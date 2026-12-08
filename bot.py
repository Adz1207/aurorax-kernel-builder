import asyncio
import glob
import gzip
import io
import ipaddress
import os
import py_compile
import random
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
import zipfile
import zlib
import requests
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, BotCommand

BOT_DIR = os.path.dirname(os.path.abspath(__file__))


def _require_env(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if not val:
        raise SystemExit(
            f"[CONFIG ERROR] Variabel environment wajib '{name}' belum diisi di .env / environment. "
            "Lengkapi .env (lihat README.md) lalu jalankan ulang bot."
        )
    return val


BOT_TOKEN = _require_env("TELEGRAM_BOT_TOKEN")
ADMIN_ID = int(_require_env("KERNEL_ADMIN_ID"))
GH_REPO = _require_env("GH_BUILDER_REPO")
GH_TOKEN = _require_env("GH_BUILDER_TOKEN")
QRIS_PATH = os.environ.get("QRIS_PATH", os.path.join(BOT_DIR, "qris.png"))
MAX_CONCURRENT_BUILDS = int(os.environ.get("MAX_CONCURRENT_BUILDS", "2"))
TG_API_ID = int(os.environ.get("TG_API_ID", "0") or "0")
TG_API_HASH = os.environ.get("TG_API_HASH", "")
MTPROTO_SESSION_PATH = os.environ.get("MTPROTO_SESSION_PATH", os.path.join(BOT_DIR, "mtproto_bot"))
FCETOOL_BIN = os.environ.get("FCETOOL_BIN", "")

PRICE_AURORA = 15000
PRICE_CUSTOM_BRAND = 25000
PRICE_SAMSUNG_AURORA = 25000
PRICE_SAMSUNG_CUSTOM = 35000
PRICE_EXTRACT = 5000
PRICE_EXTRACT_BUNDLE_ADD = 2000
PRICE_GKI_BRAND = 5000
PRICE_SMALI = 15000
PRICE_SMALI_DEODEX = 20000
PRICE_PRIORITY = 10000
WALLET_DISCOUNT = 2000
REFERRAL_PCT = 10
EST_MIN_BUILD = 15
EST_MIN_SMALI = 2
EST_MIN_GKI = 18
DEFAULT_MONTHLY_LIMIT_MIN = 1900
DEFAULT_DAILY_LIMIT_MIN = 0
GKI_FINASU_BRANCHES = [
    ("android12-5.10-lts", "Android 12 — Kernel 5.10 GKI"),
    ("android13-5.10-lts", "Android 13 — Kernel 5.10 GKI"),
    ("android13-5.15-lts", "Android 13 — Kernel 5.15 GKI"),
    ("android14-5.15-lts", "Android 14 — Kernel 5.15 GKI"),
    ("android14-6.1-lts", "Android 14 — Kernel 6.1 GKI"),
    ("android15-6.6-lts", "Android 15 — Kernel 6.6 GKI"),
    ("android16-6.12-lts", "Android 16 — Kernel 6.12 GKI"),
]
ALLOWED_PARTS = (
    "boot.img",
    "init_boot.img",
    "vendor_boot.img",
    "vendor_kernel_boot.img",
    "dtbo.img",
    "recovery.img",
    "vbmeta.img",
    "vbmeta_system.img",
    "vbmeta_vendor.img",
)
EXTRACT_MAX_PARTS = 5


def calc_extract_price(count: int) -> int:
    if count <= 1:
        return PRICE_EXTRACT
    if count <= 3:
        return PRICE_EXTRACT + PRICE_EXTRACT_BUNDLE_ADD
    return PRICE_EXTRACT + PRICE_EXTRACT_BUNDLE_ADD + (count - 3) * 1000
SMALI_PATCHES = [
    ("mock-hide", "Mock Location (Hide)"),
    ("mock-permission", "Mock App (No Dev Opt)"),
    ("secure-flag", "Allow Screenshot (FLAG_SECURE)"),
    ("high-volume", "Disable High Volume Warning"),
    ("gnss-off", "Disable GNSS Updates"),
    ("overlay-any", "Allow Overlay Any"),
]
SMALI_DEFAULT_PATCHES = ["mock-hide", "mock-permission", "secure-flag"]
SMALI_APIS = [
    ("37", "Android 17 (API 37)"),
    ("36", "Android 16 (API 36)"),
    ("35", "Android 15 (API 35)"),
    ("34", "Android 14 (API 34)"),
    ("33", "Android 13 (API 33)"),
    ("32", "Android 12L (API 32)"),
    ("31", "Android 12 (API 31)"),
    ("30", "Android 11 (API 30)"),
    ("29", "Android 10 (API 29)"),
]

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
    ("ginkgo", "Redmi Note 8 ( ginkgo )", "FlopKernel-Series/flop_trinket-mi_kernel", "floppy-unity", "vendor/trinket-perf_defconfig", "Image.gz"),
    ("joyeuse", "Redmi Note 9 Pro ( joyeuse )", "clarencelol/kernel_xiaomi_sm6250", "kinesis-v29", "vendor/atoll-perf_defconfig", "Image.gz"),
    ("moonstone", "POCO X5 5G ( moonstone )", "mayuresh2543/kernel_xiaomi_stone", "17", "stone_defconfig", "Image"),
    ("mojito", "Redmi Note 10 ( mojito )", "xiaomi-sdm678/android_kernel_xiaomi_mojito", "15", "mojito_defconfig", "Image.gz-dtb"),
    ("begonia", "Redmi Note 8 Pro ( begonia )", "xiaomi-begonia-dev/android_kernel_xiaomi_mt6785", "fifteen", "begonia_user_defconfig", "Image.gz-dtb"),
    ("rosemary", "Redmi Note 10S ( rosemary )", "silont-project/kernel_xiaomi_rosemary", "saponaria-r3", "rosemary_defconfig", "Image.gz-dtb"),
    ("veux", "POCO X4 Pro / RN11 Pro 5G ( veux )", "dereference23/kernel_xiaomi_sm6375", "main", "veux_defconfig", "Image"),
    ("a045f", "Samsung Galaxy A04 [OneUI] ( a045f )", "A04-Trees-and-ROMs/android_kernel_samsung_a04", "lineage-22.2", "a04_defconfig", "Image.gz"),
    ("a12s", "Samsung Galaxy A12 Nacho [OneUI] ( a12s )", "rsuntk/android_kernel_samsung_a12s", "C", "exynos850-a12snsxx_defconfig", "Image"),
    ("m12", "Samsung Galaxy M12 [OneUI] ( m12 )", "rsuntk/android_kernel_samsung_a12s", "C", "exynos850-m12nsxx_defconfig", "Image"),
    ("a32", "Samsung Galaxy A32 4G [OneUI] ( a32 )", "realahnet/android_kernel_samsung_a32", "stock/A325FXXSADXG1", "a32_defconfig", "Image.gz"),
    ("m21", "Samsung Galaxy M21 [OneUI] ( m21 )", "stufss/kernel_samsung_M215F_CVH1", "upstream-4.14-q", "m21_defconfig", "Image"),
    ("m31", "Samsung Galaxy M31 [OneUI] ( m31 )", "stufss/kernel_samsung_M215F_CVH1", "upstream-4.14-q", "m31_defconfig", "Image"),
    ("m31s", "Samsung Galaxy M31s [OneUI] ( m31s )", "stufss/kernel_samsung_M215F_CVH1", "upstream-4.14-q", "m31s_defconfig", "Image"),
    ("a73xq", "Samsung Galaxy A73 5G [OneUI] ( a73xq )", "salvogiangri/android_kernel_samsung_sm7325", "sep-17/stock", "vendor/a73xq_eur_open_defconfig", "Image"),
    ("beyond0lte", "Samsung Galaxy S10e [OneUI] ( beyond0lte )", "alvandot/android_kernel_samsung_exynos9820", "main", "stardust-beyond0lte_defconfig", "Image"),
    ("beyond1lte", "Samsung Galaxy S10 [OneUI] ( beyond1lte )", "alvandot/android_kernel_samsung_exynos9820", "main", "stardust-beyond1lte_defconfig", "Image"),
    ("beyond2lte", "Samsung Galaxy S10+ [OneUI] ( beyond2lte )", "alvandot/android_kernel_samsung_exynos9820", "main", "stardust-beyond2lte_defconfig", "Image"),
    ("d1", "Samsung Galaxy Note 10 [OneUI] ( d1 )", "alvandot/android_kernel_samsung_exynos9820", "main", "stardust-d1_defconfig", "Image"),
    ("d2s", "Samsung Galaxy Note 10+ [OneUI] ( d2s )", "alvandot/android_kernel_samsung_exynos9820", "main", "stardust-d2s_defconfig", "Image"),
    ("a13", "Samsung Galaxy A13 4G [AOSP/LOS] ( a13 )", "Samsung-Galaxy-A13-A135F-Development/android_kernel_samsung_exynos850", "lineage-24.0", "exynos850-a13nsxx_defconfig", "Image"),
    ("a51", "Samsung Galaxy A51 [AOSP/LOS] ( a51 )", "DaunScape/android_kernel_samsung_a51", "lineage-22.1", "exynos9611-a51_defconfig", "Image"),
    ("a52q", "Samsung Galaxy A52 4G [AOSP/LOS] ( a52q )", "LineageOS/android_kernel_samsung_sm7125", "lineage-24.0", "vendor/lineage-a52q_defconfig", "Image.gz-dtb"),
    ("a52sxq", "Samsung Galaxy A52s 5G [AOSP/LOS] ( a52sxq )", "LineageOS/android_kernel_samsung_sm7325", "lineage-24.0", "vendor/lineage-a52sxq_defconfig", "Image"),
    ("a71", "Samsung Galaxy A71 [AOSP/LOS] ( a71 )", "LineageOS/android_kernel_samsung_a71", "lineage-24.0", "a71_defconfig", "Image.gz-dtb"),
    ("a72q", "Samsung Galaxy A72 [AOSP/LOS] ( a72q )", "LineageOS/android_kernel_samsung_sm7125", "lineage-24.0", "vendor/lineage-a72q_defconfig", "Image.gz-dtb"),
    ("m52xq", "Samsung Galaxy M52 5G [AOSP/LOS] ( m52xq )", "LineageOS/android_kernel_samsung_sm7325", "lineage-24.0", "vendor/lineage-m52xq_defconfig", "Image"),
    ("le7n", "Tecno Pova Neo ( le7n )", "async202/android_kernel_tecno_le7n", "master", "le7n_defconfig", "Image.gz"),
    ("x00td", "ASUS ZenFone Max Pro M1 ( X00TD )", "LineageOS/android_kernel_asus_sdm660", "lineage-24.0", "vendor/sdm660-perf_defconfig", "Image.gz-dtb"),
    ("rmx2001", "Realme 6 ( RMX2001 )", "realme-mt6785-devs/android_kernel_realme_mt6785", "lineage-24.0", "k85v1_64_k419_defconfig", "Image.gz"),
]

db_lock = threading.RLock()


class ThreadSafeDB:
    """Per-thread SQLite connection dengan WAL + busy_timeout + RLock (anti database is locked & cross-thread commit)."""

    def __init__(self, path: str):
        self.path = path
        self._local = threading.local()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=15.0)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=15000")
            self._local.conn = conn
        return conn

    def execute(self, sql: str, params=()):
        with db_lock:
            return self._conn().execute(sql, params)

    def executemany(self, sql: str, seq):
        with db_lock:
            return self._conn().executemany(sql, seq)

    def commit(self):
        with db_lock:
            self._conn().commit()

    def rollback(self):
        with db_lock:
            self._conn().rollback()


db = ThreadSafeDB("orders.db")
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
db.execute(
    """CREATE TABLE IF NOT EXISTS wallets(
        user_id INT PRIMARY KEY,
        balance INT DEFAULT 0,
        referred_by INT DEFAULT 0
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS topups(
        topup_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        amount INT,
        status TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS brand_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        brand TEXT,
        amount INT,
        status TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS smali_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        jar_source TEXT,
        api INT,
        patches TEXT,
        amount INT,
        status TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS gki_finasu_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        gki_branch TEXT,
        brand TEXT,
        amount INT,
        status TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS gh_usage(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        day TEXT,
        month TEXT,
        kind TEXT,
        order_id TEXT,
        est_minutes INT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS bot_settings(
        k TEXT PRIMARY KEY,
        v TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS deliveries(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        file_id TEXT,
        filename TEXT
    )"""
)
try:
    db.execute("ALTER TABLE orders_v3 ADD COLUMN priority INT DEFAULT 0")
except sqlite3.OperationalError:
    pass
try:
    db.execute("ALTER TABLE wallets ADD COLUMN ref_earned INT DEFAULT 0")
except sqlite3.OperationalError:
    pass
for row in DEFAULT_CATALOG:
    db.execute("INSERT OR REPLACE INTO catalog VALUES (?,?,?,?,?,?)", row)
db.commit()

bot = telebot.TeleBot(BOT_TOKEN)
user_state = {}
pending_candidates = {}
fce_lock = threading.Lock()
lz4_lock = threading.Lock()
wallet_lock = db_lock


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
    }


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

    if is_gki:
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
        client = TelegramClient(MTPROTO_SESSION_PATH, TG_API_ID, TG_API_HASH)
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
        client = TelegramClient(MTPROTO_SESSION_PATH, TG_API_ID, TG_API_HASH)
        await client.start(bot_token=BOT_TOKEN)
        try:
            await client.send_file(chat_id, file_path, caption=caption, force_document=True)
        finally:
            await client.disconnect()

    asyncio.run(_send())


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


def run_fcetool_job(oid: str):
    row = db.execute(
        "SELECT user_id, chat_id, part_name, rom_url FROM extract_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, part_name, rom_url = row
    parts = [p.strip() for p in part_name.split(",") if p.strip()]
    tmp_dir = tempfile.mkdtemp(prefix=f"fce_{oid}_")
    t0 = time.time()
    try:
        # Re-validasi SSRF & resolve redirect sebelum diproses fcetool
        _, rom_url = safe_http_request("HEAD", rom_url, timeout=12)
        if not is_safe_public_url(rom_url):
            raise ValueError("URL ROM tidak valid / mengarah ke alamat non-publik.")
        bot.send_message(chat_id, f"Order *#{oid}*: sedang mengekstrak `{', '.join(parts)}` dari link ROM...", parse_mode="Markdown")
        fcetool_bin = FCETOOL_BIN or shutil.which("fcetool") or os.path.join(BOT_DIR, "venv", "bin", "fcetool")
        extracted_files = []
        missing_parts = []
        last_err = ""
        for p_item in parts:
            sub_dir = os.path.join(tmp_dir, p_item.replace(".", "_"))
            os.makedirs(sub_dir, exist_ok=True)
            with fce_lock:
                proc = subprocess.run(
                    [fcetool_bin, rom_url, p_item, sub_dir],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            found = [
                f for f in glob.glob(os.path.join(sub_dir, "**", "*"), recursive=True)
                if os.path.isfile(f) and os.path.getsize(f) > 0
            ]
            if proc.returncode == 0 and found:
                extracted_files.append((p_item, found[0]))
            else:
                missing_parts.append(p_item)
                last_err = (proc.stderr or proc.stdout or "File tidak ditemukan.").strip()[-240:]

        if not extracted_files:
            db.execute("UPDATE extract_orders SET status='failed' WHERE order_id=?", (oid,))
            db.commit()
            bot.send_message(
                chat_id,
                f"Gagal mengekstrak `{part_name}` (Order #{oid}). Pastikan link adalah *Recovery/OTA ROM `.zip`* direct link (bukan `.tgz` / `.tar.md5`).\n`{last_err}`",
                parse_mode="Markdown",
            )
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("💸 Refund Otomatis ke Wallet User", callback_data=f"refund:extract:{oid}"))
            bot.send_message(ADMIN_ID, f"[EXTRACT GAGAL] Order #{oid} ({part_name})\nError: {last_err}", reply_markup=kb)
            return

        boot_file_for_scan = None
        total_mb = 0.0
        for p_item, out_file in extracted_files:
            total_mb += os.path.getsize(out_file) / 1024 / 1024
            if p_item == "boot.img":
                boot_file_for_scan = out_file

        if len(extracted_files) == 1:
            p_item, out_file = extracted_files[0]
            fsize = os.path.getsize(out_file)
            caption = f"Order #{oid} SELESAI! File: {p_item} ({fsize/1024/1024:.2f} MB)"
            if fsize <= 49 * 1024 * 1024:
                with open(out_file, "rb") as fp:
                    sent = bot.send_document(chat_id, fp, caption=caption, visible_file_name=p_item)
                if sent and sent.document:
                    db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?)", (oid, uid, sent.document.file_id, p_item))
                    db.commit()
            else:
                send_large_via_telethon(chat_id, out_file, caption)
        else:
            zip_name = f"AuroraX-Extract-{oid}.zip"
            zip_path = os.path.join(tmp_dir, zip_name)
            part_lines = []
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
                for p_item, out_file in extracted_files:
                    sz_mb = os.path.getsize(out_file) / 1024 / 1024
                    part_lines.append(f"• {p_item} ({sz_mb:.2f} MB)")
                    zf.write(out_file, arcname=p_item)
            zsize = os.path.getsize(zip_path)
            caption = (
                f"Order #{oid} SELESAI! (Paket {len(extracted_files)} Partisi — {zsize/1024/1024:.2f} MB)\n"
                + "\n".join(part_lines)
            )
            if zsize <= 49 * 1024 * 1024:
                with open(zip_path, "rb") as fp:
                    sent = bot.send_document(chat_id, fp, caption=caption, visible_file_name=zip_name)
                if sent and sent.document:
                    db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?)", (oid, uid, sent.document.file_id, zip_name))
                    db.commit()
            else:
                send_large_via_telethon(chat_id, zip_path, caption)

        if boot_file_for_scan:
            try:
                with open(boot_file_for_scan, "rb") as fp:
                    scan = inspect_boot_bytes(fp.read(25165824))
                if scan.get("ok"):
                    bot.send_message(chat_id, format_scan_report(scan), parse_mode="Markdown")
            except Exception:
                pass

        if missing_parts:
            bot.send_message(chat_id, f"ℹ️ Catatan Order #{oid}: partisi `{', '.join(missing_parts)}` tidak tersedia di dalam ROM tersebut.", parse_mode="Markdown")

        dur = int(time.time() - t0)
        db.execute("UPDATE extract_orders SET status='done' WHERE order_id=?", (oid,))
        db.commit()
        ok_names = ", ".join(p for p, _ in extracted_files)
        bot.send_message(
            ADMIN_ID,
            f"✅ Extract SUKSES & terkirim!\nOrder: #{oid}\nPartisi: {ok_names} ({total_mb:.2f} MB | {dur}d)\nChat ID: {chat_id}",
        )
        post_channel_testi("✅ ORDER SELESAI & TERKIRIM!", oid, uid, f"Extract Partisi ROM (`{ok_names}`)", f"Sukses 100% dalam {dur} detik ⚡")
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


def with_unique_code(base_amount: int) -> int:
    return base_amount + random.randint(101, 999)


def wallet_price(qris_amount: int) -> int:
    base = (qris_amount // 1000) * 1000
    if base >= 15000:
        return max(1000, base - WALLET_DISCOUNT)
    return base if base > 0 else qris_amount


def ensure_wallet(user_id: int, referred_by: int = 0):
    row = db.execute("SELECT balance, referred_by FROM wallets WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        ref = referred_by if (referred_by and referred_by != user_id) else 0
        db.execute("INSERT INTO wallets(user_id, balance, referred_by, ref_earned) VALUES (?,?,?,0)", (user_id, 0, ref))
        db.commit()


def get_balance(user_id: int) -> int:
    ensure_wallet(user_id)
    row = db.execute("SELECT balance FROM wallets WHERE user_id=?", (user_id,)).fetchone()
    return int(row[0]) if row else 0


def add_balance(user_id: int, delta: int):
    ensure_wallet(user_id)
    db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (delta, user_id))
    db.commit()


def reward_referrer(user_id: int, paid_amount: int):
    row = db.execute("SELECT referred_by FROM wallets WHERE user_id=?", (user_id,)).fetchone()
    if not row or not row[0]:
        return
    ref_id = int(row[0])
    bonus = (paid_amount * REFERRAL_PCT) // 100
    if bonus > 0:
        add_balance(ref_id, bonus)
        db.execute("UPDATE wallets SET ref_earned = COALESCE(ref_earned, 0) + ? WHERE user_id=?", (bonus, ref_id))
        db.commit()
        try:
            bot.send_message(
                ref_id,
                f"🎉 Bonus Referral *+Rp{bonus:,}* masuk ke saldo Anda dari transaksi teman yang Anda undang!",
                parse_mode="Markdown",
            )
        except Exception:
            pass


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


def deliver_gki_brand_module(oid: str):
    row = db.execute("SELECT user_id, chat_id, brand, amount FROM brand_orders WHERE order_id=?", (oid,)).fetchone()
    if not row:
        return
    uid, chat_id, brand, amt = row
    zip_bytes = build_gki_brand_zip_bytes(brand)
    bio = io.BytesIO(zip_bytes)
    bio.name = f"{brand}-Kernel-Brand.zip"
    bot.send_document(
        chat_id,
        bio,
        caption=(
            f"Order *#{oid}* SELESAI!\n"
            f"Modul ZIP Custom Brand *{brand}* (aman untuk GKI 5.10–6.12 LKM).\n"
            "Install lewat FinaSU / KernelSU / FolkPatch / Magisk → Modules → Reboot."
        ),
        parse_mode="Markdown",
    )
    db.execute("UPDATE brand_orders SET status='done' WHERE order_id=?", (oid,))
    db.commit()
    bot.send_message(ADMIN_ID, f"✅ Modul Brand GKI terkirim! Order #{oid} | Brand: {brand} | User: {uid}")


def is_free_tester(username: str) -> bool:
    if not username:
        return False
    u = username.lstrip("@").lower()
    return db.execute("SELECT 1 FROM free_users WHERE username=?", (u,)).fetchone() is not None


def mask_uid(uid: int) -> str:
    s = str(uid)
    return f"{s[:4]}***{s[-3:]}" if len(s) >= 7 else f"{s[:2]}***"


def mask_user_display(uid: int) -> str:
    try:
        ch = bot.get_chat(uid)
        uname = (getattr(ch, "username", None) or "").strip()
        if uname:
            masked_u = f"@{uname[:2]}***{uname[-2:]}" if len(uname) >= 5 else f"@{uname[:2]}***"
            return f"{masked_u} (ID {mask_uid(uid)})"
    except Exception:
        pass
    return f"ID {mask_uid(uid)}"


def post_channel_testi(title: str, oid: str, uid: int, service: str, status_line: str):
    target, _ = get_fsub_config()
    if not target:
        return
    try:
        chat_ref = int(target) if re.match(r"^-?\d+$", target) else target
        me = bot.get_me().username
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⚡ Order Sekarang di Bot", url=f"https://t.me/{me}"))
        bot.send_message(
            chat_ref,
            f"*{title}*\n\n"
            f"• Order: `#{oid}`\n"
            f"• Layanan: {service}\n"
            f"• Pengguna: `{mask_user_display(uid)}`\n"
            f"• Status: {status_line}",
            parse_mode="Markdown",
            reply_markup=kb,
        )
    except Exception:
        pass


def get_archive_target(brand_key: str) -> tuple[str, str]:
    chat_id = get_setting("archive_group_id", "")
    if not chat_id:
        return "", ""
    tid = get_setting(f"archive_topic_{brand_key}", "") or get_setting("archive_topic_other", "")
    return chat_id, tid


def trigger_gh_build(
    oid: str,
    chat_id: int,
    repo: str,
    branch: str,
    defconfig: str,
    image: str,
    mode: str,
    brand: str,
    codename: str = "device",
    label: str = "",
) -> tuple[bool, int]:
    bkey = classify_device_brand(codename, label, repo)
    arch_chat, arch_topic = get_archive_target(bkey)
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
                "codename": codename or "device",
                "archive_chat_id": arch_chat,
                "archive_topic_id": arch_topic,
                "testi_chat_id": get_fsub_config()[0],
            },
        },
        timeout=15,
    )
    return r.status_code == 204, r.status_code


def trigger_gh_smali(oid: str, chat_id: int, jar_source: str, api: int, patches: str) -> tuple[bool, int]:
    r = requests.post(
        f"https://api.github.com/repos/{GH_REPO}/actions/workflows/smali-patcher.yml/dispatches",
        headers={
            "Authorization": f"Bearer {GH_TOKEN}",
            "Accept": "application/vnd.github+json",
        },
        json={
            "ref": "main",
            "inputs": {
                "jar_source": jar_source,
                "api": str(api),
                "patches": patches,
                "chat_id": str(chat_id),
                "order_id": oid,
                "testi_chat_id": get_fsub_config()[0],
            },
        },
        timeout=15,
    )
    return r.status_code == 204, r.status_code


def trigger_gh_gki_finasu(oid: str, chat_id: int, gki_branch: str, brand: str) -> tuple[bool, int]:
    arch_chat, arch_topic = get_archive_target("gki")
    r = requests.post(
        f"https://api.github.com/repos/{GH_REPO}/actions/workflows/gki-finasu-builder.yml/dispatches",
        headers={
            "Authorization": f"Bearer {GH_TOKEN}",
            "Accept": "application/vnd.github+json",
        },
        json={
            "ref": "main",
            "inputs": {
                "gki_branch": gki_branch,
                "brand": brand,
                "chat_id": str(chat_id),
                "order_id": oid,
                "archive_chat_id": arch_chat,
                "archive_topic_id": arch_topic,
                "testi_chat_id": get_fsub_config()[0],
            },
        },
        timeout=15,
    )
    return r.status_code == 204, r.status_code


def bridge_large_jar_via_telegram(chat_id: int, msg_id: int, fname: str = "services.jar") -> str:
    if not (TG_API_ID and TG_API_HASH):
        raise RuntimeError("File > 19 MB membutuhkan TG_API_ID/TG_API_HASH atau link Google Drive publik.")
    from telethon import TelegramClient

    tmp_dir = tempfile.mkdtemp(prefix="spr_")
    local_path = os.path.join(tmp_dir, fname or "services.jar")
    chunk_size = 18 * 1024 * 1024
    try:
        async def _dl():
            client = TelegramClient(os.path.join(tmp_dir, "dl"), TG_API_ID, TG_API_HASH)
            await client.start(bot_token=BOT_TOKEN)
            try:
                m = await client.get_messages(chat_id, ids=msg_id)
                if not m or not m.document:
                    raise RuntimeError("File tidak ditemukan di pesan Telegram.")
                await client.download_media(m, file=local_path)
            finally:
                await client.disconnect()

        asyncio.run(_dl())
        with open(local_path, "rb") as f:
            magic = f.read(4)
            if magic[:2] != b"PK" and magic != b"vdex":
                raise RuntimeError("File bukan .jar / .zip / .vdex yang valid.")

        file_ids = []
        with open(local_path, "rb") as f:
            idx = 0
            while True:
                data = f.read(chunk_size)
                if not data:
                    break
                bio = io.BytesIO(data)
                bio.name = f"services.jar.part{idx}"
                sent = bot.send_document(
                    ADMIN_ID,
                    bio,
                    caption=f"[temp cache chunk #{idx} untuk Smali Patcher — aman diabaikan]",
                    disable_notification=True,
                )
                file_ids.append(sent.document.file_id)
                idx += 1
        if not file_ids:
            raise RuntimeError("File kosong.")
        return "tg_parts:" + ",".join(file_ids)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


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


def wib_day_month() -> tuple[str, str]:
    tm = time.gmtime(time.time() + 7 * 3600)
    return time.strftime("%Y-%m-%d", tm), time.strftime("%Y-%m", tm)


def get_setting(key: str, default: str) -> str:
    row = db.execute("SELECT v FROM bot_settings WHERE k=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(key: str, val: str):
    db.execute("INSERT OR REPLACE INTO bot_settings VALUES (?,?)", (key, str(val)))
    db.commit()


def get_quota_limits() -> tuple[int, int]:
    m_lim = int(get_setting("monthly_limit_min", str(DEFAULT_MONTHLY_LIMIT_MIN)))
    d_lim = int(get_setting("daily_limit_min", str(DEFAULT_DAILY_LIMIT_MIN)))
    return m_lim, d_lim


def get_quota_usage() -> tuple[int, int]:
    day, month = wib_day_month()
    m_used = db.execute("SELECT COALESCE(SUM(est_minutes), 0) FROM gh_usage WHERE month=?", (month,)).fetchone()[0]
    d_used = db.execute("SELECT COALESCE(SUM(est_minutes), 0) FROM gh_usage WHERE day=?", (day,)).fetchone()[0]
    return int(m_used), int(d_used)


def check_quota(est_min: int) -> tuple[bool, str, int, int, int, int]:
    m_lim, d_lim = get_quota_limits()
    m_used, d_used = get_quota_usage()
    if m_lim > 0 and (m_used + est_min) > m_lim:
        return False, f"Kuota BULANAN penuh ({m_used}/{m_lim} menit, butuh +{est_min}m)", m_used, d_used, m_lim, d_lim
    if d_lim > 0 and (d_used + est_min) > d_lim:
        return False, f"Kuota HARIAN penuh ({d_used}/{d_lim} menit, butuh +{est_min}m)", m_used, d_used, m_lim, d_lim
    return True, "ok", m_used, d_used, m_lim, d_lim


def record_gh_usage(kind: str, oid: str, est_min: int):
    day, month = wib_day_month()
    db.execute("INSERT INTO gh_usage(day, month, kind, order_id, est_minutes) VALUES (?,?,?,?,?)", (day, month, kind, oid, est_min))
    db.commit()
    m_lim, _ = get_quota_limits()
    m_used, _ = get_quota_usage()
    if m_lim > 0 and m_used >= int(m_lim * 0.8) and get_setting("warn80_month", "") != month:
        set_setting("warn80_month", month)
        try:
            bot.send_message(
                ADMIN_ID,
                f"⚠️ *PERINGATAN KUOTA GITHUB 80%*\n"
                f"Pemakaian bulan `{month}` sudah mencapai *{m_used} / {m_lim} menit* (batas aman Free Tier 2.000 menit/bulan).\n"
                f"Order yang melebihi batas akan otomatis ditahan & minta konfirmasi Anda dulu.",
                parse_mode="Markdown",
            )
        except Exception:
            pass


def notify_admin_quota_exceeded(kind: str, oid: str, uid: int, detail: str, est_min: int, reason: str):
    m_used, d_used = get_quota_usage()
    m_lim, d_lim = get_quota_limits()
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("✅ Izinkan & Jalankan Sekarang", callback_data=f"qov:go:{kind}:{oid}"))
    kb.add(InlineKeyboardButton("⏸️ Tahan (Auto-Jalan Setelah Reset)", callback_data=f"qov:wait:{kind}:{oid}"))
    d_line = f"\n• Hari ini: `{d_used} / {d_lim} menit`" if d_lim > 0 else f"\n• Hari ini: `{d_used} menit` _(tanpa limit harian)_"
    bot.send_message(
        ADMIN_ID,
        f"🚨 *ORDER MELEBIHI LIMIT KUOTA GITHUB!*\n"
        f"Order *#{oid}* ditahan otomatis agar tetap aman di Free Tier.\n\n"
        f"• Jenis: `{kind.upper()}` (~{est_min} menit)\n"
        f"• User: `{uid}` | Info: {detail}\n"
        f"• Alasan: {reason}\n"
        f"• Bulan ini: `{m_used} / {m_lim} menit`{d_line}\n\n"
        "Pilih tindakan untuk order ini:",
        parse_mode="Markdown",
        reply_markup=kb,
    )


def start_smali_order(oid: str, override_quota: bool = False) -> tuple[bool, str]:
    row = db.execute(
        "SELECT user_id, chat_id, jar_source, api, patches FROM smali_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return False, "not_found"
    uid, chat_id, jar_source, api, patches = row
    if not override_quota:
        q_ok, reason, *_ = check_quota(EST_MIN_SMALI)
        if not q_ok:
            db.execute("UPDATE smali_orders SET status='quota_hold' WHERE order_id=?", (oid,))
            db.commit()
            notify_admin_quota_exceeded("smali", oid, uid, f"API {api} | {patches}", EST_MIN_SMALI, reason)
            return True, "quota_hold"
    ok, code = trigger_gh_smali(oid, chat_id, jar_source, api, patches)
    if ok:
        record_gh_usage("smali", oid, EST_MIN_SMALI)
        db.execute("UPDATE smali_orders SET status='patching' WHERE order_id=?", (oid,))
        db.commit()
        return True, "started"
    return False, f"http:{code}"


def start_gki_finasu_order(oid: str, override_quota: bool = False) -> tuple[bool, str]:
    row = db.execute(
        "SELECT user_id, chat_id, gki_branch, brand FROM gki_finasu_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return False, "not_found"
    uid, chat_id, gki_branch, brand = row
    if not override_quota:
        q_ok, reason, *_ = check_quota(EST_MIN_GKI)
        if not q_ok:
            db.execute("UPDATE gki_finasu_orders SET status='quota_hold' WHERE order_id=?", (oid,))
            db.commit()
            notify_admin_quota_exceeded("gki", oid, uid, f"{gki_branch} | {brand}", EST_MIN_GKI, reason)
            return True, "quota_hold"
    ok, code = trigger_gh_gki_finasu(oid, chat_id, gki_branch, brand)
    if ok:
        record_gh_usage("gki", oid, EST_MIN_GKI)
        db.execute("UPDATE gki_finasu_orders SET status='building' WHERE order_id=?", (oid,))
        db.commit()
        return True, "started"
    return False, f"http:{code}"


def enqueue_build(oid: str, override_quota: bool = False) -> tuple[bool, str]:
    if not override_quota:
        q_ok, reason, *_ = check_quota(EST_MIN_BUILD)
        if not q_ok:
            row = db.execute("SELECT user_id, label, mode, brand FROM orders_v3 WHERE order_id=?", (oid,)).fetchone()
            uid = row[0] if row else 0
            detail = f"{row[1]} | {row[2]} | {row[3]}" if row else "-"
            db.execute("UPDATE orders_v3 SET status='quota_hold' WHERE order_id=?", (oid,))
            db.commit()
            notify_admin_quota_exceeded("build", oid, uid, detail, EST_MIN_BUILD, reason)
            return True, "quota_hold"
    db.execute("UPDATE orders_v3 SET status='queued' WHERE order_id=?", (oid,))
    db.commit()
    pos = db.execute("SELECT COUNT(*) FROM orders_v3 WHERE status='queued'").fetchone()[0]
    active = get_gh_active_runs()
    if active < MAX_CONCURRENT_BUILDS:
        started = process_queue_once(override_quota=override_quota)
        if started:
            return True, "started"
    return True, f"queued:{pos}"


def process_queue_once(override_quota: bool = False) -> bool:
    # Auto-release quota_wait orders once quota resets (e.g. new month/day)
    if check_quota(EST_MIN_SMALI)[0]:
        w_smali = db.execute("SELECT order_id, chat_id, api FROM smali_orders WHERE status='quota_wait' ORDER BY rowid ASC LIMIT 1").fetchone()
        if w_smali:
            soid, schat, sapi = w_smali
            ok, st = start_smali_order(soid)
            if ok and st == "started":
                bot.send_message(schat, f"✅ Kuota server sudah reset! Order Smali Patcher *#{soid}* (API {sapi}) sekarang mulai diproses (±1–2 menit).", parse_mode="Markdown")
                bot.send_message(ADMIN_ID, f"🔄 Auto-jalan Smali Order #{soid} setelah kuota reset.")
    if check_quota(EST_MIN_GKI)[0]:
        w_gki = db.execute("SELECT order_id, chat_id, gki_branch, brand FROM gki_finasu_orders WHERE status='quota_wait' ORDER BY rowid ASC LIMIT 1").fetchone()
        if w_gki:
            goid, gchat, gbr, gbrand = w_gki
            ok, st = start_gki_finasu_order(goid)
            if ok and st == "started":
                bot.send_message(gchat, f"✅ Kuota server sudah reset! Order GKI FinaSU *#{goid}* ({gbr} | {gbrand}) sekarang mulai di-build (±15 menit).", parse_mode="Markdown")
                bot.send_message(ADMIN_ID, f"🔄 Auto-jalan GKI FinaSU Order #{goid} setelah kuota reset.")
    if check_quota(EST_MIN_BUILD)[0]:
        db.execute("UPDATE orders_v3 SET status='queued' WHERE status='quota_wait'")
        db.commit()

    active = get_gh_active_runs()
    if active >= MAX_CONCURRENT_BUILDS:
        return False
    row = db.execute(
        "SELECT order_id, user_id, chat_id, codename, label, repo, branch, defconfig, image, mode, brand "
        "FROM orders_v3 WHERE status='queued' ORDER BY COALESCE(priority, 0) DESC, rowid ASC LIMIT 1"
    ).fetchone()
    if not row:
        return False
    oid, uid, chat_id, codename, label, repo, branch, defconfig, image, mode, brand = row
    if not override_quota:
        q_ok, reason, *_ = check_quota(EST_MIN_BUILD)
        if not q_ok:
            db.execute("UPDATE orders_v3 SET status='quota_hold' WHERE order_id=?", (oid,))
            db.commit()
            notify_admin_quota_exceeded("build", oid, uid, f"{label} | {mode} | {brand}", EST_MIN_BUILD, reason)
            return False
    ok, code = trigger_gh_build(oid, chat_id, repo, branch, defconfig, image, mode, brand, codename=codename or "device", label=label or "")
    if ok:
        record_gh_usage("build", oid, EST_MIN_BUILD)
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
        "SELECT user_id, chat_id, label, repo, branch, defconfig, image, mode, brand, amount, COALESCE(priority, 0) FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, label, repo, branch, defconfig, image, mode, brand, amt, prio = row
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
    bal = get_balance(uid)
    w_amt = wallet_price(amt)
    kb = InlineKeyboardMarkup()
    if bal >= w_amt:
        kb.add(InlineKeyboardButton(f"💳 Bayar Saldo (Hemat → Rp{w_amt:,} | Saldo Rp{bal:,})", callback_data=f"paybal:build:{oid}"))
    prio_txt = "⚡ Fast Track" if prio else "Reguler"
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            chat_id,
            q,
            caption=(
                f"Order *#{oid}* siap diproses!\n"
                f"Device: {label}\n"
                f"Mode: *{mode.upper()}* | Jalur: *{prio_txt}*\n"
                f"Brand: *{brand}*\n"
                f"Total QRIS (kode unik): *Rp{amt:,}*\n"
                f"Total Saldo Wallet: *Rp{w_amt:,}* _(hemat Rp{amt - w_amt:,} | Saldo: Rp{bal:,})_\n\n"
                "⚠️ Jika transfer QRIS, nominal *HARUS persis sampai 3 digit terakhir*, lalu kirim foto bukti transfer (atau klik *Bayar Saldo*).\n"
                "⚠️ *Disclaimer:* Wajib backup `boot.img` / `init_boot.img` original sebelum flash hasil recompile."
            ),
            parse_mode="Markdown",
            reply_markup=kb if bal >= w_amt else None,
        )


def create_order_and_proceed(uid: int, chat_id: int, st: dict, username: str = ""):
    oid = f"AX{int(time.time()) % 100000}"
    has_repo = bool(st.get("repo"))
    status = "waiting_payment" if has_repo else "waiting_repo"
    db.execute(
        "INSERT INTO orders_v3 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
            int(st.get("priority", 0)),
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
BRAND_GROUPS = [
    ("xiaomi", "Xiaomi / POCO"),
    ("samsung", "Samsung"),
    ("transsion", "Infinix / Itel / Tecno"),
    ("other", "Merk Lainnya"),
]


def classify_device_brand(codename: str, label: str, repo: str) -> str:
    s = f"{codename} {label} {repo}".lower()
    if any(k in s for k in ("xiaomi", "redmi", "poco", "mi ", "moonstone", "stone", "lavender", "chime", "fog", "spes", "alioth", "munch", "apollo", "surya", "vayu", "sweet", "ginkgo", "joyeuse")):
        if "fogos" not in s and "motorola" not in s:
            return "xiaomi"
    if any(k in s for k in ("samsung", "galaxy", "a04", "a05", "a06", "a12", "a13", "a14", "a15", "a32", "a51", "a52", "a71", "a72", "a73", "m11", "m12", "m21", "m31", "m52", "beyond", "d1", "d2s")):
        return "samsung"
    if any(k in s for k in ("infinix", "itel", "tecno", "transsion", "le7n")):
        return "transsion"
    return "other"


def get_catalog_by_brand(brand_key: str) -> list:
    return [row for row in get_catalog() if classify_device_brand(row[0], row[1], row[2]) == brand_key]


def build_main_menu(page: int = 0):
    kb = InlineKeyboardMarkup()
    counts = {k: len(get_catalog_by_brand(k)) for k, _ in BRAND_GROUPS}
    btns = []
    for k, title in BRAND_GROUPS:
        badge = f" ({counts[k]})" if counts[k] > 0 else ""
        btns.append(InlineKeyboardButton(f"📱 {title}{badge}", callback_data=f"merek:{k}:0"))
    for i in range(0, len(btns), 2):
        kb.row(*btns[i : i + 2])

    kb.add(InlineKeyboardButton("➕ Request Device Lain (Ketik Codename)", callback_data="dev:request"))
    kb.add(InlineKeyboardButton(f"🔥 FinaSU Built-in (GKI 5.10–6.12) - Rp{PRICE_AURORA:,}", callback_data="tool:gkifinasu"))
    kb.add(InlineKeyboardButton(f"🧩 Smali Patcher (services.jar) - Rp{PRICE_SMALI:,}", callback_data="tool:smali"))
    kb.add(InlineKeyboardButton(f"📦 Extract Partisi ROM - Rp{PRICE_EXTRACT:,}", callback_data="tool:extract"))
    kb.row(
        InlineKeyboardButton("🔍 Cek boot.img (Gratis)", callback_data="tool:cekboot"),
        InlineKeyboardButton("👤 Profil & Referral", callback_data="tool:profile"),
    )
    kb.add(InlineKeyboardButton("💰 Top-Up Saldo Wallet", callback_data="tool:wallet"))

    text = (
        "⚡ *AuroraX Kernel Builder*\n"
        "_Kernel (< 5.10 & GKI > 5.10 FinaSU Built-in), Smali Patcher & Extract ROM_\n\n"
        "💰 *Daftar Harga:*\n"
        f"• Extract Partisi ROM `.zip`: `Rp{PRICE_EXTRACT:,}`\n"
        f"• Smali Patcher: `Rp{PRICE_SMALI:,}` (Deodex) / `Rp{PRICE_SMALI_DEODEX:,}` (Auto-Deodex `.vdex`/`.zip`)\n"
        f"• Kernel / FinaSU Built-in (*AuroraX*): `Rp{PRICE_AURORA:,}`\n"
        f"• Kernel / FinaSU Built-in (*Custom Brand*): `Rp{PRICE_CUSTOM_BRAND:,}`\n"
        f"• Kernel *Samsung* (incl. opsi Odin `.tar`): `Rp{PRICE_SAMSUNG_AURORA:,}` / Custom `Rp{PRICE_SAMSUNG_CUSTOM:,}`\n"
        f"• Opsi Fast Track Antrean: `+Rp{PRICE_PRIORITY:,}`\n\n"
        "⚠️ *Disclaimer:* Wajib backup `boot.img` / `init_boot.img` original sebelum flash hasil recompile.\n\n"
        "📱 *Pilih Merk HP (Kernel < 5.10)* atau pilih layanan di bawah:"
    )
    return text, kb


def build_brand_menu(brand_key: str, page: int = 0):
    title = dict(BRAND_GROUPS).get(brand_key, "Device")
    items = get_catalog_by_brand(brand_key)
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
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"merek:{brand_key}:{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"merek:{brand_key}:{page + 1}"))
        kb.row(*nav)

    if brand_key == "samsung":
        kb.add(InlineKeyboardButton("🔥 Samsung Baru OneUI (GKI 5.10–6.12 FinaSU)", callback_data="tool:gkifinasu"))
    elif brand_key == "transsion":
        kb.add(InlineKeyboardButton("🔥 Infinix/Tecno/Itel Baru (GKI 5.10–6.12 FinaSU)", callback_data="tool:gkifinasu"))
    kb.add(InlineKeyboardButton(f"➕ Request Codename {title}", callback_data="dev:request"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))

    if items:
        if brand_key == "samsung":
            extra_note = (
                "\n_Info: Tag [OneUI] = berbasis Stock OneUI (siap FolkPatch/APatch). Tag [AOSP/LOS] = khusus Custom ROM. "
                "Untuk Samsung baru (A15/A24/A25/A34/A35/A54/A55/S22–S24) di OneUI, klik tombol GKI 5.10–6.12 di bawah!_"
            )
        elif brand_key == "transsion":
            extra_note = (
                "\n_Catatan: Seri Infinix / Tecno / Itel terbaru (Note 30/40, GT 20/30, Pova 5/6, Itel RS4/P55) memakai GKI 5.10–6.12 — klik tombol FinaSU Built-in di bawah!_"
            )
        else:
            extra_note = ""
        text = f"📱 *Katalog {title}* _(Halaman {page + 1}/{total_pages})_{extra_note}\n\nPilih tipe HP Anda:"
    else:
        text = (
            f"📱 *Katalog {title}*\n\n"
            f"Belum ada preset otomatis untuk *{title}*.\n"
            "Klik tombol *Request Codename* di bawah (atau kirim `boot.img` di menu `🔍 Cek boot.img`) agar admin mencarikan source kernel yang cocok!"
        )
    return text, kb


def ask_mode(chat_id: int, label: str, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("FolkPatch / APatch / Aster (KALLSYMS_ALL)", callback_data="pickmode:folkpatch"))
    kb.add(InlineKeyboardButton("KernelSU-Next Legacy (KSUN 4.14–5.4)", callback_data="pickmode:ksun"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = f"Target: *{label}*\nPilih mode build:"
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def is_samsung_state(st: dict) -> bool:
    return classify_device_brand(st.get("codename", ""), st.get("label", ""), st.get("repo", "")) == "samsung"


def ask_brand(chat_id: int, msg_id: int, st: dict):
    is_sam = is_samsung_state(st)
    p_aur = PRICE_SAMSUNG_AURORA if is_sam else PRICE_AURORA
    p_cus = PRICE_SAMSUNG_CUSTOM if is_sam else PRICE_CUSTOM_BRAND
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"Pakai Brand AuroraX - Rp{p_aur:,}", callback_data="brand:aurora"))
    kb.add(InlineKeyboardButton(f"Custom Brand (Nama Sendiri) - Rp{p_cus:,}", callback_data="brand:custom"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:mode"))
    sam_note = "\n_Khusus Samsung: sudah termasuk bantuan rakit boot.img / .tar Odin jika diperlukan._" if is_sam else ""
    bot.edit_message_text(
        f"Target: *{st['label']}*\nMode: *{st['mode'].upper()}*{sam_note}\n\nPilih opsi brand `uname` kernel:",
        chat_id,
        msg_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


def ask_priority(chat_id: int, st: dict, msg_id: int = None):
    base = st["base_amount"]
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"🐢 Antrean Reguler - Rp{base:,}", callback_data="prio:0"))
    kb.add(InlineKeyboardButton(f"⚡ Fast Track (Prioritas #1) - Rp{base + PRICE_PRIORITY:,}", callback_data="prio:1"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:brand"))
    text = f"Target: *{st['label']}*\nMode: *{st['mode'].upper()}* | Brand: *{st['brand']}*\n\nPilih jalur antrean build:"
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def persistent_bottom_kb() -> ReplyKeyboardMarkup:
    rkb = ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    rkb.row(KeyboardButton("⚡ Buka Menu Utama"))
    rkb.row(KeyboardButton("👤 Profil & Referral"), KeyboardButton("🔍 Cek boot.img"))
    return rkb


def register_bot_commands():
    try:
        bot.set_my_commands([
            BotCommand("start", "⚡ Buka Menu Utama"),
            BotCommand("profile", "👤 Profil, Saldo & Referral"),
            BotCommand("myorders", "📦 Riwayat & Ambil Ulang File"),
            BotCommand("finasu", "🔥 FinaSU Built-in (GKI 5.10–6.12)"),
            BotCommand("smali", "🧩 Smali Patcher + Auto-Deodex"),
            BotCommand("extract", "📦 Extract Partisi ROM"),
            BotCommand("lz4", "🗜️ Extract .lz4 → .img Samsung (Gratis)"),
            BotCommand("cekboot", "🔍 Cek boot.img / AnyKernel3 (Gratis)"),
            BotCommand("cekstack", "🩺 Cek Konflik Modul Root (Gratis)"),
        ])
    except Exception:
        pass


def get_fsub_config() -> tuple[str, str]:
    target = get_setting("fsub_chat", "").strip()
    url = get_setting("fsub_url", "").strip()
    if target and not url and target.startswith("@"):
        url = f"https://t.me/{target.lstrip('@')}"
    return target, url


def is_user_subscribed(user_id: int) -> bool:
    if user_id == ADMIN_ID:
        return True
    target, _ = get_fsub_config()
    if not target:
        return True
    try:
        chat_ref = int(target) if re.match(r"^-?\d+$", target) else target
        m = bot.get_chat_member(chat_ref, user_id)
        return m.status in ("member", "administrator", "creator")
    except Exception:
        return True


def build_fsub_prompt() -> tuple[str, InlineKeyboardMarkup]:
    target, url = get_fsub_config()
    kb = InlineKeyboardMarkup()
    if url:
        kb.add(InlineKeyboardButton("📢 Gabung Channel / Grup Resmi", url=url))
    kb.add(InlineKeyboardButton("✅ Saya Sudah Bergabung (Cek Ulang)", callback_data="fsub:recheck"))
    text = (
        "🔒 *Akses Terkunci — Wajib Bergabung Terlebih Dahulu*\n\n"
        f"Sebelum menggunakan layanan *AuroraX Kernel Builder*, silakan bergabung ke channel/grup resmi kami (`{target}`) terlebih dahulu.\n\n"
        "Setelah bergabung, klik tombol *✅ Saya Sudah Bergabung* di bawah!"
    )
    return text, kb


@bot.message_handler(commands=["setfsub"])
def cmd_setfsub(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) not in (2, 3):
        return bot.reply_to(
            msg,
            "Format:\n• Channel/Grup Publik: `/setfsub @username_grup`\n• Grup/Channel dengan link custom: `/setfsub -1001234567890 https://t.me/link`\n\n"
            "⚠️ Pastikan bot sudah dimasukkan sebagai *Admin* di channel/grup tersebut!",
            parse_mode="Markdown",
        )
    target = parts[1].strip()
    url = parts[2].strip() if len(parts) == 3 else (f"https://t.me/{target.lstrip('@')}" if target.startswith("@") else "")
    if not url:
        return bot.reply_to(msg, "Untuk ID angka (`-100...`), wajib sertakan link join di parameter kedua.", parse_mode="Markdown")
    set_setting("fsub_chat", target)
    set_setting("fsub_url", url)
    bot.reply_to(
        msg,
        f"✅ *ForceSub AKTIF!*\n• Target: `{target}`\n• Link: `{url}`\n\n"
        "Semua user wajib join sebelum memakai bot. Matikan kapan saja dengan `/delfsub`.",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["delfsub"])
def cmd_delfsub(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    set_setting("fsub_chat", "")
    set_setting("fsub_url", "")
    bot.reply_to(msg, "✅ ForceSub *DINONAKTIFKAN*. Semua user bisa langsung memakai bot.", parse_mode="Markdown")


@bot.message_handler(commands=["checkfsub"])
def cmd_checkfsub(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    target, url = get_fsub_config()
    if not target:
        return bot.reply_to(msg, "Status ForceSub: *NONAKTIF*.\nAktifkan dengan `/setfsub @username`.", parse_mode="Markdown")
    bot.reply_to(msg, f"Status ForceSub: *AKTIF*\n• Target: `{target}`\n• Link: `{url}`", parse_mode="Markdown")


@bot.callback_query_handler(func=lambda c: c.data == "fsub:recheck")
def cb_fsub_recheck(c):
    uid = c.from_user.id
    if not is_user_subscribed(uid):
        return bot.answer_callback_query(c.id, "❌ Kamu belum bergabung! Klik tombol Gabung dulu lalu coba lagi.", show_alert=True)
    bot.answer_callback_query(c.id, "✅ Terima kasih sudah bergabung!")
    text, kb = build_main_menu(0)
    bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["start", "kernel", "menu"])
def menu(msg):
    uid = msg.from_user.id
    user_state.pop(uid, None)
    ref_id = 0
    parts = msg.text.split()
    if len(parts) == 2 and parts[1].startswith("ref_"):
        try:
            ref_id = int(parts[1][4:])
        except ValueError:
            ref_id = 0
    ensure_wallet(uid, ref_id)
    if msg.chat.type == "private" and not is_user_subscribed(uid):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    if msg.chat.type == "private":
        bot.send_message(msg.chat.id, "Selamat datang di *AuroraX Kernel Builder*! Gunakan tombol cepat di bawah kapan saja.", parse_mode="Markdown", reply_markup=persistent_bottom_kb())
    text, kb = build_main_menu(0)
    bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)


def build_profile_view(user) -> tuple[str, InlineKeyboardMarkup]:
    uid = user.id
    ensure_wallet(uid)
    row = db.execute("SELECT balance, COALESCE(ref_earned, 0), COALESCE(referred_by, 0) FROM wallets WHERE user_id=?", (uid,)).fetchone()
    bal, ref_earned, ref_by = (int(row[0]), int(row[1]), int(row[2])) if row else (0, 0, 0)
    ref_count = db.execute("SELECT COUNT(*) FROM wallets WHERE referred_by=?", (uid,)).fetchone()[0]
    cnt_k = db.execute("SELECT COUNT(*) FROM orders_v3 WHERE user_id=?", (uid,)).fetchone()[0]
    cnt_g = db.execute("SELECT COUNT(*) FROM gki_finasu_orders WHERE user_id=?", (uid,)).fetchone()[0]
    cnt_s = db.execute("SELECT COUNT(*) FROM smali_orders WHERE user_id=?", (uid,)).fetchone()[0]
    cnt_e = db.execute("SELECT COUNT(*) FROM extract_orders WHERE user_id=?", (uid,)).fetchone()[0]
    me = bot.get_me().username
    ref_link = f"https://t.me/{me}?start=ref_{uid}"
    uname = f"@{user.username}" if user.username else (user.first_name or "User")
    upline_txt = f"`{ref_by}`" if ref_by else "-"
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("📦 Riwayat & Ambil Ulang File", callback_data="tool:myorders"))
    kb.add(InlineKeyboardButton("💰 Top-Up Saldo Wallet", callback_data="tool:wallet"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    text = (
        "👤 *Profil & Program Referral*\n\n"
        f"• Akun: `{uname}` (`{uid}`)\n"
        f"• Saldo Wallet Aktif: *Rp{bal:,}*\n"
        f"• Diundang oleh: {upline_txt}\n\n"
        f"🤝 *Statistik Referral (Komisi {REFERRAL_PCT}%):*\n"
        f"• Teman Diundang: *{ref_count} orang*\n"
        f"• Total Komisi Masuk: *Rp{ref_earned:,}*\n"
        f"• Link Referral Anda:\n`{ref_link}`\n"
        "_Catatan: Saldo & komisi hanya dapat digunakan (otomatis 24/7) untuk seluruh layanan di bot ini dan tidak dapat diuangkan._\n\n"
        "📦 *Total Riwayat Order Anda:*\n"
        f"• Recompile Kernel: `{cnt_k}` | GKI FinaSU: `{cnt_g}`\n"
        f"• Smali Patcher: `{cnt_s}` | Extract ROM: `{cnt_e}`"
    )
    return text, kb


@bot.message_handler(commands=["profile", "profil"])
def cmd_profile(msg):
    text, kb = build_profile_view(msg.from_user)
    bot.reply_to(msg, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "tool:profile")
def cb_profile(c):
    bot.answer_callback_query(c.id)
    text, kb = build_profile_view(c.from_user)
    bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "tool:wallet")
def cb_wallet(c):
    uid = c.from_user.id
    bal = get_balance(uid)
    me = bot.get_me().username
    ref_link = f"https://t.me/{me}?start=ref_{uid}"
    kb = InlineKeyboardMarkup()
    kb.row(
        InlineKeyboardButton("Top-Up Rp25.000", callback_data="topup:25000"),
        InlineKeyboardButton("Top-Up Rp50.000", callback_data="topup:50000"),
    )
    kb.add(InlineKeyboardButton("Top-Up Rp100.000", callback_data="topup:100000"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        f"💰 *Saldo & Program Referral*\n\n"
        f"• Saldo Anda saat ini: *Rp{bal:,}*\n"
        f"• Pembayaran pakai saldo berjalan *otomatis 24/7* + *DISKON Rp{WALLET_DISCOUNT:,}* & bebas kode unik untuk layanan Kernel/FinaSU/Smali!\n\n"
        f"🤝 *Komisi Referral {REFERRAL_PCT}%:*\n"
        f"Bagikan link Anda di bawah; setiap teman Top-Up/Order, Anda otomatis dapat saldo *{REFERRAL_PCT}%*!\n"
        f"`{ref_link}`",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("topup:"))
def cb_topup(c):
    uid = c.from_user.id
    base_amt = int(c.data.split(":")[1])
    if base_amt not in (25000, 50000, 100000):
        return
    amt = with_unique_code(base_amt)
    tid = f"TP{int(time.time()) % 100000}"
    db.execute("INSERT INTO topups VALUES (?,?,?,?,?)", (tid, uid, c.message.chat.id, amt, "waiting_payment"))
    db.commit()
    user_state[uid] = {"step": "wait_topup_proof", "topup_id": tid}
    bot.answer_callback_query(c.id, "Membuat tagihan Top-Up...")
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            c.message.chat.id,
            q,
            caption=(
                f"Top-Up Saldo *#{tid}*\n"
                f"Total Bayar (termasuk kode unik): *Rp{amt:,}*\n"
                "_(Seluruh nominal termasuk kode unik akan masuk ke saldo Anda)_\n\n"
                "⚠️ Transfer *HARUS persis sampai 3 digit terakhir*, lalu kirim foto bukti transfer."
            ),
            parse_mode="Markdown",
        )


@bot.callback_query_handler(func=lambda c: c.data.startswith("tpadm:"))
def topup_admin_cb(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, tid = c.data.split(":")
    row = db.execute("SELECT user_id, chat_id, amount, status FROM topups WHERE topup_id=?", (tid,)).fetchone()
    if not row or row[3] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Top-Up sudah diproses.")
    uid, chat_id, amt, _ = row
    if act == "no":
        db.execute("UPDATE topups SET status='rejected' WHERE topup_id=?", (tid,))
        db.commit()
        bot.send_message(chat_id, f"Top-Up #{tid} ditolak admin.")
        return bot.edit_message_caption(f"Top-Up #{tid} DITOLAK.", c.message.chat.id, c.message.message_id)
    db.execute("UPDATE topups SET status='done' WHERE topup_id=?", (tid,))
    db.commit()
    add_balance(uid, amt)
    reward_referrer(uid, amt)
    nominal = (amt // 1000) * 1000 if amt >= 1000 else amt
    post_channel_testi(
        "💳 TOP-UP SALDO WALLET BERHASIL!",
        tid,
        uid,
        f"Top-Up Wallet (`Rp{nominal:,}`)",
        "Saldo otomatis masuk & siap dipakai (Diskon Rp2.000/order) ⚡",
    )
    bot.send_message(chat_id, f"✅ Top-Up *#{tid}* sebesar *Rp{amt:,}* berhasil! Saldo Anda sekarang: *Rp{get_balance(uid):,}*.", parse_mode="Markdown")
    bot.edit_message_caption(f"Top-Up #{tid} APPROVED (+Rp{amt:,}).", c.message.chat.id, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:gkibrand")
def cb_gkibrand(c):
    user_state[c.from_user.id] = {"step": "wait_gki_brand"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        f"🏷️ *Generator Modul Custom Brand GKI* (`Rp{PRICE_GKI_BRAND:,}`)\n"
        "_Aman 100% untuk GKI 5.10–6.12 LKM (tanpa edit boot.img)._\n\n"
        "Ketik *nama brand* yang diinginkan (2-24 karakter: huruf, angka, `-`, `_`, `.`):",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("bradm:"))
def brand_admin_cb(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, oid = c.data.split(":")
    row = db.execute("SELECT user_id, chat_id, amount, status FROM brand_orders WHERE order_id=?", (oid,)).fetchone()
    if not row or row[3] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    uid, chat_id, amt, _ = row
    if act == "no":
        db.execute("UPDATE brand_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order Modul Brand #{oid} ditolak admin.")
        return bot.edit_message_caption(f"Order Modul Brand #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    reward_referrer(uid, amt)
    bot.edit_message_caption(f"Order Modul Brand #{oid} APPROVED & SENT.", c.message.chat.id, c.message.message_id)
    deliver_gki_brand_module(oid)


def atomic_charge_order(table: str, oid: str, uid: int, w_amt: int, next_status: str = "paid") -> tuple[bool, str]:
    """Kunci status order & potong saldo secara atomik dalam 1 transaksi (anti double-charge & saldo negatif)."""
    with wallet_lock:
        ensure_wallet(uid)
        try:
            db.execute("BEGIN IMMEDIATE")
            cur1 = db.execute(
                f"UPDATE {table} SET status=?, amount=? WHERE order_id=? AND user_id=? AND status='waiting_payment'",
                (next_status, w_amt, oid, uid),
            )
            if cur1.rowcount != 1:
                db.rollback()
                return False, "Order tidak valid / sudah dibayar."
            cur2 = db.execute(
                "UPDATE wallets SET balance = balance - ? WHERE user_id=? AND balance >= ?",
                (w_amt, uid, w_amt),
            )
            if cur2.rowcount != 1:
                db.rollback()
                return False, "Saldo tidak mencukupi."
            db.commit()
            return True, "OK"
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            return False, f"Gagal memproses transaksi: {e}"


@bot.callback_query_handler(func=lambda c: c.data.startswith("paybal:"))
def pay_with_balance(c):
    uid = c.from_user.id
    _, kind, oid = c.data.split(":")
    if kind == "build":
        row = db.execute("SELECT user_id, chat_id, amount, status FROM orders_v3 WHERE order_id=?", (oid,)).fetchone()
        if not row or row[0] != uid or row[3] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, amt, _ = row
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("orders_v3", oid, uid, w_amt, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay)
        user_state.pop(uid, None)
        _, state = enqueue_build(oid)
        bot.answer_callback_query(c.id, f"Dibayar pakai saldo (Rp{w_amt:,})!")
        if state == "quota_hold":
            bot.send_message(chat_id, f"✅ Dibayar pakai saldo (*Rp{w_amt:,}* — diskon wallet). Order *#{oid}* menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.", parse_mode="Markdown")
        elif state.startswith("queued:"):
            bot.send_message(chat_id, f"✅ Dibayar pakai saldo (*Rp{w_amt:,}* — diskon wallet). Order *#{oid}* masuk antrean #{state.split(':')[1]}.", parse_mode="Markdown")
        bot.send_message(ADMIN_ID, f"[BAYAR SALDO] Order #{oid} (Rp{w_amt:,}) dari User {uid} → status: {state}.")
    elif kind == "extract":
        row = db.execute("SELECT user_id, chat_id, amount, status FROM extract_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[0] != uid or row[3] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, amt, _ = row
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("extract_orders", oid, uid, w_amt, next_status="extracting")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay)
        user_state.pop(uid, None)
        bot.answer_callback_query(c.id, f"Dibayar pakai saldo (Rp{w_amt:,})!")
        threading.Thread(target=run_fcetool_job, args=(oid,), daemon=True).start()
    elif kind == "brand":
        row = db.execute("SELECT user_id, chat_id, amount, status FROM brand_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[0] != uid or row[3] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, amt, _ = row
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("brand_orders", oid, uid, w_amt, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay)
        user_state.pop(uid, None)
        bot.answer_callback_query(c.id, "Pembayaran saldo berhasil!")
        deliver_gki_brand_module(oid)
    elif kind == "smali":
        row = db.execute(
            "SELECT user_id, chat_id, jar_source, api, patches, amount, status FROM smali_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row or row[0] != uid or row[6] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, jar_source, api, patches, amt, _ = row
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("smali_orders", oid, uid, w_amt, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay)
        user_state.pop(uid, None)
        ok, state = start_smali_order(oid)
        if ok and state == "quota_hold":
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo (Rp{w_amt:,})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai saldo (*Rp{w_amt:,}* — diskon wallet). Order Smali Patcher *#{oid}* menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
                parse_mode="Markdown",
            )
        elif ok:
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo (Rp{w_amt:,})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai saldo (*Rp{w_amt:,}* — diskon wallet). Order Smali Patcher *#{oid}* (API {api}) sedang diproses di GitHub Actions (±1–2 menit). Modul ZIP akan dikirim otomatis ke sini.",
                parse_mode="Markdown",
            )
            bot.send_message(ADMIN_ID, f"[BAYAR SALDO] Smali Order #{oid} (API {api} | Rp{w_amt:,}) dari User {uid} mulai diproses.")
        else:
            with wallet_lock:
                db.execute("UPDATE smali_orders SET status='refunded' WHERE order_id=?", (oid,))
                db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (w_amt, uid))
                db.commit()
            bot.answer_callback_query(c.id, f"Gagal trigger server ({state}), saldo dikembalikan.")
            bot.send_message(ADMIN_ID, f"[SMALI TRIGGER GAGAL] Order #{oid} ({state}), saldo user {uid} sudah dikembalikan.")
    elif kind == "gki":
        row = db.execute(
            "SELECT user_id, chat_id, gki_branch, brand, amount, status FROM gki_finasu_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row or row[0] != uid or row[5] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, gki_branch, brand, amt, _ = row
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("gki_finasu_orders", oid, uid, w_amt, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay)
        user_state.pop(uid, None)
        ok, state = start_gki_finasu_order(oid)
        if ok and state == "quota_hold":
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo (Rp{w_amt:,})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai saldo (*Rp{w_amt:,}* — diskon wallet). Order GKI FinaSU *#{oid}* menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
                parse_mode="Markdown",
            )
        elif ok:
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo (Rp{w_amt:,})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai saldo (*Rp{w_amt:,}* — diskon wallet). Order GKI FinaSU Built-in *#{oid}* ({gki_branch} | {brand}) mulai di-build di GitHub Actions (±12–16 menit). AnyKernel3 ZIP akan dikirim otomatis ke sini.",
                parse_mode="Markdown",
            )
            bot.send_message(ADMIN_ID, f"[BAYAR SALDO] GKI FinaSU Order #{oid} ({gki_branch} | {brand} | Rp{w_amt:,}) dari User {uid} mulai di-build.")
        else:
            with wallet_lock:
                db.execute("UPDATE gki_finasu_orders SET status='refunded' WHERE order_id=?", (oid,))
                db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (w_amt, uid))
                db.commit()
            bot.answer_callback_query(c.id, f"Gagal trigger server ({state}), saldo dikembalikan.")
            bot.send_message(ADMIN_ID, f"[GKI FINASU TRIGGER GAGAL] Order #{oid} ({state}), saldo user {uid} sudah dikembalikan.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("refund:"))
def cb_admin_refund(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, kind, oid = c.data.split(":")
    tbl_map = {"build": "orders_v3", "gki": "gki_finasu_orders", "smali": "smali_orders", "extract": "extract_orders"}
    tbl = tbl_map.get(kind)
    if not tbl:
        return bot.answer_callback_query(c.id, "Jenis order tidak dikenal.")
    row = db.execute(f"SELECT user_id, chat_id, amount, status FROM {tbl} WHERE order_id=?", (oid,)).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, "Order tidak ditemukan.")
    uid, chat_id, amt, status = row
    with wallet_lock:
        ensure_wallet(uid)
        db.execute("BEGIN IMMEDIATE")
        cur = db.execute(
            f"UPDATE {tbl} SET status='refunded' WHERE order_id=? AND status IN ('paid','queued','building','extracting','quota_hold','failed')",
            (oid,),
        )
        if cur.rowcount != 1:
            db.rollback()
            return bot.answer_callback_query(
                c.id,
                f"Order tidak bisa di-refund (status: {status} — hanya order yang sudah dibayar/gagal).",
                show_alert=True,
            )
        db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (amt, uid))
        db.commit()
    try:
        bot.send_message(
            chat_id,
            f"💸 *Refund Otomatis Berhasil — Order #{oid}*\n\n"
            f"Mohon maaf, proses Order `#{oid}` mengalami kendala.\n"
            f"Dana sebesar *Rp{amt:,}* sudah dikembalikan ke *Saldo Wallet* Anda (Saldo sekarang: *Rp{get_balance(uid):,}*) dan dapat langsung digunakan kembali kapan saja.",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    bot.answer_callback_query(c.id, f"Refund Rp{amt:,} terkirim ke Wallet User {uid}!")
    try:
        bot.edit_message_text(
            (c.message.text or "") + f"\n\n✅ *REFUNDED* (+Rp{amt:,} ke Wallet User `{uid}`)",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
        )
    except Exception:
        pass


def _requeue_build_order(oid: str, admin_chat_id: int, note: str = ""):
    row = db.execute(
        "SELECT user_id, chat_id, codename, label, repo, branch, defconfig, image, mode, brand FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return False, "Order tidak ditemukan."
    uid, chat_id, codename, label, repo, branch, defconfig, image, mode, brand = row
    ok, code = trigger_gh_build(oid, chat_id, repo, branch, defconfig, image, mode, brand, codename=codename, label=label)
    if not ok:
        return False, f"Gagal trigger GitHub Actions (HTTP {code})."
    db.execute("UPDATE orders_v3 SET status='building' WHERE order_id=?", (oid,))
    db.commit()
    try:
        bot.send_message(
            chat_id,
            f"🔄 *Order #{oid} Diproses Ulang oleh Admin!*\n"
            f"• Target: `{codename}` (`{mode}`)\n"
            f"• Status: Sedang build ulang di server, tunggu hasil ZIP dikirim otomatis ⚡",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    bot.send_message(
        admin_chat_id,
        f"✅ *Order #{oid} berhasil di-Re-Queue!*{note}\n"
        f"• Repo: `{repo}` (`{branch}`)\n"
        f"• Defconfig: `{defconfig}` | Image: `{image}` | Mode: `{mode}`",
        parse_mode="Markdown",
    )
    return True, "OK"


@bot.callback_query_handler(func=lambda c: c.data.startswith(("fixbuild:", "retrybuild:", "switchfp:", "editbuild:")))
def cb_admin_fixbuild(c):
    if c.from_user.id != ADMIN_ID:
        return
    act, oid = c.data.split(":", 1)
    row = db.execute(
        "SELECT user_id, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, status FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, f"Order #{oid} tidak ditemukan.", show_alert=True)
    uid, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, status = row

    if act == "fixbuild":
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("🔁 Build Ulang Langsung (Re-Queue)", callback_data=f"retrybuild:{oid}"))
        kb.add(InlineKeyboardButton("✏️ Edit Parameter (Repo/Branch/Defconfig)", callback_data=f"editbuild:{oid}"))
        if mode != "folkpatch":
            kb.add(InlineKeyboardButton("🔀 Ganti ke FolkPatch & Build Ulang", callback_data=f"switchfp:{oid}"))
        kb.add(InlineKeyboardButton("💸 Refund Otomatis ke Wallet User", callback_data=f"refund:build:{oid}"))
        bot.answer_callback_query(c.id)
        return bot.send_message(
            c.message.chat.id,
            f"🔧 *Panel Perbaikan Error — Order #{oid}*\n\n"
            f"• Device: `{codename}` ({label})\n"
            f"• Repo: `{repo}`\n"
            f"• Branch: `{branch}`\n"
            f"• Defconfig: `{defconfig}`\n"
            f"• Image: `{image}` | Mode: `{mode}` | Brand: `{brand}`\n"
            f"• Status: `{status}`\n\n"
            "Pilih tindakan perbaikan di bawah:",
            parse_mode="Markdown",
            reply_markup=kb,
        )

    if act == "retrybuild":
        ok, info = _requeue_build_order(oid, c.message.chat.id)
        return bot.answer_callback_query(c.id, "Berhasil di-Re-Queue!" if ok else info, show_alert=not ok)

    if act == "switchfp":
        db.execute("UPDATE orders_v3 SET mode='folkpatch' WHERE order_id=?", (oid,))
        db.commit()
        ok, info = _requeue_build_order(oid, c.message.chat.id, note="\n• Mode diganti ke `folkpatch`")
        return bot.answer_callback_query(c.id, "Switched ke FolkPatch & Re-Queue!" if ok else info, show_alert=not ok)

    if act == "editbuild":
        user_state[ADMIN_ID] = {"step": "admin_edit_build", "order_id": oid}
        bot.answer_callback_query(c.id)
        return bot.send_message(
            c.message.chat.id,
            f"✏️ *Edit Parameter Order #{oid}*\n\n"
            "Kirim parameter yang ingin diubah (format `key=value`, pisahkan dengan spasi atau baris baru):\n"
            "• `repo=user/nama-repo`\n"
            "• `branch=nama-branch`\n"
            "• `defconfig=nama_defconfig`\n"
            "• `image=Image` / `Image.gz` / `Image.gz-dtb`\n"
            "• `mode=folkpatch` / `ksun`\n\n"
            "_Contoh:_ `defconfig=m21_defconfig image=Image.gz`\n"
            "Setelah dikirim, bot langsung update order & *build ulang otomatis*!",
            parse_mode="Markdown",
        )


def find_order_owner(oid: str):
    for kind, tbl in (("build", "orders_v3"), ("gki", "gki_finasu_orders"), ("smali", "smali_orders"), ("extract", "extract_orders")):
        r = db.execute(f"SELECT user_id, status FROM {tbl} WHERE order_id=?", (oid,)).fetchone()
        if r:
            return kind, int(r[0]), r[1]
    return None, 0, ""


def resend_order_file(uid: int, chat_id: int, oid: str):
    kind, owner_id, _ = find_order_owner(oid)
    if not kind:
        return bot.send_message(chat_id, f"Order `#{oid}` tidak ditemukan.", parse_mode="Markdown")
    if uid != owner_id and uid != ADMIN_ID:
        return bot.send_message(chat_id, "Anda tidak memiliki akses untuk mengambil file order ini.")

    cached = db.execute("SELECT file_id, filename FROM deliveries WHERE order_id=?", (oid,)).fetchone()
    if cached and cached[0]:
        return bot.send_document(chat_id, cached[0], caption=f"📦 Pengiriman ulang Order *#{oid}* (`{cached[1]}`).", parse_mode="Markdown")

    wait_m = bot.send_message(chat_id, f"Mencari arsip Order `#{oid}` di server (retensi 14 hari)...", parse_mode="Markdown")
    tmp_dir = tempfile.mkdtemp(prefix="resend_")
    try:
        hdrs = {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"}
        r = requests.get(f"https://api.github.com/repos/{GH_REPO}/actions/artifacts", params={"per_page": 50}, headers=hdrs, timeout=15)
        if r.status_code != 200:
            return bot.edit_message_text(f"Gagal mengakses arsip server (HTTP {r.status_code}).", wait_m.chat.id, wait_m.message_id)
        art = next((a for a in r.json().get("artifacts", []) if oid in a.get("name", "") and not a.get("expired")), None)
        if not art:
            return bot.edit_message_text(
                f"File Order `#{oid}` belum selesai atau sudah melewati masa retensi 14 hari.",
                wait_m.chat.id,
                wait_m.message_id,
                parse_mode="Markdown",
            )
        dl = requests.get(art["archive_download_url"], headers=hdrs, stream=True, timeout=60)
        dl.raise_for_status()
        outer_zip = os.path.join(tmp_dir, "artifact.zip")
        with open(outer_zip, "wb") as f:
            for chunk in dl.iter_content(chunk_size=262144):
                f.write(chunk)
        with zipfile.ZipFile(outer_zip) as z:
            inner = next((nm for nm in z.namelist() if nm.endswith((".zip", ".img"))), None)
            if not inner:
                return bot.edit_message_text("Isi arsip tidak valid.", wait_m.chat.id, wait_m.message_id)
            out_path = z.extract(inner, tmp_dir)
        fsize = os.path.getsize(out_path)
        cap = f"📦 Pengiriman ulang Order *#{oid}* (`{os.path.basename(out_path)}`)."
        if fsize > 49 * 1024 * 1024:
            send_large_via_telethon(chat_id, out_path, cap)
        else:
            with open(out_path, "rb") as f:
                sent = bot.send_document(chat_id, f, caption=cap, parse_mode="Markdown")
            if sent and sent.document:
                db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?)", (oid, owner_id, sent.document.file_id, os.path.basename(out_path)))
                db.commit()
        bot.delete_message(wait_m.chat.id, wait_m.message_id)
    except Exception as e:
        bot.edit_message_text(f"Gagal mengambil ulang file: `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def build_myorders_view(uid: int) -> tuple[str, InlineKeyboardMarkup]:
    rows = []
    for o, lbl, st in db.execute("SELECT order_id, label, status FROM orders_v3 WHERE user_id=? ORDER BY rowid DESC LIMIT 4", (uid,)):
        rows.append((o, f"Kernel {lbl}", st))
    for o, br, st in db.execute("SELECT order_id, gki_branch, status FROM gki_finasu_orders WHERE user_id=? ORDER BY rowid DESC LIMIT 3", (uid,)):
        rows.append((o, f"GKI FinaSU {br}", st))
    for o, api, st in db.execute("SELECT order_id, api, status FROM smali_orders WHERE user_id=? ORDER BY rowid DESC LIMIT 3", (uid,)):
        rows.append((o, f"Smali API {api}", st))
    for o, pt, st in db.execute("SELECT order_id, part_name, status FROM extract_orders WHERE user_id=? ORDER BY rowid DESC LIMIT 3", (uid,)):
        rows.append((o, f"Extract {pt}", st))

    kb = InlineKeyboardMarkup()
    lines = []
    for o, desc, st in rows[:8]:
        lines.append(f"• `#{o}` — {desc} (`{st}`)")
        if st not in ("waiting_payment", "rejected", "refunded"):
            kb.add(InlineKeyboardButton(f"📥 Ambil Ulang #{o}", callback_data=f"resend:{o}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Profil", callback_data="tool:profile"))
    body = "\n".join(lines) if lines else "_Belum ada riwayat order._"
    text = (
        "📦 *Riwayat Order & Ambil Ulang File*\n"
        "_File hasil build tersimpan otomatis hingga 14 hari. Klik tombol di bawah atau ketik `/ambil ORDER_ID`:_\n\n"
        f"{body}"
    )
    return text, kb


@bot.message_handler(commands=["myorders"])
def cmd_myorders(msg):
    if msg.chat.type == "private" and not is_user_subscribed(msg.from_user.id):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    text, kb = build_myorders_view(msg.from_user.id)
    bot.reply_to(msg, text, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["ambil"])
def cmd_ambil(msg):
    if msg.chat.type == "private" and not is_user_subscribed(msg.from_user.id):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    parts = msg.text.split()
    if len(parts) != 2:
        return bot.reply_to(msg, "Format: `/ambil ORDER_ID` (contoh: `/ambil AX58427`)", parse_mode="Markdown")
    oid = parts[1].lstrip("#").strip()
    threading.Thread(target=resend_order_file, args=(msg.from_user.id, msg.chat.id, oid), daemon=True).start()


@bot.callback_query_handler(func=lambda c: c.data == "tool:myorders")
def cb_myorders(c):
    bot.answer_callback_query(c.id)
    text, kb = build_myorders_view(c.from_user.id)
    bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("resend:"))
def cb_resend(c):
    oid = c.data.split(":", 1)[1]
    bot.answer_callback_query(c.id, f"Menyiapkan file #{oid}...")
    threading.Thread(target=resend_order_file, args=(c.from_user.id, c.message.chat.id, oid), daemon=True).start()


@bot.message_handler(commands=["updatebot"])
def cmd_updatebot(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    wait_m = bot.reply_to(msg, "Mengunduh `bot.py` terbaru dari GitHub API (tanpa cache)...", parse_mode="Markdown")
    url = f"https://api.github.com/repos/{GH_REPO}/contents/bot.py?ref=main"
    dst = os.path.abspath(__file__)
    tmp = dst + ".new"
    try:
        r = requests.get(
            url,
            headers={
                "Authorization": f"Bearer {GH_TOKEN}",
                "Accept": "application/vnd.github.raw",
                "Cache-Control": "no-cache",
            },
            timeout=15,
        )
        if r.status_code != 200 or len(r.text) < 500:
            return bot.edit_message_text(f"Gagal mengunduh update (HTTP {r.status_code}).", wait_m.chat.id, wait_m.message_id)
        with open(tmp, "wb") as f:
            f.write(r.content)
        py_compile.compile(tmp, doraise=True)
        os.replace(tmp, dst)
        import hashlib
        h = hashlib.sha256(r.content).hexdigest()[:8]
        bot.edit_message_text(
            f"✅ `bot.py` (`{h}`, {len(r.content)} bytes) terverifikasi & berhasil di-update! Bot restart otomatis dalam 5 detik...",
            wait_m.chat.id,
            wait_m.message_id,
            parse_mode="Markdown",
        )
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        return bot.edit_message_text(f"Update dibatalkan (cek sintaks/unduhan gagal): `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")

    def _delayed_exit():
        time.sleep(1.5)
        os._exit(1)

    threading.Thread(target=_delayed_exit, daemon=True).start()


@bot.message_handler(commands=["addsaldo"])
def cmd_addsaldo(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 3:
        return bot.reply_to(msg, "Format: `/addsaldo user_id nominal`", parse_mode="Markdown")
    try:
        tid, amt = int(parts[1]), int(parts[2])
    except ValueError:
        return bot.reply_to(msg, "user_id dan nominal harus angka.")
    add_balance(tid, amt)
    bot.reply_to(msg, f"Saldo user `{tid}` ditambah `Rp{amt:,}` → total `Rp{get_balance(tid):,}`.", parse_mode="Markdown")


@bot.message_handler(commands=["quota"])
def cmd_quota(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    day, month = wib_day_month()
    m_used, d_used = get_quota_usage()
    m_lim, d_lim = get_quota_limits()
    rem = max(0, m_lim - m_used) if m_lim > 0 else 9999
    hb = db.execute("SELECT COUNT(*) FROM orders_v3 WHERE status IN ('quota_hold','quota_wait')").fetchone()[0]
    hs = db.execute("SELECT COUNT(*) FROM smali_orders WHERE status IN ('quota_hold','quota_wait')").fetchone()[0]
    hg = db.execute("SELECT COUNT(*) FROM gki_finasu_orders WHERE status IN ('quota_hold','quota_wait')").fetchone()[0]
    d_txt = f"`{d_used} / {d_lim} menit`" if d_lim > 0 else f"`{d_used} menit` _(limit harian nonaktif)_"
    bot.reply_to(
        msg,
        f"📊 *Kuota GitHub Actions (Free Tier Guard)*\n"
        f"• Bulan `{month}`: `{m_used} / {m_lim} menit` _(sisa ~{rem}m ≈ {rem // EST_MIN_BUILD} Kernel / {rem // EST_MIN_GKI} GKI / {rem // EST_MIN_SMALI} Smali)_\n"
        f"• Hari ini (`{day}`): {d_txt}\n"
        f"• Order ditahan kuota: `{hb}` Kernel, `{hg}` GKI FinaSU, `{hs}` Smali\n\n"
        "Ubah batas: `/setquota <bulanan> [harian]`\nContoh: `/setquota 1900 0` atau `/setquota 1900 60`",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["setquota"])
def cmd_setquota(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) not in (2, 3):
        return bot.reply_to(msg, "Format: `/setquota <menit_bulanan> [menit_harian]`\nContoh: `/setquota 1900 0`", parse_mode="Markdown")
    try:
        m_lim = max(0, int(parts[1]))
        d_lim = max(0, int(parts[2])) if len(parts) == 3 else get_quota_limits()[1]
    except ValueError:
        return bot.reply_to(msg, "Nominal menit harus angka.")
    set_setting("monthly_limit_min", str(m_lim))
    set_setting("daily_limit_min", str(d_lim))
    bot.reply_to(msg, f"✅ Batas kuota diperbarui!\n• Bulanan: `{m_lim} menit`\n• Harian: `{d_lim} menit` (`0` = nonaktif)", parse_mode="Markdown")


@bot.message_handler(commands=["gettopic"])
def cmd_gettopic(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    cid = msg.chat.id
    tid = getattr(msg, "message_thread_id", None) or 0
    bot.reply_to(
        msg,
        f"📌 *Info Chat / Topic:*\n"
        f"• Chat ID: `{cid}`\n"
        f"• Topic ID (`message_thread_id`): `{tid}`\n\n"
        "Untuk langsung mengikat Topic ini sebagai arsip otomatis, ketik di Topic ini:\n"
        "`/setarchive xiaomi` | `samsung` | `transsion` | `gki` | `other`",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["setarchive"])
def cmd_setarchive(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    valid = ("xiaomi", "samsung", "transsion", "gki", "other")
    if len(parts) != 2 or parts[1].lower() not in valid:
        return bot.reply_to(
            msg,
            "Format: `/setarchive <kategori>` (ketik langsung di dalam Topic grup arsip Anda)\n"
            f"Kategori: `{'`, `'.join(valid)}`",
            parse_mode="Markdown",
        )
    cat = parts[1].lower()
    cid = str(msg.chat.id)
    tid = str(getattr(msg, "message_thread_id", None) or 0)
    set_setting("archive_group_id", cid)
    set_setting(f"archive_topic_{cat}", tid)
    bot.reply_to(
        msg,
        f"✅ Topic arsip untuk *{cat.upper()}* tersimpan!\n• Grup: `{cid}`\n• Topic ID: `{tid}`\n\n"
        "Setiap build kernel kategori ini yang sukses tanpa error akan otomatis tersimpan ke Topic ini.",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["listarchive"])
def cmd_listarchive(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    gid = get_setting("archive_group_id", "(belum diset)")
    lines = [f"• `{k}`: Topic `{get_setting('archive_topic_' + k, '-')}`" for k in ("xiaomi", "samsung", "transsion", "gki", "other")]
    bot.reply_to(
        msg,
        f"📦 *Konfigurasi Grup Arsip Otomatis*\n• Grup ID: `{gid}`\n" + "\n".join(lines),
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["pusharchive"])
def cmd_pusharchive(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    arch_chat, arch_topic = get_archive_target("other")
    if not arch_chat:
        return bot.reply_to(msg, "Grup arsip belum diset. Ketik `/setarchive other` di dalam Topic grup arsip dulu.", parse_mode="Markdown")
    rep = msg.reply_to_message
    if not rep or not rep.document:
        return bot.reply_to(
            msg,
            "Caranya: *Reply* pesan file `.zip` kernel lama yang ada di chat bot ini dengan perintah:\n`/pusharchive [catatan opsional]`",
            parse_mode="Markdown",
        )
    extra = msg.text.partition(" ")[2].strip()
    cap = extra or rep.caption or f"📦 ARSIP KERNEL\nFile: {rep.document.file_name}"
    kwargs = {"caption": cap}
    if arch_topic and arch_topic != "0":
        kwargs["message_thread_id"] = int(arch_topic)
    try:
        bot.send_document(int(arch_chat), rep.document.file_id, **kwargs)
        bot.reply_to(msg, f"✅ `{rep.document.file_name}` berhasil dikirim ke Topic Arsip!", parse_mode="Markdown")
    except Exception as e:
        bot.reply_to(msg, f"Gagal kirim ke arsip: `{e}`", parse_mode="Markdown")


@bot.callback_query_handler(func=lambda c: c.data.startswith("qov:"))
def cb_quota_override(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, kind, oid = c.data.split(":")
    if kind == "build":
        row = db.execute("SELECT chat_id, status FROM orders_v3 WHERE order_id=?", (oid,)).fetchone()
        if not row or row[1] not in ("quota_hold", "quota_wait"):
            return bot.answer_callback_query(c.id, "Order sudah diproses.")
        chat_id = row[0]
        if act == "wait":
            db.execute("UPDATE orders_v3 SET status='quota_wait' WHERE order_id=?", (oid,))
            db.commit()
            bot.send_message(chat_id, f"⏳ Order *#{oid}* dijadwalkan otomatis berjalan segera setelah kuota server reset.", parse_mode="Markdown")
            return bot.edit_message_text(f"⏸️ Order Kernel #{oid} ditahan (auto-jalan setelah reset kuota).", c.message.chat.id, c.message.message_id)
        _, state = enqueue_build(oid, override_quota=True)
        bot.answer_callback_query(c.id, "Override dijalankan!")
        return bot.edit_message_text(f"✅ Order Kernel #{oid} DIIZINKAN (override kuota) → status: `{state}`.", c.message.chat.id, c.message.message_id, parse_mode="Markdown")
    elif kind == "smali":
        row = db.execute("SELECT chat_id, api, status FROM smali_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[2] not in ("quota_hold", "quota_wait"):
            return bot.answer_callback_query(c.id, "Order sudah diproses.")
        chat_id, api, _ = row
        if act == "wait":
            db.execute("UPDATE smali_orders SET status='quota_wait' WHERE order_id=?", (oid,))
            db.commit()
            bot.send_message(chat_id, f"⏳ Order Smali Patcher *#{oid}* dijadwalkan otomatis berjalan segera setelah kuota server reset.", parse_mode="Markdown")
            return bot.edit_message_text(f"⏸️ Order Smali #{oid} ditahan (auto-jalan setelah reset kuota).", c.message.chat.id, c.message.message_id)
        ok, state = start_smali_order(oid, override_quota=True)
        if ok:
            bot.send_message(chat_id, f"✅ Admin menyetujui penjadwalan! Order Smali Patcher *#{oid}* (API {api}) sekarang diproses (±1–2 menit).", parse_mode="Markdown")
            return bot.edit_message_text(f"✅ Order Smali #{oid} DIIZINKAN (override kuota) & PATCHING...", c.message.chat.id, c.message.message_id)
        return bot.answer_callback_query(c.id, f"Gagal trigger ({state}).", show_alert=True)
    elif kind == "gki":
        row = db.execute("SELECT chat_id, gki_branch, brand, status FROM gki_finasu_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[3] not in ("quota_hold", "quota_wait"):
            return bot.answer_callback_query(c.id, "Order sudah diproses.")
        chat_id, gki_branch, brand, _ = row
        if act == "wait":
            db.execute("UPDATE gki_finasu_orders SET status='quota_wait' WHERE order_id=?", (oid,))
            db.commit()
            bot.send_message(chat_id, f"⏳ Order GKI FinaSU *#{oid}* dijadwalkan otomatis berjalan segera setelah kuota server reset.", parse_mode="Markdown")
            return bot.edit_message_text(f"⏸️ Order GKI FinaSU #{oid} ditahan (auto-jalan setelah reset kuota).", c.message.chat.id, c.message.message_id)
        ok, state = start_gki_finasu_order(oid, override_quota=True)
        if ok:
            bot.send_message(chat_id, f"✅ Admin menyetujui penjadwalan! Order GKI FinaSU Built-in *#{oid}* ({gki_branch} | {brand}) mulai di-build (±12–16 menit).", parse_mode="Markdown")
            return bot.edit_message_text(f"✅ Order GKI FinaSU #{oid} DIIZINKAN (override kuota) & BUILDING...", c.message.chat.id, c.message.message_id)
        return bot.answer_callback_query(c.id, f"Gagal trigger ({state}).", show_alert=True)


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


@bot.callback_query_handler(func=lambda c: c.data.startswith("merek:"))
def cb_merek(c):
    parts = c.data.split(":")
    brand_key = parts[1] if len(parts) > 1 else "xiaomi"
    try:
        page = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        page = 0
    text, kb = build_brand_menu(brand_key, page)
    bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    bot.answer_callback_query(c.id)


def ask_extract_part(chat_id: int, msg_id: int = None, selected: list = None):
    if selected is None:
        selected = ["boot.img"]
    price = calc_extract_price(len(selected)) if selected else PRICE_EXTRACT
    bprice = calc_extract_price(2)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⚡ Preset: boot.img + vbmeta.img (Rp{bprice:,})", callback_data="exbpreset:boot.img,vbmeta.img"))
    kb.add(InlineKeyboardButton(f"⚡ Preset: init_boot.img + vbmeta.img (Rp{bprice:,})", callback_data="exbpreset:init_boot.img,vbmeta.img"))
    kb.add(InlineKeyboardButton(f"⚡ Preset: boot + dtbo + vbmeta (Rp{bprice:,})", callback_data="exbpreset:boot.img,dtbo.img,vbmeta.img"))
    for i in range(0, len(ALLOWED_PARTS), 2):
        row = []
        for p in ALLOWED_PARTS[i : i + 2]:
            mark = "✅" if p in selected else "⬜"
            row.append(InlineKeyboardButton(f"{mark} {p}", callback_data=f"exbtog:{p}"))
        kb.row(*row)
    if selected:
        kb.add(InlineKeyboardButton(f"🚀 Lanjut Kirim Link ({len(selected)} Partisi — Rp{price:,})", callback_data="exbgo:next"))
    else:
        kb.add(InlineKeyboardButton("⚠️ Pilih minimal 1 partisi dulu", callback_data="exbgo:next"))
    kb.add(InlineKeyboardButton("🗜️ Extract .lz4 → .img (Samsung — Gratis)", callback_data="tool:extractlz4"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    sel_txt = ", ".join(f"`{p}`" for p in selected) if selected else "_(belum dipilih)_"
    text = (
        f"📦 *Extract Partisi dari Link ROM `.zip`* (Multi-Select)\n"
        "_Mendukung Recovery/OTA ROM `.zip` & `payload.bin` (tanpa download ROM penuh)._\n\n"
        "💰 *Skema Harga:*\n"
        f"• 1 Partisi: `Rp{PRICE_EXTRACT:,}` (kirim langsung `.img`)\n"
        f"• 2–3 Partisi (Bundle): `Rp{bprice:,}` (disatukan jadi 1 file `.zip`)\n"
        f"• 4–{EXTRACT_MAX_PARTS} Partisi: `+Rp1,000`/partisi tambahan (1 file `.zip`)\n\n"
        f"📌 *Dipilih ({len(selected)}/{EXTRACT_MAX_PARTS}):* {sel_txt}\n\n"
        "✅ *Sumber Support:* Direct link Recovery/OTA `.zip` (Xiaomi/POCO/Redmi, OnePlus/Realme/Oppo, Pixel/Custom ROM).\n"
        "❌ *Tidak Support:* Fastboot `.tgz`, Odin Samsung `.tar.md5` (pakai `/lz4`), atau link non-direct.\n\n"
        "Klik *Preset Cepat* atau centang partisi di bawah, lalu klik *Lanjut Kirim Link*:"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["extract"])
def cmd_extract(msg):
    uid = msg.from_user.id
    user_state[uid] = {"step": "extract_bundle_pick", "bundle_parts": ["boot.img"]}
    ask_extract_part(msg.chat.id, selected=user_state[uid]["bundle_parts"])


@bot.message_handler(commands=["lz4"])
def cmd_lz4(msg):
    if msg.chat.type == "private" and not is_user_subscribed(msg.from_user.id):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    user_state[msg.from_user.id] = {"step": "wait_lz4_file", "lz4_count": 0}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.reply_to(
        msg,
        "🗜️ *Extract `.lz4` → `.img` (Khusus Samsung — GRATIS)*\n\n"
        "📤 *Dukungan Batch / Multi-File:*\n"
        "Kirim *1 atau beberapa file `.lz4` sekaligus* dalam satu sesi (contoh: `boot.img.lz4`, `init_boot.img.lz4`, `vbmeta.img.lz4`, maks `65 MB`/file).\n"
        "Bot akan memproses berurutan secara otomatis, langsung mengecek `boot.img` via `/cekboot`, dan memberi label tipe file untuk partisi lainnya.\n\n"
        "💡 *Punya file `AP_...tar.md5` / `.tar`?* Ekstrak dulu dengan ZArchiver / 7-Zip untuk mengambil file `.lz4` di dalamnya sebelum dikirim ke sini.",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data == "tool:extractlz4")
def cb_extractlz4(c):
    user_state[c.from_user.id] = {"step": "wait_lz4_file", "lz4_count": 0}
    bot.answer_callback_query(c.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:extract"))
    bot.edit_message_text(
        "🗜️ *Extract `.lz4` → `.img` (Khusus Samsung — GRATIS)*\n\n"
        "📤 *Dukungan Batch / Multi-File:*\n"
        "Kirim *1 atau beberapa file `.lz4` sekaligus* dalam satu sesi (contoh: `boot.img.lz4`, `init_boot.img.lz4`, `vbmeta.img.lz4`, maks `65 MB`/file).\n"
        "Bot akan memproses berurutan secara otomatis, langsung mengecek `boot.img` via `/cekboot`, dan memberi label tipe file untuk partisi lainnya.\n\n"
        "💡 *Punya file `AP_...tar.md5` / `.tar`?* Ekstrak dulu dengan ZArchiver / 7-Zip untuk mengambil file `.lz4` di dalamnya sebelum dikirim ke sini.",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data == "tool:extract")
def cb_extract(c):
    uid = c.from_user.id
    user_state[uid] = {"step": "extract_bundle_pick", "bundle_parts": ["boot.img"]}
    bot.answer_callback_query(c.id)
    ask_extract_part(c.message.chat.id, c.message.message_id, user_state[uid]["bundle_parts"])


def ask_smali_upload(chat_id: int, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = (
        f"🧩 *Smali Patcher (`services.jar` + Auto-Deodex)*\n"
        "_Support Android 10–17 | Output langsung Modul ZIP Magisk / KernelSU / APatch (±1–2 menit)._\n\n"
        "💰 *Tarif:*\n"
        f"• Sudah Deodex (`services.jar`): `Rp{PRICE_SMALI:,}`\n"
        f"• Belum Deodex / Auto-Deodex (`services.vdex` / `.zip`): `Rp{PRICE_SMALI_DEODEX:,}`\n\n"
        "📤 *Langkah 1:* Kirim file langsung ke chat ini (atau kirim link Google Drive publik):\n"
        "• `services.jar` (sudah deodex `>= 1 MB`), *ATAU*\n"
        "• `services.vdex` (`/system/framework/oat/arm64/services.vdex`), *ATAU*\n"
        "• File `.zip` berisi `services.jar` + `services.vdex` (*direkomendasikan untuk ROM Stock!*)\n\n"
        "⚠️ *Syarat:* Ukuran wajib `>= 1 MB`. Bot cek ukuran *gratis* sebelum bayar."
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_smali_api(chat_id: int, size_mb: float, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    for i in range(0, len(SMALI_APIS), 2):
        row_btns = [
            InlineKeyboardButton(lbl, callback_data=f"smapi:{api}")
            for api, lbl in SMALI_APIS[i : i + 2]
        ]
        kb.row(*row_btns)
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:smali"))
    size_str = f"`{size_mb:.2f} MB`" if size_mb > 0 else "_(via Link)_"
    text = (
        f"✅ File `services.jar` lolos cek awal ({size_str})!\n\n"
        "📱 *Langkah 2:* Pilih *versi Android* HP Anda:"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_smali_patches(chat_id: int, msg_id: int, st: dict):
    selected = st.get("patches", list(SMALI_DEFAULT_PATCHES))
    price = st.get("smali_price", PRICE_SMALI)
    mode_lbl = "Auto-Deodex" if st.get("needs_deodex") else "Deodex"
    kb = InlineKeyboardMarkup()
    for pid, plabel in SMALI_PATCHES:
        mark = "✅" if pid in selected else "⬜"
        kb.add(InlineKeyboardButton(f"{mark} {plabel}", callback_data=f"smpatch:{pid}"))
    kb.add(InlineKeyboardButton(f"🚀 Lanjut Bayar (Rp{price:,})", callback_data="smpay:go"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="smback:api"))
    chosen_txt = ", ".join(f"`{p}`" for p in selected) if selected else "_(belum ada yang dipilih)_"
    bot.edit_message_text(
        f"🧩 *Langkah 3: Pilih Patch Smali*\n"
        f"• Mode: *{mode_lbl}* (`Rp{price:,}`)\n"
        f"• Android API: `{st['api']}`\n"
        f"• Dipilih ({len(selected)}): {chosen_txt}\n\n"
        "Tap tombol di bawah untuk mencentang/menghapus patch, lalu klik *Lanjut Bayar*:",
        chat_id,
        msg_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.message_handler(commands=["smali"])
def cmd_smali(msg):
    user_state[msg.from_user.id] = {"step": "wait_smali_jar"}
    ask_smali_upload(msg.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:smali")
def cb_smali(c):
    user_state[c.from_user.id] = {"step": "wait_smali_jar"}
    ask_smali_upload(c.message.chat.id, c.message.message_id)


def ask_gki_finasu_branch(chat_id: int, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    for br, lbl in GKI_FINASU_BRANCHES:
        kb.add(InlineKeyboardButton(f"🔥 {lbl}", callback_data=f"gkibr:{br}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = (
        "🔥 *FinaSU Built-in — Khusus Kernel GKI 5.10–6.12*\n"
        "_Compile kernel AOSP GKI resmi (5.10 / 5.15 / 6.1 / 6.6 / 6.12) dengan FinaSU Built-in + output AnyKernel3 ZIP siap flash._\n\n"
        "• Cocok untuk semua HP GKI 2.0 (Xiaomi, POCO, Samsung, OnePlus, Infinix, Realme, dll.) yang memakai kernel `5.10`, `5.15`, `6.1`, `6.6`, atau `6.12`.\n"
        f"• Harga: Brand *AuroraX* `Rp{PRICE_AURORA:,}` | *Custom Brand* `Rp{PRICE_CUSTOM_BRAND:,}`.\n\n"
        "Pilih versi Android & kernel GKI HP Anda (cek di *Tentang Ponsel → Versi Kernel* atau pakai `🔍 Cek boot.img`):"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_gki_finasu_brand(chat_id: int, msg_id: int, gki_branch: str):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"Pakai Brand AuroraX - Rp{PRICE_AURORA:,}", callback_data="gkibrand:aurora"))
    kb.add(InlineKeyboardButton(f"Custom Brand (Nama Sendiri) - Rp{PRICE_CUSTOM_BRAND:,}", callback_data="gkibrand:custom"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:gkifinasu"))
    bot.edit_message_text(
        f"Target: *GKI FinaSU Built-in (`{gki_branch}`)*\n\nPilih opsi brand `uname` kernel:",
        chat_id,
        msg_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


def finalize_gki_finasu_order(uid: int, chat_id: int, gki_branch: str, brand: str, base_amt: int, username: str = ""):
    oid = f"GF{int(time.time()) % 100000}"
    amt = with_unique_code(base_amt)
    db.execute(
        "INSERT INTO gki_finasu_orders VALUES (?,?,?,?,?,?,?)",
        (oid, uid, chat_id, gki_branch, brand, amt, "waiting_payment"),
    )
    db.commit()
    if is_free_tester(username):
        user_state.pop(uid, None)
        ok, state = start_gki_finasu_order(oid)
        if ok and state == "quota_hold":
            return bot.send_message(chat_id, f"⏳ Order GKI FinaSU *#{oid}* menunggu konfirmasi kuota admin.", parse_mode="Markdown")
        if ok:
            return bot.send_message(
                chat_id,
                f"Mode Uji Coba (Gratis) aktif untuk `@{username}`!\nOrder GKI FinaSU Built-in *#{oid}* (`{gki_branch}` | `{brand}`) mulai di-build (±12–16 menit).",
                parse_mode="Markdown",
            )
        return bot.send_message(chat_id, f"Gagal trigger GitHub Actions ({state}).")

    user_state[uid] = {"step": "wait_gkifinasu_proof", "order_id": oid}
    bal = get_balance(uid)
    w_amt = wallet_price(amt)
    kb = InlineKeyboardMarkup()
    if bal >= w_amt:
        kb.add(InlineKeyboardButton(f"💳 Bayar Saldo (Hemat → Rp{w_amt:,} | Saldo Rp{bal:,})", callback_data=f"paybal:gki:{oid}"))
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            chat_id,
            q,
            caption=(
                f"Order GKI FinaSU Built-in *#{oid}*\n"
                f"Kernel GKI: `{gki_branch}`\n"
                f"Brand: *{brand}*\n"
                f"Total QRIS (kode unik): *Rp{amt:,}*\n"
                f"Total Saldo Wallet: *Rp{w_amt:,}* _(hemat Rp{amt - w_amt:,} | Saldo: Rp{bal:,})_\n\n"
                "⚠️ Jika transfer QRIS, nominal *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Saldo*).\n"
                "⚠️ *Disclaimer:* Wajib backup `boot.img` / `init_boot.img` original sebelum flash hasil recompile."
            ),
            parse_mode="Markdown",
            reply_markup=kb if bal >= w_amt else None,
        )


@bot.message_handler(commands=["finasu"])
def cmd_finasu(msg):
    user_state.pop(msg.from_user.id, None)
    ask_gki_finasu_branch(msg.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:gkifinasu")
def cb_gkifinasu(c):
    user_state.pop(c.from_user.id, None)
    bot.answer_callback_query(c.id)
    ask_gki_finasu_branch(c.message.chat.id, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkibr:"))
def cb_gkibr(c):
    br = c.data.split(":", 1)[1]
    if br not in {b[0] for b in GKI_FINASU_BRANCHES}:
        return
    user_state[c.from_user.id] = {"step": "gki_pick_brand", "gki_branch": br}
    bot.answer_callback_query(c.id)
    ask_gki_finasu_brand(c.message.chat.id, c.message.message_id, br)


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkibrand:"))
def cb_gkibrand_pick(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "gki_pick_brand":
        return bot.answer_callback_query(c.id, "Sesi habis, pilih menu FinaSU Built-in lagi.")
    choice = c.data.split(":")[1]
    if choice == "aurora":
        bot.answer_callback_query(c.id, "Membuat order...")
        finalize_gki_finasu_order(uid, c.message.chat.id, st["gki_branch"], "AuroraX", PRICE_AURORA, c.from_user.username or "")
    elif choice == "custom":
        st["step"] = "wait_gkifinasu_custom_brand"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"gkibr:{st['gki_branch']}"))
        bot.edit_message_text(
            "Ketik *nama brand* yang diinginkan (2-24 karakter: huruf, angka, `-`, `_`, `.`).\nContoh: `MyKernel` atau `VortexX`",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkiadm:"))
def gki_finasu_admin_action(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, oid = c.data.split(":")
    row = db.execute(
        "SELECT user_id, chat_id, gki_branch, brand, amount, status FROM gki_finasu_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[5] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    uid, chat_id, gki_branch, brand, amt, _ = row
    if act == "no":
        db.execute("UPDATE gki_finasu_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order GKI FinaSU #{oid} ditolak admin.")
        return bot.edit_message_caption(f"Order GKI FinaSU #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    reward_referrer(uid, amt)
    ok, state = start_gki_finasu_order(oid)
    if ok and state == "quota_hold":
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Order GKI FinaSU *#{oid}* diverifikasi! Order menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order GKI FinaSU #{oid} APPROVED (QUOTA HOLD).", c.message.chat.id, c.message.message_id)
    elif ok:
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Order GKI FinaSU Built-in *#{oid}* diverifikasi! Build berjalan di GitHub Actions (±12–16 menit). AnyKernel3 ZIP akan dikirim otomatis ke sini.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order GKI FinaSU #{oid} APPROVED & BUILDING...", c.message.chat.id, c.message.message_id)
    else:
        bot.send_message(ADMIN_ID, f"Gagal trigger GKI FinaSU Order #{oid} ({state}).")
        bot.answer_callback_query(c.id, f"Gagal trigger GitHub ({state}).", show_alert=True)


@bot.callback_query_handler(func=lambda c: c.data.startswith("smapi:"))
def cb_smali_api(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or "jar_source" not in st:
        return bot.answer_callback_query(c.id, "Sesi habis, pilih menu Smali Patcher lagi.")
    api = int(c.data.split(":")[1])
    st["api"] = api
    st["step"] = "smali_pick_patches"
    if "patches" not in st:
        st["patches"] = list(SMALI_DEFAULT_PATCHES)
    bot.answer_callback_query(c.id)
    ask_smali_patches(c.message.chat.id, c.message.message_id, st)


@bot.callback_query_handler(func=lambda c: c.data == "smback:api")
def cb_smali_back_api(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or "jar_source" not in st:
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    st["step"] = "smali_pick_api"
    ask_smali_api(c.message.chat.id, st.get("size_mb", 0.0), c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("smpatch:"))
def cb_smali_toggle(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "smali_pick_patches":
        return bot.answer_callback_query(c.id, "Sesi habis, pilih menu Smali Patcher lagi.")
    pid = c.data.split(":")[1]
    valid_ids = {p[0] for p in SMALI_PATCHES}
    if pid not in valid_ids:
        return
    selected = st.setdefault("patches", list(SMALI_DEFAULT_PATCHES))
    if pid in selected:
        selected.remove(pid)
    else:
        selected.append(pid)
    bot.answer_callback_query(c.id)
    ask_smali_patches(c.message.chat.id, c.message.message_id, st)


@bot.callback_query_handler(func=lambda c: c.data == "smpay:go")
def cb_smali_pay(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "smali_pick_patches":
        return bot.answer_callback_query(c.id, "Sesi habis, pilih menu Smali Patcher lagi.")
    selected = st.get("patches") or []
    if not selected:
        return bot.answer_callback_query(c.id, "Pilih minimal 1 patch dulu!", show_alert=True)
    patches_csv = ",".join(selected)
    api = int(st["api"])
    jar_source = st["jar_source"]
    oid = f"SM{int(time.time()) % 100000}"
    amt = with_unique_code(st.get("smali_price", PRICE_SMALI))
    db.execute(
        "INSERT INTO smali_orders VALUES (?,?,?,?,?,?,?,?)",
        (oid, uid, c.message.chat.id, jar_source, api, patches_csv, amt, "waiting_payment"),
    )
    db.commit()
    bot.answer_callback_query(c.id, "Membuat order...")
    uname = c.from_user.username or ""
    if is_free_tester(uname):
        user_state.pop(uid, None)
        ok, state = start_smali_order(oid)
        if ok and state == "quota_hold":
            return bot.send_message(c.message.chat.id, f"⏳ Order Smali Patcher *#{oid}* menunggu konfirmasi kuota admin.", parse_mode="Markdown")
        if ok:
            return bot.send_message(
                c.message.chat.id,
                f"Mode Uji Coba (Gratis) aktif untuk `@{uname}`!\nOrder Smali Patcher *#{oid}* (API {api}) mulai berjalan di GitHub Actions (±1–2 menit).",
                parse_mode="Markdown",
            )
        return bot.send_message(c.message.chat.id, f"Gagal trigger GitHub Actions ({state}).")

    user_state[uid] = {"step": "wait_smali_proof", "order_id": oid}
    bal = get_balance(uid)
    w_amt = wallet_price(amt)
    kb = InlineKeyboardMarkup()
    if bal >= w_amt:
        kb.add(InlineKeyboardButton(f"💳 Bayar Saldo (Hemat → Rp{w_amt:,} | Saldo Rp{bal:,})", callback_data=f"paybal:smali:{oid}"))
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            c.message.chat.id,
            q,
            caption=(
                f"Order Smali Patcher *#{oid}*\n"
                f"Android API: `{api}`\n"
                f"Patch: `{patches_csv}`\n"
                f"Total QRIS (kode unik): *Rp{amt:,}*\n"
                f"Total Saldo Wallet: *Rp{w_amt:,}* _(hemat Rp{amt - w_amt:,} | Saldo: Rp{bal:,})_\n\n"
                "⚠️ Jika transfer QRIS, nominal *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Saldo*).\n"
                "_Catatan: Selalu siapkan akses disable modul (KSU/TWRP/Safe Mode) sebelum flash._"
            ),
            parse_mode="Markdown",
            reply_markup=kb if bal >= w_amt else None,
        )


@bot.callback_query_handler(func=lambda c: c.data.startswith("smadm:"))
def smali_admin_action(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, oid = c.data.split(":")
    row = db.execute(
        "SELECT user_id, chat_id, jar_source, api, patches, amount, status FROM smali_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[6] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    uid, chat_id, jar_source, api, patches, amt, _ = row
    if act == "no":
        db.execute("UPDATE smali_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order Smali Patcher #{oid} ditolak admin.")
        return bot.edit_message_caption(f"Order Smali #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    reward_referrer(uid, amt)
    ok, state = start_smali_order(oid)
    if ok and state == "quota_hold":
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Order Smali Patcher *#{oid}* diverifikasi! Order menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order Smali #{oid} APPROVED (QUOTA HOLD).", c.message.chat.id, c.message.message_id)
    elif ok:
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Order Smali Patcher *#{oid}* diverifikasi! Proses patch berjalan di GitHub Actions (±1–2 menit). Modul ZIP akan dikirim otomatis ke sini.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order Smali #{oid} APPROVED & PATCHING...", c.message.chat.id, c.message.message_id)
    else:
        bot.send_message(ADMIN_ID, f"Gagal trigger Smali Order #{oid} ({state}).")
        bot.answer_callback_query(c.id, f"Gagal trigger GitHub ({state}).", show_alert=True)


@bot.callback_query_handler(func=lambda c: c.data.startswith("expart:"))
def cb_expart(c):
    part = c.data.split(":", 1)[1]
    if part not in ALLOWED_PARTS:
        return
    user_state[c.from_user.id] = {"step": "wait_extract_url", "part_name": part, "extract_price": PRICE_EXTRACT}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:extract"))
    bot.edit_message_text(
        f"Partisi dipilih: *`{part}`* (`Rp{PRICE_EXTRACT:,}`)\n\n"
        "Sekarang kirim *direct link Recovery / OTA ROM `.zip`* (harus link langsung ke file `.zip`, bukan `.tgz` / halaman web).\n"
        "Contoh: `https://bkt-sgp-miui-ota-update-alisgp.oss-ap-southeast-1.aliyuncs.com/.../miui_...zip`",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


def ask_extract_bundle(chat_id: int, msg_id: int, selected: list):
    ask_extract_part(chat_id, msg_id, selected)


@bot.callback_query_handler(func=lambda c: c.data == "exbundle:open")
def cb_exbundle_open(c):
    uid = c.from_user.id
    user_state[uid] = {"step": "extract_bundle_pick", "bundle_parts": ["boot.img", "vbmeta.img"]}
    bot.answer_callback_query(c.id)
    ask_extract_part(c.message.chat.id, c.message.message_id, user_state[uid]["bundle_parts"])


@bot.callback_query_handler(func=lambda c: c.data.startswith("exbtog:"))
def cb_exbundle_toggle(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "extract_bundle_pick":
        user_state[uid] = {"step": "extract_bundle_pick", "bundle_parts": ["boot.img"]}
        st = user_state[uid]
    p = c.data.split(":", 1)[1]
    if p not in ALLOWED_PARTS:
        return
    sel = st.setdefault("bundle_parts", [])
    if p in sel:
        sel.remove(p)
    else:
        if len(sel) >= EXTRACT_MAX_PARTS:
            return bot.answer_callback_query(c.id, f"Maksimal {EXTRACT_MAX_PARTS} partisi per order!", show_alert=True)
        sel.append(p)
    bot.answer_callback_query(c.id)
    ask_extract_part(c.message.chat.id, c.message.message_id, sel)


@bot.callback_query_handler(func=lambda c: c.data.startswith("exbpreset:") or c.data == "exbgo:next")
def cb_exbundle_go(c):
    uid = c.from_user.id
    if c.data.startswith("exbpreset:"):
        sel = [p for p in c.data.split(":", 1)[1].split(",") if p in ALLOWED_PARTS]
    else:
        st = user_state.get(uid)
        if not st or st.get("step") != "extract_bundle_pick":
            return bot.answer_callback_query(c.id, "Sesi habis, buka menu Extract lagi.")
        sel = st.get("bundle_parts") or []
    if len(sel) < 1 or len(sel) > EXTRACT_MAX_PARTS:
        return bot.answer_callback_query(c.id, f"Pilih 1 sampai {EXTRACT_MAX_PARTS} partisi dulu!", show_alert=True)
    bprice = calc_extract_price(len(sel))
    parts_csv = ",".join(sel)
    user_state[uid] = {"step": "wait_extract_url", "part_name": parts_csv, "extract_price": bprice}
    bot.answer_callback_query(c.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:extract"))
    pkg_note = "1 file `.zip` paket" if len(sel) > 1 else "file `.img` langsung"
    bot.edit_message_text(
        f"📦 *Partisi Dipilih ({len(sel)}):* `{', '.join(sel)}`\n"
        f"💰 *Tarif:* `Rp{bprice:,}` ({pkg_note})\n\n"
        "Sekarang kirim *direct link Recovery / OTA ROM `.zip`* (bot akan validasi isi partisi terlebih dahulu sebelum bayar):",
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
        "SELECT user_id, chat_id, part_name, amount, status FROM extract_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[4] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    uid, chat_id, part_name, amt, _ = row
    if act == "no":
        db.execute("UPDATE extract_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order Extract #{oid} ditolak admin.")
        return bot.edit_message_caption(f"Order Extract #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    reward_referrer(uid, amt)
    db.execute("UPDATE extract_orders SET status='extracting' WHERE order_id=?", (oid,))
    db.commit()
    bot.edit_message_caption(f"Order Extract #{oid} APPROVED & EXTRACTING...", c.message.chat.id, c.message.message_id)
    threading.Thread(target=run_fcetool_job, args=(oid,), daemon=True).start()


def analyze_root_stack(text: str) -> str:
    s = text.lower()
    issues = []
    tips = []

    managers = [m for m in ("magisk", "kernelsu", "ksun", "finasu", "sukisu", "apatch", "folkpatch", "aster") if m in s]
    norm_mgrs = set()
    for m in managers:
        if m in ("kernelsu", "ksun", "finasu", "sukisu"):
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


@bot.message_handler(commands=["cekstack"])
def cmd_cekstack(msg):
    if msg.chat.type == "private" and not is_user_subscribed(msg.from_user.id):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    user_state[msg.from_user.id] = {"step": "wait_stack_text"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.reply_to(
        msg,
        "🩺 *Cek Konflik Stack Modul Root (GRATIS)*\n\n"
        "Kirim daftar root manager & modul yang Anda pakai (boleh dipisah koma atau baris baru).\n"
        "Contoh:\n`KernelSU-Next, ZygiskNext, NeoZygisk, LSPosed, SmaliPatcher`",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data == "tool:cekstack")
def cb_cekstack(c):
    user_state[c.from_user.id] = {"step": "wait_stack_text"}
    bot.answer_callback_query(c.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        "🩺 *Cek Konflik Stack Modul Root (GRATIS)*\n\n"
        "Kirim daftar root manager & modul yang Anda pakai (boleh dipisah koma atau baris baru).\n"
        "Contoh:\n`KernelSU-Next, ZygiskNext, NeoZygisk, LSPosed, SmaliPatcher`",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.message_handler(commands=["cekboot"])
def cmd_cekboot(msg):
    user_state[msg.from_user.id] = {"step": "wait_boot_scan"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.reply_to(
        msg,
        "Kirim file *`boot.img`* (hingga 2 GB) atau file *AnyKernel3 `.zip`* langsung ke chat ini, atau kirim link download.",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data == "tool:cekboot")
def cb_cekboot(c):
    user_state[c.from_user.id] = {"step": "wait_boot_scan"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("🩺 Cek Konflik Modul Root (Gratis)", callback_data="tool:cekstack"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        "Kirim file *`boot.img`* (hingga 2 GB) atau file *AnyKernel3 `.zip`* langsung ke chat ini, atau kirim link download.",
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
    if msg.chat.type == "private" and not is_user_subscribed(uid):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    st = user_state.get(uid)
    doc = msg.document
    fname = (doc.file_name or "").lower()
    if st and st.get("step") == "wait_smali_jar":
        if not fname.endswith((".jar", ".vdex", ".zip")):
            return bot.reply_to(msg, "File harus berekstensi `.jar`, `.vdex`, atau `.zip` (berisi `services.vdex` + `services.jar`).", parse_mode="Markdown")
        fsize = doc.file_size or 0
        if fsize < 1_000_000:
            return bot.reply_to(
                msg,
                f"❌ Ukuran `{doc.file_name}` hanya `{fsize/1024:.1f} KB` (< 1 MB).\n"
                "Jika ROM Anda masih odex, kirim file `services.vdex` (dari `/system/framework/oat/arm64/services.vdex`) atau `.zip` berisi `services.jar` + `services.vdex` agar bot bisa *Auto-Deodex*.\n"
                "_Tidak ada biaya yang dipotong._",
                parse_mode="Markdown",
            )
        needs_deodex = fname.endswith((".vdex", ".zip"))
        smali_price = PRICE_SMALI_DEODEX if needs_deodex else PRICE_SMALI
        if fsize <= 19 * 1024 * 1024:
            user_state[uid] = {
                "step": "smali_pick_api",
                "jar_source": f"tg_file_id:{doc.file_id}",
                "size_mb": fsize / 1024 / 1024,
                "needs_deodex": needs_deodex,
                "smali_price": smali_price,
            }
            return ask_smali_api(msg.chat.id, fsize / 1024 / 1024)
        wait_m = bot.reply_to(msg, "File > 19 MB terdeteksi, menyiapkan transfer internal Telegram ke GitHub Actions...")
        try:
            jar_src = bridge_large_jar_via_telegram(msg.chat.id, msg.message_id, doc.file_name or "services.jar")
        except Exception as e:
            return bot.edit_message_text(
                f"Gagal meneruskan file besar otomatis: `{e}`\n\nSilakan upload `services.jar` ke Google Drive (publik), lalu kirim link-nya ke sini.",
                wait_m.chat.id,
                wait_m.message_id,
                parse_mode="Markdown",
            )
        user_state[uid] = {
            "step": "smali_pick_api",
            "jar_source": jar_src,
            "size_mb": fsize / 1024 / 1024,
            "needs_deodex": needs_deodex,
            "smali_price": smali_price,
        }
        return ask_smali_api(wait_m.chat.id, fsize / 1024 / 1024, wait_m.message_id)

    if fname.endswith((".tar", ".tar.md5")):
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("🗜️ Siap Kirim File .lz4", callback_data="tool:extractlz4"))
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
        return bot.reply_to(
            msg,
            f"📦 *Terdeteksi Arsip Firmware Samsung (`{doc.file_name}`)*\n\n"
            "File `.tar` / `.tar.md5` (seperti `AP_...` atau `BL_...`) masih membungkus file `.lz4` di dalamnya sehingga tidak bisa langsung diproses oleh `/lz4`.\n\n"
            "🔧 *Cara Cepat (30 detik):*\n"
            "1. Buka file `.tar` / `.tar.md5` pakai *ZArchiver* (HP) atau *7-Zip* (PC).\n"
            "2. Ekstrak partisi `.lz4` yang dibutuhkan (misal `boot.img.lz4`, `init_boot.img.lz4`, `vbmeta.img.lz4`).\n"
            "3. Kirim *1 atau beberapa file `.lz4`* tersebut langsung ke chat ini — bot otomatis extract berurutan + cek `boot.img`!",
            parse_mode="Markdown",
            reply_markup=kb,
        )

    if fname.endswith(".lz4") or (st and st.get("step") == "wait_lz4_file"):
        if not fname.endswith(".lz4"):
            return bot.reply_to(
                msg,
                "File harus berekstensi `.lz4` (contoh: `boot.img.lz4`, `init_boot.img.lz4`, `vbmeta.img.lz4`).\n"
                "Jika masih berbentuk `.tar` / `.tar.md5`, ekstrak dulu pakai ZArchiver / 7-Zip untuk mengambil file `.lz4`-nya.",
                parse_mode="Markdown",
            )
        if doc.file_size and doc.file_size > 65 * 1024 * 1024:
            return bot.reply_to(msg, "File `.lz4` terlalu besar (> 65 MB).", parse_mode="Markdown")
        wait_m = bot.reply_to(msg, f"⏳ Masuk antrean extract `{doc.file_name}` → `.img`...", parse_mode="Markdown")

        def _process_lz4_one():
            tmp_dir = tempfile.mkdtemp(prefix="lz4_")
            orig_name = doc.file_name or "file.img.lz4"
            in_p = os.path.join(tmp_dir, orig_name)
            out_name = orig_name[:-4] if orig_name.lower().endswith(".lz4") else orig_name
            if not out_name.lower().endswith(".img"):
                out_name += ".img"
            out_p = os.path.join(tmp_dir, out_name)
            try:
                with lz4_lock:
                    try:
                        bot.edit_message_text(f"🗜️ Meng-extract `{orig_name}` menjadi `.img`...", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
                    except Exception:
                        pass
                    if doc.file_size and doc.file_size > 19 * 1024 * 1024:
                        raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=70 * 1024 * 1024)
                    else:
                        fi = bot.get_file(doc.file_id)
                        raw = bot.download_file(fi.file_path)
                    with open(in_p, "wb") as f:
                        f.write(raw)
                    del raw
                    decompress_lz4_frame_file(in_p, out_p)
                    try:
                        os.remove(in_p)
                    except OSError:
                        pass
                    fsize = os.path.getsize(out_p)
                    cap = f"✅ Extract `{orig_name}` selesai!\nFile: `{out_name}` ({fsize/1024/1024:.2f} MB)"
                    if fsize > 49 * 1024 * 1024:
                        send_large_via_telethon(msg.chat.id, out_p, cap)
                    else:
                        with open(out_p, "rb") as f:
                            bot.send_document(msg.chat.id, f, caption=cap, parse_mode="Markdown", visible_file_name=out_name)
                    with open(out_p, "rb") as f:
                        head24 = f.read(25165824)
                kind, res, label_txt = classify_extracted_img(out_name, head24)
                del head24
                prev_st = user_state.get(uid) or {}
                cnt = int(prev_st.get("lz4_count", 0)) + 1
                new_st = {"step": "wait_lz4_file", "lz4_count": cnt}
                if prev_st.get("scanned_banner"):
                    new_st["scanned_banner"] = prev_st["scanned_banner"]
                kb = InlineKeyboardMarkup()
                if kind == "boot_kernel" and res and res.get("ok"):
                    new_st["scanned_banner"] = res["banner"][:150]
                    if res["ver_tuple"] < (5, 10):
                        kb.add(InlineKeyboardButton("🚀 Lanjut Order Recompile (Pakai Info Ini)", callback_data="fromscan:order"))
                    elif res["ver_tuple"] >= (5, 10):
                        kb.add(InlineKeyboardButton("🔥 Order FinaSU Built-in (GKI 5.10–6.12)", callback_data="tool:gkifinasu"))
                    kb.add(InlineKeyboardButton("✅ Selesai Sesi /lz4 (Menu Utama)", callback_data="back:menu"))
                    user_state[uid] = new_st
                    bot.edit_message_text(
                        format_scan_report(res) + "\n\n_Masih ada file `.lz4` lain? Langsung kirim saja ke chat ini._",
                        wait_m.chat.id,
                        wait_m.message_id,
                        parse_mode="Markdown",
                        reply_markup=kb,
                    )
                else:
                    user_state[uid] = new_st
                    kb.add(InlineKeyboardButton("✅ Selesai Sesi /lz4 (Menu Utama)", callback_data="back:menu"))
                    bot.edit_message_text(
                        f"✅ Berhasil extract `{out_name}` (`{fsize/1024/1024:.2f} MB`)!\n"
                        f"{label_txt}\n\n"
                        "_Masih ada file `.lz4` lain (batch)? Langsung kirim saja ke chat ini._",
                        wait_m.chat.id,
                        wait_m.message_id,
                        parse_mode="Markdown",
                        reply_markup=kb,
                    )
            except Exception as e:
                bot.edit_message_text(f"Gagal extract `{orig_name}`: `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

        threading.Thread(target=_process_lz4_one, daemon=True).start()
        return

    if not (st and st.get("step") == "wait_boot_scan") and not fname.endswith((".img", ".win", ".zip")):
        return
    is_zip = fname.endswith(".zip")
    if is_zip and doc.file_size and doc.file_size > 65 * 1024 * 1024:
        return bot.reply_to(msg, "File `.zip` terlalu besar untuk AnyKernel3 (> 65 MB). Jika ini file ROM penuh, gunakan menu *📦 Extract Partisi ROM*.", parse_mode="Markdown")
    wait_m = bot.reply_to(msg, "Memeriksa `AnyKernel3 .zip`..." if is_zip else "Memeriksa `boot.img`...", parse_mode="Markdown")
    try:
        if doc.file_size and doc.file_size > 19 * 1024 * 1024:
            max_b = 65 * 1024 * 1024 if is_zip else 25165824
            raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=max_b)
        else:
            fi = bot.get_file(doc.file_id)
            raw = bot.download_file(fi.file_path)
        res = inspect_anykernel_zip_bytes(raw) if is_zip else inspect_boot_bytes(raw)
    except Exception as e:
        res = {"ok": False, "error": str(e)}
    kb = InlineKeyboardMarkup()
    if res["ok"]:
        user_state[uid] = {
            "step": "scanned",
            "scanned_banner": res["banner"][:150],
            "scanned_codename": res.get("ak3_codename", ""),
        }
        if res["ver_tuple"] < (5, 10):
            kb.add(InlineKeyboardButton("🚀 Lanjut Order Recompile (Pakai Info Ini)", callback_data="fromscan:order"))
        elif res["ver_tuple"] >= (5, 10):
            kb.add(InlineKeyboardButton("🔥 Order FinaSU Built-in (GKI 5.10–6.12)", callback_data="tool:gkifinasu"))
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
    if mode not in ("folkpatch", "ksun", "finasu"):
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
    is_sam = is_samsung_state(st)
    if choice == "aurora":
        st["brand"] = "AuroraX"
        st["base_amount"] = PRICE_SAMSUNG_AURORA if is_sam else PRICE_AURORA
        st["step"] = "pick_prio"
        ask_priority(c.message.chat.id, st, c.message.message_id)
    elif choice == "custom":
        st["base_amount"] = PRICE_SAMSUNG_CUSTOM if is_sam else PRICE_CUSTOM_BRAND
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


@bot.callback_query_handler(func=lambda c: c.data.startswith("prio:"))
def pick_prio_cb(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "pick_prio":
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    prio = int(c.data.split(":")[1])
    st["priority"] = 1 if prio == 1 else 0
    st["amount"] = with_unique_code(st["base_amount"] + (PRICE_PRIORITY if st["priority"] else 0))
    bot.answer_callback_query(c.id, "Memproses order...")
    create_order_and_proceed(uid, c.message.chat.id, st, c.from_user.username or "")


@bot.message_handler(content_types=["text"])
def handle_text(msg):
    if msg.text.startswith("/"):
        return
    uid = msg.from_user.id
    txt = msg.text.strip()
    if msg.chat.type == "private" and not is_user_subscribed(uid):
        ftext, fkb = build_fsub_prompt()
        return bot.send_message(msg.chat.id, ftext, parse_mode="Markdown", reply_markup=fkb)
    if msg.chat.type == "private":
        if txt in ("⚡ Buka Menu Utama", "Buka Menu", "Menu", "menu"):
            user_state.pop(uid, None)
            ensure_wallet(uid)
            text, kb = build_main_menu(0)
            return bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)
        if txt == "👤 Profil & Referral":
            user_state.pop(uid, None)
            text, kb = build_profile_view(msg.from_user)
            return bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)
        if txt == "🔍 Cek boot.img":
            user_state[uid] = {"step": "wait_boot_scan"}
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
            return bot.send_message(
                msg.chat.id,
                "Kirim file *`boot.img`* (hingga 2 GB) atau file *AnyKernel3 `.zip`* langsung ke chat ini, atau kirim link download.",
                parse_mode="Markdown",
                reply_markup=kb,
            )
    st = user_state.get(uid)
    if not st:
        if msg.chat.type == "private":
            ensure_wallet(uid)
            text, kb = build_main_menu(0)
            return bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)
        return
    step = st.get("step")

    if step == "admin_edit_build" and uid == ADMIN_ID:
        oid = st["order_id"]
        allowed_cols = {"repo", "branch", "defconfig", "image", "mode", "brand"}
        updates = {}
        for tok in txt.split():
            if "=" in tok:
                k, v = tok.split("=", 1)
                k = k.strip().lower()
                v = v.strip()
                if k in allowed_cols and v:
                    updates[k] = v
        if not updates:
            return bot.reply_to(
                msg,
                "Format tidak terbaca. Contoh: `defconfig=m21_defconfig image=Image.gz` (atau ketik `/start` untuk batal).",
                parse_mode="Markdown",
            )
        set_clause = ", ".join(f"{k}=?" for k in updates)
        db.execute(f"UPDATE orders_v3 SET {set_clause} WHERE order_id=?", (*updates.values(), oid))
        db.commit()
        user_state.pop(uid, None)
        changed = ", ".join(f"`{k}={v}`" for k, v in updates.items())
        ok, info = _requeue_build_order(oid, msg.chat.id, note=f"\n• Update: {changed}")
        if not ok:
            bot.reply_to(msg, f"Parameter tersimpan, tapi {info}")
        return

    if step == "wait_gki_brand":
        if not SAFE_BRAND.match(txt):
            return bot.reply_to(msg, "Nama brand tidak valid. Gunakan 2-24 karakter (huruf/angka/`-`/`_`/`.`), tanpa spasi.")
        oid = f"BR{int(time.time()) % 100000}"
        amt = with_unique_code(PRICE_GKI_BRAND)
        db.execute("INSERT INTO brand_orders VALUES (?,?,?,?,?,?)", (oid, uid, msg.chat.id, txt, amt, "waiting_payment"))
        db.commit()
        uname = msg.from_user.username or ""
        if is_free_tester(uname):
            user_state.pop(uid, None)
            deliver_gki_brand_module(oid)
            return
        user_state[uid] = {"step": "wait_brand_proof", "order_id": oid}
        bal = get_balance(uid)
        kb = InlineKeyboardMarkup()
        if bal >= amt:
            kb.add(InlineKeyboardButton(f"💳 Bayar Instan Pakai Saldo (Rp{bal:,})", callback_data=f"paybal:brand:{oid}"))
        with open(QRIS_PATH, "rb") as q:
            return bot.send_photo(
                msg.chat.id,
                q,
                caption=(
                    f"Order Modul Brand GKI *#{oid}*\nBrand: *{txt}*\n"
                    f"Total Bayar (termasuk kode unik): *Rp{amt:,}* (Saldo: `Rp{bal:,}`)\n\n"
                    "⚠️ Transfer *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Pakai Saldo*)."
                ),
                parse_mode="Markdown",
                reply_markup=kb if bal >= amt else None,
            )

    if step == "wait_stack_text":
        user_state.pop(uid, None)
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("🩺 Cek Stack Lagi", callback_data="tool:cekstack"))
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
        return bot.reply_to(msg, analyze_root_stack(txt), parse_mode="Markdown", reply_markup=kb)

    if step == "wait_gkifinasu_custom_brand":
        if not SAFE_BRAND.match(txt):
            return bot.reply_to(msg, "Nama brand tidak valid. Gunakan 2-24 karakter (huruf/angka/`-`/`_`/`.`), tanpa spasi.")
        return finalize_gki_finasu_order(uid, msg.chat.id, st["gki_branch"], txt, PRICE_CUSTOM_BRAND, msg.from_user.username or "")

    if step == "wait_smali_jar":
        url = txt
        gm = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?.*id=)([A-Za-z0-9_-]{15,})", url)
        if gm:
            url = f"https://drive.usercontent.google.com/download?id={gm.group(1)}&export=download&confirm=t"
        tm = re.match(r"https?://tmpfiles\.org/(\d+/.+)", url)
        if tm:
            url = f"https://tmpfiles.org/dl/{tm.group(1)}"
        if not is_safe_public_url(url):
            return bot.reply_to(msg, "Kirim file `services.jar` langsung ke chat ini atau link HTTP/HTTPS publik yang valid.", parse_mode="Markdown")
        size_mb = 0.0
        try:
            hr, url = safe_http_request("HEAD", url, timeout=8)
            cl = int(hr.headers.get("Content-Length", "0") or "0")
            ctype = (hr.headers.get("Content-Type") or "").lower()
            if cl > 0 and "text/html" not in ctype:
                if cl < 1_000_000:
                    return bot.reply_to(
                        msg,
                        f"❌ Ukuran file di link hanya `{cl/1024:.1f} KB` (< 1 MB / masih odex/stripped).\n_Tidak ada biaya yang dipotong._",
                        parse_mode="Markdown",
                    )
                size_mb = cl / 1024 / 1024
        except Exception:
            pass
        needs_deodex = ".vdex" in url.lower() or ".zip" in url.lower()
        smali_price = PRICE_SMALI_DEODEX if needs_deodex else PRICE_SMALI
        user_state[uid] = {
            "step": "smali_pick_api",
            "jar_source": url,
            "size_mb": size_mb,
            "needs_deodex": needs_deodex,
            "smali_price": smali_price,
        }
        return ask_smali_api(msg.chat.id, size_mb)

    if step == "wait_extract_url":
        if not is_safe_public_url(txt):
            return bot.reply_to(msg, "Link tidak valid. Kirim direct link HTTP/HTTPS file ROM `.zip`.", parse_mode="Markdown")
        wanted_parts = [p.strip() for p in st["part_name"].split(",") if p.strip()]
        chk_m = bot.reply_to(msg, "🔍 Memvalidasi link ROM `.zip` & mengecek ketersediaan partisi...", parse_mode="Markdown")
        pf = preflight_check_rom_zip(txt, wanted_parts)
        if not pf.get("ok"):
            bot.edit_message_text(
                f"❌ *Validasi Link Gagal:*\n{pf.get('error')}\n\n"
                "Pastikan mengirim *direct link Recovery/OTA ROM `.zip`* (bukan halaman web, `.tgz`, atau `.tar.md5`).",
                chk_m.chat.id,
                chk_m.message_id,
                parse_mode="Markdown",
            )
            return
        preflight_note = ""
        if pf.get("checked"):
            valid_parts = pf.get("valid_parts") or []
            missing_parts = pf.get("missing_parts") or []
            if not valid_parts:
                avail = ", ".join(f"`{p}`" for p in (pf.get("available_sample") or [])) or "_(tidak terdeteksi)_"
                bot.edit_message_text(
                    f"❌ *Partisi Tidak Ditemukan di ROM Ini!*\n\n"
                    f"• Diminta: `{', '.join(wanted_parts)}`\n"
                    f"• Tersedia di ROM: {avail}\n\n"
                    "Silakan pilih ulang partisi yang tersedia di menu `/extract` agar tidak gagal saat diproses.",
                    chk_m.chat.id,
                    chk_m.message_id,
                    parse_mode="Markdown",
                )
                return
            wanted_parts = valid_parts
            if missing_parts:
                preflight_note = (
                    f"\n⚠️ *Validasi Awal:* `{', '.join(missing_parts)}` tidak ada di ROM ini & otomatis dikeluarkan. "
                    f"Tarif disesuaikan untuk `{len(wanted_parts)}` partisi.\n"
                )
            bot.edit_message_text(
                f"✅ Validasi ROM lolos! Partisi ditemukan: `{', '.join(wanted_parts)}`.",
                chk_m.chat.id,
                chk_m.message_id,
                parse_mode="Markdown",
            )
        else:
            bot.edit_message_text("✅ Link diterima, menyiapkan order...", chk_m.chat.id, chk_m.message_id)

        part_name = ",".join(wanted_parts)
        base_ex = calc_extract_price(len(wanted_parts))
        oid = f"EX{int(time.time()) % 100000}"
        amt = with_unique_code(base_ex)
        db.execute(
            "INSERT INTO extract_orders VALUES (?,?,?,?,?,?,?)",
            (oid, uid, msg.chat.id, part_name, txt, amt, "waiting_payment"),
        )
        db.commit()
        uname = msg.from_user.username or ""
        if is_free_tester(uname):
            user_state.pop(uid, None)
            db.execute("UPDATE extract_orders SET status='extracting' WHERE order_id=?", (oid,))
            db.commit()
            bot.reply_to(msg, f"Mode Uji Coba (Gratis) aktif untuk `@{uname}`! Memulai extract `{part_name}`...{preflight_note}", parse_mode="Markdown")
            threading.Thread(target=run_fcetool_job, args=(oid,), daemon=True).start()
            return
        user_state[uid] = {"step": "wait_extract_proof", "order_id": oid}
        bal = get_balance(uid)
        kb = InlineKeyboardMarkup()
        if bal >= amt:
            kb.add(InlineKeyboardButton(f"💳 Bayar Instan Pakai Saldo (Rp{bal:,})", callback_data=f"paybal:extract:{oid}"))
        with open(QRIS_PATH, "rb") as q:
            return bot.send_photo(
                msg.chat.id,
                q,
                caption=(
                    f"Order Extract *#{oid}*\n"
                    f"Partisi: *`{part_name}`*{' (1 Paket .zip)' if len(wanted_parts) > 1 else ''}\n"
                    f"Total Bayar (termasuk kode unik): *Rp{amt:,}* (Saldo: `Rp{bal:,}`)"
                    f"{preflight_note}\n"
                    "⚠️ Transfer *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Pakai Saldo*)."
                ),
                parse_mode="Markdown",
                reply_markup=kb if bal >= amt else None,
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
            r, _ = safe_http_request("GET", url, headers={"Range": "bytes=0-25165823"}, stream=True, timeout=20)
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
            elif res["ver_tuple"] > (5, 10):
                kb.add(InlineKeyboardButton("🔥 Order FinaSU Built-in (GKI > 5.10)", callback_data="tool:gkifinasu"))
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
        st["step"] = "pick_prio"
        return ask_priority(msg.chat.id, st)


@bot.message_handler(content_types=["photo"])
def recv_proof(msg):
    uid = msg.from_user.id
    st = user_state.get(uid)
    if not st:
        return
    if st.get("step") == "wait_topup_proof":
        tid = st["topup_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT amount FROM topups WHERE topup_id=?", (tid,)).fetchone()
        if not row:
            return
        db.execute("UPDATE topups SET status='waiting_verify' WHERE topup_id=?", (tid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve Top-Up", callback_data=f"tpadm:ok:{tid}"),
            InlineKeyboardButton("Tolak", callback_data=f"tpadm:no:{tid}"),
        )
        bot.send_photo(ADMIN_ID, msg.photo[-1].file_id, caption=f"Bukti Top-Up #{tid}\nUser: {uid}\nNominal: Rp{row[0]:,}", reply_markup=kb)
        return bot.reply_to(msg, f"Bukti Top-Up #{tid} diterima. Menunggu verifikasi admin.")
    if st.get("step") == "wait_brand_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT brand, amount FROM brand_orders WHERE order_id=?", (oid,)).fetchone()
        if not row:
            return
        db.execute("UPDATE brand_orders SET status='waiting_verify' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve & Kirim ZIP", callback_data=f"bradm:ok:{oid}"),
            InlineKeyboardButton("Tolak", callback_data=f"bradm:no:{oid}"),
        )
        bot.send_photo(ADMIN_ID, msg.photo[-1].file_id, caption=f"Bukti Bayar Modul Brand #{oid}\nUser: {uid}\nBrand: {row[0]}\nTotal: Rp{row[1]:,}", reply_markup=kb)
        return bot.reply_to(msg, f"Bukti transfer Order Modul Brand #{oid} diterima. Menunggu verifikasi admin.")
    if st.get("step") == "wait_gkifinasu_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT gki_branch, brand, amount FROM gki_finasu_orders WHERE order_id=?", (oid,)).fetchone()
        if not row:
            return
        db.execute("UPDATE gki_finasu_orders SET status='waiting_verify' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve & Build", callback_data=f"gkiadm:ok:{oid}"),
            InlineKeyboardButton("Tolak", callback_data=f"gkiadm:no:{oid}"),
        )
        bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=f"Bukti Bayar GKI FinaSU #{oid}\nUser: {uid}\nBranch: {row[0]}\nBrand: {row[1]}\nTotal: Rp{row[2]:,}",
            reply_markup=kb,
        )
        return bot.reply_to(msg, f"Bukti transfer Order GKI FinaSU #{oid} diterima. Menunggu verifikasi admin.")
    if st.get("step") == "wait_smali_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT api, patches, amount FROM smali_orders WHERE order_id=?", (oid,)).fetchone()
        if not row:
            return
        db.execute("UPDATE smali_orders SET status='waiting_verify' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve & Patch", callback_data=f"smadm:ok:{oid}"),
            InlineKeyboardButton("Tolak", callback_data=f"smadm:no:{oid}"),
        )
        bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=f"Bukti Bayar Smali Patcher #{oid}\nUser: {uid}\nAPI: {row[0]}\nPatch: {row[1]}\nTotal: Rp{row[2]:,}",
            reply_markup=kb,
        )
        return bot.reply_to(msg, f"Bukti transfer Order Smali Patcher #{oid} diterima. Menunggu verifikasi admin.")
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
        "SELECT user_id, chat_id, repo, branch, defconfig, image, mode, brand, amount, status FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[9] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")

    uid, chat_id, repo, branch, defconfig, image, mode, brand, amt, _ = row
    if act == "no":
        db.execute("UPDATE orders_v3 SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order #{oid} ditolak admin. Silakan hubungi admin jika ada kekeliruan.")
        return bot.edit_message_caption(f"Order #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)

    reward_referrer(uid, amt)
    _, state = enqueue_build(oid)
    if state == "quota_hold":
        bot.send_message(
            chat_id,
            f"Pembayaran Order *#{oid}* diverifikasi! Order menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order #{oid} APPROVED (QUOTA HOLD).", c.message.chat.id, c.message.message_id)
    elif state.startswith("queued:"):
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
    register_bot_commands()
    threading.Thread(target=queue_worker, daemon=True).start()
    bot.infinity_polling(skip_pending=True)
