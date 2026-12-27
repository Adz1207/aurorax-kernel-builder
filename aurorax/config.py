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
DIGIFLAZZ_USERNAME = os.environ.get("DIGIFLAZZ_USERNAME", "").strip()
DIGIFLAZZ_API_KEY = os.environ.get("DIGIFLAZZ_API_KEY", "").strip()
LICENSE_API_BASE_URL = os.environ.get("AURORAX_LICENSE_API_URL", "https://api.getauroramodule.my.id").strip().rstrip("/")
LICENSE_API_SECRET = os.environ.get("AURORAX_LICENSE_API_SECRET", "").strip()
DIGIFLAZZ_TESTING = os.environ.get("DIGIFLAZZ_TESTING", "0").strip().lower() in ("1", "true", "yes")
DIGIFLAZZ_MARKUP_BASIC = int(os.environ.get("DIGIFLAZZ_MARKUP_BASIC", "1000") or "1000")
DIGIFLAZZ_MARKUP_GAME = int(os.environ.get("DIGIFLAZZ_MARKUP_GAME", "2000") or "2000")
DIGIFLAZZ_CATEGORIES = [
    ("game", "🎮 Top-Up Game", ("games",), DIGIFLAZZ_MARKUP_GAME),
    ("pulsa", "📱 Pulsa & Paket Data", ("pulsa", "data", "masa aktif", "paket sms & telpon"), DIGIFLAZZ_MARKUP_BASIC),
    ("pln", "⚡ Token Listrik PLN", ("pln",), DIGIFLAZZ_MARKUP_BASIC),
    ("ewallet", "💳 Top-Up E-Wallet", ("e-money",), DIGIFLAZZ_MARKUP_BASIC),
    ("voucher", "🎟️ Voucher Digital", ("voucher", "streaming", "aktivasi voucher"), DIGIFLAZZ_MARKUP_GAME),
]
DIGIFLAZZ_CAT_MAP = {k: (lbl, raw_cats, mk) for k, lbl, raw_cats, mk in DIGIFLAZZ_CATEGORIES}

PRICE_AURORA = 15000
PRICE_CUSTOM_BRAND = 25000
PRICE_SAMSUNG_AURORA = 25000
PRICE_SAMSUNG_CUSTOM = 35000
PRICE_EXTRACT = 5000
PRICE_EXTRACT_BUNDLE_ADD = 2000
PRICE_GKI_BRAND = 5000
PRICE_CLEAN_BOOT = 5000
PRICE_SMALI = 15000
PRICE_SMALI_DEODEX = 20000
PRICE_PRIORITY = 10000
PRICE_ODIN_TAR = 3000
WALLET_DISCOUNT = 2000
COIN_IDR_RATE = 10000
PRICE_VOUCHER_USER = 85000
PRICE_VOUCHER_ADMIN_RETAIL = 70000
PRICE_VOUCHER_ADMIN_BULK = 65000
PRICE_VOUCHER_ADMIN_25 = 1500000
STARS_IDR_RATE = int(os.environ.get("STARS_IDR_RATE", "200"))


def idr_to_coin(amount_idr: int, strip_unique: bool = False) -> float:
    """Konversi nominal IDR ke Coin (1 Coin = Rp10.000)."""
    base = (amount_idr // 1000) * 1000 if (strip_unique and amount_idr >= 1000) else amount_idr
    return base / COIN_IDR_RATE


def fmt_coin(amount_idr: int, strip_unique: bool = False) -> str:
    """Format nominal IDR menjadi tampilan Coin rapi tanpa trailing .0 (misal 1.5 Coin, 7 Coin, 0.2 Coin)."""
    val = idr_to_coin(amount_idr, strip_unique=strip_unique)
    s = f"{val:,.2f}".rstrip("0").rstrip(".")
    return f"{s} Coin"


def fmt_coin_idr(amount_idr: int, strip_unique: bool = False) -> str:
    """Format gabungan Coin + IDR (misal 1.5 Coin (Rp15,000))."""
    return f"{fmt_coin(amount_idr, strip_unique=strip_unique)} (Rp{amount_idr:,})"


def calc_voucher_price(qty: int, is_admin: bool) -> tuple[int, int, str]:
    """Hitung (harga_satuan, total_idr, label_tier) untuk Voucher Masa Aktif Aurora Module."""
    qty = max(1, int(qty))
    if not is_admin:
        return PRICE_VOUCHER_USER, qty * PRICE_VOUCHER_USER, "Ecer User"
    if qty == 25:
        return PRICE_VOUCHER_ADMIN_25 // 25, PRICE_VOUCHER_ADMIN_25, "Paket 25 Voucher (Admin)"
    if qty >= 5:
        if qty > 25:
            bundles, rem = divmod(qty, 25)
            total = bundles * PRICE_VOUCHER_ADMIN_25 + rem * PRICE_VOUCHER_ADMIN_BULK
            return total // qty, total, f"Paket Admin ({qty} Voucher)"
        return PRICE_VOUCHER_ADMIN_BULK, qty * PRICE_VOUCHER_ADMIN_BULK, "Paket 5-24 Voucher (Admin)"
    return PRICE_VOUCHER_ADMIN_RETAIL, qty * PRICE_VOUCHER_ADMIN_RETAIL, "Ecer Admin"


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
    ("aurorasu", "❄️ AuroraSU Built-in (Aurora Manager)"),
]
GKI_SU_LABELS = {"finasu": "FinaSU", "bakasu": "BakaSU", "kowsu": "KowSU", "aurorasu": "AuroraSU"}
TCP_CONG_ALGOS = [
    ("bbr", "🚀 BBR (⭐ Rekomendasi — 4G/5G & Gaming)", "CONFIG_TCP_CONG_BBR"),
    ("westwood", "📶 Westwood (Stabil di Sinyal Naik-Turun)", "CONFIG_TCP_CONG_WESTWOOD"),
    ("cubic", "🛡️ Cubic (Default Standar Linux/Android)", "CONFIG_TCP_CONG_CUBIC"),
    ("vegas", "🎯 Vegas (Fokus Latency Rendah)", "CONFIG_TCP_CONG_VEGAS"),
    ("htcp", "⚡ HTCP (High-Speed Wi-Fi / 5G)", "CONFIG_TCP_CONG_HTCP"),
    ("reno", "🧱 Reno (Klasik / Minimalis)", "CONFIG_TCP_CONG_RENO"),
]
TCP_CONG_MAP = {k: lbl for k, lbl, _ in TCP_CONG_ALGOS}
TCP_CONG_ALLOWED = {k for k, _, _ in TCP_CONG_ALGOS}
TRUSTED_OWNERS = {
    "LineageOS", "xiaomi-sdm678", "xiaomi-begonia-dev", "silont-project",
    "FlopKernel-Series", "clarencelol", "mayuresh2543", "rsuntk", "realahnet",
    "salvogiangri", "DaunScape", "alvandot", "dereference23", "chaldeaprjkt",
    "A04-Trees-and-ROMs", "realme-mt6785-devs", "PixelExperience-Devices",
    "ArrowOS-Devices", "crdroidandroid",
}
ROM_TYPES = [
    ("aosp", "AOSP / LineageOS / crDroid", ("aosp", "lineage", "los", "pixel", "crdroid", "caf", "main", "master")),
    ("miui", "MIUI / HyperOS", ("miui", "hyperos", "oss", "china", "global")),
    ("coloros", "ColorOS / OxygenOS / RealmeUI", ("coloros", "oos", "oxygen", "oxygenos", "realme", "realmeui", "rui")),
    ("oneui", "Samsung One UI", ("oneui", "sep", "samsung", "osrc")),
    ("other", "Lainnya / Universal", ("main", "master", "aosp", "lineage", "4.19", "4.14", "5.4")),
]
ROM_TYPE_MAP = {k: (lbl, kws) for k, lbl, kws in ROM_TYPES}
ROM_EXCLUSIVE_TOKENS = {
    "aosp": {"aosp", "lineage", "los", "pixel", "crdroid", "caf"},
    "miui": {"miui", "hyperos"},
    "coloros": {"coloros", "oos", "oxygen", "oxygenos", "realmeui", "rui"},
    "oneui": {"oneui", "sep", "osrc"},
}
ROM_GENERIC_TOKENS = {"main", "master", "oss", "china", "global", "stock", "4.19", "4.14", "5.4"}
AOSP_STANDALONE_VERSIONS = {"14", "15", "16", "17"}
KERNEL_VERSIONS = [
    ("4.14", "Kernel 4.14"),
    ("4.19", "Kernel 4.19"),
    ("5.4", "Kernel 5.4"),
    ("auto", "Tidak tahu / Auto"),
]
KERNEL_VERSION_MAP = dict(KERNEL_VERSIONS)

# Alias pencarian kernel berbasis platform / unified tree (urut dari paling spesifik)
DEVICE_ALIASES = {
    "joyeuse": ("miatoll", "sm6250", "atoll"),
    "curtana": ("miatoll", "sm6250", "atoll"),
    "excalibur": ("miatoll", "sm6250", "atoll"),
    "gram": ("miatoll", "sm6250", "atoll"),
    "miatoll": ("sm6250", "atoll", "joyeuse", "curtana"),
    "sweet": ("sweetin", "sm6150"),
    "sweetin": ("sweet", "sm6150"),
    "alioth": ("aliothin", "sm8250"),
    "munch": ("sm8250",),
    "apollo": ("sm8250",),
    "lmi": ("sm8250",),
    "chime": ("citrus", "lime", "juice", "sm6115", "bengal"),
    "citrus": ("chime", "juice", "sm6115", "bengal"),
    "lime": ("chime", "juice", "sm6115", "bengal"),
    "spes": ("spesn", "sm6225", "bengal"),
    "spesn": ("spes", "sm6225", "bengal"),
    "fog": ("rain", "wind", "sm6225", "bengal"),
    "ginkgo": ("willow", "trinket"),
    "willow": ("ginkgo", "trinket"),
    "lavender": ("sdm660", "southwest"),
    "veux": ("peux", "sm6375"),
    "peux": ("veux", "sm6375"),
    "moonstone": ("stone", "sunstone", "gemstone", "sm6375"),
    "sunstone": ("stone", "moonstone", "gemstone", "sm6375"),
    "stone": ("moonstone", "sunstone", "gemstone", "sm6375"),
    "mojito": ("sunny", "sdm678"),
    "sunny": ("mojito", "sdm678"),
    "surya": ("karna", "sm7150"),
    "karna": ("surya", "sm7150"),
    "vayu": ("bhima", "sm8150"),
    "bhima": ("vayu", "sm8150"),
    "begonia": ("mt6785",),
    "rosemary": ("secret", "maltose", "mt6785"),
    "dandelion": ("blossom", "dandelion_c3l2", "angelica", "angelican", "angelicain", "cattail", "mt6765"),
    "blossom": ("dandelion", "dandelion_c3l2", "angelica", "angelican", "angelicain", "cattail", "mt6765"),
    "a51": ("exynos9611", "a515f"),
    "f41": ("a51", "exynos9611", "f415f"),
    "m21": ("a51", "exynos9611", "m215f"),
    "m31": ("a51", "exynos9611", "m315f"),
    "m31s": ("a51", "exynos9611", "m317f"),
    "a515f": ("a51", "exynos9611"),
    "f415f": ("f41", "exynos9611"),
    "m215f": ("m21", "exynos9611"),
    "m315f": ("m31", "exynos9611"),
    "m317f": ("m31s", "exynos9611"),
    "a52q": ("sm7125",),
    "a72q": ("sm7125",),
    "a52sxq": ("sm7325",),
    "m52xq": ("sm7325",),
    "a73xq": ("sm7325",),
    "a12s": ("exynos850", "a12snsxx"),
    "m12": ("a12s", "exynos850", "m12nsxx"),
    "a13": ("exynos850", "a13nsxx"),
    "beyond0lte": ("exynos9820",),
    "beyond1lte": ("exynos9820",),
    "beyond2lte": ("exynos9820",),
    "d1": ("exynos9820",),
    "d2s": ("exynos9820",),
    "x00td": ("sdm660",),
    "rmx2001": ("mt6785", "rm6785"),
}

# Alias ro.product.device yang aman untuk AnyKernel3 do.devicecheck=1 (hanya codename device, bukan nama SoC)
DEVICE_CHECK_ALIASES = {
    "joyeuse": ("miatoll", "curtana", "excalibur", "gram"),
    "curtana": ("miatoll", "joyeuse", "excalibur", "gram"),
    "excalibur": ("miatoll", "joyeuse", "curtana", "gram"),
    "gram": ("miatoll", "joyeuse", "curtana", "excalibur"),
    "miatoll": ("joyeuse", "curtana", "excalibur", "gram"),
    "sweet": ("sweetin",),
    "sweetin": ("sweet",),
    "alioth": ("aliothin",),
    "chime": ("citrus", "lime", "juice"),
    "citrus": ("chime", "lime", "juice"),
    "lime": ("chime", "citrus", "juice"),
    "spes": ("spesn",),
    "spesn": ("spes",),
    "fog": ("rain", "wind"),
    "ginkgo": ("willow",),
    "willow": ("ginkgo",),
    "veux": ("peux",),
    "peux": ("veux",),
    "moonstone": ("sunstone", "gemstone", "stone"),
    "sunstone": ("moonstone", "gemstone", "stone"),
    "stone": ("moonstone", "sunstone", "gemstone"),
    "mojito": ("sunny",),
    "sunny": ("mojito",),
    "surya": ("karna",),
    "karna": ("surya",),
    "vayu": ("bhima",),
    "bhima": ("vayu",),
    "rosemary": ("secret", "maltose"),
}


def get_codename_aliases(codename: str) -> list:
    code = (codename or "").strip().lower()
    if not code:
        return []
    out = [code]
    for a in DEVICE_ALIASES.get(code, ()):
        al = a.lower()
        if al not in out:
            out.append(al)
    return out


def get_device_check_names(codename: str) -> list:
    code = (codename or "").strip().lower()
    if not code or code == "device":
        return []
    out = [code]
    for a in DEVICE_CHECK_ALIASES.get(code, ()):
        al = a.lower()
        if al not in out:
            out.append(al)
    return out[:5]


def tokenize_branch(branch: str) -> list:
    """Pecah nama branch menjadi token utuh (pertahankan versi bertitik seperti 4.14 / 4.19 / 5.4)."""
    return re.findall(r"\d+\.\d+|[a-z0-9]+", (branch or "").lower())


def branch_matches_rom(branch: str, rom_type: str, repo: str = "") -> int:
    """Cocokkan branch dengan keluarga ROM memakai token utuh. Return 0 jika tidak cocok, >0 untuk prioritas."""
    rf = (rom_type or "other").strip().lower()
    if rf not in ROM_TYPE_MAP:
        rf = "other"
    b_low = (branch or "").strip().lower()
    tokens = set(tokenize_branch(b_low))
    if not tokens:
        return 0

    if rf != "other":
        for other_rf, ex_toks in ROM_EXCLUSIVE_TOKENS.items():
            if other_rf != rf and (tokens & ex_toks):
                return 0

    _, kws = ROM_TYPE_MAP[rf]
    kw_set = set(kws)
    matched = tokens & kw_set

    # Izinkan token 'stock' hanya untuk One UI pada repo Samsung (menghindari tumpang tindih lintas OEM)
    if rf == "oneui" and "stock" in tokens and "samsung" in (repo or "").lower():
        matched = matched | {"stock"}

    if rf == "aosp":
        if b_low in AOSP_STANDALONE_VERSIONS or ("android" in tokens and bool(tokens & AOSP_STANDALONE_VERSIONS)):
            if not matched:
                return 20

    if not matched:
        return 0

    specific = matched - ROM_GENERIC_TOKENS
    if specific:
        return 30
    return 10


def infer_rom_family_from_text(text: str) -> str:
    s = (text or "").lower()
    toks = set(tokenize_branch(s))
    if "one ui" in s or "[oneui]" in s or (toks & {"oneui", "sep", "osrc"}):
        return "oneui"
    if toks & {"miui", "hyperos"}:
        return "miui"
    if toks & {"coloros", "oxygen", "oxygenos", "oos", "realmeui", "rui"}:
        return "coloros"
    return "aosp"


def infer_rom_family(label: str, repo: str, branch: str) -> str:
    s = f"{label} {repo} {branch}".lower()
    toks = set(tokenize_branch(s))
    if "[oneui]" in s or "one ui" in s or "stock/" in s or "sep-17" in s or (toks & {"oneui", "sep", "osrc"}):
        return "oneui"
    if toks & {"miui", "hyperos"}:
        return "miui"
    if toks & {"coloros", "oxygen", "oxygenos", "oos", "realmeui", "rui"}:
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
    ("ginkgo", "Redmi Note 8 ( ginkgo )", "LineageOS/android_kernel_xiaomi_sm6125", "lineage-24.0", "vendor/trinket-perf_defconfig", "Image.gz"),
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
    ("a51", "Samsung Galaxy A51 [OneUI] ( a51 / A515F )", "Exynos9611Development/android_kernel_samsung_universal9611-old", "Grass-Stable", "vendor/a51_defconfig", "Image"),
    ("f41", "Samsung Galaxy F41 [OneUI] ( f41 / F415F )", "Exynos9611Development/android_kernel_samsung_universal9611-old", "Grass-Stable", "vendor/f41_defconfig", "Image"),
    ("m31s", "Samsung Galaxy M31s [OneUI] ( m31s / M317F )", "Exynos9611Development/android_kernel_samsung_universal9611-old", "Grass-Stable", "vendor/m31s_defconfig", "Image"),
    ("m31", "Samsung Galaxy M31 [OneUI] ( m31 / M315F )", "Exynos9611Development/android_kernel_samsung_universal9611-old", "Grass-Stable", "vendor/m31_defconfig", "Image"),
    ("m21", "Samsung Galaxy M21 [OneUI] ( m21 / M215F )", "Exynos9611Development/android_kernel_samsung_universal9611-old", "Grass-Stable", "vendor/m21_defconfig", "Image"),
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

# Pinned 40-char commit SHA untuk setiap (repo, branch) di DEFAULT_CATALOG agar build selalu reproducible
DEFAULT_CATALOG_SHAS = {
    ("A04-Trees-and-ROMs/android_kernel_samsung_a04", "lineage-22.2"): "a112ae5ab930045c39d3466a4e7c819b061c7c73",
    ("DaunScape/android_kernel_samsung_a51", "lineage-22.1"): "611a7ffb2498554814ad23f7aab4ac0d669eca0e",
    ("EmanuelCN/kernel_xiaomi_sm8250", "staging"): "fe757d7ce25ddec8a29aeaab6018d83815e09b8c",
    ("Exynos9611Development/android_kernel_samsung_universal9611-old", "Grass-Stable"): "ab36312d28963961c72f3f13ec3d217ea09d076b",
    ("LineageOS/android_kernel_xiaomi_sm6125", "lineage-24.0"): "e51dd574901c25905eb8a489ec3aead9e0819af8",
    ("LineageOS/android_kernel_asus_sdm660", "lineage-24.0"): "796bb6ddc67d9595400670a1949b51d3e2770b80",
    ("LineageOS/android_kernel_samsung_a71", "lineage-24.0"): "1ba7a90fd164cd9e1137d72e63949178e73afc51",
    ("LineageOS/android_kernel_samsung_sm7125", "lineage-24.0"): "27e3ac7947d5b00296ae49abcb96ca5238690ad8",
    ("LineageOS/android_kernel_samsung_sm7325", "lineage-24.0"): "9f7591664c86d438f729cf3cad888a11745a8fcf",
    ("Samsung-Galaxy-A13-A135F-Development/android_kernel_samsung_exynos850", "lineage-24.0"): "6e7aadd53cb02d109da85decebb2224f9f9fe214",
    ("alvandot/android_kernel_samsung_exynos9820", "main"): "224e5999e76bfb04026bd9a9e2589ec8fe4543d5",
    ("asterixiverz/kernel_xiaomi_fog-msm4.19", "4.19"): "40da2dafd1bc775f9acdd5791a28f169fe6ce5a3",
    ("async202/android_kernel_tecno_le7n", "master"): "97114be646ed35c538670612e8d0d4e0acf21a33",
    ("chaldeaprjkt/kernel_xiaomi_vayu", "main"): "dc5807de5313b9f46595015d7db5c45ba6fa8d60",
    ("clarencelol/kernel_xiaomi_sm6250", "kinesis-v29"): "427fbc703eb984d471fa7a457c323884010f2300",
    ("dereference23/kernel_xiaomi_sm6375", "main"): "f4b8a13a43a130a9aab83cc985ce4d4421291ae6",
    ("greenforce-project/kernel_xiaomi_citrus_sm6115", "qti-perf"): "7c8816bb9c3b518ce80802057c53806a0f514393",
    ("greenforce-project/kernel_xiaomi_spes_sm6225", "qti-perf"): "51610fb247b88900d49933baabc57d324e639c5e",
    ("mayuresh2543/kernel_xiaomi_stone", "17"): "a2ddfb5aa8ba27212a61ca392845c7daba09b025",
    ("pix106/android_kernel_xiaomi_southwest-4.19", "main-dynamic"): "aff10f12ab6019dffffbc9e92785fb221e678c8e",
    ("realahnet/android_kernel_samsung_a32", "stock/A325FXXSADXG1"): "9c91f8093f00869692e2ead2d00d09e20b9f25e8",
    ("realme-mt6785-devs/android_kernel_realme_mt6785", "lineage-24.0"): "f957aea259276cf05288ffa13dc3167dd5f2183d",
    ("rsuntk/android_kernel_samsung_a12s", "C"): "001b8fb6f0709e88e107537642bd180aada88440",
    ("salvogiangri/android_kernel_samsung_sm7325", "sep-17/stock"): "03a555d60422e3dc68ce19353eea90805eef347e",
    ("silont-project/kernel_xiaomi_rosemary", "saponaria-r3"): "e7f00bb249ee0340c00dacb017ebc3d18ea65d2c",
    ("stormbreaker-project/kernel_xiaomi_surya", "staging/main"): "07843c4a74f3fde3df48b941091ce41141fe886d",
    ("xiaomi-begonia-dev/android_kernel_xiaomi_mt6785", "fifteen"): "80d45b2c963e6a9e558988b130d938ea612b40ec",
    ("xiaomi-sdm678/android_kernel_xiaomi_mojito", "15"): "05796f9b9df0fdea41af9e78540f5a6a4e6a4180",
    ("zelodev/kernel_xiaomi_sm6150", "zelo-13"): "3a76e1d51eb31b8173558dc3bd25a7c3ed4a790d",
}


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


