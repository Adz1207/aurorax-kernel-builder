import gzip
import io
import os
import re
import shutil
import struct
import subprocess
import zipfile
import zlib

def decompress_lz4_block(blk: bytes, history: bytearray) -> bytes:
    out = bytearray()
    bp = 0
    blen = len(blk)
    while bp < blen:
        tok = blk[bp]
        bp += 1
        ll = tok >> 4
        if ll == 15:
            while bp < blen:
                b = blk[bp]
                bp += 1
                ll += b
                if b != 255:
                    break
        out.extend(blk[bp : bp + ll])
        bp += ll
        if bp >= blen or bp + 2 > blen:
            break
        off = struct.unpack_from("<H", blk, bp)[0]
        bp += 2
        ml = (tok & 0x0F) + 4
        if (tok & 0x0F) == 15:
            while bp < blen:
                b = blk[bp]
                bp += 1
                ml += b
                if b != 255:
                    break
        cur_len = len(out)
        if off <= cur_len:
            start = cur_len - off
            if off >= ml:
                out.extend(out[start : start + ml])
            else:
                for i in range(ml):
                    out.append(out[start + i])
        else:
            hist_off = len(history) - (off - cur_len)
            for i in range(ml):
                if hist_off + i < len(history):
                    out.append(history[hist_off + i])
                else:
                    out.append(out[i - (len(history) - hist_off)])
    return bytes(out)


def decompress_lz4_frame_file(in_path: str, out_path: str):
    if shutil.which("lz4"):
        proc = subprocess.run(["lz4", "-d", "-f", in_path, out_path], capture_output=True, text=True, timeout=60)
        if proc.returncode == 0 and os.path.exists(out_path):
            return
    with open(in_path, "rb") as fin, open(out_path, "wb") as fout:
        if fin.read(4) != b"\x04\x22\x4d\x18":
            raise ValueError("Bukan file LZ4 Samsung (.lz4) yang valid.")
        flg, _ = struct.unpack("<BB", fin.read(2))
        b_indep = bool((flg >> 5) & 1)
        b_cksum = bool((flg >> 4) & 1)
        if (flg >> 3) & 1:
            fin.read(8)
        if flg & 1:
            fin.read(4)
        fin.read(1)
        history = bytearray()
        while True:
            hdr = fin.read(4)
            if len(hdr) < 4:
                break
            raw_sz = struct.unpack("<I", hdr)[0]
            if raw_sz == 0:
                break
            uncompressed = bool(raw_sz & 0x80000000)
            data = fin.read(raw_sz & 0x7FFFFFFF)
            if b_cksum:
                fin.read(4)
            chunk = data if uncompressed else decompress_lz4_block(data, history)
            fout.write(chunk)
            if not b_indep:
                history.extend(chunk)
                if len(history) > 65536:
                    del history[:-65536]


def classify_extracted_img(out_name: str, head24: bytes):
    """Deteksi tipe file .img hasil extract .lz4 Samsung + auto-scan jika boot.img berisi kernel."""
    low = out_name.lower()
    if head24[:8] == b"ANDROID!":
        res = inspect_boot_bytes(head24)
        if res.get("ok"):
            return "boot_kernel", res, None
        if "init_boot" in low:
            return (
                "init_boot",
                None,
                "📦 *Tipe File:* `Android Init Boot / Ramdisk` (tanpa kernel — normal untuk Android 13+, digunakan untuk patch Magisk / APatch / KernelSU).",
            )
        if "recovery" in low:
            return "recovery", None, "🛠️ *Tipe File:* `Android Recovery Image` (partisi recovery)."
        return "android_img", None, "📦 *Tipe File:* `Android Boot/Ramdisk Image` (header `ANDROID!`, tanpa kernel image di dalamnya)."
    if head24[:8] == b"VNDRBOOT":
        return "vendor_boot", None, "📦 *Tipe File:* `Vendor Boot Image` (`VNDRBOOT` — ramdisk vendor & DTB)."
    if head24[:4] == b"AVB0" or "vbmeta" in low:
        return "vbmeta", None, "🛡️ *Tipe File:* `Android Verified Boot Metadata` (`AVB0` — untuk disable verity/verification saat flash)."
    if head24[:4] == b"\xd7\xb7\xab\x1e" or "dtbo" in low:
        return "dtbo", None, "🧩 *Tipe File:* `Device Tree Blob Overlay` (`DTBO`)."
    return "raw_img", None, "📄 *Tipe File:* `Raw Partition Image (.img)`."


def decompress_lz4_legacy(data: bytes) -> bytes:
    pos = 4
    out = bytearray()
    n = len(data)
    while pos + 4 <= n:
        blk_sz = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if blk_sz == 0 or blk_sz == 0x184C2102 or pos + blk_sz > n:
            break
        blk = data[pos : pos + blk_sz]
        pos += blk_sz
        bp = 0
        blen = len(blk)
        while bp < blen:
            token = blk[bp]
            bp += 1
            lit_len = token >> 4
            if lit_len == 15:
                while bp < blen:
                    b = blk[bp]
                    bp += 1
                    lit_len += b
                    if b != 255:
                        break
            out.extend(blk[bp : bp + lit_len])
            bp += lit_len
            if bp >= blen:
                break
            if bp + 2 > blen:
                break
            offset = struct.unpack_from("<H", blk, bp)[0]
            bp += 2
            match_len = (token & 0x0F) + 4
            if (token & 0x0F) == 15:
                while bp < blen:
                    b = blk[bp]
                    bp += 1
                    match_len += b
                    if b != 255:
                        break
            start = len(out) - offset
            if start < 0:
                break
            for i in range(match_len):
                out.append(out[start + i])
    return bytes(out)


_GKI_KMI_BRANCH_MAP = {
    ("12", "5.10"): "android12-5.10-lts",
    ("13", "5.10"): "android13-5.10-lts",
    ("13", "5.15"): "android13-5.15-lts",
    ("14", "5.15"): "android14-5.15-lts",
    ("14", "6.1"): "android14-6.1-lts",
    ("15", "6.6"): "android15-6.6-lts",
    ("16", "6.12"): "android16-6.12-lts",
}


def detect_gki_kmi(banner: str, ver_tuple: tuple[int, int]) -> dict:
    """Deteksi apakah kernel >= 5.10 memakai KMI GKI AOSP resmi (-androidXX-Y-) atau Non-GKI Modern / Custom KMI."""
    if not ver_tuple or ver_tuple < (5, 10):
        return {"is_gki_kmi": False, "gki_kmi": "", "gki_branch_hint": "", "non_gki_modern": False}
    m = re.search(r"\b(\d+\.\d+)\.\d+-android(\d+)-(\d+)\b", banner or "")
    if m:
        kver, aver = m.group(1), m.group(2)
        kmi = f"android{aver}-{kver}"
        br = _GKI_KMI_BRANCH_MAP.get((aver, kver), "")
        return {"is_gki_kmi": True, "gki_kmi": kmi, "gki_branch_hint": br, "non_gki_modern": False}
    return {"is_gki_kmi": False, "gki_kmi": "", "gki_branch_hint": "", "non_gki_modern": True}


def inspect_boot_bytes(raw: bytes) -> dict:
    if len(raw) < 4096 or raw[:8] != b"ANDROID!":
        return {"ok": False, "error": "Bukan file Android boot.img yang valid (header ANDROID! tidak ditemukan)."}
    k_sz = struct.unpack("<I", raw[8:12])[0]
    r_sz = struct.unpack("<I", raw[12:16])[0]
    hdr_ver = struct.unpack("<I", raw[40:44])[0]
    page_sz = 4096 if hdr_ver >= 3 else struct.unpack("<I", raw[36:40])[0]
    if page_sz not in (2048, 4096, 8192, 16384):
        page_sz = 4096
    if page_sz + k_sz > len(raw):
        return {"ok": False, "error": f"Data boot.img terpotong (butuh {(page_sz + k_sz)/1024/1024:.1f} MB)."}

    k = raw[page_sz : page_sz + k_sz]
    try:
        if k[:2] == b"\x1f\x8b":
            img = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(k)
            comp = "gzip"
        elif k[:4] == b"\x02\x21\x4c\x18":
            img = decompress_lz4_legacy(k)
            comp = "lz4_legacy"
        else:
            img = k
            comp = "raw/other"
    except Exception as e:
        return {"ok": False, "error": f"Gagal dekompresi kernel: {e}"}

    banner = "Tidak terdeteksi"
    for m in re.finditer(rb"Linux version ([^\x00\n]{5,220})", img):
        s = m.group(1).decode("utf-8", errors="replace")
        if "%s" not in s:
            banner = s
            break
    vm = re.match(r"(\d+)\.(\d+)\.(\d+)", banner)
    ver_tuple = (int(vm.group(1)), int(vm.group(2))) if vm else (0, 0)

    cfg_status = {}
    pos = img.find(b"IKCFG_ST")
    if pos != -1:
        end = img.find(b"IKCFG_ED", pos)
        if end != -1:
            try:
                cfg_txt = gzip.decompress(img[pos + 8 : end]).decode("utf-8", errors="ignore")
                for key in ("CONFIG_KALLSYMS", "CONFIG_KALLSYMS_ALL", "CONFIG_OVERLAY_FS", "CONFIG_KPROBES", "CONFIG_KSU", "CONFIG_CFI_CLANG"):
                    if f"{key}=y" in cfg_txt:
                        cfg_status[key] = "y"
                    elif f"# {key} is not set" in cfg_txt:
                        cfg_status[key] = "n"
            except Exception:
                pass

    kmi_info = detect_gki_kmi(banner, ver_tuple)
    return {
        "ok": True,
        "source": "boot",
        "hdr_ver": hdr_ver,
        "comp": comp,
        "k_mb": k_sz / 1024 / 1024,
        "r_sz": r_sz,
        "banner": banner,
        "ver_tuple": ver_tuple,
        "cfg": cfg_status,
        **kmi_info,
    }


def inspect_anykernel_zip_bytes(raw: bytes) -> dict:
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        return {"ok": False, "error": "Bukan file ZIP AnyKernel3 yang valid."}
    names = z.namelist()
    ak3_str = ""
    ak3_code = ""
    if "anykernel.sh" in names:
        sh = z.read("anykernel.sh").decode("utf-8", errors="ignore")
        ms = re.search(r"kernel\.string=(.+)", sh)
        if ms:
            ak3_str = ms.group(1).strip().strip("'\"")[:80]
        mc = re.search(r"device\.name1=([A-Za-z0-9_-]+)", sh)
        if mc:
            ak3_code = mc.group(1).strip().lower()
    kname = None
    for cand in ("Image.gz-dtb", "Image.gz", "Image", "Image.lz4-dtb", "Image.lz4", "zImage"):
        if cand in names:
            kname = cand
            break
    if not kname:
        return {"ok": False, "error": "File kernel (Image / Image.gz) tidak ditemukan di dalam ZIP AnyKernel3."}
    k = z.read(kname)
    try:
        if k[:2] == b"\x1f\x8b":
            img = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(k)
            comp = "gzip"
        elif k[:4] == b"\x02\x21\x4c\x18":
            img = decompress_lz4_legacy(k)
            comp = "lz4_legacy"
        else:
            img = k
            comp = "raw/other"
    except Exception as e:
        return {"ok": False, "error": f"Gagal dekompresi {kname}: {e}"}

    banner = "Tidak terdeteksi"
    for m in re.finditer(rb"Linux version ([^\x00\n]{5,220})", img):
        s = m.group(1).decode("utf-8", errors="replace")
        if "%s" not in s:
            banner = s
            break
    vm = re.match(r"(\d+)\.(\d+)\.(\d+)", banner)
    ver_tuple = (int(vm.group(1)), int(vm.group(2))) if vm else (0, 0)

    cfg_status = {}
    pos = img.find(b"IKCFG_ST")
    if pos != -1:
        end = img.find(b"IKCFG_ED", pos)
        if end != -1:
            try:
                cfg_txt = gzip.decompress(img[pos + 8 : end]).decode("utf-8", errors="ignore")
                for key in ("CONFIG_KALLSYMS", "CONFIG_KALLSYMS_ALL", "CONFIG_OVERLAY_FS", "CONFIG_KPROBES", "CONFIG_KSU", "CONFIG_CFI_CLANG"):
                    if f"{key}=y" in cfg_txt:
                        cfg_status[key] = "y"
                    elif f"# {key} is not set" in cfg_txt:
                        cfg_status[key] = "n"
            except Exception:
                pass
    kmi_info = detect_gki_kmi(banner, ver_tuple)
    return {
        "ok": True,
        "source": "anykernel",
        "ak3_file": kname,
        "ak3_string": ak3_str,
        "ak3_codename": ak3_code,
        "comp": comp,
        "k_mb": len(k) / 1024 / 1024,
        "banner": banner,
        "ver_tuple": ver_tuple,
        "cfg": cfg_status,
        **kmi_info,
    }


def format_scan_report(res: dict) -> str:
    if not res["ok"]:
        return f"Gagal membaca file kernel: {res['error']}"
    vt = res["ver_tuple"]
    cfg = res["cfg"]
    is_gki = vt >= (5, 10)
    k_all = cfg.get("CONFIG_KALLSYMS_ALL", "tidak terbaca")
    ovl = cfg.get("CONFIG_OVERLAY_FS", "tidak terbaca")
    kpr = cfg.get("CONFIG_KPROBES", "tidak terbaca")
    ksu = cfg.get("CONFIG_KSU", "-")
    cfi = cfg.get("CONFIG_CFI_CLANG", "-")

    warnings = []
    if cfi == "y":
        warnings.append("⚠️ Terdeteksi `CONFIG_CFI_CLANG=y` (QGKI/`vendor_dlkm` terkunci). Jika `KALLSYMS_ALL=y`, cukup patch stock `boot.img` langsung tanpa mengganti kernel Image.")
    if ksu == "y":
        warnings.append("ℹ️ Kernel sudah tertanam KSU. Jika driver KSU sudah lawas, order mode *KSUN* untuk auto-update ke versi terbaru, atau *FolkPatch/APatch/Aster* (KSU lama dibersihkan otomatis).")

    is_gki_kmi = bool(res.get("is_gki_kmi"))
    non_gki_modern = bool(res.get("non_gki_modern"))
    gki_kmi = res.get("gki_kmi") or ""
    gki_br = res.get("gki_branch_hint") or ""

    if is_gki and is_gki_kmi:
        br_txt = f" (`{gki_br}`)" if gki_br else ""
        rec = f"✅ Kernel ini *GKI AOSP Resmi (`{gki_kmi}`)* — cocok pakai *GKI Built-in (FinaSU/BakaSU/KowSU)*{br_txt} atau LKM!"
    elif is_gki and non_gki_modern:
        rec = (
            "⚠️ *PERINGATAN NON-GKI MODERN / CUSTOM KMI:* Meskipun versi kernel `5.10+`, banner *tidak* memakai tag KMI AOSP resmi (`-android12/13/14/15-`). "
            "Mem-flash *GKI LTS generik berisiko tinggi BOOTLOOP* karena ketidakcocokan modul vendor (`vendor_dlkm`/`vendor_boot`)!\n"
            "• Jika root (FinaSU/KSU) sudah terpasang & hanya ingin ganti nama kernel → gunakan *🏷️ Rebrand boot.img In-Place* (`/rebrandboot`, aman 100%).\n"
            "• Jika belum ada root → patch `init_boot.img` (Magisk / KSU LKM) atau compile dari source kernel ROM ini."
        )
    elif is_gki:
        rec = "Kernel ini *GKI 5.10+* — bisa langsung pakai *FinaSU Built-in (GKI 5.10–6.12)* atau LKM!"
    elif k_all == "y" and ovl == "y":
        rec = "Kernel ini *SUDAH support FolkPatch / APatch / Aster* tanpa recompile! Anda tetap bisa order jika ingin update *KSUN terbaru* atau *Custom Brand*."
    else:
        rec = "Kernel ini *perlu recompile* (`CONFIG_KALLSYMS_ALL` belum aktif / non-GKI < 5.10). Klik tombol di bawah untuk langsung order!"
    if warnings:
        rec = rec + "\n" + "\n".join(warnings)

    extra_cfg = ""
    if ksu != "-":
        extra_cfg += f"- `CONFIG_KSU`: `{ksu}`\n"
    if cfi != "-":
        extra_cfg += f"- `CONFIG_CFI_CLANG`: `{cfi}`\n"

    if res.get("source") == "anykernel":
        extra = ""
        if res.get("ak3_string"):
            extra += f"- AnyKernel: `{res['ak3_string']}`\n"
        if res.get("ak3_codename"):
            extra += f"- Codename terdeteksi: `{res['ak3_codename']}`\n"
        return (
            "*Hasil Scan AnyKernel3 `.zip`*\n"
            f"{extra}"
            f"- Kernel: `{res['banner'][:120]}`\n"
            f"- File: `{res['ak3_file']}` | Kompresi: `{res['comp']}` | Ukuran: `{res['k_mb']:.1f} MB`\n"
            f"- `CONFIG_KALLSYMS_ALL`: `{k_all}`\n"
            f"- `CONFIG_OVERLAY_FS`: `{ovl}`\n"
            f"- `CONFIG_KPROBES`: `{kpr}`\n"
            f"{extra_cfg}\n"
            f"*Rekomendasi:*\n{rec}"
        )

    return (
        "*Hasil Scan `boot.img`*\n"
        f"- Kernel: `{res['banner'][:120]}`\n"
        f"- Boot Header: `v{res['hdr_ver']}` | Kompresi: `{res['comp']}` | Kernel: `{res['k_mb']:.1f} MB`\n"
        f"- `CONFIG_KALLSYMS_ALL`: `{k_all}`\n"
        f"- `CONFIG_OVERLAY_FS`: `{ovl}`\n"
        f"- `CONFIG_KPROBES`: `{kpr}`\n"
        f"{extra_cfg}\n"
        f"*Rekomendasi:*\n{rec}"
    )


def build_gki_brand_zip_bytes(brand: str) -> bytes:
    safe_id = re.sub(r"[^a-z0-9_]", "_", brand.lower())
    module_prop = (
        f"id=brand_{safe_id}\n"
        f"name={brand} Kernel Brand\n"
        "version=v1.0\n"
        "versionCode=1\n"
        f"author={brand}\n"
        f"description=Displays {brand} kernel brand in About Phone (/proc/version) and SUSFS uname safely without modifying boot.img.\n"
    )
    updater_script = "#MAGISK\n"
    update_binary = (
        "#!/sbin/sh\numask 022\nui_print() { echo \"$1\"; }\n"
        "OUTFD=$2\nZIPFILE=$3\nmount /data 2>/dev/null\n"
        ". /data/adb/magisk/util_functions.sh\ninstall_module\nexit 0\n"
    )
    customize_sh = (
        f"ui_print \"- Installing {brand} Kernel Brand...\"\n"
        "set_perm \"$MODPATH/service.sh\" 0 0 0755\n"
    )
    service_sh = f"""#!/system/bin/sh
sleep 3
ORIG="$(cat /proc/version 2>/dev/null)"
[ -z "$ORIG" ] && exit 0
KVER="$(printf '%s' "$ORIG" | sed -n 's/^Linux version \\([0-9][0-9]*\\.[0-9][0-9]*\\.[0-9][0-9]*\\).*/\\1/p')"
[ -z "$KVER" ] && KVER="6.1.0"
BRANDED="$(printf '%s' "$ORIG" | sed -E "s/^(Linux version )[0-9]+\\.[0-9]+\\.[0-9]+[^ ]*/\\1${{KVER}}-{brand}/; s/\\([^ )]+@[^ )]+\\)/({brand}@Build)/")"
TARGET="/dev/.brand_{safe_id}_ver"
printf '%s\\n' "$BRANDED" > "$TARGET"
chmod 0444 "$TARGET"
chcon --reference=/proc/version "$TARGET" 2>/dev/null || chcon u:object_r:proc_version:s0 "$TARGET" 2>/dev/null || true
umount /proc/version 2>/dev/null || true
mount -o bind "$TARGET" /proc/version 2>/dev/null || true
for b in /data/adb/ksu/bin/ksu_susfs /data/adb/ap/bin/ksu_susfs "$(command -v ksu_susfs 2>/dev/null)"; do
    if [ -n "$b" ] && [ -x "$b" ]; then
        "$b" set_uname "${{KVER}}-{brand}" "default" 2>/dev/null || true
        break
    fi
done
"""
    buf = io.BytesIO()
    files = {
        "module.prop": (module_prop, 0o644),
        "customize.sh": (customize_sh, 0o644),
        "service.sh": (service_sh, 0o755),
        "META-INF/com/google/android/updater-script": (updater_script, 0o644),
        "META-INF/com/google/android/update-binary": (update_binary, 0o755),
    }
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, (content, mode) in files.items():
            zi = zipfile.ZipInfo(name)
            zi.external_attr = (mode & 0xFFFF) << 16
            z.writestr(zi, content.replace("\r\n", "\n").encode("utf-8"))
    return buf.getvalue()


def analyze_root_stack(text: str) -> str:
    s = text.lower()
    issues = []
    tips = []

    managers = [m for m in ("magisk", "kernelsu", "ksun", "bakasu", "finasu", "kowsu", "aurorasu", "aurora manager", "yukisu", "sukisu", "apatch", "folkpatch", "aster") if m in s]
    norm_mgrs = set()
    for m in managers:
        if m in ("kernelsu", "ksun", "bakasu", "finasu", "kowsu", "aurorasu", "aurora manager", "yukisu", "sukisu"):
            norm_mgrs.add("KernelSU/FinaSU")
        elif m in ("apatch", "folkpatch", "aster"):
            norm_mgrs.add("APatch/FolkPatch/Aster")
        else:
            norm_mgrs.add("Magisk")
    if len(norm_mgrs) > 1:
        issues.append(f"❌ *Bentrok Root Manager:* Terdeteksi lebih dari satu root manager ({', '.join(sorted(norm_mgrs))}). Gunakan hanya *1 root manager* agar `su` & mount tidak bentrok.")

    zygisks = [z for z in ("zygisknext", "rezygisk", "neozygisk", "folkzygisk", "magisk zygisk", "built-in zygisk") if z in s]
    if len(zygisks) > 1:
        issues.append(f"❌ *Bentrok Zygisk:* Terdeteksi > 1 implementasi Zygisk ({', '.join(zygisks)}). Pilih *salah satu saja* (jika pakai ZygiskNext/ReZygisk/NeoZygisk, matikan Zygisk bawaan).")

    if "shamiko" in s and any(k in s for k in ("rezygisk", "neozygisk")):
        issues.append("⚠️ *Kompatibilitas Shamiko:* Shamiko umumnya hanya berjalan optimal dengan ZygiskNext / Magisk Zygisk, bukan ReZygisk/NeoZygisk.")

    if any(k in s for k in ("smalipatcher", "services.jar")) and "lsposed" in s:
        tips.append("ℹ️ *SmaliPatcher + LSPosed:* Pastikan tidak ada modul Xposed yang mem-hook method `services.jar` yang sama dengan patch Smali Anda agar tidak bootloop.")

    if "overlayfs" in s and "magic mount" in s:
        issues.append("⚠️ *Bentrok Mount:* Jangan aktifkan OverlayFS dan Magic Mount secara bersamaan pada modul meta.")

    if not issues:
        header = "✅ *Tidak Ditemukan Konflik Kritis!* Stack modul Anda terlihat rapi."
    else:
        header = "🚨 *Ditemukan Potensi Konflik Stack Modul:*"

    tips.append("• Selalu backup `boot.img` / `init_boot.img` original sebelum pasang modul sistem baru.")
    tips.append("• Pastikan tahu cara masuk *Safe Mode* (KSU/APatch: tekan Vol Down 3× saat boot) atau TWRP untuk disable modul jika bootloop.")

    body = "\n".join(issues) + ("\n\n" if issues else "\n") + "*Saran Pengecekan:*\n" + "\n".join(tips)
    return f"🩺 *Hasil Analisis Stack Root*\n\n{header}\n{body}"


def detect_kernel_tcp_algos(raw_zip: bytes) -> dict:
    """Scan AnyKernel3 .zip untuk mendeteksi versi kernel, algoritma TCP congestion yang tersedia, dan rekomendasi terbaik."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw_zip))
    except Exception:
        return {"ok": False, "error": "Bukan file ZIP AnyKernel3 yang valid."}
    names = z.namelist()
    if "anykernel.sh" not in names:
        return {"ok": False, "error": "File `anykernel.sh` tidak ditemukan — pastikan ini arsip AnyKernel3 `.zip`."}
    kname = next((c for c in ("Image.gz-dtb", "Image.gz", "Image", "Image.lz4-dtb", "Image.lz4", "zImage") if c in names), None)
    if not kname:
        return {"ok": False, "error": "File kernel (`Image` / `Image.gz`) tidak ditemukan di dalam ZIP AnyKernel3."}
    k = z.read(kname)
    try:
        if k[:2] == b"\x1f\x8b":
            img = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(k)
        elif k[:4] == b"\x02\x21\x4c\x18":
            img = decompress_lz4_legacy(k)
        else:
            img = k
    except Exception as e:
        return {"ok": False, "error": f"Gagal dekompresi `{kname}`: {e}"}

    banner = "Tidak terdeteksi"
    for m in re.finditer(rb"Linux version ([^\x00\n]{5,220})", img):
        s = m.group(1).decode("utf-8", errors="replace")
        if "%s" not in s:
            banner = s
            break
    vm = re.match(r"(\d+)\.(\d+)\.(\d+)", banner)
    ver_tuple = (int(vm.group(1)), int(vm.group(2))) if vm else (0, 0)

    known = ("bbr", "westwood", "cubic", "vegas", "htcp", "veno", "bic", "illinois", "yeah", "reno")
    available = []
    default_algo = ""
    pos = img.find(b"IKCFG_ST")
    if pos != -1:
        end = img.find(b"IKCFG_ED", pos)
        if end != -1:
            try:
                cfg_txt = gzip.decompress(img[pos + 8 : end]).decode("utf-8", errors="ignore")
                md = re.search(r'^CONFIG_DEFAULT_TCP_CONG="([^"]+)"', cfg_txt, re.M)
                if md:
                    default_algo = md.group(1).strip().lower()
                for alg in known:
                    if alg == "reno" or f"CONFIG_TCP_CONG_{alg.upper()}=y" in cfg_txt:
                        available.append(alg)
            except Exception:
                pass
    if not available:
        for alg in known:
            if alg == "reno" or (f"tcp_{alg}".encode() in img) or (b"\x00" + alg.encode() + b"\x00" in img):
                available.append(alg)
        if "cubic" not in available:
            available.append("cubic")

    if "bbr" in available:
        rec = "bbr"
        rec_reason = "BBR tersedia di kernel ini — throughput tertinggi & latency paling stabil untuk 4G/5G & gaming."
    elif "westwood" in available:
        rec = "westwood"
        rec_reason = "BBR tidak ada di kernel ini; Westwood adalah pilihan terbaik untuk sinyal seluler naik-turun (atau pilih Recompile Baru untuk menanam BBR)."
    else:
        rec = "cubic"
        rec_reason = "Kernel ini hanya punya algoritma standar (Cubic/Reno). Untuk mendapatkan BBR / Westwood, pilih opsi Recompile Baru."

    return {
        "ok": True,
        "banner": banner,
        "ver_tuple": ver_tuple,
        "available": available,
        "default_algo": default_algo or "cubic",
        "recommended": rec,
        "rec_reason": rec_reason,
    }


def patch_anykernel_tcp_zip(raw_zip: bytes, algo: str) -> bytes:
    """Modifikasi AnyKernel3 .zip existing dengan menyisipkan overlay.d/init.aurorax_tcp.rc dan label kernel.string."""
    algo = re.sub(r"[^a-z0-9_]", "", algo.lower()) or "bbr"
    qdisc = "fq" if algo == "bbr" else "fq_codel"
    rc_content = (
        "# AuroraX TCP Congestion Auto-Tweak\n"
        "on property:sys.boot_completed=1\n"
        f"    write /proc/sys/net/core/default_qdisc {qdisc}\n"
        f"    write /proc/sys/net/ipv4/tcp_congestion_control {algo}\n"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "ramdisk/overlay.d/init.aurorax_tcp.rc":
                continue
            data = zin.read(item.filename)
            if item.filename == "anykernel.sh":
                sh = data.decode("utf-8", errors="ignore")
                if f"[TCP:{algo.upper()}]" not in sh:
                    sh = re.sub(
                        r"(kernel\.string=[^\r\n'\"]+)",
                        rf"\1 [TCP:{algo.upper()}]",
                        sh,
                        count=1,
                    )
                data = sh.encode("utf-8")
            zout.writestr(item, data)
        zi = zipfile.ZipInfo("ramdisk/overlay.d/init.aurorax_tcp.rc")
        zi.external_attr = 0o750 << 16
        zout.writestr(zi, rc_content)
    return out.getvalue()


def build_tcp_module_zip_bytes(algo: str) -> bytes:
    """Buat modul flashable Magisk / KernelSU / APatch pendamping agar TCP congestion 100% aktif di semua Android."""
    algo = re.sub(r"[^a-z0-9_]", "", algo.lower()) or "bbr"
    qdisc = "fq" if algo == "bbr" else "fq_codel"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "module.prop",
            f"id=aurorax_tcp_{algo}\n"
            f"name=AuroraX TCP Congestion ({algo.upper()})\n"
            "version=v1.0\n"
            "versionCode=1\n"
            "author=AuroraX\n"
            f"description=Set default TCP congestion control to {algo} ({qdisc}) on boot.\n",
        )
        z.writestr(
            "service.sh",
            "#!/system/bin/sh\n"
            "while [ \"$(getprop sys.boot_completed)\" != \"1\" ]; do sleep 2; done\n"
            "sleep 3\n"
            f"if grep -qw \"{algo}\" /proc/sys/net/ipv4/tcp_available_congestion_control 2>/dev/null; then\n"
            f"  echo \"{qdisc}\" > /proc/sys/net/core/default_qdisc 2>/dev/null || true\n"
            f"  echo \"{algo}\" > /proc/sys/net/ipv4/tcp_congestion_control 2>/dev/null || true\n"
            "fi\n",
        )
        z.writestr(
            "META-INF/com/google/android/update-binary",
            "#!/sbin/sh\n"
            "OUTFD=$2; ZIPFILE=$3\n"
            "ui_print() { echo \"ui_print $1\" > /proc/self/fd/$OUTFD; echo \"ui_print\" > /proc/self/fd/$OUTFD; }\n"
            f"ui_print \"Installing AuroraX TCP Congestion ({algo.upper()})...\"\n"
            "mkdir -p \"$MODPATH\"\n"
            "unzip -o \"$ZIPFILE\" module.prop service.sh -d \"$MODPATH\" >/dev/null\n"
            "chmod 0755 \"$MODPATH/service.sh\"\n"
            "ui_print \"Done! Reboot to apply.\"\n",
        )
        z.writestr("META-INF/com/google/android/updater-script", "#MAGISK\n")
    return buf.getvalue()


def rebrand_boot_image_bytes(raw: bytes, new_brand: str, new_builder: str = "") -> dict:
    """Binary-patch in-place nama brand & builder di boot.img (uncompressed ARM64 Image)
    tanpa menyentuh VERMAGIC_STRING atau path /lib/firmware/ agar modul vendor .ko tetap aman 100%.
    """
    brand = re.sub(r"[^A-Za-z0-9._-]", "", (new_brand or "").strip())[:24]
    if len(brand) < 2:
        return {"ok": False, "error": "Nama brand tidak valid (minimal 2 karakter: huruf/angka/`-`/`_`/`.`)."}
    builder = (new_builder or f"{brand}@Build").strip()[:32]

    if len(raw) < 4096 or raw[:8] != b"ANDROID!":
        return {"ok": False, "error": "Bukan file Android boot.img yang valid (header ANDROID! tidak ditemukan)."}

    k_sz = struct.unpack("<I", raw[8:12])[0]
    r_sz = struct.unpack("<I", raw[12:16])[0]
    hdr_ver = struct.unpack("<I", raw[40:44])[0]
    page_sz = 4096 if hdr_ver >= 3 else struct.unpack("<I", raw[36:40])[0]
    if page_sz not in (2048, 4096, 8192, 16384):
        page_sz = 4096
    if k_sz == 0 or page_sz + k_sz > len(raw):
        return {"ok": False, "error": "Ukuran kernel di boot.img tidak valid atau file terpotong."}

    k_slice = raw[page_sz : page_sz + k_sz]
    if k_slice[:2] == b"\x1f\x8b" or k_slice[:4] == b"\x02\x21\x4c\x18":
        return {
            "ok": False,
            "error": (
                "Kernel di dalam boot.img terkompresi (`gzip`/`lz4`). "
                "Fitur Rebrand In-Place saat ini khusus untuk kernel `Image` mentah (GKI / Android 12–16 modern). "
                "Untuk kernel terkompresi (< 5.10), gunakan menu Recompile Custom Brand."
            ),
        }

    kimg = bytearray(k_slice)
    bm = None
    for m in re.finditer(rb"Linux version ([^\s\x00]{5,64}) \(([^)\x00]{3,64})\)", kimg):
        if b"%s" not in m.group(0):
            bm = m
            break
    if not bm:
        return {"ok": False, "error": "Banner `Linux version ...` tidak ditemukan di kernel Image."}

    old_rel_b = bm.group(1)
    old_bld_b = bm.group(2)
    old_rel = old_rel_b.decode("utf-8", errors="ignore")
    old_bld = old_bld_b.decode("utf-8", errors="ignore")

    # Bangun new_rel dengan panjang <= len(old_rel) agar tidak menggeser offset byte 1 pun
    # Contoh: "6.6.144-HyperNet-ge67b42bbbb92" -> "6.6.144-AuroraX-ge67b42bbbb92"
    m_rel = re.match(r"^(\d+\.\d+\.\d+)-([^-]+)(.*)$", old_rel)
    if m_rel:
        cand = f"{m_rel.group(1)}-{brand}{m_rel.group(3)}"
        if len(cand.encode("utf-8")) > len(old_rel_b):
            # Pangkas suffix hash jika brand baru lebih panjang dari brand lama
            max_suf = len(old_rel_b) - len(f"{m_rel.group(1)}-{brand}".encode("utf-8"))
            if max_suf >= 0:
                cand = f"{m_rel.group(1)}-{brand}{m_rel.group(3)[:max_suf]}"
            else:
                cand = f"{m_rel.group(1)}-{brand}"[: len(old_rel_b)]
    else:
        cand = f"{old_rel.split('-')[0]}-{brand}"[: len(old_rel_b)]
    new_rel_b = cand.encode("utf-8")
    if len(new_rel_b) > len(old_rel_b):
        return {"ok": False, "error": f"Nama brand terlalu panjang untuk slot release `{old_rel}` (maks {len(old_rel_b)} byte)."}

    new_bld_b = builder.encode("utf-8")
    if len(new_bld_b) > len(old_bld_b):
        new_bld_b = new_bld_b[: len(old_bld_b)]

    def _patch_cstr(buf: bytearray, start: int, repls: list[tuple[bytes, bytes]]) -> bool:
        end = buf.find(b"\x00", start)
        if end == -1 or end <= start:
            return False
        orig = bytes(buf[start:end])
        upd = orig
        changed = False
        for o, n in repls:
            if o and o in upd:
                upd = upd.replace(o, n, 1)
                changed = True
        if not changed or len(upd) > len(orig):
            return False
        buf[start:end] = upd + b"\x00" * (len(orig) - len(upd))
        return True

    patched_banners = 0
    # 1) Patch linux_proc_banner ("%s version %s (<old_bld>)...")
    proc_needle = b"%s version %s (" + old_bld_b + b")"
    pos = 0
    while True:
        idx = kimg.find(proc_needle, pos)
        if idx == -1:
            break
        if _patch_cstr(kimg, idx, [(b"(" + old_bld_b + b")", b"(" + new_bld_b + b")")]):
            patched_banners += 1
        pos = idx + len(proc_needle)

    # 2) Patch semua linux_banner ("Linux version <old_rel> (<old_bld>)...")
    lb_needle = b"Linux version " + old_rel_b + b" (" + old_bld_b + b")"
    pos = 0
    while True:
        idx = kimg.find(lb_needle, pos)
        if idx == -1:
            break
        if _patch_cstr(
            kimg,
            idx,
            [(old_rel_b, new_rel_b), (b"(" + old_bld_b + b")", b"(" + new_bld_b + b")")],
        ):
            patched_banners += 1
        pos = idx + len(lb_needle)

    # 3) Patch standalone init_uts_ns.name.release (\x00<old_rel>\x00) — JANGAN sentuh VERMAGIC_STRING atau /lib/firmware/
    patched_uts = 0
    uts_needle = b"\x00" + old_rel_b + b"\x00"
    pos = 0
    while True:
        idx = kimg.find(uts_needle, pos)
        if idx == -1:
            break
        str_start = idx + 1
        before = bytes(kimg[max(0, str_start - 32) : str_start])
        after = bytes(kimg[str_start + len(old_rel_b) : str_start + len(old_rel_b) + 24])
        is_fw_path = b"firmware/" in before
        is_vermagic = b"SMP" in after or b"mod_unload" in after or b"modversions" in after
        if not is_fw_path and not is_vermagic:
            if _patch_cstr(kimg, str_start, [(old_rel_b, new_rel_b)]):
                patched_uts += 1
        pos = idx + len(uts_needle)

    if patched_banners == 0 and patched_uts == 0:
        return {"ok": False, "error": "Tidak ada string banner/UTS yang bisa di-patch dengan aman."}

    # Pastikan VERMAGIC_STRING (jika ada) tetap utuh 100%
    vermagic_intact = (old_rel_b + b" SMP") in kimg or (old_rel_b + b" preempt") in kimg

    # Rakit ulang boot.img bersih tanpa AVB footer lama yang sudah tidak cocok
    def _up(n: int) -> int:
        return ((n + page_sz - 1) // page_sz) * page_sz if n else 0

    hdr = bytearray(raw[:page_sz])
    if hdr_ver >= 4:
        struct.pack_into("<I", hdr, 1580, 0)  # signature_size = 0
        payload_end = page_sz + _up(k_sz) + _up(r_sz)
    elif hdr_ver == 3:
        payload_end = page_sz + _up(k_sz) + _up(r_sz)
    else:
        s_sz = struct.unpack("<I", raw[24:28])[0]
        rec_sz = struct.unpack("<I", raw[1632:1636])[0] if hdr_ver >= 1 and len(raw) >= 1660 else 0
        dtb_sz = struct.unpack("<I", raw[1648:1652])[0] if hdr_ver == 2 and len(raw) >= 1660 else 0
        payload_end = page_sz + _up(k_sz) + _up(r_sz) + _up(s_sz) + _up(rec_sz) + _up(dtb_sz)

    rest_start = page_sz + _up(k_sz)
    rest_tail = raw[rest_start : min(len(raw), payload_end)] if payload_end > rest_start else b""
    k_pad = b"\x00" * (_up(k_sz) - k_sz)
    out_bytes = bytes(hdr) + bytes(kimg) + k_pad + rest_tail

    ver_res = inspect_boot_bytes(out_bytes)
    return {
        "ok": True,
        "data": out_bytes,
        "brand": brand,
        "old_release": old_rel,
        "new_release": cand,
        "old_builder": old_bld,
        "new_builder": new_bld_b.decode("utf-8", errors="ignore"),
        "patched_banners": patched_banners,
        "patched_uts": patched_uts,
        "vermagic_intact": vermagic_intact,
        "new_banner": ver_res.get("banner", ""),
    }


