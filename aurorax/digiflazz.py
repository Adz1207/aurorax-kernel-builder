import hashlib
import threading
import time
import requests

from aurorax.config import (
    DIGIFLAZZ_USERNAME,
    DIGIFLAZZ_API_KEY,
    DIGIFLAZZ_TESTING,
    DIGIFLAZZ_CATEGORIES,
    DIGIFLAZZ_CAT_MAP,
)

DIGIFLAZZ_BASE = "https://api.digiflazz.com/v1"
PRICE_CACHE_TTL = 1800  # 30 menit

_cache_lock = threading.RLock()
_price_cache = {
    "ts": 0.0,
    "items": [],
    "by_sku": {},
}


def is_configured() -> bool:
    return bool(DIGIFLAZZ_USERNAME and DIGIFLAZZ_API_KEY)


def _sign(suffix: str) -> str:
    raw = f"{DIGIFLAZZ_USERNAME}{DIGIFLAZZ_API_KEY}{suffix}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()


def _map_category_key(raw_cat: str) -> str:
    low = (raw_cat or "").strip().lower()
    for key, _, raw_cats, _ in DIGIFLAZZ_CATEGORIES:
        if low in raw_cats:
            return key
    return ""


def _markup_for_cat(cat_key: str) -> int:
    entry = DIGIFLAZZ_CAT_MAP.get(cat_key)
    return int(entry[2]) if entry else 1500


def check_deposit() -> tuple[bool, int, str]:
    """Cek sisa saldo deposit Buyer Digiflazz."""
    if not is_configured():
        return False, 0, "DIGIFLAZZ_USERNAME / DIGIFLAZZ_API_KEY belum diisi di .env."
    payload = {
        "cmd": "deposit",
        "username": DIGIFLAZZ_USERNAME,
        "sign": _sign("depo"),
    }
    try:
        r = requests.post(f"{DIGIFLAZZ_BASE}/cek-saldo", json=payload, timeout=20)
        j = r.json()
        data = j.get("data") or {}
        if isinstance(data, dict) and "deposit" in data:
            return True, int(data["deposit"]), "OK"
        msg = data.get("message") if isinstance(data, dict) else str(j)[:150]
        return False, 0, msg or f"HTTP {r.status_code}"
    except Exception as e:
        return False, 0, str(e)[:150]


def fetch_pricelist(force: bool = False) -> tuple[bool, list, str]:
    """Ambil & cache daftar produk prepaid Digiflazz yang aktif."""
    if not is_configured():
        return False, [], "Digiflazz belum dikonfigurasi di .env VPS."
    now = time.time()
    with _cache_lock:
        if not force and _price_cache["items"] and (now - _price_cache["ts"] < PRICE_CACHE_TTL):
            return True, _price_cache["items"], "cache"

    payload = {
        "cmd": "prepaid",
        "username": DIGIFLAZZ_USERNAME,
        "sign": _sign("pricelist"),
    }
    try:
        r = requests.post(f"{DIGIFLAZZ_BASE}/price-list", json=payload, timeout=30)
        j = r.json()
        data = j.get("data")
        if not isinstance(data, list):
            err = (data or {}).get("message", "") if isinstance(data, dict) else str(j)[:150]
            return False, [], err or f"Respons tidak valid (HTTP {r.status_code})"
        cleaned = []
        by_sku = {}
        for row in data:
            if not isinstance(row, dict):
                continue
            if not row.get("buyer_product_status") or not row.get("seller_product_status"):
                continue
            cat_key = _map_category_key(row.get("category", ""))
            if not cat_key:
                continue
            sku = str(row.get("buyer_sku_code") or "").strip()
            buy_price = int(row.get("price") or 0)
            if not sku or buy_price <= 0:
                continue
            markup = _markup_for_cat(cat_key)
            sell_price = buy_price + markup
            item = {
                "sku": sku,
                "name": str(row.get("product_name") or sku).strip(),
                "cat_key": cat_key,
                "raw_category": str(row.get("category") or "").strip(),
                "brand": str(row.get("brand") or "LAINNYA").strip().upper(),
                "buy_price": buy_price,
                "sell_price": sell_price,
                "desc": str(row.get("desc") or "").strip()[:140],
                "unlimited": bool(row.get("unlimited_stock")),
                "stock": int(row.get("stock") or 0),
            }
            cleaned.append(item)
            by_sku[sku] = item
        cleaned.sort(key=lambda x: (x["brand"], x["sell_price"], x["name"]))
        with _cache_lock:
            _price_cache["ts"] = time.time()
            _price_cache["items"] = cleaned
            _price_cache["by_sku"] = by_sku
        return True, cleaned, "live"
    except Exception as e:
        return False, [], str(e)[:150]


def get_brands_for_category(cat_key: str) -> tuple[bool, list, str]:
    ok, items, err = fetch_pricelist()
    if not ok:
        return False, [], err
    brands = sorted({it["brand"] for it in items if it["cat_key"] == cat_key})
    return True, brands, ""


def get_products_for_brand(cat_key: str, brand: str) -> tuple[bool, list, str]:
    ok, items, err = fetch_pricelist()
    if not ok:
        return False, [], err
    b_up = (brand or "").strip().upper()
    prods = [it for it in items if it["cat_key"] == cat_key and it["brand"] == b_up]
    prods.sort(key=lambda x: (x["sell_price"], x["name"]))
    return True, prods, ""


def get_product_by_sku(sku: str) -> dict | None:
    ok, _, _ = fetch_pricelist()
    if not ok:
        return None
    with _cache_lock:
        return _price_cache["by_sku"].get((sku or "").strip())


def create_or_check_transaction(ref_id: str, sku: str, customer_no: str) -> tuple[bool, dict]:
    """Kirim transaksi prepaid ke Digiflazz atau cek status transaksi dengan ref_id yang sama (idempotent)."""
    if not is_configured():
        return False, {"status": "Gagal", "message": "Digiflazz belum dikonfigurasi.", "sn": "", "rc": "CONFIG"}
    payload = {
        "username": DIGIFLAZZ_USERNAME,
        "buyer_sku_code": sku,
        "customer_no": customer_no,
        "ref_id": ref_id,
        "sign": _sign(ref_id),
    }
    if DIGIFLAZZ_TESTING:
        payload["testing"] = True
    try:
        r = requests.post(f"{DIGIFLAZZ_BASE}/transaction", json=payload, timeout=35)
        j = r.json()
        data = j.get("data") or {}
        if not isinstance(data, dict):
            return False, {"status": "Pending", "message": f"Respons tidak terduga (HTTP {r.status_code})", "sn": "", "rc": ""}
        status = str(data.get("status") or "Pending").strip()
        return True, {
            "status": status,
            "sn": str(data.get("sn") or "").strip(),
            "message": str(data.get("message") or "").strip(),
            "rc": str(data.get("rc") or "").strip(),
            "price": int(data.get("price") or 0),
        }
    except Exception as e:
        return False, {"status": "Pending", "message": f"Koneksi timeout/gangguan: {str(e)[:120]}", "sn": "", "rc": "NET"}
