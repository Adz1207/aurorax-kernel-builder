import sqlite3
import threading
from aurorax.config import DEFAULT_CATALOG, DEFAULT_CATALOG_SHAS, classify_device_brand, infer_rom_family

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
db.execute(
    """CREATE TABLE IF NOT EXISTS commit_feedback(
        repo TEXT,
        commit_sha TEXT,
        codename TEXT,
        status TEXT DEFAULT 'unknown',
        ok_count INT DEFAULT 0,
        fail_count INT DEFAULT 0,
        updated_at INT DEFAULT 0,
        PRIMARY KEY (repo, commit_sha)
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS catalog_rom(
        codename TEXT,
        rom_family TEXT,
        label TEXT,
        repo TEXT,
        branch TEXT,
        defconfig TEXT,
        image TEXT,
        commit_sha TEXT DEFAULT '',
        device_profile TEXT DEFAULT '{}',
        PRIMARY KEY (codename, rom_family)
    )"""
)
for _alter_sql in (
    "ALTER TABLE orders_v3 ADD COLUMN priority INT DEFAULT 0",
    "ALTER TABLE orders_v3 ADD COLUMN commit_sha TEXT DEFAULT ''",
    "ALTER TABLE orders_v3 ADD COLUMN device_profile TEXT DEFAULT '{}'",
    "ALTER TABLE catalog ADD COLUMN commit_sha TEXT DEFAULT ''",
    "ALTER TABLE catalog ADD COLUMN device_profile TEXT DEFAULT '{}'",
    "ALTER TABLE wallets ADD COLUMN ref_earned INT DEFAULT 0",
    "ALTER TABLE gki_finasu_orders ADD COLUMN su_variant TEXT DEFAULT 'finasu'",
):
    try:
        db.execute(_alter_sql)
    except sqlite3.OperationalError:
        pass
for row in DEFAULT_CATALOG:
    pin_sha = DEFAULT_CATALOG_SHAS.get((row[2], row[3]), "")
    db.execute(
        """INSERT INTO catalog(codename, label, repo, branch, defconfig, image, commit_sha)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(codename) DO UPDATE SET
             label=excluded.label, repo=excluded.repo, branch=excluded.branch,
             defconfig=excluded.defconfig, image=excluded.image,
             commit_sha=CASE WHEN catalog.commit_sha IS NULL OR catalog.commit_sha='' THEN excluded.commit_sha ELSE catalog.commit_sha END""",
        (*row, pin_sha),
    )
    rf = infer_rom_family(row[1], row[2], row[3])
    db.execute(
        """INSERT INTO catalog_rom(codename, rom_family, label, repo, branch, defconfig, image, commit_sha)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(codename, rom_family) DO UPDATE SET
             label=excluded.label, repo=excluded.repo, branch=excluded.branch,
             defconfig=excluded.defconfig, image=excluded.image,
             commit_sha=CASE WHEN catalog_rom.commit_sha IS NULL OR catalog_rom.commit_sha='' THEN excluded.commit_sha ELSE catalog_rom.commit_sha END""",
        (row[0], rf, row[1], row[2], row[3], row[4], row[5], pin_sha),
    )
db.commit()


wallet_lock = db_lock

def get_catalog():
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog ORDER BY codename").fetchall()


def get_device(codename: str):
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog WHERE codename=?", (codename.lower(),)).fetchone()


def get_device_for_rom(codename: str, rom_family: str):
    return db.execute(
        "SELECT codename, rom_family, label, repo, branch, defconfig, image, COALESCE(commit_sha,''), COALESCE(device_profile,'{}') "
        "FROM catalog_rom WHERE codename=? AND rom_family=?",
        (codename.lower(), rom_family.lower()),
    ).fetchone()


def get_supported_roms(codename: str) -> list:
    return [
        r[0]
        for r in db.execute(
            "SELECT rom_family FROM catalog_rom WHERE codename=? ORDER BY rom_family",
            (codename.lower(),),
        ).fetchall()
    ]


def upsert_catalog_rom(codename: str, rom_family: str, label: str, repo: str, branch: str, defconfig: str, image: str, commit_sha: str = ""):
    db.execute(
        """INSERT INTO catalog_rom(codename, rom_family, label, repo, branch, defconfig, image, commit_sha)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(codename, rom_family) DO UPDATE SET
             label=excluded.label, repo=excluded.repo, branch=excluded.branch,
             defconfig=excluded.defconfig, image=excluded.image,
             commit_sha=CASE WHEN excluded.commit_sha!='' THEN excluded.commit_sha ELSE catalog_rom.commit_sha END""",
        (codename.lower(), rom_family.lower(), label, repo, branch, defconfig, image, commit_sha),
    )
    db.commit()


def get_device_meta(codename: str) -> tuple[str, str]:
    row = db.execute(
        "SELECT COALESCE(commit_sha, ''), COALESCE(device_profile, '{}') FROM catalog WHERE codename=?",
        (codename.lower(),),
    ).fetchone()
    return (row[0] or "", row[1] or "{}") if row else ("", "{}")


def set_device_profile(codename: str, profile_json: str) -> bool:
    cur = db.execute("UPDATE catalog SET device_profile=? WHERE codename=?", (profile_json, codename.lower()))
    db.commit()
    return cur.rowcount > 0


def pin_device_sha(codename: str, commit_sha: str):
    if not commit_sha:
        return
    db.execute("UPDATE catalog SET commit_sha=? WHERE codename=?", (commit_sha, codename.lower()))
    db.commit()


def record_commit_feedback(repo: str, commit_sha: str, codename: str, is_ok: bool):
    import time as _t
    now = int(_t.time())
    sha_key = (commit_sha or "").strip() or "HEAD"
    row = db.execute(
        "SELECT ok_count, fail_count FROM commit_feedback WHERE repo=? AND commit_sha=?",
        (repo, sha_key),
    ).fetchone()
    ok_c = (row[0] if row else 0) + (1 if is_ok else 0)
    fail_c = (row[1] if row else 0) + (0 if is_ok else 1)
    status = "verified" if is_ok else "banned"
    db.execute(
        """INSERT OR REPLACE INTO commit_feedback(repo, commit_sha, codename, status, ok_count, fail_count, updated_at)
           VALUES (?,?,?,?,?,?,?)""",
        (repo, sha_key, codename, status, ok_c, fail_c, now),
    )
    if is_ok and commit_sha and len(commit_sha) >= 7:
        db.execute("UPDATE catalog SET commit_sha=? WHERE codename=? AND repo=?", (commit_sha, codename.lower(), repo))
    db.commit()


def is_commit_banned(repo: str, commit_sha: str) -> bool:
    if not repo or not commit_sha:
        return False
    row = db.execute(
        "SELECT status FROM commit_feedback WHERE repo=? AND commit_sha=?",
        (repo, commit_sha),
    ).fetchone()
    return bool(row and row[0] == "banned")


def get_repo_feedback_stats(repo: str) -> tuple[int, int]:
    row = db.execute(
        "SELECT COALESCE(SUM(ok_count),0), COALESCE(SUM(fail_count),0) FROM commit_feedback WHERE repo=?",
        (repo,),
    ).fetchone()
    return (int(row[0]), int(row[1])) if row else (0, 0)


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

