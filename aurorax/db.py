import sqlite3
import threading
from aurorax.config import DEFAULT_CATALOG, classify_device_brand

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
db.execute(
    """CREATE TABLE IF NOT EXISTS star_payments(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        kind TEXT,
        stars INT,
        charge_id TEXT,
        created_at INT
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
try:
    db.execute("ALTER TABLE gki_finasu_orders ADD COLUMN su_variant TEXT DEFAULT 'finasu'")
except sqlite3.OperationalError:
    pass
for row in DEFAULT_CATALOG:
    db.execute("INSERT OR REPLACE INTO catalog VALUES (?,?,?,?,?,?)", row)
db.commit()


wallet_lock = db_lock

def get_catalog():
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog ORDER BY codename").fetchall()


def get_device(codename: str):
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog WHERE codename=?", (codename,)).fetchone()


def get_catalog_by_brand(brand_key: str) -> list:
    return [row for row in get_catalog() if classify_device_brand(row[0], row[1], row[2]) == brand_key]


def get_setting(key: str, default: str) -> str:
    row = db.execute("SELECT v FROM bot_settings WHERE k=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(key: str, val: str):
    db.execute("INSERT OR REPLACE INTO bot_settings VALUES (?,?)", (key, str(val)))
    db.commit()


def is_free_tester(username: str) -> bool:
    if not username:
        return False
    u = username.lstrip("@").lower()
    return db.execute("SELECT 1 FROM free_users WHERE username=?", (u,)).fetchone() is not None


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

