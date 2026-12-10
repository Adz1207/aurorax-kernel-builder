import os
import re

# Base directory points to the root folder containing bot.py
BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))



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
STARS_IDR_RATE = int(os.environ.get("STARS_IDR_RATE", "200"))


def idr_to_stars(amount_idr: int) -> int:
    """Konversi tarif IDR (tanpa kode unik 3 digit) ke jumlah Telegram Stars (XTR)."""
    base = (amount_idr // 1000) * 1000 if amount_idr >= 1000 else amount_idr
    rate = max(50, STARS_IDR_RATE)
    return max(1, (base + rate - 1) // rate)
REFERRAL_PCT = 10
EST_MIN_BUILD = 15
EST_MIN_SMALI = 2
EST_MIN_GKI = 18
DEFAULT_MONTHLY_LIMIT_MIN = 1900
DEFAULT_DAILY_LIMIT_MIN = 0
GKI_SU_VARIANTS = [
    ("finasu", "🔥 FinaSU Built-in"),
    ("bakasu", "🐾 BakaSU Built-in (ex-ReSukiSU)"),
    ("kowsu", "⚡ KowSU Built-in"),
]
GKI_SU_LABELS = {"finasu": "FinaSU", "bakasu": "BakaSU", "kowsu": "KowSU"}
TRUSTED_OWNERS = {
    "LineageOS", "xiaomi-sdm678", "xiaomi-begonia-dev", "silont-project",
    "FlopKernel-Series", "clarencelol", "mayuresh2543", "rsuntk", "realahnet",
    "salvogiangri", "DaunScape", "alvandot", "dereference23", "chaldeaprjkt",
    "A04-Trees-and-ROMs", "realme-mt6785-devs", "PixelExperience-Devices",
    "ArrowOS-Devices", "crdroidandroid",
}
ROM_TYPES = [
    ("aosp", "AOSP / LineageOS / crDroid", ("aosp", "lineage", "los", "pixel", "crdroid", "caf", "14", "15", "16", "17", "main", "master")),
    ("miui", "MIUI / HyperOS", ("miui", "hyperos", "stock", "oss", "china", "global")),
    ("coloros", "ColorOS / OxygenOS / RealmeUI", ("coloros", "oos", "oxygen", "realme", "rui", "stock")),
    ("oneui", "Samsung One UI", ("oneui", "stock", "sep", "samsung", "osrc")),
    ("other", "Lainnya / Universal", ("main", "master", "aosp", "lineage", "stock", "4.19", "4.14", "5.4")),
]
ROM_TYPE_MAP = {k: (lbl, kws) for k, lbl, kws in ROM_TYPES}


def infer_rom_family(label: str, repo: str, branch: str) -> str:
    s = f"{label} {repo} {branch}".lower()
    if "[oneui]" in s or "oneui" in s or "stock/" in s or "sep-17" in s:
        return "oneui"
    if "miui" in s or "hyperos" in s:
        return "miui"
    if "coloros" in s or "oxygen" in s or "realmeui" in s:
        return "coloros"
    return "aosp"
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
    ("joyeuse", "Redmi Note 9 Pro ( joyeuse )", "clarencelol/kernel_xiaomi_sm6250", "kinesis-v29", "vendor/xiaomi/miatoll_defconfig", "Image.gz"),
    ("miatoll", "Redmi Note 9S/9 Pro/M2 Pro ( miatoll )", "clarencelol/kernel_xiaomi_sm6250", "kinesis-v29", "vendor/xiaomi/miatoll_defconfig", "Image.gz"),
    ("moonstone", "POCO X5 5G ( moonstone )", "mayuresh2543/kernel_xiaomi_stone", "17", "stone_defconfig", "Image"),
    ("mojito", "Redmi Note 10 ( mojito )", "xiaomi-sdm678/android_kernel_xiaomi_mojito", "15", "mojito_defconfig", "Image.gz-dtb"),
    ("begonia", "Redmi Note 8 Pro ( begonia )", "xiaomi-begonia-dev/android_kernel_xiaomi_mt6785", "fifteen", "begonia_user_defconfig", "Image.gz-dtb"),
    ("rosemary", "Redmi Note 10S ( rosemary )", "silont-project/kernel_xiaomi_rosemary", "saponaria-r3", "rosemary_defconfig", "Image.gz-dtb"),
    ("veux", "POCO X4 Pro / RN11 Pro 5G ( veux )", "dereference23/kernel_xiaomi_sm6375", "main", "veux_defconfig", "Image"),
    ("a045f", "Samsung Galaxy A04 [OneUI] ( a045f )", "A04-Trees-and-ROMs/android_kernel_samsung_a04", "lineage-22.2", "a04_defconfig", "Image.gz"),
    ("a12s", "Samsung Galaxy A12 Nacho [OneUI] ( a12s )", "rsuntk/android_kernel_samsung_a12s", "C", "exynos850-a12snsxx_defconfig", "Image"),
    ("m12", "Samsung Galaxy M12 [OneUI] ( m12 )", "rsuntk/android_kernel_samsung_a12s", "C", "exynos850-m12nsxx_defconfig", "Image"),
    ("a32", "Samsung Galaxy A32 4G [OneUI] ( a32 )", "realahnet/android_kernel_samsung_a32", "stock/A325FXXSADXG1", "a32_defconfig", "Image.gz"),
    ("m21", "Samsung Galaxy M21 [AOSP/LOS] ( m21 )", "DaunScape/android_kernel_samsung_a51", "lineage-22.1", "exynos9611-m21_defconfig", "Image"),
    ("m31", "Samsung Galaxy M31 [AOSP/LOS] ( m31 )", "DaunScape/android_kernel_samsung_a51", "lineage-22.1", "exynos9611-m31_defconfig", "Image"),
    ("m31s", "Samsung Galaxy M31s [AOSP/LOS] ( m31s )", "DaunScape/android_kernel_samsung_a51", "lineage-22.1", "exynos9611-m31s_defconfig", "Image"),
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


