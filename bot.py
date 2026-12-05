import asyncio
import glob
import gzip
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
import zlib
import requests
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ADMIN_ID = int(os.environ["KERNEL_ADMIN_ID"])
GH_REPO = os.environ["GH_BUILDER_REPO"]
GH_TOKEN = os.environ["GH_BUILDER_TOKEN"]
QRIS_PATH = os.environ.get("QRIS_PATH", "qris.png")
MAX_CONCURRENT_BUILDS = int(os.environ.get("MAX_CONCURRENT_BUILDS", "2"))
TG_API_ID = int(os.environ.get("TG_API_ID", "0") or "0")
TG_API_HASH = os.environ.get("TG_API_HASH", "")

PRICE_AURORA = 15000
PRICE_CUSTOM_BRAND = 25000
PRICE_EXTRACT = 5000
ALLOWED_PARTS = ("boot.img", "init_boot.img", "vendor_boot.img", "dtbo.img", "vbmeta.img")

SAFE_CODENAME = re.compile(r"^[a-z0-9_-]{2,24}$")
SAFE_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SAFE_TOKEN = re.compile(r"^[A-Za-z0-9._/-]{1,64}$")
SAFE_BRAND = re.compile(r"^[A-Za-z0-9._-]{2,24}$")

DEFAULT_CATALOG = [
    ("lavender", "Redmi Note 7 ( lavender )", "pix106/android_kernel_xiaomi_southwest-4.19", "main-dynamic", "lavender_defconfig", "Image.gz-dtb"),
    ("chime", "Redmi 9T / POCO M3 ( chime )", "greenforce-project/kernel_xiaomi_citrus_sm6115", "qti-perf", "vendor/bengal-perf_defconfig", "Image.gz"),
    ("fog", "Redmi 10C ( fog )", "asterixiverz/kernel_xiaomi_fog-msm4.19", "4.19", "vendor/fog-perf_defconfig", "Image.gz"),
    ("spes", "Redmi Note 11 ( spes )", "greenforce-project/kernel_xiaomi_spes_sm6225", "qti-perf", "vendor/bengal-perf_defconfig", "Image.gz"),
    ("spesn", "Redmi Note 11 NFC ( spesn )", "greenforce-project/kernel_xiaomi_spes_sm6225", "qti-perf", "vendor/bengal-perf_defconfig", "Image.gz"),
    ("alioth", "POCO F3 / Mi 11X ( alioth )", "EmanuelCN/kernel_xiaomi_sm8250", "staging", "vendor/alioth_defconfig", "Image.gz"),
    ("munch", "POCO F4 ( munch )", "EmanuelCN/kernel_xiaomi_sm8250", "staging", "vendor/munch_defconfig", "Image.gz"),
    ("apollo", "Mi 10T / 10T Pro ( apollo )", "EmanuelCN/kernel_xiaomi_sm8250", "staging", "vendor/apollo_defconfig", "Image.gz"),
    ("surya", "POCO X3 NFC ( surya )", "stormbreaker-project/kernel_xiaomi_surya", "staging/main", "vendor/surya-stock_defconfig", "Image.gz"),
    ("vayu", "POCO X3 Pro ( vayu )", "chaldeaprjkt/kernel_xiaomi_vayu", "main", "vendor/vayu-perf_defconfig", "Image.gz"),
    ("sweet", "Redmi Note 10 Pro ( sweet )", "zelodev/kernel_xiaomi_sm6150", "zelo-13", "sweet_defconfig", "Image.gz"),
    ("ginkgo", "Redmi Note 8 ( ginkgo )", "FlopKernel-Series/flop_trinket-mi_kernel", "floppy-unity", "ginkgo-stock_defconfig", "Image.gz"),
    ("joyeuse", "Redmi Note 9 Pro ( joyeuse )", "clarencelol/kernel_xiaomi_sm6250", "kinesis-v29", "vendor/atoll-perf_defconfig", "Image.gz"),
]

db = sqlite3.connect("orders.db", check_same_thread=False)
db.execute(
    """CREATE TABLE IF NOT EXISTS catalog(
        codename TEXT PRIMARY KEY,
        label TEXT,
        repo TEXT,
        branch TEXT,
        defconfig TEXT,
        image TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS orders_v3(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        codename TEXT,
        label TEXT,
        rom_info TEXT,
        repo TEXT,
        branch TEXT,
        defconfig TEXT,
        image TEXT,
        mode TEXT,
        brand TEXT,
        amount INT,
        status TEXT
    )"""
)
db.execute("CREATE TABLE IF NOT EXISTS free_users(username TEXT PRIMARY KEY)")
db.execute(
    """CREATE TABLE IF NOT EXISTS extract_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        part_name TEXT,
        rom_url TEXT,
        amount INT,
        status TEXT
    )"""
)
for row in DEFAULT_CATALOG:
    db.execute("INSERT OR IGNORE INTO catalog VALUES (?,?,?,?,?,?)", row)
    db.execute("UPDATE catalog SET label=? WHERE codename=?", (row[1], row[0]))
db.commit()

bot = telebot.TeleBot(BOT_TOKEN)
user_state = {}
pending_candidates = {}
fce_lock = threading.Lock()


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

    m = re.search(rb"Linux version ([^\x00\n]{5,220})", img)
    banner = m.group(1).decode("utf-8", errors="replace") if m else "Tidak terdeteksi"
    vm = re.match(r"(\d+)\.(\d+)\.(\d+)", banner)
    ver_tuple = (int(vm.group(1)), int(vm.group(2))) if vm else (0, 0)

    cfg_status = {}
    pos = img.find(b"IKCFG_ST")
    if pos != -1:
        end = img.find(b"IKCFG_ED", pos)
        if end != -1:
            try:
                cfg_txt = gzip.decompress(img[pos + 8 : end]).decode("utf-8", errors="ignore")
                for key in ("CONFIG_KALLSYMS", "CONFIG_KALLSYMS_ALL", "CONFIG_OVERLAY_FS", "CONFIG_KPROBES"):
                    if f"{key}=y" in cfg_txt:
                        cfg_status[key] = "y"
                    elif f"# {key} is not set" in cfg_txt:
                        cfg_status[key] = "n"
            except Exception:
                pass

    return {
        "ok": True,
        "hdr_ver": hdr_ver,
        "comp": comp,
        "k_mb": k_sz / 1024 / 1024,
        "r_sz": r_sz,
        "banner": banner,
        "ver_tuple": ver_tuple,
        "cfg": cfg_status,
    }


def is_safe_public_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        h = p.hostname.lower()
        blocked = ("localhost", "127.", "10.", "192.168.", "169.254.", "0.0.0.0", "::1")
        if h in ("localhost",) or any(h.startswith(b) for b in blocked):
            return False
        if re.match(r"^172\.(1[6-9]|2\d|3[0-1])\.", h):
            return False
        return True
    except Exception:
        return False


def format_scan_report(res: dict) -> str:
    if not res["ok"]:
        return f"Gagal membaca `boot.img`: {res['error']}"
    vt = res["ver_tuple"]
    cfg = res["cfg"]
    is_gki = vt >= (5, 10)
    k_all = cfg.get("CONFIG_KALLSYMS_ALL", "tidak terbaca")
    ovl = cfg.get("CONFIG_OVERLAY_FS", "tidak terbaca")
    kpr = cfg.get("CONFIG_KPROBES", "tidak terbaca")

    if is_gki:
        rec = "Kernel ini *GKI 5.10+* — tidak perlu recompile! Bisa langsung pakai *FinaSU / KSUN LKM*."
    elif k_all == "y" and ovl == "y":
        rec = "Kernel ini *SUDAH support FolkPatch* tanpa recompile! Anda tetap bisa order jika ingin *KernelSU-Next Legacy* atau *Custom Brand*."
    else:
        rec = "Kernel ini *perlu recompile* (`CONFIG_KALLSYMS_ALL` belum aktif / non-GKI < 5.10). Klik tombol di bawah untuk langsung order!"

    return (
        "*Hasil Scan `boot.img`*\n"
        f"- Kernel: `{res['banner'][:120]}`\n"
        f"- Boot Header: `v{res['hdr_ver']}` | Kompresi: `{res['comp']}` | Kernel: `{res['k_mb']:.1f} MB`\n"
        f"- `CONFIG_KALLSYMS_ALL`: `{k_all}`\n"
        f"- `CONFIG_OVERLAY_FS`: `{ovl}`\n"
        f"- `CONFIG_KPROBES`: `{kpr}`\n\n"
        f"*Rekomendasi:*\n{rec}"
    )  # order_id -> list of (repo, branch, defconfig, image)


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


def get_catalog():
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog ORDER BY codename").fetchall()


def get_device(codename: str):
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog WHERE codename=?", (codename,)).fetchone()


def download_large_via_telethon(chat_id: int, message_id: int, max_bytes: int = 25165824) -> bytes:
    if not (TG_API_ID and TG_API_HASH):
        raise RuntimeError("TG_API_ID / TG_API_HASH belum diset di .env")
    from telethon import TelegramClient

    async def _fetch():
        client = TelegramClient("/opt/aurorax-kernel-bot/mtproto_bot", TG_API_ID, TG_API_HASH)
        await client.start(bot_token=BOT_TOKEN)
        try:
            m = await client.get_messages(chat_id, ids=message_id)
            if not m or not m.media:
                raise RuntimeError("Media tidak ditemukan di pesan.")
            buf = bytearray()
            async for chunk in client.iter_download(m.media, chunk_size=524288):
                buf.extend(chunk)
                if len(buf) >= max_bytes:
                    break
            return bytes(buf)
        finally:
            await client.disconnect()

    return asyncio.run(_fetch())


def send_large_via_telethon(chat_id: int, file_path: str, caption: str):
    if not (TG_API_ID and TG_API_HASH):
        raise RuntimeError("TG_API_ID / TG_API_HASH belum diset di .env untuk kirim file > 50 MB.")
    from telethon import TelegramClient

    async def _send():
        client = TelegramClient("/opt/aurorax-kernel-bot/mtproto_bot", TG_API_ID, TG_API_HASH)
        await client.start(bot_token=BOT_TOKEN)
        try:
            await client.send_file(chat_id, file_path, caption=caption, force_document=True)
        finally:
            await client.disconnect()

    asyncio.run(_send())


def run_fcetool_job(oid: str):
    row = db.execute(
        "SELECT chat_id, part_name, rom_url FROM extract_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    chat_id, part_name, rom_url = row
    tmp_dir = tempfile.mkdtemp(prefix=f"fce_{oid}_")
    try:
        bot.send_message(chat_id, f"Order *#{oid}*: sedang mengekstrak `{part_name}` dari link ROM...", parse_mode="Markdown")
        fcetool_bin = shutil.which("fcetool") or "/opt/aurorax-kernel-bot/venv/bin/fcetool"
        with fce_lock:
            proc = subprocess.run(
                [fcetool_bin, rom_url, part_name, tmp_dir],
                capture_output=True,
                text=True,
                timeout=180,
            )
        found = [
            f for f in glob.glob(os.path.join(tmp_dir, "**", "*"), recursive=True)
            if os.path.isfile(f) and os.path.getsize(f) > 0
        ]
        if proc.returncode != 0 or not found:
            err = (proc.stderr or proc.stdout or "File tidak ditemukan di dalam ZIP ROM.").strip()[-300:]
            db.execute("UPDATE extract_orders SET status='failed' WHERE order_id=?", (oid,))
            db.commit()
            bot.send_message(
                chat_id,
                f"Gagal mengekstrak `{part_name}` (Order #{oid}). Pastikan link adalah *Recovery/OTA ROM `.zip`* direct link (bukan `.tgz` / `.tar.md5`).\n`{err}`",
                parse_mode="Markdown",
            )
            bot.send_message(ADMIN_ID, f"[EXTRACT GAGAL] Order #{oid} ({part_name})\nError: {err}")
            return

        out_file = found[0]
        fsize = os.path.getsize(out_file)
        caption = f"Order #{oid} SELESAI! File: {part_name} ({fsize/1024/1024:.2f} MB)"
        if fsize <= 49 * 1024 * 1024:
            with open(out_file, "rb") as fp:
                bot.send_document(chat_id, fp, caption=caption, visible_file_name=part_name)
        else:
            send_large_via_telethon(chat_id, out_file, caption)

        if part_name == "boot.img":
            try:
                with open(out_file, "rb") as fp:
                    scan = inspect_boot_bytes(fp.read(25165824))
                if scan.get("ok"):
                    bot.send_message(chat_id, format_scan_report(scan), parse_mode="Markdown")
            except Exception:
                pass

        db.execute("UPDATE extract_orders SET status='done' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(
            ADMIN_ID,
            f"✅ Extract SUKSES & terkirim!\nOrder: #{oid}\nPartisi: {part_name} ({fsize/1024/1024:.2f} MB)\nChat ID: {chat_id}",
        )
    except subprocess.TimeoutExpired:
        db.execute("UPDATE extract_orders SET status='failed' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order #{oid} timeout (> 3 menit). Coba link mirror yang lebih cepat.")
        bot.send_message(ADMIN_ID, f"[EXTRACT TIMEOUT] Order #{oid} ({part_name})")
    except Exception as e:
        db.execute("UPDATE extract_orders SET status='failed' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order #{oid} error: {e}")
        bot.send_message(ADMIN_ID, f"[EXTRACT ERROR] Order #{oid}: {e}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def is_free_tester(username: str) -> bool:
    if not username:
        return False
    u = username.lstrip("@").lower()
    return db.execute("SELECT 1 FROM free_users WHERE username=?", (u,)).fetchone() is not None


def trigger_gh_build(oid: str, chat_id: int, repo: str, branch: str, defconfig: str, image: str, mode: str, brand: str) -> tuple[bool, int]:
    r = requests.post(
        f"https://api.github.com/repos/{GH_REPO}/actions/workflows/universal-builder.yml/dispatches",
        headers={
            "Authorization": f"Bearer {GH_TOKEN}",
            "Accept": "application/vnd.github+json",
        },
        json={
            "ref": "main",
            "inputs": {
                "repo": repo,
                "branch": branch,
                "defconfig": defconfig,
                "image": image,
                "mode": mode,
                "brand": brand,
                "chat_id": str(chat_id),
                "order_id": oid,
            },
        },
        timeout=15,
    )
    return r.status_code == 204, r.status_code


def get_gh_active_runs() -> int:
    hdrs = {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"}
    total = 0
    for st in ("in_progress", "queued"):
        try:
            r = requests.get(
                f"https://api.github.com/repos/{GH_REPO}/actions/runs",
                params={"status": st, "per_page": 20},
                headers=hdrs,
                timeout=10,
            )
            if r.status_code == 200:
                total += int(r.json().get("total_count", 0))
        except Exception:
            pass
    return total


def enqueue_build(oid: str) -> tuple[bool, str]:
    db.execute("UPDATE orders_v3 SET status='queued' WHERE order_id=?", (oid,))
    db.commit()
    pos = db.execute("SELECT COUNT(*) FROM orders_v3 WHERE status='queued'").fetchone()[0]
    active = get_gh_active_runs()
    if active < MAX_CONCURRENT_BUILDS:
        started = process_queue_once()
        if started:
            return True, "started"
    return True, f"queued:{pos}"


def process_queue_once() -> bool:
    active = get_gh_active_runs()
    if active >= MAX_CONCURRENT_BUILDS:
        return False
    row = db.execute(
        "SELECT order_id, chat_id, label, repo, branch, defconfig, image, mode, brand "
        "FROM orders_v3 WHERE status='queued' ORDER BY rowid ASC LIMIT 1"
    ).fetchone()
    if not row:
        return False
    oid, chat_id, label, repo, branch, defconfig, image, mode, brand = row
    ok, code = trigger_gh_build(oid, chat_id, repo, branch, defconfig, image, mode, brand)
    if ok:
        db.execute("UPDATE orders_v3 SET status='building' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(
            chat_id,
            f"Build Order *#{oid}* ({label} | {mode.upper()} | {brand}) mulai berjalan di GitHub Actions (±10–15 menit). File ZIP akan dikirim otomatis ke sini.",
            parse_mode="Markdown",
        )
        return True
    bot.send_message(ADMIN_ID, f"Gagal trigger antrean Order #{oid} (HTTP {code}), akan dicoba ulang.")
    return False


def queue_worker():
    while True:
        try:
            process_queue_once()
        except Exception:
            pass
        time.sleep(30)


def send_qris_for_order(oid: str, username: str = ""):
    row = db.execute(
        "SELECT user_id, chat_id, label, repo, branch, defconfig, image, mode, brand, amount FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, label, repo, branch, defconfig, image, mode, brand, amt = row
    if not username:
        try:
            username = bot.get_chat(chat_id).username or ""
        except Exception:
            username = ""
    if is_free_tester(username):
        user_state.pop(uid, None)
        _, state = enqueue_build(oid)
        if state.startswith("queued:"):
            pos = state.split(":")[1]
            bot.send_message(
                chat_id,
                f"Mode Uji Coba (Gratis) aktif untuk `@{username.lstrip('@')}`!\n"
                f"Order *#{oid}* masuk antrean build (posisi ke-{pos}). Build akan dimulai otomatis saat slot kosong.",
                parse_mode="Markdown",
            )
        bot.send_message(ADMIN_ID, f"[TESTER GRATIS] Order #{oid} (@{username.lstrip('@')}) masuk antrean/build: {repo} ({branch})")
        return
    db.execute("UPDATE orders_v3 SET status='waiting_payment' WHERE order_id=?", (oid,))
    db.commit()
    user_state[uid] = {"step": "wait_proof", "order_id": oid}
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            chat_id,
            q,
            caption=(
                f"Order *#{oid}* siap diproses!\n"
                f"Device: {label}\n"
                f"Mode: *{mode.upper()}*\n"
                f"Brand: *{brand}*\n"
                f"Total: *Rp{amt:,}*\n\n"
                "Silakan scan QRIS di atas lalu *kirim foto bukti transfer* ke chat ini."
            ),
            parse_mode="Markdown",
        )


def create_order_and_proceed(uid: int, chat_id: int, st: dict, username: str = ""):
    oid = f"AX{int(time.time()) % 100000}"
    has_repo = bool(st.get("repo"))
    status = "waiting_payment" if has_repo else "waiting_repo"
    db.execute(
        "INSERT INTO orders_v3 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            oid,
            uid,
            chat_id,
            st["codename"],
            st["label"],
            st.get("rom_info", "-"),
            st.get("repo", ""),
            st.get("branch", ""),
            st.get("defconfig", ""),
            st.get("image", "Image.gz"),
            st["mode"],
            st["brand"],
            st["amount"],
            status,
        ),
    )
    db.commit()

    if has_repo:
        send_qris_for_order(oid, username)
    else:
        user_state.pop(uid, None)
        bot.send_message(
            chat_id,
            f"Request Order *#{oid}* untuk codename `{st['codename']}` sudah diteruskan ke admin.\n"
            "Admin akan mengecek source kernel yang cocok dulu, lalu tagihan QRIS akan otomatis dikirim ke chat ini.",
            parse_mode="Markdown",
        )
        cands = search_github_candidates(st["codename"])
        kb = InlineKeyboardMarkup()
        cand_lines = []
        if cands:
            pending_candidates[oid] = cands
            for idx, (rp, br, dc, im) in enumerate(cands):
                cand_lines.append(f"{idx+1}. `{rp}` (`{br}`) | `{dc}`")
                kb.add(InlineKeyboardButton(f"Pilih #{idx+1}: {rp} ({br})", callback_data=f"pickcand:{oid}:{idx}"))
        cand_text = ("\n*Saran Repo GitHub (klik untuk pilih):*\n" + "\n".join(cand_lines) + "\n") if cand_lines else "\n_(Tidak ditemukan kandidat otomatis di GitHub)_\n"
        bot.send_message(
            ADMIN_ID,
            f"REQUEST CODENAME BARU — Order #{oid}\n"
            f"User: {uid}\n"
            f"Codename: `{st['codename']}`\n"
            f"ROM/Kernel Info: {st.get('rom_info', '-')}\n"
            f"Mode: {st['mode']} | Brand: {st['brand']} | Harga: Rp{st['amount']:,}\n"
            f"{cand_text}\n"
            f"Atau set manual:\n"
            f"`/setrepo {oid} owner/repo branch defconfig Image.gz`",
            parse_mode="Markdown",
            reply_markup=kb if cands else None,
        )


PAGE_SIZE = 5


def build_main_menu(page: int = 0):
    items = get_catalog()
    total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * PAGE_SIZE
    chunk = items[start : start + PAGE_SIZE]

    kb = InlineKeyboardMarkup()
    for codename, label, *_ in chunk:
        kb.add(InlineKeyboardButton(f"📱 {label}", callback_data=f"dev:{codename}"))

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"page:{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"page:{page + 1}"))
        kb.row(*nav)

    kb.add(InlineKeyboardButton("➕ Request Device Lain (Ketik Codename)", callback_data="dev:request"))
    kb.add(InlineKeyboardButton(f"📦 Extract Partisi ROM - Rp{PRICE_EXTRACT:,}", callback_data="tool:extract"))
    kb.add(InlineKeyboardButton("🔍 Cek boot.img (Gratis)", callback_data="tool:cekboot"))

    text = (
        "⚡ *AuroraX Kernel Builder*\n"
        "_Recompile Kernel Android (< 5.10) — FolkPatch & KernelSU-Next_\n\n"
        "💰 *Daftar Harga:*\n"
        f"• Extract Partisi ROM `.zip`: `Rp{PRICE_EXTRACT:,}`\n"
        f"• Recompile Brand *AuroraX*: `Rp{PRICE_AURORA:,}`\n"
        f"• Recompile *Custom Brand*: `Rp{PRICE_CUSTOM_BRAND:,}`\n\n"
        f"📱 *Pilih Device* _(Halaman {page + 1}/{total_pages})_:"
    )
    return text, kb


def ask_mode(chat_id: int, label: str, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("FolkPatch / APatch (KALLSYMS_ALL)", callback_data="pickmode:folkpatch"))
    kb.add(InlineKeyboardButton("KernelSU-Next Legacy (4.19)", callback_data="pickmode:ksun"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = f"Target: *{label}*\nPilih mode build:"
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_brand(chat_id: int, msg_id: int, st: dict):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"Pakai Brand AuroraX - Rp{PRICE_AURORA:,}", callback_data="brand:aurora"))
    kb.add(InlineKeyboardButton(f"Custom Brand (Nama Sendiri) - Rp{PRICE_CUSTOM_BRAND:,}", callback_data="brand:custom"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:mode"))
    bot.edit_message_text(
        f"Target: *{st['label']}*\nMode: *{st['mode'].upper()}*\n\nPilih opsi brand `uname` kernel:",
        chat_id,
        msg_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.message_handler(commands=["start", "kernel"])
def menu(msg):
    user_state.pop(msg.from_user.id, None)
    text, kb = build_main_menu(0)
    bot.reply_to(msg, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "noop")
def cb_noop(c):
    bot.answer_callback_query(c.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("page:"))
def cb_page(c):
    try:
        page = int(c.data.split(":")[1])
    except ValueError:
        page = 0
    text, kb = build_main_menu(page)
    bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    bot.answer_callback_query(c.id)


def ask_extract_part(chat_id: int, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton("boot.img", callback_data="expart:boot.img"),
        InlineKeyboardButton("init_boot.img", callback_data="expart:init_boot.img"),
    )
    kb.row(
        InlineKeyboardButton("vendor_boot.img", callback_data="expart:vendor_boot.img"),
        InlineKeyboardButton("dtbo.img", callback_data="expart:dtbo.img"),
    )
    kb.add(InlineKeyboardButton("vbmeta.img", callback_data="expart:vbmeta.img"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = (
        f"📦 *Extract Partisi dari Link ROM `.zip`* (`Rp{PRICE_EXTRACT:,}`)\n"
        "_Mendukung Recovery/OTA ROM `.zip` & `payload.bin` (tanpa download ROM penuh)._\n\n"
        "Pilih partisi yang ingin diambil:"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["extract"])
def cmd_extract(msg):
    user_state.pop(msg.from_user.id, None)
    ask_extract_part(msg.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:extract")
def cb_extract(c):
    user_state.pop(c.from_user.id, None)
    ask_extract_part(c.message.chat.id, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("expart:"))
def cb_expart(c):
    part = c.data.split(":", 1)[1]
    if part not in ALLOWED_PARTS:
        return
    user_state[c.from_user.id] = {"step": "wait_extract_url", "part_name": part}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:extract"))
    bot.edit_message_text(
        f"Partisi dipilih: *`{part}`* (`Rp{PRICE_EXTRACT:,}`)\n\n"
        "Sekarang kirim *direct link ROM `.zip`* (Recovery/OTA ROM yang mendukung HTTP Range):",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("exadm:"))
def extract_admin_action(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, oid = c.data.split(":")
    row = db.execute(
        "SELECT chat_id, part_name, status FROM extract_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[2] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    chat_id, part_name, _ = row
    if act == "no":
        db.execute("UPDATE extract_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order Extract #{oid} ditolak admin.")
        return bot.edit_message_caption(f"Order Extract #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    db.execute("UPDATE extract_orders SET status='extracting' WHERE order_id=?", (oid,))
    db.commit()
    bot.edit_message_caption(f"Order Extract #{oid} APPROVED & EXTRACTING...", c.message.chat.id, c.message.message_id)
    threading.Thread(target=run_fcetool_job, args=(oid,), daemon=True).start()


@bot.message_handler(commands=["cekboot"])
def cmd_cekboot(msg):
    user_state[msg.from_user.id] = {"step": "wait_boot_scan"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.reply_to(
        msg,
        "Kirim file *`boot.img`* langsung ke chat ini (mendukung hingga 2 GB, termasuk dump 64–128 MB) atau kirim link download.",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data == "tool:cekboot")
def cb_cekboot(c):
    user_state[c.from_user.id] = {"step": "wait_boot_scan"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        "Kirim file *`boot.img`* langsung ke chat ini (mendukung hingga 2 GB, termasuk dump 64–128 MB) atau kirim link download.",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data == "fromscan:order")
def cb_fromscan_order(c):
    uid = c.from_user.id
    st = user_state.get(uid) or {}
    scanned_info = st.get("scanned_banner", "-")
    user_state[uid] = {"step": "req_codename", "prefill_rom_info": scanned_info}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        "Info kernel dari `boot.img` sudah disimpan otomatis!\n\n"
        "Sekarang cukup ketik *codename* HP Anda (contoh: `surya`, `spes`, `ginkgo`, `lavender`, `fog`):",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.message_handler(content_types=["document"])
def handle_document(msg):
    uid = msg.from_user.id
    st = user_state.get(uid)
    doc = msg.document
    fname = (doc.file_name or "").lower()
    if not (st and st.get("step") == "wait_boot_scan") and not fname.endswith((".img", ".win")):
        return
    wait_m = bot.reply_to(msg, "Memeriksa `boot.img`...", parse_mode="Markdown")
    try:
        if doc.file_size and doc.file_size > 19 * 1024 * 1024:
            raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=25165824)
        else:
            fi = bot.get_file(doc.file_id)
            raw = bot.download_file(fi.file_path)
        res = inspect_boot_bytes(raw)
    except Exception as e:
        res = {"ok": False, "error": str(e)}
    kb = InlineKeyboardMarkup()
    if res["ok"]:
        user_state[uid] = {"step": "scanned", "scanned_banner": res["banner"][:150]}
        if res["ver_tuple"] < (5, 10):
            kb.add(InlineKeyboardButton("🚀 Lanjut Order Recompile (Pakai Info Ini)", callback_data="fromscan:order"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(format_scan_report(res), wait_m.chat.id, wait_m.message_id, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("back:"))
def go_back(c):
    uid = c.from_user.id
    target = c.data.split(":")[1]
    st = user_state.get(uid)
    if target == "menu" or not st:
        user_state.pop(uid, None)
        text, kb = build_main_menu()
        return bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    if target == "mode":
        st["step"] = "pick_mode"
        return ask_mode(c.message.chat.id, st["label"], c.message.message_id)
    if target == "brand":
        st["step"] = "pick_brand"
        return ask_brand(c.message.chat.id, c.message.message_id, st)


@bot.message_handler(commands=["queue"])
def cmd_queue(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    active = get_gh_active_runs()
    rows = db.execute("SELECT order_id, codename, mode, brand FROM orders_v3 WHERE status='queued' ORDER BY rowid ASC").fetchall()
    q_lines = [f"{i+1}. `#{r[0]}` — {r[1]} ({r[2]} | {r[3]})" for i, r in enumerate(rows)]
    bot.reply_to(
        msg,
        f"*Status Antrean Build*\n"
        f"- Sedang jalan di GitHub: `{active}/{MAX_CONCURRENT_BUILDS}`\n"
        f"- Menunggu di antrean: `{len(rows)}`\n"
        + ("\n".join(q_lines) if q_lines else "_(Antrean kosong)_"),
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["addtest"])
def add_test_user(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 2:
        return bot.reply_to(msg, "Format: `/addtest username` (contoh: `/addtest budi123`)", parse_mode="Markdown")
    u = parts[1].lstrip("@").lower()
    db.execute("INSERT OR REPLACE INTO free_users VALUES (?)", (u,))
    db.commit()
    bot.reply_to(msg, f"Username `@{u}` ditambahkan sebagai *Tester Gratis* (bebas QRIS).", parse_mode="Markdown")


@bot.message_handler(commands=["deltest"])
def del_test_user(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 2:
        return bot.reply_to(msg, "Format: `/deltest username`", parse_mode="Markdown")
    u = parts[1].lstrip("@").lower()
    db.execute("DELETE FROM free_users WHERE username=?", (u,))
    db.commit()
    bot.reply_to(msg, f"Username `@{u}` dihapus dari daftar Tester Gratis.", parse_mode="Markdown")


@bot.message_handler(commands=["listtest"])
def list_test_users(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    rows = db.execute("SELECT username FROM free_users ORDER BY username").fetchall()
    text = "\n".join(f"- `@{r[0]}`" for r in rows) or "(kosong)"
    bot.reply_to(msg, "*Daftar Tester Gratis (Bebas QRIS):*\n" + text, parse_mode="Markdown")


@bot.message_handler(commands=["listdevice"])
def list_device(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    rows = get_catalog()
    lines = [f"- `{c}`: `{r}` (`{b}`) | `{d}` | `{i}`" for c, _, r, b, d, i in rows]
    bot.reply_to(msg, "*Katalog Device:*\n" + ("\n".join(lines) or "(kosong)"), parse_mode="Markdown")


@bot.message_handler(commands=["deldevice"])
def del_device(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 2:
        return bot.reply_to(msg, "Format: `/deldevice codename`", parse_mode="Markdown")
    db.execute("DELETE FROM catalog WHERE codename=?", (parts[1].lower(),))
    db.commit()
    bot.reply_to(msg, f"Codename `{parts[1].lower()}` dihapus dari katalog.", parse_mode="Markdown")


@bot.message_handler(commands=["adddevice"])
def add_device(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 6:
        return bot.reply_to(msg, "Format: `/adddevice codename owner/repo branch defconfig Image.gz`", parse_mode="Markdown")
    _, code, repo, branch, defconfig, image = parts
    code = code.lower()
    if not (SAFE_CODENAME.match(code) and SAFE_REPO.match(repo) and SAFE_TOKEN.match(branch) and SAFE_TOKEN.match(defconfig) and image in ("Image.gz", "Image.gz-dtb")):
        return bot.reply_to(msg, "Parameter tidak valid.")
    db.execute("INSERT OR REPLACE INTO catalog VALUES (?,?,?,?,?,?)", (code, f"Device ({code})", repo, branch, defconfig, image))
    db.commit()
    bot.reply_to(msg, f"Codename `{code}` disimpan ke katalog permanen!", parse_mode="Markdown")


@bot.message_handler(commands=["setrepo"])
def set_repo(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 6:
        return bot.reply_to(msg, "Format: `/setrepo ORDER_ID owner/repo branch defconfig Image.gz`", parse_mode="Markdown")
    _, oid, repo, branch, defconfig, image = parts
    if not (SAFE_REPO.match(repo) and SAFE_TOKEN.match(branch) and SAFE_TOKEN.match(defconfig) and image in ("Image.gz", "Image.gz-dtb")):
        return bot.reply_to(msg, "Parameter tidak valid (image harus `Image.gz` atau `Image.gz-dtb`).", parse_mode="Markdown")
    row = db.execute("SELECT codename, label, status FROM orders_v3 WHERE order_id=?", (oid,)).fetchone()
    if not row:
        return bot.reply_to(msg, f"Order `{oid}` tidak ditemukan.", parse_mode="Markdown")
    codename, label, _ = row
    db.execute("INSERT OR REPLACE INTO catalog VALUES (?,?,?,?,?,?)", (codename, label, repo, branch, defconfig, image))
    db.execute(
        "UPDATE orders_v3 SET repo=?, branch=?, defconfig=?, image=? WHERE order_id=?",
        (repo, branch, defconfig, image, oid),
    )
    db.commit()
    send_qris_for_order(oid)
    bot.reply_to(msg, f"Repo untuk `{codename}` disimpan ke katalog permanen & QRIS sudah dikirim ke user Order #{oid}!", parse_mode="Markdown")


@bot.callback_query_handler(func=lambda c: c.data.startswith("dev:"))
def pick_device(c):
    dev = c.data.split(":")[1]
    uid = c.from_user.id
    if dev == "request":
        user_state[uid] = {"step": "req_codename"}
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
        bot.edit_message_text(
            "Ketik *codename* HP Anda (huruf kecil, tanpa spasi).\nContoh: `surya`, `spes`, `ginkgo`, `alioth`, `joyeuse`",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return
    row = get_device(dev)
    if not row:
        return
    codename, label, repo, branch, defconfig, image = row
    user_state[uid] = {
        "step": "pick_mode",
        "codename": codename,
        "label": label,
        "repo": repo,
        "branch": branch,
        "defconfig": defconfig,
        "image": image,
    }
    ask_mode(c.message.chat.id, label, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("pickmode:"))
def pick_mode_cb(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st:
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    mode = c.data.split(":")[1]
    if mode not in ("folkpatch", "ksun"):
        return
    st["mode"] = mode
    st["step"] = "pick_brand"
    ask_brand(c.message.chat.id, c.message.message_id, st)


@bot.callback_query_handler(func=lambda c: c.data.startswith("brand:"))
def pick_brand_cb(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "pick_brand":
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    choice = c.data.split(":")[1]
    if choice == "aurora":
        st["brand"] = "AuroraX"
        st["amount"] = PRICE_AURORA
        bot.answer_callback_query(c.id, "Memproses order...")
        create_order_and_proceed(uid, c.message.chat.id, st, c.from_user.username or "")
    elif choice == "custom":
        st["amount"] = PRICE_CUSTOM_BRAND
        st["step"] = "custom_brand_input"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:brand"))
        bot.edit_message_text(
            "Ketik *nama brand* yang diinginkan (2-24 karakter: huruf, angka, `-`, `_`, `.`).\nContoh: `MyKernel` atau `VortexX`",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )


@bot.message_handler(content_types=["text"])
def handle_text(msg):
    if msg.text.startswith("/"):
        return
    uid = msg.from_user.id
    st = user_state.get(uid)
    if not st:
        return
    txt = msg.text.strip()
    step = st.get("step")

    if step == "wait_extract_url":
        if not is_safe_public_url(txt):
            return bot.reply_to(msg, "Link tidak valid. Kirim direct link HTTP/HTTPS file ROM `.zip`.", parse_mode="Markdown")
        part_name = st["part_name"]
        oid = f"EX{int(time.time()) % 100000}"
        db.execute(
            "INSERT INTO extract_orders VALUES (?,?,?,?,?,?,?)",
            (oid, uid, msg.chat.id, part_name, txt, PRICE_EXTRACT, "waiting_payment"),
        )
        db.commit()
        uname = msg.from_user.username or ""
        if is_free_tester(uname):
            user_state.pop(uid, None)
            db.execute("UPDATE extract_orders SET status='extracting' WHERE order_id=?", (oid,))
            db.commit()
            bot.reply_to(msg, f"Mode Uji Coba (Gratis) aktif untuk `@{uname}`! Memulai extract `{part_name}`...", parse_mode="Markdown")
            threading.Thread(target=run_fcetool_job, args=(oid,), daemon=True).start()
            return
        user_state[uid] = {"step": "wait_extract_proof", "order_id": oid}
        with open(QRIS_PATH, "rb") as q:
            return bot.send_photo(
                msg.chat.id,
                q,
                caption=(
                    f"Order Extract *#{oid}*\n"
                    f"Partisi: *`{part_name}`*\n"
                    f"Total: *Rp{PRICE_EXTRACT:,}*\n\n"
                    "Silakan scan QRIS di atas lalu *kirim foto bukti transfer* ke chat ini."
                ),
                parse_mode="Markdown",
            )

    if step == "wait_boot_scan":
        url = txt
        gm = re.search(r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)", url)
        if gm:
            url = f"https://drive.google.com/uc?export=download&id={gm.group(1)}"
        tm = re.match(r"https?://tmpfiles\.org/(\d+/.+)", url)
        if tm:
            url = f"https://tmpfiles.org/dl/{tm.group(1)}"
        if not is_safe_public_url(url):
            return bot.reply_to(msg, "Kirim file `boot.img` (<= 20 MB) atau link HTTP/HTTPS publik yang valid.", parse_mode="Markdown")
        wait_m = bot.reply_to(msg, "Mengunduh header `boot.img` & memeriksa...", parse_mode="Markdown")
        try:
            r = requests.get(url, headers={"Range": "bytes=0-25165823"}, stream=True, timeout=20)
            buf = bytearray()
            for chunk in r.iter_content(chunk_size=131072):
                buf.extend(chunk)
                if len(buf) >= 25165824:
                    break
            res = inspect_boot_bytes(bytes(buf))
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        kb = InlineKeyboardMarkup()
        if res["ok"]:
            user_state[uid] = {"step": "scanned", "scanned_banner": res["banner"][:150]}
            if res["ver_tuple"] < (5, 10):
                kb.add(InlineKeyboardButton("🚀 Lanjut Order Recompile (Pakai Info Ini)", callback_data="fromscan:order"))
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
        return bot.edit_message_text(format_scan_report(res), wait_m.chat.id, wait_m.message_id, parse_mode="Markdown", reply_markup=kb)

    if step == "req_codename":
        code = txt.lower()
        if not SAFE_CODENAME.match(code):
            return bot.reply_to(msg, "Codename tidak valid. Gunakan huruf kecil/angka saja (contoh: `surya`, `ginkgo`).", parse_mode="Markdown")
        existing = get_device(code)
        if existing:
            codename, label, repo, branch, defconfig, image = existing
            user_state[uid] = {
                "step": "pick_mode",
                "codename": codename,
                "label": label,
                "repo": repo,
                "branch": branch,
                "defconfig": defconfig,
                "image": image,
            }
            return ask_mode(msg.chat.id, label)
        st["codename"] = code
        st["label"] = f"Device ({code})"
        if st.get("prefill_rom_info"):
            st["rom_info"] = st["prefill_rom_info"]
            st["step"] = "pick_mode"
            return ask_mode(msg.chat.id, st["label"])
        st["step"] = "req_rom"
        return bot.reply_to(
            msg,
            f"Codename `{code}` belum ada di katalog.\n"
            "Kirim info *ROM, versi Android, dan versi kernel* Anda (contoh: `MIUI 14, Android 13, 4.19.157`):",
            parse_mode="Markdown",
        )

    if step == "req_rom":
        st["rom_info"] = txt[:160]
        st["step"] = "pick_mode"
        return ask_mode(msg.chat.id, st["label"])

    if step == "custom_brand_input":
        if not SAFE_BRAND.match(txt):
            return bot.reply_to(msg, "Nama brand tidak valid. Gunakan 2-24 karakter (huruf/angka/`-`/`_`/`.`), tanpa spasi.")
        st["brand"] = txt
        return create_order_and_proceed(uid, msg.chat.id, st, msg.from_user.username or "")


@bot.message_handler(content_types=["photo"])
def recv_proof(msg):
    uid = msg.from_user.id
    st = user_state.get(uid)
    if not st:
        return
    if st.get("step") == "wait_extract_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT part_name, rom_url, amount FROM extract_orders WHERE order_id=?", (oid,)).fetchone()
        if not row:
            return
        db.execute("UPDATE extract_orders SET status='waiting_verify' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve & Extract", callback_data=f"exadm:ok:{oid}"),
            InlineKeyboardButton("Tolak", callback_data=f"exadm:no:{oid}"),
        )
        bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=f"Bukti Bayar Extract #{oid}\nUser: {uid}\nPartisi: {row[0]}\nTotal: Rp{row[2]:,}\nURL: {row[1][:120]}",
            reply_markup=kb,
        )
        return bot.reply_to(msg, f"Bukti transfer Order Extract #{oid} diterima. Menunggu verifikasi admin.")
    if st.get("step") != "wait_proof":
        return
    oid = st["order_id"]
    user_state.pop(uid, None)
    row = db.execute(
        "SELECT label, repo, branch, defconfig, mode, brand, amount FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    db.execute("UPDATE orders_v3 SET status='waiting_verify' WHERE order_id=?", (oid,))
    db.commit()
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton("Approve & Build", callback_data=f"adm:ok:{oid}"),
        InlineKeyboardButton("Tolak", callback_data=f"adm:no:{oid}"),
    )
    bot.send_photo(
        ADMIN_ID,
        msg.photo[-1].file_id,
        caption=(
            f"Bukti Bayar Order #{oid}\n"
            f"User: {uid}\n"
            f"Device: {row[0]}\n"
            f"Repo: {row[1]} ({row[2]})\n"
            f"Defconfig: {row[3]}\n"
            f"Mode: {row[4]} | Brand: {row[5]}\n"
            f"Total: Rp{row[6]:,}"
        ),
        reply_markup=kb,
    )
    bot.reply_to(msg, f"Bukti transfer Order #{oid} diterima. Menunggu verifikasi admin.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("pickcand:"))
def pick_candidate_cb(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, oid, idx_s = c.data.split(":")
    idx = int(idx_s)
    cands = pending_candidates.get(oid)
    if not cands or idx >= len(cands):
        return bot.answer_callback_query(c.id, "Kandidat sudah kedaluwarsa, pakai /setrepo.")
    repo, branch, defconfig, image = cands[idx]
    row = db.execute("SELECT codename, label FROM orders_v3 WHERE order_id=?", (oid,)).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, "Order tidak ditemukan.")
    codename, label = row
    pending_candidates.pop(oid, None)
    db.execute("INSERT OR REPLACE INTO catalog VALUES (?,?,?,?,?,?)", (codename, label, repo, branch, defconfig, image))
    db.execute("UPDATE orders_v3 SET repo=?, branch=?, defconfig=?, image=? WHERE order_id=?", (repo, branch, defconfig, image, oid))
    db.commit()
    send_qris_for_order(oid)
    bot.edit_message_text(
        f"Order #{oid} (`{codename}`) diset ke:\n`{repo}` (`{branch}`) | `{defconfig}`\n\nTersimpan di katalog permanen & QRIS sudah dikirim ke user!",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("adm:"))
def admin_action(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, oid = c.data.split(":")
    row = db.execute(
        "SELECT chat_id, repo, branch, defconfig, image, mode, brand, status FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[7] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")

    chat_id, repo, branch, defconfig, image, mode, brand, _ = row
    if act == "no":
        db.execute("UPDATE orders_v3 SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order #{oid} ditolak admin. Silakan hubungi admin jika ada kekeliruan.")
        return bot.edit_message_caption(f"Order #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)

    _, state = enqueue_build(oid)
    if state.startswith("queued:"):
        pos = state.split(":")[1]
        bot.send_message(
            chat_id,
            f"Pembayaran Order *#{oid}* diverifikasi! Saat ini masuk antrean build (posisi ke-{pos}) dan akan mulai otomatis begitu slot kosong.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order #{oid} APPROVED (ANTREAN #{pos}).", c.message.chat.id, c.message.message_id)
    else:
        bot.edit_message_caption(f"Order #{oid} APPROVED & BUILDING.", c.message.chat.id, c.message.message_id)


if __name__ == "__main__":
    threading.Thread(target=queue_worker, daemon=True).start()
    bot.infinity_polling(skip_pending=True)
