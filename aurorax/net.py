import ipaddress
import re
import socket
import struct
import urllib.parse
import requests
from aurorax.config import ALLOWED_PARTS, SAFE_REPO, SAFE_TOKEN

def _is_global_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
        if getattr(ip, "ipv4_mapped", None) is not None:
            ip = ip.ipv4_mapped
        return bool(ip.is_global) and not (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified
        )
    except ValueError:
        return False


def is_safe_public_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            return False
        host = p.hostname.strip(".").lower()
        if not host or host in ("localhost", "localhost.localdomain"):
            return False
        port = p.port or (443 if p.scheme == "https" else 80)
        if port not in (80, 443, 8080, 8443):
            return False
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not infos:
            return False
        for info in infos:
            ip_str = info[4][0]
            if not _is_global_ip(ip_str):
                return False
        return True
    except Exception:
        return False


def safe_http_request(method: str, url: str, max_redirects: int = 5, **kwargs):
    """Jalankan HTTP request dengan validasi SSRF di setiap lompatan redirect."""
    cur_url = url
    kwargs.pop("allow_redirects", None)
    for _ in range(max_redirects + 1):
        if not is_safe_public_url(cur_url):
            raise ValueError("URL atau target redirect mengarah ke alamat non-publik / tidak diizinkan.")
        resp = requests.request(method, cur_url, allow_redirects=False, **kwargs)
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location")
            resp.close()
            if not loc:
                return resp, cur_url
            cur_url = urllib.parse.urljoin(cur_url, loc)
            continue
        return resp, cur_url
    raise ValueError("Terlalu banyak redirect pada URL.")


def _pb_read_varint(buf: bytes, pos: int):
    val = 0
    shift = 0
    blen = len(buf)
    while pos < blen:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
        if shift > 63:
            break
    return val, pos


def _pb_parse_payload_partitions(manifest: bytes) -> set:
    parts = set()
    pos = 0
    mlen = len(manifest)
    while pos < mlen:
        tag, pos = _pb_read_varint(manifest, pos)
        field_num = tag >> 3
        wire_type = tag & 7
        if wire_type == 0:
            _, pos = _pb_read_varint(manifest, pos)
        elif wire_type == 1:
            pos += 8
        elif wire_type == 2:
            ln, pos = _pb_read_varint(manifest, pos)
            end = pos + ln
            if end > mlen:
                break
            if field_num == 13:  # DeltaArchiveManifest.partitions (PartitionUpdate)
                sub = manifest[pos:end]
                sp = 0
                slen = len(sub)
                while sp < slen:
                    stag, sp = _pb_read_varint(sub, sp)
                    sfn = stag >> 3
                    swt = stag & 7
                    if swt == 0:
                        _, sp = _pb_read_varint(sub, sp)
                    elif swt == 1:
                        sp += 8
                    elif swt == 2:
                        sln, sp = _pb_read_varint(sub, sp)
                        send = sp + sln
                        if send > slen:
                            break
                        if sfn == 1:  # PartitionUpdate.partition_name
                            pname = sub[sp:send].decode("utf-8", errors="ignore").strip()
                            if pname:
                                parts.add(pname if pname.endswith(".img") else f"{pname}.img")
                            break
                        sp = send
                    elif swt == 5:
                        sp += 4
                    else:
                        break
            pos = end
        elif wire_type == 5:
            pos += 4
        else:
            break
    return parts


def preflight_check_rom_zip(url: str, wanted_parts: list) -> dict:
    """Validasi cepat via HTTP Range (anti-SSRF per redirect): cek link valid .zip & partisi tersedia."""
    fallback = {"ok": True, "checked": False, "valid_parts": list(wanted_parts), "missing_parts": [], "available_sample": [], "final_url": url}
    try:
        r0, safe_url = safe_http_request("GET", url, headers={"Range": "bytes=0-3"}, timeout=12)
        fallback["final_url"] = safe_url
        if r0.status_code >= 400:
            return {"ok": False, "error": f"Link tidak dapat diakses (HTTP {r0.status_code})."}
        head = r0.content[:4]
        if head not in (b"PK\x03\x04", b"PK\x05\x06"):
            low = head.lower()
            if low.startswith(b"<") or b"htm" in r0.headers.get("Content-Type", "").lower():
                return {"ok": False, "error": "Link mengarah ke halaman web (HTML), bukan direct link file `.zip`."}
            if head[:2] == b"\x1f\x8b":
                return {"ok": False, "error": "File adalah Fastboot ROM (`.tgz`/`.gz`), bukan Recovery/OTA ROM `.zip`."}
            return {"ok": False, "error": "File pada link tersebut bukan arsip `.zip` yang valid."}
        cr = r0.headers.get("Content-Range", "")
        m_cr = re.search(r"/(\d+)$", cr)
        if r0.status_code != 206 or not m_cr:
            return fallback
        total_size = int(m_cr.group(1))
        if total_size < 64:
            return {"ok": False, "error": "Ukuran file `.zip` terlalu kecil / rusak."}

        tail_sz = min(total_size, 262144)
        tail_start = total_size - tail_sz
        rt, _ = safe_http_request("GET", safe_url, headers={"Range": f"bytes={tail_start}-{total_size - 1}"}, timeout=15)
        if rt.status_code not in (200, 206):
            return fallback
        tail = rt.content
        eocd_pos = tail.rfind(b"PK\x05\x06")
        if eocd_pos < 0 or eocd_pos + 22 > len(tail):
            return fallback
        cd_size, cd_offset = struct.unpack_from("<II", tail, eocd_pos + 12)
        if cd_offset == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:
            loc_pos = tail.rfind(b"PK\x06\x07", 0, eocd_pos)
            if loc_pos >= 0 and loc_pos + 20 <= len(tail):
                z64_off = struct.unpack_from("<Q", tail, loc_pos + 8)[0]
                if z64_off >= tail_start and (z64_off - tail_start) + 56 <= len(tail):
                    rel = z64_off - tail_start
                    if tail[rel : rel + 4] == b"PK\x06\x06":
                        cd_size, cd_offset = struct.unpack_from("<QQ", tail, rel + 40)
                else:
                    rz64, _ = safe_http_request("GET", safe_url, headers={"Range": f"bytes={z64_off}-{z64_off + 55}"}, timeout=12)
                    if rz64.status_code in (200, 206) and rz64.content[:4] == b"PK\x06\x06" and len(rz64.content) >= 56:
                        cd_size, cd_offset = struct.unpack_from("<QQ", rz64.content, 40)
        if cd_size == 0 or cd_size > 2 * 1024 * 1024:
            return fallback
        if cd_offset >= tail_start and (cd_offset - tail_start) + cd_size <= len(tail):
            cd_data = tail[cd_offset - tail_start : cd_offset - tail_start + cd_size]
        else:
            rcd, _ = safe_http_request("GET", safe_url, headers={"Range": f"bytes={cd_offset}-{cd_offset + cd_size - 1}"}, timeout=15)
            if rcd.status_code not in (200, 206):
                return fallback
            cd_data = rcd.content

        entries = {}
        pos = 0
        clen = len(cd_data)
        while pos + 46 <= clen:
            if cd_data[pos : pos + 4] != b"PK\x01\x02":
                break
            comp_method = struct.unpack_from("<H", cd_data, pos + 10)[0]
            fn_len, ex_len, cm_len = struct.unpack_from("<HHH", cd_data, pos + 28)
            loc_off = struct.unpack_from("<I", cd_data, pos + 42)[0]
            fn_start = pos + 46
            ex_start = fn_start + fn_len
            if ex_start + ex_len > clen:
                break
            fname = cd_data[fn_start:ex_start].decode("utf-8", errors="ignore")
            if loc_off == 0xFFFFFFFF:
                ep = ex_start
                ex_end = ex_start + ex_len
                while ep + 4 <= ex_end:
                    hid, hsz = struct.unpack_from("<HH", cd_data, ep)
                    ep += 4
                    if hid == 0x0001 and ep + hsz <= ex_end:
                        vals = []
                        for off_i in range(0, hsz, 8):
                            if off_i + 8 <= hsz:
                                vals.append(struct.unpack_from("<Q", cd_data, ep + off_i)[0])
                        if vals:
                            loc_off = vals[-1]
                        break
                    ep += hsz
            entries[fname] = (comp_method, loc_off)
            pos = ex_start + ex_len + cm_len

        available = set()
        payload_entry = None
        for k, v in entries.items():
            base = k.rsplit("/", 1)[-1].lower()
            if base == "payload.bin":
                payload_entry = v
            elif base.endswith(".img"):
                available.add(base)

        if payload_entry is not None and payload_entry[0] == 0:
            loc_off = payload_entry[1]
            rlh, _ = safe_http_request("GET", safe_url, headers={"Range": f"bytes={loc_off}-{loc_off + 511}"}, timeout=15)
            if rlh.status_code in (200, 206) and rlh.content[:4] == b"PK\x03\x04" and len(rlh.content) >= 30:
                lfn, lex = struct.unpack_from("<HH", rlh.content, 26)
                p_start = loc_off + 30 + lfn + lex
                rp_hdr, _ = safe_http_request("GET", safe_url, headers={"Range": f"bytes={p_start}-{p_start + 23}"}, timeout=12)
                if rp_hdr.status_code in (200, 206) and rp_hdr.content[:4] == b"CrAU" and len(rp_hdr.content) >= 24:
                    manifest_sz = struct.unpack_from(">Q", rp_hdr.content, 12)[0]
                    if 0 < manifest_sz <= 2 * 1024 * 1024:
                        rm, _ = safe_http_request("GET", safe_url, headers={"Range": f"bytes={p_start + 24}-{p_start + 24 + manifest_sz - 1}"}, timeout=18)
                        if rm.status_code in (200, 206):
                            available.update(_pb_parse_payload_partitions(rm.content))

        if not available:
            return fallback

        valid = [p for p in wanted_parts if p.lower() in available]
        missing = [p for p in wanted_parts if p.lower() not in available]
        return {
            "ok": True,
            "checked": True,
            "valid_parts": valid,
            "missing_parts": missing,
            "available_sample": sorted(p for p in available if p in ALLOWED_PARTS) or sorted(available)[:12],
            "final_url": safe_url,
        }
    except ValueError as ve:
        return {"ok": False, "error": str(ve)}
    except Exception:
        return fallback


def detect_defconfig(repo: str, branch: str, codename: str) -> str:
    hdrs = {"Accept": "application/vnd.github+json"}
    for sub, prefix in (("arch/arm64/configs/vendor", "vendor/"), ("arch/arm64/configs", "")):
        try:
            r = requests.get(
                f"https://api.github.com/repos/{repo}/contents/{sub}?ref={branch}",
                headers=hdrs,
                timeout=8,
            )
            if r.status_code != 200:
                continue
            names = [item["name"] for item in r.json() if isinstance(item, dict) and item.get("type") == "file"]
            for pat in (f"{codename}-perf_defconfig", f"{codename}_defconfig"):
                if pat in names:
                    return prefix + pat
            for n in names:
                if codename in n.lower() and n.endswith("_defconfig"):
                    return prefix + n
        except Exception:
            continue
    return f"vendor/{codename}-perf_defconfig"


def search_github_candidates(codename: str) -> list:
    hdrs = {"Accept": "application/vnd.github+json"}
    q = f"kernel {codename} 4.19"
    try:
        r = requests.get(
            "https://api.github.com/search/repositories",
            params={"q": q, "sort": "stars", "per_page": 5},
            headers=hdrs,
            timeout=10,
        )
        if r.status_code != 200:
            return []
        items = r.json().get("items", [])[:3]
    except Exception:
        return []

    out = []
    for it in items:
        repo = it.get("full_name", "")
        branch = it.get("default_branch", "main")
        if not (SAFE_REPO.match(repo) and SAFE_TOKEN.match(branch)):
            continue
        defcfg = detect_defconfig(repo, branch, codename)
        if not SAFE_TOKEN.match(defcfg):
            defcfg = f"{codename}_defconfig"
        out.append((repo, branch, defcfg, "Image.gz"))
    return out

