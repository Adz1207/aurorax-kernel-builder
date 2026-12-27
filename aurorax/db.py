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
db.execute("CREATE TABLE IF NOT EXISTS voucher_admins(username TEXT PRIMARY KEY, added_at INT DEFAULT 0)")
db.execute(
    """CREATE TABLE IF NOT EXISTS voucher_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        username TEXT,
        role TEXT,
        qty INT,
        unit_price INT,
        amount INT,
        pay_method TEXT DEFAULT '',
        status TEXT,
        created_at INT DEFAULT 0
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS digi_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        sku TEXT,
        product_name TEXT,
        category TEXT,
        brand TEXT,
        customer_no TEXT,
        buy_price INT,
        amount INT,
        pay_method TEXT DEFAULT '',
        status TEXT,
        sn TEXT DEFAULT '',
        digi_msg TEXT DEFAULT '',
        created_at INT DEFAULT 0
    )"""
)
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
    """CREATE TABLE IF NOT EXISTS clean_boot_orders(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        chat_id INT,
        file_id TEXT,
        src_msg_id INT,
        filename TEXT,
        file_size INT,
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
        codename TEXT DEFAULT '',
        rom_family TEXT DEFAULT '',
        status TEXT DEFAULT 'unknown',
        ok_count INT DEFAULT 0,
        fail_count INT DEFAULT 0,
        updated_at INT DEFAULT 0,
        PRIMARY KEY (repo, commit_sha, codename, rom_family)
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS order_feedback(
        order_id TEXT PRIMARY KEY,
        user_id INT,
        vote TEXT,
        created_at INT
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
        verified INT DEFAULT 0,
        PRIMARY KEY (codename, rom_family)
    )"""
)
_cf_cols = [r[1] for r in db.execute("PRAGMA table_info(commit_feedback)").fetchall()]
if _cf_cols and "rom_family" not in _cf_cols:
    db.execute("ALTER TABLE commit_feedback RENAME TO commit_feedback_legacy")
    db.execute(
        """CREATE TABLE commit_feedback(
            repo TEXT,
            commit_sha TEXT,
            codename TEXT DEFAULT '',
            rom_family TEXT DEFAULT '',
            status TEXT DEFAULT 'unknown',
            ok_count INT DEFAULT 0,
            fail_count INT DEFAULT 0,
            updated_at INT DEFAULT 0,
            PRIMARY KEY (repo, commit_sha, codename, rom_family)
        )"""
    )
    db.execute(
        """INSERT OR IGNORE INTO commit_feedback(repo, commit_sha, codename, rom_family, status, ok_count, fail_count, updated_at)
           SELECT repo, commit_sha, LOWER(COALESCE(codename, '')), '', status, ok_count, fail_count, updated_at
           FROM commit_feedback_legacy"""
    )
    db.execute("DROP TABLE commit_feedback_legacy")

for _alter_sql in (
    "ALTER TABLE orders_v3 ADD COLUMN priority INT DEFAULT 0",
    "ALTER TABLE orders_v3 ADD COLUMN commit_sha TEXT DEFAULT ''",
    "ALTER TABLE orders_v3 ADD COLUMN device_profile TEXT DEFAULT '{}'",
    "ALTER TABLE orders_v3 ADD COLUMN rom_family TEXT DEFAULT ''",
    "ALTER TABLE catalog ADD COLUMN commit_sha TEXT DEFAULT ''",
    "ALTER TABLE catalog ADD COLUMN device_profile TEXT DEFAULT '{}'",
    "ALTER TABLE catalog_rom ADD COLUMN verified INT DEFAULT 0",
    "ALTER TABLE wallets ADD COLUMN ref_earned INT DEFAULT 0",
    "ALTER TABLE gki_finasu_orders ADD COLUMN su_variant TEXT DEFAULT 'finasu'",
    "ALTER TABLE gki_finasu_orders ADD COLUMN output_fmt TEXT DEFAULT 'zip'",
    "ALTER TABLE gki_finasu_orders ADD COLUMN boot_source TEXT DEFAULT ''",
    "ALTER TABLE orders_v3 ADD COLUMN output_fmt TEXT DEFAULT 'zip'",
    "ALTER TABLE orders_v3 ADD COLUMN boot_source TEXT DEFAULT ''",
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
           ON CONFLICT(codename) DO NOTHING""",
        (*row, pin_sha),
    )
    if pin_sha:
        db.execute(
            """UPDATE catalog SET commit_sha=?
               WHERE codename=? AND repo=? AND branch=? AND (commit_sha IS NULL OR commit_sha='')""",
            (pin_sha, row[0], row[2], row[3]),
        )
    rf = infer_rom_family(row[1], row[2], row[3])
    db.execute(
        """INSERT INTO catalog_rom(codename, rom_family, label, repo, branch, defconfig, image, commit_sha, verified)
           VALUES (?,?,?,?,?,?,?,?,0)
           ON CONFLICT(codename, rom_family) DO NOTHING""",
        (row[0], rf, row[1], row[2], row[3], row[4], row[5], pin_sha),
    )
    if pin_sha:
        db.execute(
            """UPDATE catalog_rom SET commit_sha=?
               WHERE codename=? AND rom_family=? AND repo=? AND branch=? AND (commit_sha IS NULL OR commit_sha='')""",
            (pin_sha, row[0], rf, row[2], row[3]),
        )
db.commit()


wallet_lock = db_lock


def nonempty_profile(prof: str) -> str:
    """Anggap '{}' atau whitespace sebagai profil kosong agar fallback tidak tertutup."""
    p = (prof or "").strip()
    return "" if (not p or p == "{}") else p


def get_catalog():
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog ORDER BY codename").fetchall()


def get_device(codename: str):
    return db.execute("SELECT codename, label, repo, branch, defconfig, image FROM catalog WHERE codename=?", (codename.lower(),)).fetchone()


def get_device_for_rom(codename: str, rom_family: str):
    return db.execute(
        "SELECT codename, rom_family, label, repo, branch, defconfig, image, COALESCE(commit_sha,''), COALESCE(device_profile,'{}'), COALESCE(verified,0) "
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


def get_supported_roms_status(codename: str) -> dict:
    return {
        r[0]: int(r[1] or 0)
        for r in db.execute(
            "SELECT rom_family, COALESCE(verified, 0) FROM catalog_rom WHERE codename=? ORDER BY rom_family",
            (codename.lower(),),
        ).fetchall()
    }


def upsert_catalog_rom(
    codename: str,
    rom_family: str,
    label: str,
    repo: str,
    branch: str,
    defconfig: str,
    image: str,
    commit_sha: str = "",
    device_profile: str = "",
):
    code = codename.lower()
    rf = rom_family.lower()
    prof_clean = nonempty_profile(device_profile)
    db.execute(
        """INSERT INTO catalog_rom(codename, rom_family, label, repo, branch, defconfig, image, commit_sha, device_profile, verified)
           VALUES (?,?,?,?,?,?,?,?,?,0)
           ON CONFLICT(codename, rom_family) DO UPDATE SET
             label=excluded.label,
             repo=excluded.repo,
             branch=excluded.branch,
             defconfig=excluded.defconfig,
             image=excluded.image,
             commit_sha=CASE WHEN excluded.commit_sha!='' THEN excluded.commit_sha ELSE catalog_rom.commit_sha END,
             device_profile=CASE WHEN ? != '' THEN ? ELSE catalog_rom.device_profile END,
             verified=CASE
               WHEN catalog_rom.repo != excluded.repo
                 OR catalog_rom.branch != excluded.branch
                 OR (excluded.commit_sha != '' AND catalog_rom.commit_sha != excluded.commit_sha)
               THEN 0
               ELSE catalog_rom.verified
             END""",
        (code, rf, label, repo, branch, defconfig, image, commit_sha, prof_clean or "{}", prof_clean, prof_clean),
    )
    db.commit()


def get_device_meta(codename: str, rom_family: str = "") -> tuple[str, str]:
    code = (codename or "").strip().lower()
    rf = (rom_family or "").strip().lower()
    sha, prof = "", ""
    if rf:
        r = db.execute(
            "SELECT COALESCE(commit_sha, ''), COALESCE(device_profile, '{}') FROM catalog_rom WHERE codename=? AND rom_family=?",
            (code, rf),
        ).fetchone()
        if r:
            sha = (r[0] or "").strip()
            prof = nonempty_profile(r[1])
    else:
        rows = db.execute(
            "SELECT COALESCE(commit_sha, ''), COALESCE(device_profile, '{}') FROM catalog_rom WHERE codename=? ORDER BY COALESCE(verified,0) DESC, rom_family ASC",
            (code,),
        ).fetchall()
        for r_sha, r_prof in rows:
            if not sha and (r_sha or "").strip():
                sha = (r_sha or "").strip()
            if not prof and nonempty_profile(r_prof):
                prof = nonempty_profile(r_prof)
    if not sha or not prof:
        c_row = db.execute(
            "SELECT COALESCE(commit_sha, ''), COALESCE(device_profile, '{}') FROM catalog WHERE codename=?",
            (code,),
        ).fetchone()
        if c_row:
            if not sha:
                sha = (c_row[0] or "").strip()
            if not prof:
                prof = nonempty_profile(c_row[1])
    return sha, (prof or "{}")


def set_device_profile(codename: str, profile_json: str, rom_family: str = "") -> bool:
    code = (codename or "").strip().lower()
    rf = (rom_family or "").strip().lower()
    updated = 0
    if rf:
        cur = db.execute(
            "UPDATE catalog_rom SET device_profile=? WHERE codename=? AND rom_family=?",
            (profile_json, code, rf),
        )
        updated += cur.rowcount
    else:
        cur1 = db.execute("UPDATE catalog_rom SET device_profile=? WHERE codename=?", (profile_json, code))
        cur2 = db.execute("UPDATE catalog SET device_profile=? WHERE codename=?", (profile_json, code))
        updated += cur1.rowcount + cur2.rowcount
    db.commit()
    return updated > 0


def pin_device_sha(codename: str, commit_sha: str, rom_family: str = ""):
    if not commit_sha:
        return
    code = (codename or "").strip().lower()
    rf = (rom_family or "").strip().lower()
    if rf:
        db.execute("UPDATE catalog_rom SET commit_sha=? WHERE codename=? AND rom_family=?", (commit_sha, code, rf))
    else:
        db.execute("UPDATE catalog_rom SET commit_sha=? WHERE codename=?", (commit_sha, code))
        db.execute("UPDATE catalog SET commit_sha=? WHERE codename=?", (commit_sha, code))
    db.commit()


def record_order_commit_feedback(
    order_id: str,
    user_id: int,
    repo: str,
    commit_sha: str,
    codename: str,
    rom_family: str,
    is_ok: bool,
) -> tuple[bool, str, dict]:
    """Catat feedback Boot OK / Bootloop: maks 1 laporan/order, kunci per (repo, sha, codename, rom_family),
    blokir hanya jika fail_count - ok_count >= 2, dan promosikan SHA + status verified ke catalog_rom."""
    import time as _t

    now = int(_t.time())
    code = (codename or "").strip().lower()
    rf = (rom_family or "").strip().lower()
    sha_key = (commit_sha or "").strip() or "HEAD"
    vote = "ok" if is_ok else "fail"
    with db_lock:
        try:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                "INSERT OR IGNORE INTO order_feedback(order_id, user_id, vote, created_at) VALUES (?,?,?,?)",
                (order_id, user_id, vote, now),
            )
            if cur.rowcount != 1:
                db.rollback()
                return False, "already_reported", {}
            row = db.execute(
                "SELECT ok_count, fail_count FROM commit_feedback WHERE repo=? AND commit_sha=? AND codename=? AND rom_family=?",
                (repo, sha_key, code, rf),
            ).fetchone()
            ok_c = (int(row[0]) if row else 0) + (1 if is_ok else 0)
            fail_c = (int(row[1]) if row else 0) + (0 if is_ok else 1)
            if fail_c - ok_c >= 2:
                status = "banned"
            elif ok_c > 0 and ok_c >= fail_c:
                status = "verified"
            else:
                status = "warning"
            db.execute(
                """INSERT OR REPLACE INTO commit_feedback(repo, commit_sha, codename, rom_family, status, ok_count, fail_count, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (repo, sha_key, code, rf, status, ok_c, fail_c, now),
            )
            promoted = False
            if is_ok and status == "verified":
                has_sha = bool(commit_sha and len(commit_sha) >= 7)
                if has_sha:
                    if rf:
                        c1 = db.execute(
                            "UPDATE catalog_rom SET commit_sha=?, verified=1 WHERE codename=? AND rom_family=? AND repo=?",
                            (commit_sha, code, rf, repo),
                        )
                    else:
                        c1 = db.execute(
                            "UPDATE catalog_rom SET commit_sha=?, verified=1 WHERE codename=? AND repo=?",
                            (commit_sha, code, repo),
                        )
                    db.execute("UPDATE catalog SET commit_sha=? WHERE codename=? AND repo=?", (commit_sha, code, repo))
                    promoted = c1.rowcount > 0
                else:
                    if rf:
                        c1 = db.execute(
                            "UPDATE catalog_rom SET verified=1 WHERE codename=? AND rom_family=? AND repo=?",
                            (code, rf, repo),
                        )
                    else:
                        c1 = db.execute(
                            "UPDATE catalog_rom SET verified=1 WHERE codename=? AND repo=?",
                            (code, repo),
                        )
                    promoted = c1.rowcount > 0
            db.commit()
            return True, status, {"ok_count": ok_c, "fail_count": fail_c, "status": status, "promoted": promoted}
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            raise


def is_commit_banned(repo: str, commit_sha: str, codename: str = "", rom_family: str = "") -> bool:
    if not repo or not commit_sha:
        return False
    code = (codename or "").strip().lower()
    rf = (rom_family or "").strip().lower()
    row = db.execute(
        "SELECT status, ok_count, fail_count FROM commit_feedback WHERE repo=? AND commit_sha=? AND codename=? AND rom_family=?",
        (repo, commit_sha, code, rf),
    ).fetchone()
    if not row:
        return False
    status, ok_c, fail_c = row
    return status == "banned" and (int(fail_c) - int(ok_c) >= 2)


def get_repo_feedback_stats(repo: str, codename: str = "", rom_family: str = "") -> tuple[int, int]:
    code = (codename or "").strip().lower()
    rf = (rom_family or "").strip().lower()
    if code and rf:
        row = db.execute(
            "SELECT COALESCE(SUM(ok_count),0), COALESCE(SUM(fail_count),0) FROM commit_feedback WHERE repo=? AND codename=? AND rom_family=?",
            (repo, code, rf),
        ).fetchone()
    elif code:
        row = db.execute(
            "SELECT COALESCE(SUM(ok_count),0), COALESCE(SUM(fail_count),0) FROM commit_feedback WHERE repo=? AND codename=?",
            (repo, code),
        ).fetchone()
    else:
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


def is_voucher_admin(username: str) -> bool:
    if not username:
        return False
    u = username.lstrip("@").lower()
    return db.execute("SELECT 1 FROM voucher_admins WHERE username=?", (u,)).fetchone() is not None


def add_voucher_admin(username: str) -> str:
    import time as _t
    u = username.lstrip("@").lower()
    db.execute("INSERT OR REPLACE INTO voucher_admins(username, added_at) VALUES (?,?)", (u, int(_t.time())))
    db.commit()
    return u


def del_voucher_admin(username: str) -> bool:
    u = username.lstrip("@").lower()
    cur = db.execute("DELETE FROM voucher_admins WHERE username=?", (u,))
    db.commit()
    return cur.rowcount > 0


def list_voucher_admins() -> list:
    return [r[0] for r in db.execute("SELECT username FROM voucher_admins ORDER BY username").fetchall()]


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

