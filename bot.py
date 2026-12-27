import asyncio
import glob
import hashlib
import io
import json
import os
import py_compile
import random
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import zipfile
import requests
import telebot
from telebot.handler_backends import BaseMiddleware, CancelUpdate
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, BotCommand, LabeledPrice

_BOOT_DIR = os.path.dirname(os.path.abspath(__file__))


def _ensure_aurorax_package():
    """Auto-sync modul aurorax/ dari GitHub tarball jika belum ada (transisi mulus /updatebot tanpa SSH)."""
    pkg_init = os.path.join(_BOOT_DIR, "aurorax", "__init__.py")
    if os.path.isfile(pkg_init):
        return
    repo = (os.environ.get("GH_BUILDER_REPO") or "").strip()
    tok = (os.environ.get("GH_BUILDER_TOKEN") or "").strip()
    if not repo or not tok:
        return
    r = requests.get(
        f"https://api.github.com/repos/{repo}/tarball/main",
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Auto-bootstrap aurorax/ gagal (HTTP {r.status_code})")
    tmp_dir = tempfile.mkdtemp(prefix="aurorax_boot_")
    try:
        with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as tf:
            for m in tf.getmembers():
                parts = m.name.split("/", 1)
                if len(parts) == 2 and parts[1].startswith("aurorax/") and m.isfile() and parts[1].endswith(".py"):
                    rel = parts[1]
                    out_p = os.path.join(tmp_dir, rel)
                    os.makedirs(os.path.dirname(out_p), exist_ok=True)
                    with tf.extractfile(m) as src_f, open(out_p, "wb") as dst_f:
                        dst_f.write(src_f.read())
                    py_compile.compile(out_p, doraise=True)
        src_pkg = os.path.join(tmp_dir, "aurorax")
        dst_pkg = os.path.join(_BOOT_DIR, "aurorax")
        if os.path.isdir(src_pkg):
            shutil.copytree(src_pkg, dst_pkg, dirs_exist_ok=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


_ensure_aurorax_package()

from aurorax.config import (  # noqa: E402
    BOT_DIR,
    BOT_TOKEN,
    ADMIN_ID,
    GH_REPO,
    GH_TOKEN,
    QRIS_PATH,
    MAX_CONCURRENT_BUILDS,
    TG_API_ID,
    TG_API_HASH,
    MTPROTO_SESSION_PATH,
    FCETOOL_BIN,
    PRICE_AURORA,
    PRICE_CUSTOM_BRAND,
    PRICE_SAMSUNG_AURORA,
    PRICE_SAMSUNG_CUSTOM,
    PRICE_EXTRACT,
    PRICE_GKI_BRAND,
    PRICE_CLEAN_BOOT,
    PRICE_SMALI,
    PRICE_SMALI_DEODEX,
    PRICE_PRIORITY,
    PRICE_ODIN_TAR,
    WALLET_DISCOUNT,
    COIN_IDR_RATE,
    fmt_coin,
    fmt_coin_idr,
    PRICE_VOUCHER_USER,
    PRICE_VOUCHER_ADMIN_RETAIL,
    PRICE_VOUCHER_ADMIN_BULK,
    PRICE_VOUCHER_ADMIN_25,
    calc_voucher_price,
    idr_to_stars,
    REFERRAL_PCT,
    EST_MIN_BUILD,
    EST_MIN_SMALI,
    EST_MIN_GKI,
    DEFAULT_MONTHLY_LIMIT_MIN,
    DEFAULT_DAILY_LIMIT_MIN,
    GKI_SU_VARIANTS,
    GKI_SU_LABELS,
    TCP_CONG_ALGOS,
    TCP_CONG_MAP,
    TCP_CONG_ALLOWED,
    DIGIFLAZZ_TESTING,
    DIGIFLAZZ_CATEGORIES,
    DIGIFLAZZ_CAT_MAP,
    ROM_TYPES,
    ROM_TYPE_MAP,
    KERNEL_VERSIONS,
    KERNEL_VERSION_MAP,
    GKI_FINASU_BRANCHES,
    ALLOWED_PARTS,
    EXTRACT_MAX_PARTS,
    calc_extract_price,
    SMALI_PATCHES,
    SMALI_DEFAULT_PATCHES,
    SMALI_APIS,
    SAFE_CODENAME,
    SAFE_REPO,
    SAFE_TOKEN,
    SAFE_BRAND,
    PAGE_SIZE,
    BRAND_GROUPS,
    classify_device_brand,
    get_device_check_names,
    infer_rom_family,
    infer_rom_family_from_text,
)
from aurorax.db import (  # noqa: E402
    wallet_lock,
    db,
    get_catalog,
    get_device,
    get_device_for_rom,
    get_supported_roms_status,
    upsert_catalog_rom,
    get_device_meta,
    set_device_profile,
    nonempty_profile,
    record_order_commit_feedback,
    get_catalog_by_brand,
    get_setting,
    set_setting,
    is_free_tester,
    is_voucher_admin,
    add_voucher_admin,
    del_voucher_admin,
    list_voucher_admins,
    ensure_wallet,
    get_balance,
    add_balance,
    atomic_charge_order,
)
from aurorax.net import (  # noqa: E402
    gh_get,
    is_safe_public_url,
    safe_http_request,
    preflight_check_rom_zip,
    search_github_candidates,
)
from aurorax.images import (  # noqa: E402
    decompress_lz4_frame_file,
    classify_extracted_img,
    inspect_boot_bytes,
    inspect_anykernel_zip_bytes,
    format_scan_report,
    build_gki_brand_zip_bytes,
    analyze_root_stack,
    detect_kernel_tcp_algos,
    patch_anykernel_tcp_zip,
    build_tcp_module_zip_bytes,
    rebrand_boot_image_bytes,
    clean_boot_image_bytes,
)
from aurorax import digiflazz as digi  # noqa: E402

bot = telebot.TeleBot(BOT_TOKEN, use_class_middlewares=True)
_BOT_USERNAME_CACHE = ""


def _get_bot_username() -> str:
    global _BOT_USERNAME_CACHE
    if _BOT_USERNAME_CACHE:
        return _BOT_USERNAME_CACHE
    try:
        uname = (bot.get_me().username or "").strip().lstrip("@").lower()
        if uname:
            _BOT_USERNAME_CACHE = uname
    except Exception:
        pass
    return _BOT_USERNAME_CACHE


_GROUP_ADMIN_CACHE = {}
_GROUP_ADMIN_TTL = 120
_TOPIC_MGMT_CMDS = {"setbottopic", "delbottopic", "listbottopic", "setarchive", "listarchive"}


def _get_allowed_topics(chat_id: int) -> set[str]:
    raw = (get_setting(f"bot_allowed_topics_{chat_id}", "") or "").strip()
    if not raw:
        return set()
    return {t.strip() for t in raw.split(",") if t.strip()}


def _save_allowed_topics(chat_id: int, topics: set[str]):
    val = ",".join(sorted(topics, key=lambda x: int(x) if x.isdigit() else 0))
    set_setting(f"bot_allowed_topics_{chat_id}", val)


def _extract_command_for_this_bot(message) -> str:
    """Kembalikan nama command (lowercase) bila pesan diawali /cmd atau /cmd@bot_ini; kosong bila bukan."""
    content = (getattr(message, "text", None) or getattr(message, "caption", None) or "").lstrip()
    m = re.match(r"^/([A-Za-z0-9_]+)(?:@([A-Za-z0-9_]+))?(?:\s|$)", content)
    if not m:
        return ""
    target_bot = (m.group(2) or "").lower()
    if target_bot:
        uname = _get_bot_username()
        if not (uname and target_bot == uname):
            return ""
    return m.group(1).lower()


def _is_group_admin_or_owner(message) -> bool:
    """True bila pengirim adalah Owner bot (ADMIN_ID), admin anonim grup, atau creator/administrator grup."""
    chat = getattr(message, "chat", None)
    user = getattr(message, "from_user", None)
    sender_chat = getattr(message, "sender_chat", None)
    if chat and sender_chat and getattr(sender_chat, "id", None) == getattr(chat, "id", None):
        return True
    if not user:
        return False
    uid = getattr(user, "id", 0)
    if uid == ADMIN_ID:
        return True
    cid = getattr(chat, "id", 0) if chat else 0
    if not cid or not uid:
        return False
    now = time.time()
    cached = _GROUP_ADMIN_CACHE.get((cid, uid))
    if cached and (now - cached[1]) < _GROUP_ADMIN_TTL:
        return cached[0]
    is_adm = False
    try:
        member = bot.get_chat_member(cid, uid)
        is_adm = getattr(member, "status", "") in ("creator", "administrator")
    except Exception:
        is_adm = False
    _GROUP_ADMIN_CACHE[(cid, uid)] = (is_adm, now)
    if len(_GROUP_ADMIN_CACHE) > 500:
        _GROUP_ADMIN_CACHE.clear()
    return is_adm


class _GroupAdminCommandMiddleware(BaseMiddleware):
    """Di grup/supergroup, hanya respon /command dari admin/owner dan (jika diset) hanya di topic yang diizinkan."""

    def __init__(self):
        super().__init__()
        self.update_sensitive = False
        self.update_types = ["message", "edited_message"]

    def pre_process(self, message, data):
        try:
            chat = getattr(message, "chat", None)
            if not chat or getattr(chat, "type", "private") not in ("group", "supergroup"):
                return None
            cmd = _extract_command_for_this_bot(message)
            if not cmd:
                return CancelUpdate()
            if not _is_group_admin_or_owner(message):
                return CancelUpdate()
            if cmd not in _TOPIC_MGMT_CMDS:
                allowed = _get_allowed_topics(chat.id)
                if allowed:
                    tid = str(getattr(message, "message_thread_id", None) or 0)
                    if tid not in allowed:
                        return CancelUpdate()
            return None
        except Exception as e:
            print(f"[GroupMiddleware] error: {e}", flush=True)
            return None

    def post_process(self, message, data, exception):
        return None


bot.setup_middleware(_GroupAdminCommandMiddleware())
user_state = {}
gki_scan_cache = {}
GKI_SCAN_TTL = 1800


def _save_gki_scan_cache(uid: int, res: dict):
    if not res or not res.get("ok"):
        return
    gki_scan_cache[uid] = {
        "ts": time.time(),
        "banner": (res.get("banner") or "")[:160],
        "ver_tuple": tuple(res.get("ver_tuple") or (0, 0)),
        "is_gki_kmi": bool(res.get("is_gki_kmi")),
        "gki_kmi": res.get("gki_kmi") or "",
        "gki_branch_hint": res.get("gki_branch_hint") or "",
        "non_gki_modern": bool(res.get("non_gki_modern")),
    }


def _get_gki_scan_cache(uid: int) -> dict | None:
    ev = gki_scan_cache.get(uid)
    if not ev:
        return None
    if time.time() - ev.get("ts", 0) > GKI_SCAN_TTL:
        gki_scan_cache.pop(uid, None)
        return None
    return ev
pending_candidates = {}
active_star_invoices = {}
fce_lock = threading.Lock()
lz4_lock = threading.Lock()


def download_large_via_telethon(chat_id: int, message_id: int, max_bytes: int = 68 * 1024 * 1024) -> bytes:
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
                    scan = inspect_boot_bytes(fp.read(68 * 1024 * 1024))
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
                f"🎉 Bonus Referral *+{fmt_coin(bonus)}* masuk ke saldo Anda dari transaksi teman yang Anda undang!",
                parse_mode="Markdown",
            )
        except Exception:
            pass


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


def deliver_clean_boot_order(oid: str, pay_method: str = "wallet"):
    row = db.execute(
        "SELECT user_id, chat_id, file_id, src_msg_id, filename, file_size, amount, status FROM clean_boot_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, file_id, src_msg_id, orig_fname, fsize_in, amt, status = row
    if status != "paid":
        return

    wait_m = None
    try:
        wait_m = bot.send_message(
            chat_id,
            f"🧹 Order *#{oid}* dibayar! Memeriksa & membersihkan patch root + AVB footer dari `{orig_fname}`...",
            parse_mode="Markdown",
        )
    except Exception:
        pass

    def _fail_and_refund(err_msg: str):
        safe_e = str(err_msg or "Gagal membersihkan image").replace("`", "'")[:200]
        ref_note = ""
        if pay_method != "free" and amt > 0:
            claimed = False
            with wallet_lock:
                cur = db.execute(
                    "UPDATE clean_boot_orders SET status='refunded' WHERE order_id=? AND status='paid'",
                    (oid,),
                )
                db.commit()
                claimed = cur.rowcount == 1
            if claimed:
                ref_amt = wallet_price(amt)
                sp_row = db.execute("SELECT stars, charge_id FROM star_payments WHERE order_id=?", (oid,)).fetchone()
                if sp_row:
                    stars_cnt, charge_id = sp_row
                    try:
                        bot.refund_star_payment(uid, charge_id)
                        ref_note = f"\n💸 Telegram Stars (*{stars_cnt} ⭐*) Anda telah *otomatis dikembalikan*."
                    except Exception:
                        add_balance(uid, ref_amt)
                        ref_note = f"\n💸 Dana *{fmt_coin(ref_amt)}* otomatis dikembalikan ke *Coin Wallet* Anda (Saldo: `{fmt_coin(get_balance(uid))}`)."
                else:
                    add_balance(uid, ref_amt)
                    ref_note = f"\n💸 Dana *{fmt_coin(ref_amt)}* otomatis dikembalikan ke *Coin Wallet* Anda (Saldo: `{fmt_coin(get_balance(uid))}`)."
                try:
                    bot.send_message(ADMIN_ID, f"[CLEAN IMG AUTO-REFUND] Order #{oid} | User {uid} | Method: {pay_method} | Err: {safe_e}")
                except Exception:
                    pass
        else:
            db.execute("UPDATE clean_boot_orders SET status='failed' WHERE order_id=?", (oid,))
            db.commit()
        err_txt = f"❌ Gagal Create Clean IMG (Order *#{oid}*): {safe_e}{ref_note}"
        try:
            if wait_m:
                bot.edit_message_text(err_txt, wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
            else:
                bot.send_message(chat_id, err_txt, parse_mode="Markdown")
        except Exception:
            try:
                bot.send_message(chat_id, err_txt.replace("*", "").replace("`", ""))
            except Exception:
                pass

    tmp_dir = tempfile.mkdtemp(prefix="cleanboot_")
    try:
        if fsize_in and fsize_in > 19 * 1024 * 1024:
            raw = download_large_via_telethon(chat_id, src_msg_id, max_bytes=136 * 1024 * 1024)
        else:
            fi = bot.get_file(file_id)
            raw = bot.download_file(fi.file_path)
        res = clean_boot_image_bytes(raw, orig_filename=orig_fname)
        del raw
        if not res.get("ok"):
            return _fail_and_refund(res.get("error") or "Gagal membersihkan image")

        base_slot = "init_boot" if res.get("is_init_boot") else "boot"
        out_name = f"{base_slot}_clean.img"
        out_path = os.path.join(tmp_dir, out_name)
        with open(out_path, "wb") as f:
            f.write(res["data"])
        fsize = len(res["data"])
        acts = res.get("actions") or []
        warns = res.get("warnings") or []
        act_lines = "\n".join(f"• {a}" for a in acts) if acts else "• Image sudah bersih (tidak ditemukan patch root/AVB)."
        warn_block = ("\n\n⚠️ *Catatan / Peringatan:*\n" + "\n".join(f"• {w}" for w in warns)) if warns else ""
        safe_banner = (res.get("banner") or "").replace("`", "'")[:90]
        banner_line = f"\n• Kernel: `{safe_banner}`" if safe_banner else ""
        status_hdr = (
            f"ℹ️ *Order #{oid} — Image Sudah Bersih (Dikirim Ulang)*"
            if res.get("already_clean")
            else f"✅ *Order #{oid} — Clean IMG Berhasil Dibuat!*"
        )
        cap = (
            f"{status_hdr}\n"
            f"• Target: `{base_slot}.img` (Header v{res['hdr_ver']})\n"
            f"• Ukuran: `{res['orig_size']/1024/1024:.2f} MB` → `{fsize/1024/1024:.2f} MB`{banner_line}\n\n"
            f"🧹 *Tindakan Pembersihan:*\n{act_lines}{warn_block}\n\n"
            "🛡️ *Cara Uji & Flash Aman:*\n"
            + (
                f"1. `fastboot flash init_boot {out_name}`\n"
                if base_slot == "init_boot"
                else f"1. Uji sementara: `fastboot boot {out_name}`\n2. Jika normal: `fastboot flash boot {out_name}`\n"
            )
            + "💡 Mau dibungkus ke `.tar` Samsung Odin? Kirim file ini ke `/totar`."
        )
        if len(cap) > 1000:
            cap = cap[:997] + "..."
        if fsize > 49 * 1024 * 1024:
            send_large_via_telethon(chat_id, out_path, cap)
        else:
            try:
                with open(out_path, "rb") as f:
                    bot.send_document(chat_id, f, caption=cap, parse_mode="Markdown", visible_file_name=out_name)
            except Exception:
                with open(out_path, "rb") as f:
                    bot.send_document(chat_id, f, caption=cap.replace("*", "").replace("`", ""), visible_file_name=out_name)
        db.execute("UPDATE clean_boot_orders SET status='done' WHERE order_id=?", (oid,))
        db.commit()
        if wait_m:
            try:
                bot.delete_message(wait_m.chat.id, wait_m.message_id)
            except Exception:
                pass
        try:
            bot.send_message(ADMIN_ID, f"✅ Clean IMG terkirim! Order #{oid} | File: {orig_fname} -> {out_name} | User: {uid} | Pay: {pay_method}")
        except Exception:
            pass
    except Exception as e:
        _fail_and_refund(str(e))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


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
    commit_sha: str = "",
    device_profile: str = "",
    rom_family: str = "",
    output_fmt: str = "zip",
    boot_source: str = "",
) -> tuple[bool, int]:
    bkey = classify_device_brand(codename, label, repo)
    arch_chat, arch_topic = get_archive_target(bkey)
    cat_sha, cat_prof = get_device_meta(codename, rom_family=rom_family)
    cat_row = (get_device_for_rom(codename, rom_family) if rom_family else None) or get_device(codename)
    cat_repo = (cat_row[3] if cat_row and len(cat_row) > 6 else (cat_row[2] if cat_row else "")) or ""
    cat_br = (cat_row[4] if cat_row and len(cat_row) > 6 else (cat_row[3] if cat_row else "")) or ""
    same_cat_src = (
        cat_repo.strip().lower() == (repo or "").strip().lower()
        and cat_br.strip() == (branch or "").strip()
    )
    ref_target = (commit_sha or (cat_sha if same_cat_src else "") or branch).strip()
    raw_prof = nonempty_profile(device_profile) or nonempty_profile(cat_prof) or "{}"
    try:
        prof_obj = json.loads(raw_prof)
        if not isinstance(prof_obj, dict):
            prof_obj = {}
    except Exception:
        prof_obj = {}
    if "device_names" not in prof_obj:
        dnames = get_device_check_names(codename)
        if dnames:
            prof_obj["device_names"] = dnames
    prof_json = json.dumps(prof_obj, separators=(",", ":"))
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
                "branch": ref_target,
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
                "device_profile": prof_json,
                "output_fmt": (output_fmt or "zip").strip().lower(),
                "boot_source": (boot_source or "").strip(),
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


def trigger_gh_gki_finasu(
    oid: str,
    chat_id: int,
    gki_branch: str,
    brand: str,
    su_variant: str = "finasu",
    output_fmt: str = "zip",
    boot_source: str = "",
) -> tuple[bool, int]:
    arch_chat, arch_topic = get_archive_target("gki")
    su_variant = su_variant if su_variant in GKI_SU_LABELS else "finasu"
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
                "su_variant": su_variant,
                "brand": brand,
                "chat_id": str(chat_id),
                "order_id": oid,
                "archive_chat_id": arch_chat,
                "archive_topic_id": arch_topic,
                "testi_chat_id": get_fsub_config()[0],
                "output_fmt": (output_fmt or "zip").strip().lower(),
                "boot_source": (boot_source or "").strip(),
            },
        },
        timeout=15,
    )
    return r.status_code == 204, r.status_code


def bridge_boot_to_tmpfiles(chat_id: int, msg_id: int, file_id: str, file_size: int, fname: str = "boot.img") -> str:
    """Unduh boot.img / boot.img.lz4 dari Telegram, validasi header, gzip bila perlu, lalu upload ke tmpfiles.org untuk GitHub Actions."""
    import gzip as _gzip

    if file_size and file_size > 150 * 1024 * 1024:
        raise RuntimeError("Ukuran file terlalu besar (> 150 MB). Kompres dulu ke .lz4 / .gz atau kirim link Google Drive.")
    tmp_dir = tempfile.mkdtemp(prefix="odinboot_")
    raw_path = os.path.join(tmp_dir, "input_boot")
    up_path = os.path.join(tmp_dir, "boot.img.gz")
    try:
        if file_size and file_size > 19 * 1024 * 1024:
            if not (TG_API_ID and TG_API_HASH):
                raise RuntimeError("File > 19 MB butuh TG_API_ID/TG_API_HASH atau kirim link download publik (Google Drive / tmpfiles.org).")
            from telethon import TelegramClient

            async def _dl():
                client = TelegramClient(os.path.join(tmp_dir, "dl"), TG_API_ID, TG_API_HASH)
                await client.start(bot_token=BOT_TOKEN)
                try:
                    m = await client.get_messages(chat_id, ids=msg_id)
                    if not m or not m.document:
                        raise RuntimeError("File tidak ditemukan di pesan Telegram.")
                    await client.download_media(m, file=raw_path)
                finally:
                    await client.disconnect()

            asyncio.run(_dl())
        else:
            fi = bot.get_file(file_id)
            data = bot.download_file(fi.file_path)
            with open(raw_path, "wb") as f:
                f.write(data)

        with open(raw_path, "rb") as f:
            head = f.read(8)
        is_android = head[:8] == b"ANDROID!"
        is_lz4 = head[:4] == b"\x04\x22\x4d\x18"
        is_gz = head[:2] == b"\x1f\x8b"
        if not (is_android or is_lz4 or is_gz):
            raise RuntimeError("File bukan boot.img (ANDROID!) atau .lz4 / .gz yang valid.")

        if is_lz4 or is_gz:
            up_path = raw_path
            up_name = "boot.img.lz4" if is_lz4 else "boot.img.gz"
        else:
            with open(raw_path, "rb") as fin, _gzip.open(up_path, "wb", compresslevel=6) as fout:
                shutil.copyfileobj(fin, fout, length=1024 * 1024)
            up_name = "boot.img.gz"

        with open(up_path, "rb") as f:
            r = requests.post("https://tmpfiles.org/api/v1/upload", files={"file": (up_name, f)}, timeout=180)
        if r.status_code != 200:
            raise RuntimeError(f"Upload bridge gagal (HTTP {r.status_code}). Kirim link Google Drive saja.")
        j = r.json()
        url = (j.get("data") or {}).get("url", "")
        if not url:
            raise RuntimeError("Upload bridge tidak mengembalikan URL.")
        url = re.sub(r"^https?://tmpfiles\.org/(\d+/.+)$", r"https://tmpfiles.org/dl/\1", url)
        return url
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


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
        "SELECT user_id, chat_id, gki_branch, brand, COALESCE(su_variant, 'finasu'), COALESCE(output_fmt, 'zip'), COALESCE(boot_source, '') FROM gki_finasu_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return False, "not_found"
    uid, chat_id, gki_branch, brand, su_variant, output_fmt, boot_source = row
    su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
    if not override_quota:
        q_ok, reason, *_ = check_quota(EST_MIN_GKI)
        if not q_ok:
            db.execute("UPDATE gki_finasu_orders SET status='quota_hold' WHERE order_id=?", (oid,))
            db.commit()
            notify_admin_quota_exceeded("gki", oid, uid, f"{su_lbl} | {gki_branch} | {brand}", EST_MIN_GKI, reason)
            return True, "quota_hold"
    ok, code = trigger_gh_gki_finasu(
        oid,
        chat_id,
        gki_branch,
        brand,
        su_variant=su_variant,
        output_fmt=output_fmt,
        boot_source=boot_source,
    )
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
        w_gki = db.execute("SELECT order_id, chat_id, gki_branch, brand, COALESCE(su_variant, 'finasu') FROM gki_finasu_orders WHERE status='quota_wait' ORDER BY rowid ASC LIMIT 1").fetchone()
        if w_gki:
            goid, gchat, gbr, gbrand, gsu = w_gki
            gsu_lbl = GKI_SU_LABELS.get(gsu, "FinaSU")
            ok, st = start_gki_finasu_order(goid)
            if ok and st == "started":
                bot.send_message(gchat, f"✅ Kuota server sudah reset! Order GKI {gsu_lbl} *#{goid}* ({gbr} | {gbrand}) sekarang mulai di-build (±15 menit).", parse_mode="Markdown")
                bot.send_message(ADMIN_ID, f"🔄 Auto-jalan GKI {gsu_lbl} Order #{goid} setelah kuota reset.")
    if check_quota(EST_MIN_BUILD)[0]:
        db.execute("UPDATE orders_v3 SET status='queued' WHERE status='quota_wait'")
        db.commit()

    active = get_gh_active_runs()
    if active >= MAX_CONCURRENT_BUILDS:
        return False
    row = db.execute(
        "SELECT order_id, user_id, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, "
        "COALESCE(commit_sha, ''), COALESCE(device_profile, '{}'), COALESCE(rom_family, ''), "
        "COALESCE(output_fmt, 'zip'), COALESCE(boot_source, '') "
        "FROM orders_v3 WHERE status='queued' ORDER BY COALESCE(priority, 0) DESC, rowid ASC LIMIT 1"
    ).fetchone()
    if not row:
        return False
    oid, uid, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, commit_sha, device_profile, rom_family, output_fmt, boot_source = row
    if not override_quota:
        q_ok, reason, *_ = check_quota(EST_MIN_BUILD)
        if not q_ok:
            db.execute("UPDATE orders_v3 SET status='quota_hold' WHERE order_id=?", (oid,))
            db.commit()
            notify_admin_quota_exceeded("build", oid, uid, f"{label} | {mode} | {brand}", EST_MIN_BUILD, reason)
            return False
    ok, code = trigger_gh_build(
        oid,
        chat_id,
        repo,
        branch,
        defconfig,
        image,
        mode,
        brand,
        codename=codename or "device",
        label=label or "",
        commit_sha=commit_sha,
        device_profile=device_profile,
        rom_family=rom_family,
        output_fmt=output_fmt,
        boot_source=boot_source,
    )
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
        "SELECT user_id, chat_id, label, repo, branch, defconfig, image, mode, brand, amount, COALESCE(priority, 0), COALESCE(rom_info, '-') FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, label, repo, branch, defconfig, image, mode, brand, amt, prio, rom_info = row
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
    stars = idr_to_stars(amt)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:build:{oid}"))
    if bal >= w_amt:
        kb.add(InlineKeyboardButton(f"💳 Bayar Saldo (Hemat → {fmt_coin(w_amt)} | Saldo {fmt_coin(bal)})", callback_data=f"paybal:build:{oid}"))
    prio_txt = "⚡ Fast Track" if prio else "Reguler"
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            chat_id,
            q,
            caption=(
                f"Order *#{oid}* siap diproses!\n"
                f"Device: {label}\n"
                f"ROM: `{rom_info[:80]}`\n"
                f"Mode: *{mode.upper()}* | Jalur: *{prio_txt}*\n"
                f"Brand: *{brand}*\n"
                f"Total: *{fmt_coin(amt, strip_unique=True)}* (Transfer QRIS: *Rp{amt:,}*)\n"
                f"Total Coin Wallet: *{fmt_coin(w_amt)}* _(hemat {fmt_coin(max(0, ((amt // 1000) * 1000) - w_amt))} | Saldo: {fmt_coin(bal)})_\n"
                f"Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_\n\n"
                "⚠️ Jika transfer QRIS, nominal *HARUS persis sampai 3 digit terakhir*, lalu kirim foto bukti transfer (atau klik *Bayar Stars / Saldo*).\n"
                "⚠️ *Disclaimer:* Wajib backup `boot.img` / `init_boot.img` original sebelum flash hasil recompile."
            ),
            parse_mode="Markdown",
            reply_markup=kb,
        )


def _async_search_and_notify_admin(oid: str, uid: int, st_snap: dict):
    codename = st_snap["codename"]
    rom_type = st_snap.get("rom_type", "other")
    rom_lbl = ROM_TYPE_MAP.get(rom_type, ("Lainnya", ()))[0]
    rom_info = st_snap.get("rom_info", "-")
    kernel_ver = st_snap.get("kernel_ver", "")
    kver_lbl = KERNEL_VERSION_MAP.get(kernel_ver, kernel_ver or "Auto")
    cands = []
    search_err = ""
    try:
        cands = search_github_candidates(codename, rom_type=rom_type, rom_info=rom_info, kernel_ver=kernel_ver)
    except Exception as e:
        search_err = str(e)[:120]
    kb = InlineKeyboardMarkup()
    cand_lines = []
    if cands:
        pending_candidates[oid] = cands
        for idx, cinfo in enumerate(cands):
            rp = cinfo["repo"]
            br = cinfo["branch"]
            sha7 = cinfo["sha"][:7]
            dc = cinfo["defconfig"]
            im = cinfo["image"]
            sc = cinfo["score"]
            rsn = ", ".join(cinfo["reasons"][:5])
            cand_lines.append(
                f"{idx+1}. *[Skor {sc}]* `{rp}` (`{br}` @ `{sha7}`)\n"
                f"   `{dc}` | `{im}` — {rsn}"
            )
            kb.add(InlineKeyboardButton(f"Pilih #{idx+1} (Skor {sc}): {rp} ({br})", callback_data=f"pickcand:{oid}:{idx}"))
    if cand_lines:
        cand_text = "\n*Kandidat Lolos Penyaring Ketat (wajib cek & klik):*\n" + "\n".join(cand_lines) + "\n"
    elif search_err:
        cand_text = f"\n_(Pencarian otomatis gagal: `{search_err}`)_\n"
    else:
        cand_text = "\n_(Tidak ada kandidat yang lolos penyaring ketat GitHub)_\n"
    try:
        bot.send_message(
            ADMIN_ID,
            f"REQUEST CODENAME BARU — Order #{oid}\n"
            f"User: {uid}\n"
            f"Codename: `{codename}` | ROM: *{rom_lbl}* | Kernel Stock: *{kver_lbl}*\n"
            f"ROM/Kernel Info: {rom_info}\n"
            f"Mode: {st_snap['mode']} | Brand: {st_snap['brand']} | Harga: Rp{st_snap['amount']:,}\n"
            f"{cand_text}\n"
            f"Atau set manual:\n"
            f"`/setrepo {oid} owner/repo branch defconfig Image.gz`",
            parse_mode="Markdown",
            reply_markup=kb if cands else None,
        )
    except Exception:
        pass


def create_order_and_proceed(uid: int, chat_id: int, st: dict, username: str = ""):
    oid = f"AX{int(time.time()) % 100000}"
    has_repo = bool(st.get("repo"))
    status = "waiting_payment" if has_repo else "waiting_repo"
    rom_family = (st.get("rom_type") or "").strip().lower()
    if not rom_family and st.get("rom_info"):
        rom_family = infer_rom_family_from_text(st.get("rom_info", ""))
    cat_sha, cat_prof = get_device_meta(st["codename"], rom_family=rom_family) if has_repo else ("", "{}")
    eff_prof = nonempty_profile(st.get("device_profile")) or nonempty_profile(cat_prof) or "{}"
    db.execute(
        """INSERT INTO orders_v3(
            order_id, user_id, chat_id, codename, label, rom_info, repo, branch,
            defconfig, image, mode, brand, amount, status, priority, commit_sha, device_profile, rom_family,
            output_fmt, boot_source
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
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
            st.get("commit_sha") or cat_sha,
            eff_prof,
            rom_family,
            st.get("output_fmt", "zip"),
            st.get("boot_source", ""),
        ),
    )
    db.commit()

    if has_repo:
        send_qris_for_order(oid, username)
    else:
        st_snap = dict(st)
        user_state.pop(uid, None)
        bot.send_message(
            chat_id,
            f"Request Order *#{oid}* untuk codename `{st_snap['codename']}` sudah diteruskan ke admin.\n"
            "Bot sedang mencarikan kandidat kernel di latar belakang; setelah admin memilih source yang cocok, tagihan akan otomatis dikirim ke chat ini.",
            parse_mode="Markdown",
        )
        threading.Thread(
            target=_async_search_and_notify_admin,
            args=(oid, uid, st_snap),
            daemon=True,
        ).start()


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
    kb.add(InlineKeyboardButton("🛒 Toko Digital (Game, Pulsa, PLN, E-Wallet)", callback_data="tool:digi"))
    kb.add(InlineKeyboardButton("🎟️ Beli Voucher Masa Aktif Aurora Module", callback_data="tool:voucher"))
    kb.add(InlineKeyboardButton(f"🔥 GKI Built-in (FinaSU/BakaSU/KowSU/AuroraSU) - {fmt_coin(PRICE_AURORA)}", callback_data="tool:gkifinasu"))
    kb.add(InlineKeyboardButton(f"🧩 Smali Patcher (services.jar) - {fmt_coin(PRICE_SMALI)}", callback_data="tool:smali"))
    kb.add(InlineKeyboardButton(f"📦 Extract Partisi ROM - {fmt_coin(PRICE_EXTRACT)}", callback_data="tool:extract"))
    kb.add(InlineKeyboardButton("🌐 Modifikasi TCP Congestion (AnyKernel / Recompile)", callback_data="tool:tcptweak"))
    kb.add(InlineKeyboardButton("🏷️ Rebrand boot.img In-Place (Gratis)", callback_data="tool:rebrandboot"))
    kb.add(InlineKeyboardButton(f"🧹 Create Clean boot.img (Unroot) - {fmt_coin(PRICE_CLEAN_BOOT)}", callback_data="tool:cleanboot"))
    kb.row(
        InlineKeyboardButton("🔍 Cek boot.img (Gratis)", callback_data="tool:cekboot"),
        InlineKeyboardButton("👤 Profil & Referral", callback_data="tool:profile"),
    )
    kb.add(InlineKeyboardButton("🪙 Top-Up Coin Wallet", callback_data="tool:wallet"))

    text = (
        "⚡ *AuroraX Kernel Builder*\n"
        "_Kernel (< 5.10 & GKI > 5.10 FinaSU Built-in), Smali Patcher & Extract ROM_\n\n"
        f"🪙 *Daftar Harga (1 Coin = Rp{COIN_IDR_RATE:,}):*\n"
        f"• Extract Partisi ROM `.zip`: `{fmt_coin(PRICE_EXTRACT)}`\n"
        f"• Create Clean `boot.img` / `init_boot.img`: `{fmt_coin(PRICE_CLEAN_BOOT)}`\n"
        f"• Smali Patcher: `{fmt_coin(PRICE_SMALI)}` (Deodex) / `{fmt_coin(PRICE_SMALI_DEODEX)}` (Auto-Deodex `.vdex`/`.zip`)\n"
        f"• Kernel / FinaSU Built-in (*AuroraX*): `{fmt_coin(PRICE_AURORA)}`\n"
        f"• Kernel / FinaSU Built-in (*Custom Brand*): `{fmt_coin(PRICE_CUSTOM_BRAND)}`\n"
        f"• Kernel *Samsung* (AnyKernel3): `{fmt_coin(PRICE_SAMSUNG_AURORA)}` / Custom `{fmt_coin(PRICE_SAMSUNG_CUSTOM)}`\n"
        f"• Opsi Output *Odin `.tar`* (Samsung One UI): `+{fmt_coin(PRICE_ODIN_TAR)}`\n"
        "• Voucher Masa Aktif *Aurora Module*: _Khusus Admin Terdaftar_\n"
        f"• Opsi Fast Track Antrean: `+{fmt_coin(PRICE_PRIORITY)}`\n\n"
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


def ask_mode(chat_id: int, label: str, msg_id: int = None, note: str = ""):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("FolkPatch / APatch / Aster (KALLSYMS_ALL)", callback_data="pickmode:folkpatch"))
    kb.add(InlineKeyboardButton("KernelSU-Next Legacy (KSUN Stable v3.4.0)", callback_data="pickmode:ksun"))
    kb.add(InlineKeyboardButton("BakaSU Legacy (4.14–5.4, Manual Hook)", callback_data="pickmode:bakasu"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    extra = f"\n\n{note}" if note else ""
    text = f"Target: *{label}*{extra}\n\nPilih mode build:"
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_kernel_version(chat_id: int, codename: str, rom_lbl: str, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    btns = [InlineKeyboardButton(lbl, callback_data=f"reqkver:{kv}") for kv, lbl in KERNEL_VERSIONS]
    for i in range(0, len(btns), 2):
        kb.row(*btns[i : i + 2])
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = (
        f"📱 Device: `{codename}` | ROM: *{rom_lbl}*\n\n"
        "Pilih *versi kernel stock* HP Anda (cek di _Pengaturan → Tentang Ponsel → Versi Kernel_ atau lewat `/cekboot`):"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def is_samsung_state(st: dict) -> bool:
    if (st.get("rom_type") or "").lower() == "oneui":
        return True
    return classify_device_brand(st.get("codename", ""), st.get("label", ""), st.get("repo", "")) == "samsung"


def ask_tcp_algo(chat_id: int, st: dict, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("🚀 BBR (⭐ Rekomendasi — 4G/5G & Gaming)", callback_data="ordtcp:bbr"))
    kb.add(InlineKeyboardButton("📶 Westwood (Stabil di Sinyal Naik-Turun)", callback_data="ordtcp:westwood"))
    kb.row(
        InlineKeyboardButton("🛡️ Cubic (Standar)", callback_data="ordtcp:cubic"),
        InlineKeyboardButton("🎯 Vegas (Low Latency)", callback_data="ordtcp:vegas"),
    )
    kb.row(
        InlineKeyboardButton("⚡ HTCP (Wi-Fi/5G)", callback_data="ordtcp:htcp"),
        InlineKeyboardButton("🧱 Reno (Klasik)", callback_data="ordtcp:reno"),
    )
    kb.add(InlineKeyboardButton("⏭️ Bawaan Kernel (Tanpa Ubah TCP)", callback_data="ordtcp:default"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:brand"))
    text = (
        f"Target: *{st['label']}*\n"
        f"Mode: *{st['mode'].upper()}* | Brand: *{st['brand']}*\n\n"
        "🌐 *Pilih TCP Congestion Algorithm (Gratis — Ditanam di Kernel):*\n"
        "⭐ *Rekomendasi Terbaik:* *`BBR`* (Google BBR + `fq` qdisc) — paling kencang & stabil untuk jaringan seluler 4G/5G dan gaming.\n"
        "• *`Westwood`* — alternatif terbaik bila sering di area sinyal naik-turun.\n"
        "• *`Cubic`* — standar default Android/Linux.\n\n"
        "Pilih algoritma yang ingin dikunci sebagai default kernel:"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_output_format(chat_id: int, st: dict, msg_id: int = None):
    base = st["brand_base_amount"]
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"📦 AnyKernel3 .zip (Standar) — {fmt_coin(base)}", callback_data="outfmt:zip"))
    kb.add(InlineKeyboardButton(f"📲 Odin .tar Siap Flash (+{fmt_coin(PRICE_ODIN_TAR)}) — {fmt_coin(base + PRICE_ODIN_TAR)}", callback_data="outfmt:tar"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:brand"))
    text = (
        f"Target: *{st['label']}*\n"
        f"Mode: *{st['mode'].upper()}* | Brand: *{st['brand']}*\n\n"
        "📱 *Pilih Format Output Khusus Samsung:*\n"
        "• *AnyKernel3 `.zip`* — flash lewat TWRP / Franco Kernel Manager.\n"
        f"• *Odin `.tar` (`+{fmt_coin(PRICE_ODIN_TAR)}`)* — auto-repack ke `boot.img` stock Anda menjadi `.tar` siap flash di slot *AP* Odin (tetap dapat `.zip` cadangan).\n\n"
        "_Untuk opsi Odin `.tar`, Anda akan diminta kirim `boot.img` / `boot.img.lz4` bawaan HP._"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_brand(chat_id: int, msg_id: int, st: dict):
    is_sam = is_samsung_state(st)
    p_aur = PRICE_SAMSUNG_AURORA if is_sam else PRICE_AURORA
    p_cus = PRICE_SAMSUNG_CUSTOM if is_sam else PRICE_CUSTOM_BRAND
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"Pakai Brand AuroraX - {fmt_coin(p_aur)}", callback_data="brand:aurora"))
    kb.add(InlineKeyboardButton(f"Custom Brand (Nama Sendiri) - {fmt_coin(p_cus)}", callback_data="brand:custom"))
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
    kb.add(InlineKeyboardButton(f"🐢 Antrean Reguler - {fmt_coin(base)}", callback_data="prio:0"))
    kb.add(InlineKeyboardButton(f"⚡ Fast Track (Prioritas #1) - {fmt_coin(base + PRICE_PRIORITY)}", callback_data="prio:1"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:brand"))
    text = f"Target: *{st['label']}*\nMode: *{st['mode'].upper()}* | Brand: *{st['brand']}*\n\nPilih jalur antrean build:"
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def persistent_bottom_kb() -> ReplyKeyboardMarkup:
    rkb = ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    rkb.row(KeyboardButton("⚡ Buka Menu Utama"))
    rkb.row(KeyboardButton("👤 Profil & Referral"), KeyboardButton("🎟️ Beli Voucher"))
    return rkb


def register_bot_commands():
    try:
        bot.set_my_commands([
            BotCommand("start", "⚡ Buka Menu Utama"),
            BotCommand("profile", "👤 Profil, Saldo & Referral"),
            BotCommand("myorders", "📦 Riwayat & Ambil Ulang File"),
            BotCommand("toko", "🛒 Toko Digital (Game, Pulsa, PLN, E-Wallet)"),
            BotCommand("voucher", "🎟️ Beli Voucher Masa Aktif Aurora Module"),
            BotCommand("klaim", "🔑 Klaim Akses AuroraX Installer (Member)"),
            BotCommand("finasu", "🔥 GKI Built-in (FinaSU/BakaSU/KowSU/AuroraSU)"),
            BotCommand("smali", "🧩 Smali Patcher + Auto-Deodex"),
            BotCommand("extract", "📦 Extract Partisi ROM"),
            BotCommand("lz4", "🗜️ Extract .lz4 → .img Samsung (Gratis)"),
            BotCommand("totar", "📲 Bungkus .img → .tar Siap Odin (Gratis)"),
            BotCommand("tcptweak", "🌐 Modifikasi TCP Congestion (BBR/Westwood/dll)"),
            BotCommand("rebrandboot", "🏷️ Rebrand nama kernel di boot.img (tanpa recompile)"),
            BotCommand("cleanboot", f"🧹 Create Clean boot.img / init_boot.img ({fmt_coin(PRICE_CLEAN_BOOT)})"),
            BotCommand("cekboot", "🔍 Cek boot.img / AnyKernel3 (Gratis)"),
            BotCommand("cekstack", "🩺 Cek Konflik Modul Root (Gratis)"),
            BotCommand("paysupport", "🛟 Bantuan Pembayaran & Refund"),
            BotCommand("terms", "📜 Syarat & Ketentuan Layanan"),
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


@bot.message_handler(commands=["paysupport"])
def cmd_paysupport(msg):
    bot.reply_to(
        msg,
        "🛟 *Bantuan Pembayaran & Refund (Telegram Stars / QRIS / Wallet)*\n\n"
        "Jika mengalami kendala pembayaran, build gagal, atau ingin mengajukan refund:\n"
        "1. Cek riwayat & kode order Anda lewat `/myorders`.\n"
        "2. Untuk pembayaran *Telegram Stars*, jika build gagal di server, Stars dapat dikembalikan langsung ke akun Telegram Anda (`refundStarPayment`).\n"
        "3. Untuk pembayaran *QRIS / Wallet*, refund dikembalikan ke Saldo Wallet bot.\n\n"
        "📩 Hubungi admin dengan menyertakan *Order ID* Anda (misal `#AX12345` / `#GF12345`) untuk penanganan cepat.",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["terms"])
def cmd_terms(msg):
    bot.reply_to(
        msg,
        "📜 *Syarat & Ketentuan Layanan (Terms of Service)*\n\n"
        "1. *Produk Digital:* Seluruh layanan (Recompile Kernel, GKI Built-in SU, Smali Patcher, Extract Partisi ROM, Custom Brand) adalah layanan pemrosesan file digital otomatis.\n"
        "2. *Kewajiban Backup:* Pengguna WAJIB mem-backup `boot.img` / `init_boot.img` original sebelum melakukan flash. Risiko kesalahan instalasi / ketidakcocokan ROM ditanggung pengguna.\n"
        "3. *Kebijakan Refund:* Jika proses build/ekstraksi gagal di sisi server, pengguna berhak mendapatkan pengembalian penuh (*Telegram Stars* untuk pembayaran Stars, atau *Saldo Wallet* untuk QRIS/Wallet). Order yang sudah berhasil di-build & terkirim tidak dapat di-refund.\n"
        "4. *Bantuan:* Gunakan `/paysupport` kapan saja untuk kendala pembayaran atau refund.",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["start", "kernel", "menu"])
def menu(msg):
    uid = msg.from_user.id
    user_state.pop(uid, None)
    ref_id = 0
    parts = (msg.text or "").split()
    if len(parts) >= 2 and parts[1].lower() in ("klaim", "klaimakses"):
        from aurorax.license_api import handle_member_claim

        handle_member_claim(bot, msg, get_setting)
        return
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
        f"• Saldo Wallet Aktif: *🪙 {fmt_coin(bal)}*\n"
        f"• Diundang oleh: {upline_txt}\n\n"
        f"🤝 *Statistik Referral (Komisi {REFERRAL_PCT}%):*\n"
        f"• Teman Diundang: *{ref_count} orang*\n"
        f"• Total Komisi Masuk: *🪙 {fmt_coin(ref_earned)}*\n"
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
        InlineKeyboardButton("🪙 1 Coin (Rp10.000)", callback_data="topup:10000"),
        InlineKeyboardButton("🪙 2.5 Coin (Rp25.000)", callback_data="topup:25000"),
    )
    kb.row(
        InlineKeyboardButton("🪙 5 Coin (Rp50.000)", callback_data="topup:50000"),
        InlineKeyboardButton("🪙 10 Coin (Rp100.000)", callback_data="topup:100000"),
    )
    kb.add(InlineKeyboardButton("🪙 25 Coin (Rp250.000)", callback_data="topup:250000"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        f"🪙 *Saldo Coin & Program Referral*\n"
        f"_Kurs: 1 Coin = Rp{COIN_IDR_RATE:,}_\n\n"
        f"• Saldo Anda saat ini: *🪙 {fmt_coin(bal)}*\n"
        f"• Pembayaran pakai Coin Wallet berjalan *otomatis 24/7* + *DISKON {fmt_coin(WALLET_DISCOUNT)}* & bebas kode unik untuk layanan Kernel/FinaSU/Smali!\n\n"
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
    if base_amt not in (10000, 25000, 50000, 100000, 250000):
        return
    amt = with_unique_code(base_amt)
    tid = f"TP{int(time.time()) % 100000}"
    db.execute("INSERT INTO topups VALUES (?,?,?,?,?)", (tid, uid, c.message.chat.id, amt, "waiting_payment"))
    db.commit()
    user_state[uid] = {"step": "wait_topup_proof", "topup_id": tid}
    bot.answer_callback_query(c.id, "Membuat tagihan Top-Up Coin...")
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            c.message.chat.id,
            q,
            caption=(
                f"🪙 *Top-Up Coin Wallet #{tid}*\n"
                f"• Paket: *{fmt_coin(base_amt)}*\n"
                f"• Total Transfer QRIS (kode unik): *Rp{amt:,}*\n"
                "_(Seluruh nominal termasuk kode unik akan dikonversi masuk ke saldo Coin Anda)_\n\n"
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
        "🪙 TOP-UP COIN WALLET BERHASIL!",
        tid,
        uid,
        f"Top-Up Wallet (`{fmt_coin(nominal)}`)",
        f"Coin otomatis masuk & siap dipakai (Diskon {fmt_coin(WALLET_DISCOUNT)}/order) ⚡",
    )
    bot.send_message(chat_id, f"✅ Top-Up *#{tid}* sebesar *🪙 {fmt_coin(amt)}* (`Rp{amt:,}`) berhasil! Saldo Anda sekarang: *🪙 {fmt_coin(get_balance(uid))}*.", parse_mode="Markdown")
    bot.edit_message_caption(f"Top-Up #{tid} APPROVED (+{fmt_coin(amt)} / Rp{amt:,}).", c.message.chat.id, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:gkibrand")
def cb_gkibrand(c):
    user_state[c.from_user.id] = {"step": "wait_gki_brand"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    bot.edit_message_text(
        f"🏷️ *Generator Modul Custom Brand GKI* (`{fmt_coin(PRICE_GKI_BRAND)}`)\n"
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


@bot.callback_query_handler(func=lambda c: c.data.startswith("cbadm:"))
def cleanboot_admin_cb(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, act, oid = c.data.split(":")
    row = db.execute("SELECT user_id, chat_id, amount, status FROM clean_boot_orders WHERE order_id=?", (oid,)).fetchone()
    if not row or row[3] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    uid, chat_id, amt, _ = row
    if act == "no":
        db.execute("UPDATE clean_boot_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"❌ Order Clean IMG *#{oid}* ditolak admin.", parse_mode="Markdown")
        return bot.edit_message_caption(f"Order Clean IMG #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    db.execute("UPDATE clean_boot_orders SET status='paid' WHERE order_id=?", (oid,))
    db.commit()
    reward_referrer(uid, amt)
    bot.edit_message_caption(f"Order Clean IMG #{oid} APPROVED — sedang diproses.", c.message.chat.id, c.message.message_id)
    threading.Thread(target=deliver_clean_boot_order, args=(oid, "qris"), daemon=True).start()


def build_voucher_menu(username: str) -> tuple[str, InlineKeyboardMarkup]:
    is_vadm = is_voucher_admin(username or "")
    kb = InlineKeyboardMarkup()
    if is_vadm:
        kb.row(
            InlineKeyboardButton(f"1 Voucher ({fmt_coin(PRICE_VOUCHER_ADMIN_RETAIL)})", callback_data="vbuy:1"),
            InlineKeyboardButton(f"2 Voucher ({fmt_coin(PRICE_VOUCHER_ADMIN_RETAIL * 2)})", callback_data="vbuy:2"),
        )
        kb.row(
            InlineKeyboardButton(f"5 Voucher ({fmt_coin(PRICE_VOUCHER_ADMIN_BULK * 5)})", callback_data="vbuy:5"),
            InlineKeyboardButton(f"10 Voucher ({fmt_coin(PRICE_VOUCHER_ADMIN_BULK * 10)})", callback_data="vbuy:10"),
        )
        kb.row(
            InlineKeyboardButton(f"15 Voucher ({fmt_coin(PRICE_VOUCHER_ADMIN_BULK * 15)})", callback_data="vbuy:15"),
            InlineKeyboardButton(f"20 Voucher ({fmt_coin(PRICE_VOUCHER_ADMIN_BULK * 20)})", callback_data="vbuy:20"),
        )
        kb.add(InlineKeyboardButton(f"🔥 Paket 25 Voucher — {fmt_coin(PRICE_VOUCHER_ADMIN_25)}", callback_data="vbuy:25"))
        kb.add(InlineKeyboardButton("✏️ Input Jumlah Custom (1–24)", callback_data="vbuy:custom"))
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
        uname_disp = f"`@{(username or '').lstrip('@')}`"
        text = (
            "🎟️ *Voucher Masa Aktif Aurora Module*\n"
            f"👑 *Status Akun:* Admin Terdaftar ({uname_disp})\n\n"
            f"🪙 *Daftar Harga Khusus Admin (1 Coin = Rp{COIN_IDR_RATE:,}):*\n"
            f"• Ecer (1–4 voucher): `{fmt_coin(PRICE_VOUCHER_ADMIN_RETAIL)}` / voucher\n"
            f"• Paket 5–24 voucher: `{fmt_coin(PRICE_VOUCHER_ADMIN_BULK)}` / voucher\n"
            f"• Paket 25 voucher: `{fmt_coin(PRICE_VOUCHER_ADMIN_25)}` (`{fmt_coin(PRICE_VOUCHER_ADMIN_25 // 25)}` / voucher)\n\n"
            "Pilih paket atau jumlah voucher di bawah:"
        )
    else:
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
        text = (
            "🔒 *Akses Dibatasi — Voucher Masa Aktif Aurora Module*\n\n"
            "Layanan pembelian *Voucher Masa Aktif Aurora Module* hanya tersedia untuk *Admin terdaftar*.\n"
            "Akun Anda saat ini belum memiliki status Admin.\n\n"
            "Silakan hubungi owner/admin utama untuk mendaftarkan username Anda."
        )
    return text, kb


def notify_owner_voucher_paid(oid: str, pay_method: str, proof_file_id: str = ""):
    row = db.execute(
        "SELECT user_id, chat_id, username, role, qty, unit_price, amount, status FROM voucher_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, _, uname, role, qty, unit_price, amt, _ = row
    uname_lbl = f"@{uname}" if uname else "(tanpa username)"
    role_lbl = "👑 Admin" if role == "admin" else "👤 User Biasa"
    _, _, tier_lbl = calc_voucher_price(qty, role == "admin")
    header = "🎟️ [BUKTI QRIS] ORDER VOUCHER AURORA MODULE" if proof_file_id else "🎟️ [LUNAS] ORDER VOUCHER AURORA MODULE"
    body = (
        f"{header}\n\n"
        f"• Order ID: #{oid}\n"
        f"• Pembeli: {uname_lbl} (ID: {uid})\n"
        f"• Status: {role_lbl}\n"
        f"• Paket: {qty} Voucher ({tier_lbl} @ Rp{unit_price:,})\n"
        f"• Total Bayar: Rp{amt:,}\n"
        f"• Metode: {pay_method}\n\n"
        "Silakan input voucher manual di server Anda, lalu klik tombol Done / Approved di bawah."
    )
    kb = InlineKeyboardMarkup()
    if proof_file_id:
        kb.row(
            InlineKeyboardButton("✅ Done / Approved", callback_data=f"vadm:done:{oid}"),
            InlineKeyboardButton("❌ Tolak", callback_data=f"vadm:reject:{oid}"),
        )
        bot.send_photo(ADMIN_ID, proof_file_id, caption=body, reply_markup=kb)
    else:
        kb.add(InlineKeyboardButton("✅ Done / Approved (Sudah Diinput)", callback_data=f"vadm:done:{oid}"))
        kb.add(InlineKeyboardButton("💸 Refund ke User", callback_data=f"refund:voucher:{oid}"))
        bot.send_message(ADMIN_ID, body, reply_markup=kb)


def create_voucher_order_and_invoice(uid: int, chat_id: int, username: str, qty: int):
    uname = (username or "").lstrip("@")
    is_vadm = is_voucher_admin(uname)
    if not is_vadm:
        bot.send_message(
            chat_id,
            "🔒 *Akses Ditolak.*\nLayanan pembelian Voucher Masa Aktif Aurora Module khusus *Admin terdaftar*.",
            parse_mode="Markdown",
        )
        return
    unit_price, base_total, tier_lbl = calc_voucher_price(qty, True)
    qris_amt = with_unique_code(base_total)
    oid = f"AV{int(time.time()) % 100000}"
    if db.execute("SELECT 1 FROM voucher_orders WHERE order_id=?", (oid,)).fetchone():
        oid = f"AV{int(time.time()) % 100000}{random.randint(10, 99)}"
    role = "admin" if is_vadm else "user"
    db.execute(
        """INSERT INTO voucher_orders(order_id, user_id, chat_id, username, role, qty, unit_price, amount, pay_method, status, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (oid, uid, chat_id, uname, role, qty, unit_price, qris_amt, "", "waiting_payment", int(time.time())),
    )
    db.commit()
    user_state[uid] = {"step": "wait_voucher_proof", "order_id": oid}
    bal = get_balance(uid)
    stars = idr_to_stars(base_total)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:voucher:{oid}"))
    if bal >= base_total:
        kb.add(InlineKeyboardButton(f"💳 Bayar Instan Pakai Coin ({fmt_coin(base_total)})", callback_data=f"paybal:voucher:{oid}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Voucher", callback_data="tool:voucher"))
    role_line = f"Status: *👑 Admin* (`{tier_lbl}`)\n" if is_vadm else ""
    caption = (
        f"🎟️ *Invoice Voucher Masa Aktif Aurora Module — #{oid}*\n\n"
        f"{role_line}"
        f"• Jumlah: *{qty} Voucher* (`{fmt_coin(unit_price)}` / voucher)\n"
        f"• Total Coin Wallet: *{fmt_coin(base_total)}* (Saldo Anda: `{fmt_coin(bal)}`)\n"
        f"• Total Transfer QRIS (kode unik): *Rp{qris_amt:,}*\n"
        f"• Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_\n\n"
        "⚠️ Jika transfer QRIS, *HARUS persis sampai 3 digit terakhir*, lalu kirim foto bukti transfer ke chat ini (atau klik *Bayar Stars / Saldo*)."
    )
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(chat_id, q, caption=caption, parse_mode="Markdown", reply_markup=kb)


def build_tcptweak_menu() -> tuple[str, InlineKeyboardMarkup]:
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("📦 Patch AnyKernel3 .zip Existing (Instan & Gratis)", callback_data="tcpmode:existing"))
    kb.add(InlineKeyboardButton("🔨 Recompile Kernel Baru (Brand AuroraX / Custom)", callback_data="tcpmode:recompile"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    text = (
        "🌐 *Modifikasi TCP Congestion Algorithm*\n\n"
        "Tingkatkan stabilitas sinyal, throughput 4G/5G, dan kurangi latency/ping gaming dengan mengubah algoritma TCP Congestion kernel (misal *BBR*, *Westwood*, *Cubic*, *Vegas*, *HTCP*).\n\n"
        "Pilih metode yang diinginkan:\n"
        "1️⃣ *Patch AnyKernel3 `.zip` Existing (Instan):* kirim file AnyKernel3 `.zip` Anda → bot memindai algoritma TCP yang tersedia di kernel, memberi ⭐ rekomendasi terbaik, lalu memodifikasi AnyKernel3 `.zip` + modul pendamping.\n"
        "2️⃣ *Recompile Kernel Baru (AuroraX / Custom Brand):* bangun ulang kernel dari source dan tanam langsung *BBR / Westwood / dll* sebagai `CONFIG_DEFAULT_TCP_CONG` di dalam kernel!"
    )
    return text, kb


@bot.message_handler(commands=["tcptweak"])
def cmd_tcptweak(msg):
    user_state.pop(msg.from_user.id, None)
    text, kb = build_tcptweak_menu()
    bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "tool:tcptweak")
def cb_tcptweak_menu(c):
    user_state.pop(c.from_user.id, None)
    text, kb = build_tcptweak_menu()
    bot.answer_callback_query(c.id)
    try:
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        bot.send_message(c.message.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("tcpmode:"))
def cb_tcptweak_mode(c):
    uid = c.from_user.id
    mode = c.data.split(":", 1)[1]
    bot.answer_callback_query(c.id)
    if mode == "existing":
        user_state[uid] = {"step": "wait_tcp_ak3"}
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:tcptweak"))
        txt = (
            "📦 *Patch AnyKernel3 `.zip` Existing — TCP Congestion*\n\n"
            "Kirim file *AnyKernel3 `.zip`* Anda (maks. 65 MB) langsung ke chat ini.\n\n"
            "Bot akan memindai isi kernel untuk mendeteksi algoritma TCP yang sudah tersedia (`bbr`, `westwood`, `cubic`, dll) dan merekomendasikan pilihan terbaik sebelum memodifikasi ZIP!"
        )
        try:
            bot.edit_message_text(txt, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
        except Exception:
            bot.send_message(c.message.chat.id, txt, parse_mode="Markdown", reply_markup=kb)
    elif mode == "recompile":
        user_state.pop(uid, None)
        text, kb = build_main_menu(0)
        tip = (
            "🔨 *Recompile Kernel Baru + TCP Congestion Custom*\n"
            "_Pilih merk/device (atau Request Codename) di bawah. Setelah pilih Brand (AuroraX / Custom), bot akan menampilkan menu pilih *TCP Congestion Algorithm* (BBR / Westwood / Cubic / Vegas / HTCP) untuk dikunci langsung di kernel!_\n\n"
        )
        try:
            bot.edit_message_text(tip + text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
        except Exception:
            bot.send_message(c.message.chat.id, tip + text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("ak3tcp:"))
def cb_ak3_apply_tcp(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "pick_ak3_tcp" or not st.get("ak3_tmp_path"):
        return bot.answer_callback_query(c.id, "Sesi habis, kirim ulang AnyKernel3 .zip via /tcptweak.", show_alert=True)
    algo = c.data.split(":", 1)[1].strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{2,16}", algo):
        return bot.answer_callback_query(c.id, "Algoritma tidak valid.", show_alert=True)
    tmp_path = st["ak3_tmp_path"]
    tmp_dir = st.get("ak3_tmp_dir", "")
    orig_name = st.get("ak3_name", "AnyKernel3.zip")
    user_state.pop(uid, None)
    bot.answer_callback_query(c.id, f"Memodifikasi AnyKernel3 untuk TCP {algo.upper()}...")
    try:
        with open(tmp_path, "rb") as f:
            raw_zip = f.read()
        patched_zip = patch_anykernel_tcp_zip(raw_zip, algo)
        mod_zip = build_tcp_module_zip_bytes(algo)
        base_n = orig_name[:-4] if orig_name.lower().endswith(".zip") else orig_name
        out_ak3 = f"{base_n}-TCP-{algo.upper()}.zip"
        out_mod = f"AuroraX-TCP-{algo.upper()}-Module.zip"
        qdisc = "fq" if algo == "bbr" else "fq_codel"
        bot.send_document(
            c.message.chat.id,
            (out_ak3, io.BytesIO(patched_zip)),
            caption=(
                f"✅ *AnyKernel3 `.zip` Berhasil Dimodifikasi (TCP: `{algo.upper()}`)*\n"
                f"• File: `{out_ak3}`\n"
                f"• Qdisc: `{qdisc}` | TCP: `{algo}`\n"
                "• Disisipkan `ramdisk/overlay.d/init.aurorax_tcp.rc` + label `[TCP]` di `anykernel.sh`.\n\n"
                "Flash lewat TWRP / Franco Kernel Manager."
            ),
            parse_mode="Markdown",
        )
        bot.send_document(
            c.message.chat.id,
            (out_mod, io.BytesIO(mod_zip)),
            caption=(
                f"🧩 *Bonus Modul Pendamping (`{out_mod}`)*\n"
                "_Khusus Android 11–16 (header v3/v4 / tanpa ramdisk di boot.img): install modul ini di KernelSU / APatch / Magisk agar TCP "
                f"`{algo}` + `{qdisc}` dijamin 100% aktif otomatis saat boot!_"
            ),
            parse_mode="Markdown",
        )
        try:
            bot.edit_message_text(
                f"✅ Modifikasi TCP Congestion *`{algo.upper()}`* selesai! Kedua file sudah dikirim di bawah.",
                c.message.chat.id,
                c.message.message_id,
                parse_mode="Markdown",
            )
        except Exception:
            pass
    except Exception as e:
        bot.send_message(c.message.chat.id, f"❌ Gagal memodifikasi AnyKernel3 `.zip`: `{e}`", parse_mode="Markdown")
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


@bot.message_handler(commands=["totar"])
def cmd_totar(msg):
    user_state[msg.from_user.id] = {"step": "wait_totar_file"}
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    bot.send_message(
        msg.chat.id,
        "📲 *Bungkus `.img` → `.tar` Siap Flash Odin (Gratis)*\n\n"
        "Kirim file `.img` Anda (misal `boot.img`, hasil patch `folk_patched_*.img` / `apatch_patched_*.img`, `init_boot.img`, `recovery.img`, atau `vbmeta.img`).\n\n"
        "Bot otomatis menamai partisi di dalam arsip `.tar` (format `ustar` Odin) agar langsung dikenali di slot *AP* Odin!",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.message_handler(commands=["voucher"])
def cmd_voucher(msg):
    text, kb = build_voucher_menu(msg.from_user.username or "")
    bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)


def build_digi_categories() -> tuple[str, InlineKeyboardMarkup]:
    kb = InlineKeyboardMarkup()
    if not digi.is_configured():
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
        return (
            "🛒 *Toko Digital AuroraX*\n\n"
            "⏳ Katalog produk digital sedang dalam konfigurasi oleh admin.\n"
            "Silakan coba lagi beberapa saat lagi.",
            kb,
        )
    for key, lbl, _, _ in DIGIFLAZZ_CATEGORIES:
        kb.add(InlineKeyboardButton(lbl, callback_data=f"digicat:{key}:0"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    mode_note = "\n⚠️ _Mode Testing Digiflazz aktif._" if DIGIFLAZZ_TESTING else ""
    text = (
        "🛒 *Toko Digital AuroraX (Otomatis 24/7)*\n"
        f"_Kurs: 1 Coin = Rp{COIN_IDR_RATE:,} • Proses instan via API Digiflazz_{mode_note}\n\n"
        "Pilih kategori produk digital di bawah:"
    )
    return text, kb


def _render_digi_brands(cat_key: str, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    cat_info = DIGIFLAZZ_CAT_MAP.get(cat_key)
    cat_lbl = cat_info[0] if cat_info else cat_key
    ok, brands, err = digi.get_brands_for_category(cat_key)
    kb = InlineKeyboardMarkup()
    if not ok:
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Kategori", callback_data="tool:digi"))
        return f"❌ Gagal memuat daftar produk ({cat_lbl}): `{err}`", kb
    if not brands:
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Kategori", callback_data="tool:digi"))
        return f"Belum ada produk aktif pada kategori *{cat_lbl}* saat ini.", kb
    per_page = 12
    total_pages = max(1, (len(brands) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    start = page * per_page
    chunk = brands[start : start + per_page]
    btns = [InlineKeyboardButton(b[:26], callback_data=f"digibr:{cat_key}:{start + i}:0") for i, b in enumerate(chunk)]
    for i in range(0, len(btns), 2):
        kb.row(*btns[i : i + 2])
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"digicat:{cat_key}:{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"digicat:{cat_key}:{page + 1}"))
        kb.row(*nav)
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Kategori", callback_data="tool:digi"))
    return f"🛒 *{cat_lbl}*\nPilih brand / operator ({len(brands)} tersedia):", kb


def _render_digi_products(cat_key: str, brand_idx: int, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    ok, brands, err = digi.get_brands_for_category(cat_key)
    kb = InlineKeyboardMarkup()
    if not ok or brand_idx < 0 or brand_idx >= len(brands):
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"digicat:{cat_key}:0"))
        return f"Brand tidak ditemukan ({err or 'coba refresh'}).", kb
    brand = brands[brand_idx]
    ok2, prods, err2 = digi.get_products_for_brand(cat_key, brand)
    if not ok2 or not prods:
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"digicat:{cat_key}:0"))
        return f"Tidak ada produk aktif untuk *{brand}* ({err2}).", kb
    per_page = 8
    total_pages = max(1, (len(prods) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    start = page * per_page
    chunk = prods[start : start + per_page]
    for it in chunk:
        sku = it["sku"]
        if len(f"digisku:{sku}") > 64:
            continue
        nm = it["name"][:34]
        kb.add(InlineKeyboardButton(f"{nm} — {fmt_coin(it['sell_price'])}", callback_data=f"digisku:{sku}"))
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"digibr:{cat_key}:{brand_idx}:{page - 1}"))
        nav.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"digibr:{cat_key}:{brand_idx}:{page + 1}"))
        kb.row(*nav)
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Daftar Brand", callback_data=f"digicat:{cat_key}:0"))
    return (
        f"🛒 *{brand}*\n"
        f"_Menampilkan {len(prods)} produk aktif (1 Coin = Rp{COIN_IDR_RATE:,})._\n\n"
        "Pilih nominal / paket yang ingin dibeli:",
        kb,
    )


def _auto_refund_digi_order(oid: str, reason: str):
    row = db.execute(
        "SELECT user_id, chat_id, product_name, customer_no, buy_price, amount, pay_method, status FROM digi_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, pname, cno, buy_price, amt, pay_method, _ = row
    base_amt = (amt // 1000) * 1000 if (pay_method == "QRIS" and amt >= 1000) else amt
    with wallet_lock:
        db.execute("BEGIN IMMEDIATE")
        cur = db.execute(
            "UPDATE digi_orders SET status='refunded', digi_msg=? WHERE order_id=? AND status IN ('paid','processing')",
            (reason[:200], oid),
        )
        if cur.rowcount != 1:
            db.rollback()
            return
        db.commit()

    sp_row = db.execute("SELECT stars, charge_id FROM star_payments WHERE order_id=?", (oid,)).fetchone()
    ref_txt = ""
    if sp_row:
        stars_cnt, charge_id = sp_row
        try:
            bot.refund_star_payment(uid, charge_id)
            ref_txt = f"Sebanyak *{stars_cnt} ⭐ Telegram Stars* otomatis dikembalikan."
        except Exception:
            add_balance(uid, base_amt)
            ref_txt = f"Dana *{fmt_coin(base_amt)}* (`Rp{base_amt:,}`) dikembalikan ke *Coin Wallet* Anda."
    else:
        add_balance(uid, base_amt)
        ref_txt = f"Dana *🪙 {fmt_coin(base_amt)}* (`Rp{base_amt:,}`) otomatis dikembalikan ke *Coin Wallet* Anda (Saldo: *🪙 {fmt_coin(get_balance(uid))}*)."
    safe_p = pname.replace("`", "'")
    safe_r = reason.replace("`", "'")[:140]
    try:
        bot.send_message(
            chat_id,
            f"❌ *Transaksi Digital Gagal — Order #{oid}*\n\n"
            f"• Produk: `{safe_p}`\n"
            f"• Tujuan: `{cno}`\n"
            f"• Keterangan: `{safe_r}`\n\n"
            f"💸 {ref_txt}",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    try:
        bot.send_message(ADMIN_ID, f"[DIGIFLAZZ GAGAL + AUTO-REFUND] Order #{oid} | {pname} ({cno}) | User {uid} | Reason: {reason[:120]}")
    except Exception:
        pass


def _finish_digi_success(oid: str, sn: str, msg_txt: str):
    row = db.execute(
        "SELECT user_id, chat_id, product_name, customer_no, amount, status FROM digi_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return
    uid, chat_id, pname, cno, amt, _ = row
    with wallet_lock:
        db.execute("BEGIN IMMEDIATE")
        cur = db.execute(
            "UPDATE digi_orders SET status='done', sn=?, digi_msg=? WHERE order_id=? AND status IN ('paid','processing')",
            (sn[:250], msg_txt[:200], oid),
        )
        if cur.rowcount != 1:
            db.rollback()
            return
        db.commit()
    safe_p = pname.replace("`", "'")
    safe_sn = (sn or "Transaksi sukses").replace("`", "'")
    try:
        bot.send_message(
            chat_id,
            f"✅ *Transaksi Digital SUKSES — Order #{oid}*\n\n"
            f"• Produk: `{safe_p}`\n"
            f"• Tujuan: `{cno}`\n"
            f"• SN / Kode / Token:\n`{safe_sn}`\n\n"
            "Terima kasih telah bertransaksi di *AuroraX Digital Store*! ⚡",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    try:
        bot.send_message(ADMIN_ID, f"✅ [DIGIFLAZZ SUKSES] Order #{oid} | {pname} | Tujuan: {cno} | User {uid} | SN: {sn[:80]}")
    except Exception:
        pass
    try:
        post_channel_testi(
            "🛒 TRANSAKSI DIGITAL SUKSES!",
            oid,
            uid,
            f"{pname}",
            "Sukses & SN terkirim otomatis ⚡",
        )
    except Exception:
        pass


def execute_digi_order(oid: str, is_recheck: bool = False):
    """Jalankan transaksi Digiflazz + polling otomatis bila status masih Pending."""
    def _worker():
        row = db.execute(
            "SELECT user_id, chat_id, sku, product_name, customer_no, status FROM digi_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row:
            return
        uid, chat_id, sku, pname, cno, status = row
        if status not in ("paid", "processing"):
            return
        if status == "paid":
            db.execute("UPDATE digi_orders SET status='processing' WHERE order_id=?", (oid,))
            db.commit()
        _, res = digi.create_or_check_transaction(oid, sku, cno)
        st_lbl = (res.get("status") or "Pending").strip().lower()
        sn = res.get("sn") or ""
        dmsg = res.get("message") or ""
        if st_lbl == "sukses":
            return _finish_digi_success(oid, sn, dmsg)
        if st_lbl == "gagal":
            return _auto_refund_digi_order(oid, dmsg or f"RC {res.get('rc', '')}")

        if not is_recheck:
            try:
                bot.send_message(
                    chat_id,
                    f"⏳ Order *#{oid}* (`{pname.replace('`', '')}`) sedang diproses provider (`Pending`).\n"
                    "Bot akan otomatis mengirim *SN / Token* ke sini begitu selesai.",
                    parse_mode="Markdown",
                )
            except Exception:
                pass

        for delay in (12, 20, 30, 45, 60):
            time.sleep(delay)
            cur_st = db.execute("SELECT status FROM digi_orders WHERE order_id=?", (oid,)).fetchone()
            if not cur_st or cur_st[0] != "processing":
                return
            _, res2 = digi.create_or_check_transaction(oid, sku, cno)
            st2 = (res2.get("status") or "Pending").strip().lower()
            if st2 == "sukses":
                return _finish_digi_success(oid, res2.get("sn") or "", res2.get("message") or "")
            if st2 == "gagal":
                return _auto_refund_digi_order(oid, res2.get("message") or f"RC {res2.get('rc', '')}")

        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("🔄 Cek Status Ulang", callback_data=f"dgadm:recheck:{oid}"),
            InlineKeyboardButton("💸 Refund ke User", callback_data=f"refund:digi:{oid}"),
        )
        try:
            bot.send_message(
                ADMIN_ID,
                f"⏳ [DIGIFLAZZ MASIH PENDING] Order #{oid}\n"
                f"Produk: {pname} | Tujuan: {cno} | User: {uid}\n"
                "Cek dashboard Digiflazz atau klik Cek Status Ulang di bawah.",
                reply_markup=kb,
            )
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def create_digi_order_and_invoice(uid: int, chat_id: int, prod: dict, customer_no: str):
    sell_price = int(prod["sell_price"])
    buy_price = int(prod["buy_price"])
    qris_amt = with_unique_code(sell_price)
    oid = f"DG{int(time.time()) % 100000}"
    if db.execute("SELECT 1 FROM digi_orders WHERE order_id=?", (oid,)).fetchone():
        oid = f"DG{int(time.time()) % 100000}{random.randint(10, 99)}"
    db.execute(
        """INSERT INTO digi_orders(
            order_id, user_id, chat_id, sku, product_name, category, brand, customer_no,
            buy_price, amount, pay_method, status, sn, digi_msg, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (oid, uid, chat_id, prod["sku"], prod["name"], prod["cat_key"], prod["brand"], customer_no, buy_price, qris_amt, "", "waiting_payment", "", "", int(time.time())),
    )
    db.commit()
    user_state[uid] = {"step": "wait_digi_proof", "order_id": oid}
    bal = get_balance(uid)
    stars = idr_to_stars(sell_price)
    kb = InlineKeyboardMarkup()
    if bal >= sell_price:
        kb.add(InlineKeyboardButton(f"🪙 Bayar Instan Pakai Coin ({fmt_coin(sell_price)})", callback_data=f"paybal:digi:{oid}"))
    kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:digi:{oid}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Toko Digital", callback_data="tool:digi"))
    safe_nm = prod["name"].replace("`", "'")
    caption = (
        f"🛒 *Invoice Toko Digital — #{oid}*\n\n"
        f"• Produk: `{safe_nm}` (`{prod['brand']}`)\n"
        f"• Tujuan / ID: `{customer_no}`\n"
        f"• Total Coin Wallet: *{fmt_coin(sell_price)}* (Saldo Anda: `{fmt_coin(bal)}`)\n"
        f"• Total Transfer QRIS (kode unik): *Rp{qris_amt:,}*\n"
        f"• Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_\n\n"
        "⚠️ Jika bayar via QRIS, transfer *persis sampai 3 digit terakhir* lalu kirim bukti foto (atau klik *Bayar Coin / Stars* untuk proses instan otomatis)."
    )
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(chat_id, q, caption=caption, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["toko"])
def cmd_toko(msg):
    user_state.pop(msg.from_user.id, None)
    text, kb = build_digi_categories()
    bot.send_message(msg.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data == "tool:digi")
def cb_digi_menu(c):
    user_state.pop(c.from_user.id, None)
    text, kb = build_digi_categories()
    bot.answer_callback_query(c.id)
    try:
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        bot.send_message(c.message.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("digicat:"))
def cb_digi_cat(c):
    parts = c.data.split(":")
    if len(parts) != 3:
        return
    cat_key, page = parts[1], int(parts[2])
    bot.answer_callback_query(c.id, "Memuat daftar brand...")
    text, kb = _render_digi_brands(cat_key, page)
    try:
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        bot.send_message(c.message.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("digibr:"))
def cb_digi_brand(c):
    parts = c.data.split(":")
    if len(parts) != 4:
        return
    cat_key, bidx, page = parts[1], int(parts[2]), int(parts[3])
    bot.answer_callback_query(c.id)
    text, kb = _render_digi_products(cat_key, bidx, page)
    try:
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        bot.send_message(c.message.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("digisku:"))
def cb_digi_sku(c):
    uid = c.from_user.id
    sku = c.data.split(":", 1)[1]
    prod = digi.get_product_by_sku(sku)
    if not prod:
        return bot.answer_callback_query(c.id, "Produk sedang tidak tersedia / stok kosong.", show_alert=True)
    user_state[uid] = {"step": "wait_digi_target", "sku": sku}
    cat = prod["cat_key"]
    if cat == "game":
        hint = "Ketik *User ID Game* tujuan (untuk Mobile Legends gabungkan `UserID+ZoneID` tanpa spasi, contoh: `123456789012`):"
    elif cat == "pln":
        hint = "Ketik *Nomor Meter / ID Pelanggan PLN* tujuan (contoh: `14123456789`):"
    else:
        hint = "Ketik *Nomor HP / Tujuan* (contoh: `081234567890`):"
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⬅️ Batal", callback_data=f"digicat:{cat}:0"))
    bot.answer_callback_query(c.id)
    safe_nm = prod["name"].replace("`", "'")
    bot.edit_message_text(
        f"🛒 *Konfirmasi Produk*\n\n"
        f"• Produk: `{safe_nm}` (`{prod['brand']}`)\n"
        f"• Harga: *🪙 {fmt_coin(prod['sell_price'])}* (`Rp{prod['sell_price']:,}`)\n\n"
        f"{hint}",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda c: c.data.startswith("dgadm:"))
def cb_digi_admin(c):
    if c.from_user.id != ADMIN_ID:
        return
    parts = c.data.split(":")
    if len(parts) != 3:
        return
    _, act, oid = parts
    row = db.execute("SELECT user_id, chat_id, product_name, customer_no, amount, status FROM digi_orders WHERE order_id=?", (oid,)).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, "Order digital tidak ditemukan.", show_alert=True)
    uid, chat_id, pname, cno, amt, status = row
    if act == "recheck":
        bot.answer_callback_query(c.id, f"Mengecek ulang status #{oid} ke Digiflazz...")
        return execute_digi_order(oid, is_recheck=True)
    if status != "waiting_verify":
        return bot.answer_callback_query(c.id, f"Order sudah diproses (status: {status}).", show_alert=True)
    if act == "no":
        db.execute("UPDATE digi_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"❌ Pembayaran Order Digital *#{oid}* ditolak admin.", parse_mode="Markdown")
        return bot.edit_message_caption(f"Order Digital #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    db.execute("UPDATE digi_orders SET status='paid' WHERE order_id=?", (oid,))
    db.commit()
    bot.answer_callback_query(c.id, f"Order #{oid} APPROVED — menembak API Digiflazz...")
    bot.edit_message_caption(f"Order Digital #{oid} APPROVED → proses ke Digiflazz...", c.message.chat.id, c.message.message_id)
    execute_digi_order(oid)


@bot.message_handler(commands=["digisaldo"])
def cmd_digi_saldo(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    ok, dep, err = digi.check_deposit()
    if not ok:
        return bot.reply_to(msg, f"❌ Gagal cek saldo Digiflazz: `{err}`", parse_mode="Markdown")
    mode = "TESTING (Dev)" if DIGIFLAZZ_TESTING else "PRODUCTION (Live)"
    bot.reply_to(
        msg,
        f"💳 *Saldo Deposit Digiflazz*\n\n"
        f"• Mode API: `{mode}`\n"
        f"• Sisa Deposit: *Rp{dep:,}* (`{fmt_coin(dep)}`)",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["digisync"])
def cmd_digi_sync(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    wait_m = bot.reply_to(msg, "🔄 Menyinkronkan daftar produk & harga terbaru dari Digiflazz...")
    ok, items, err = digi.fetch_pricelist(force=True)
    if not ok:
        return bot.edit_message_text(f"❌ Gagal sync Digiflazz: `{err}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
    counts = {}
    for it in items:
        counts[it["cat_key"]] = counts.get(it["cat_key"], 0) + 1
    lines = [f"• {lbl}: `{counts.get(k, 0)}` produk" for k, lbl, _, _ in DIGIFLAZZ_CATEGORIES]
    bot.edit_message_text(
        f"✅ *Sync Digiflazz Selesai!* Total `{len(items)}` produk aktif:\n\n" + "\n".join(lines),
        wait_m.chat.id,
        wait_m.message_id,
        parse_mode="Markdown",
    )


@bot.callback_query_handler(func=lambda c: c.data == "tool:voucher")
def cb_voucher_menu(c):
    user_state.pop(c.from_user.id, None)
    text, kb = build_voucher_menu(c.from_user.username or "")
    bot.answer_callback_query(c.id)
    try:
        bot.edit_message_text(text, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        bot.send_message(c.message.chat.id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("vbuy:"))
def cb_voucher_buy(c):
    uid = c.from_user.id
    uname = c.from_user.username or ""
    if not is_voucher_admin(uname):
        return bot.answer_callback_query(c.id, "🔒 Akses ditolak. Pembelian voucher khusus Admin terdaftar.", show_alert=True)
    val = c.data.split(":", 1)[1]
    if val == "custom":
        user_state[uid] = {"step": "wait_voucher_qty"}
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Batal", callback_data="tool:voucher"))
        prompt = (
            "✏️ *Input Jumlah Voucher (Admin)*\n\n"
            f"• 1–4 voucher: `{fmt_coin(PRICE_VOUCHER_ADMIN_RETAIL)}` / voucher\n"
            f"• 5–24 voucher: `{fmt_coin(PRICE_VOUCHER_ADMIN_BULK)}` / voucher\n"
            f"• 25 voucher: `{fmt_coin(PRICE_VOUCHER_ADMIN_25)}`\n\n"
            "Ketik angka jumlah voucher yang ingin dibeli (contoh: `3` atau `12`):"
        )
        bot.answer_callback_query(c.id)
        try:
            bot.edit_message_text(prompt, c.message.chat.id, c.message.message_id, parse_mode="Markdown", reply_markup=kb)
        except Exception:
            bot.send_message(c.message.chat.id, prompt, parse_mode="Markdown", reply_markup=kb)
        return
    try:
        qty = int(val)
    except ValueError:
        return bot.answer_callback_query(c.id, "Jumlah tidak valid.", show_alert=True)
    if qty < 1 or qty > 100:
        return bot.answer_callback_query(c.id, "Jumlah harus antara 1–100.", show_alert=True)
    bot.answer_callback_query(c.id, f"Menyiapkan invoice {qty} voucher...")
    create_voucher_order_and_invoice(uid, c.message.chat.id, uname, qty)


@bot.callback_query_handler(func=lambda c: c.data.startswith("vadm:"))
def cb_voucher_admin_action(c):
    if c.from_user.id != ADMIN_ID:
        return
    parts = c.data.split(":")
    if len(parts) != 3:
        return
    _, act, oid = parts
    row = db.execute(
        "SELECT user_id, chat_id, username, role, qty, unit_price, amount, status FROM voucher_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, "Order voucher tidak ditemukan.", show_alert=True)
    uid, chat_id, uname, role, qty, unit_price, amt, status = row

    if act == "done":
        with wallet_lock:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                "UPDATE voucher_orders SET status='done' WHERE order_id=? AND status IN ('paid','waiting_verify')",
                (oid,),
            )
            if cur.rowcount != 1:
                db.rollback()
                return bot.answer_callback_query(c.id, f"Order #{oid} sudah diproses (status: {status}).", show_alert=True)
            db.commit()
        bot.answer_callback_query(c.id, f"Order #{oid} ditandai DONE / APPROVED!")
        done_stamp = f"\n\n✅ DONE / APPROVED — Voucher ({qty}x) sudah diinput ke server."
        try:
            if c.message.photo:
                bot.edit_message_caption((c.message.caption or "") + done_stamp, c.message.chat.id, c.message.message_id)
            else:
                bot.edit_message_text((c.message.text or "") + done_stamp, c.message.chat.id, c.message.message_id)
        except Exception:
            pass
        try:
            bot.send_message(
                chat_id,
                f"✅ *Voucher Masa Aktif Aurora Module AKTIF!*\n\n"
                f"• Order: `#{oid}`\n"
                f"• Jumlah: *{qty} Voucher*\n"
                f"• Status: *Done / Approved oleh Admin*\n\n"
                "Voucher masa aktif Anda telah berhasil diinput ke server. Terima kasih telah menggunakan layanan AuroraX!",
                parse_mode="Markdown",
            )
        except Exception:
            pass
        try:
            post_channel_testi(
                "🎟️ VOUCHER AURORA MODULE AKTIF",
                oid,
                uid,
                f"Voucher Aurora Module ({qty}x)",
                "Done / Approved oleh Admin ✅",
            )
        except Exception:
            pass
    elif act == "reject":
        with wallet_lock:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                "UPDATE voucher_orders SET status='rejected' WHERE order_id=? AND status='waiting_verify'",
                (oid,),
            )
            if cur.rowcount != 1:
                db.rollback()
                return bot.answer_callback_query(c.id, f"Order #{oid} sudah diproses (status: {status}).", show_alert=True)
            db.commit()
        bot.answer_callback_query(c.id, f"Order #{oid} ditolak.")
        rej_stamp = "\n\n❌ DITOLAK oleh Admin."
        try:
            if c.message.photo:
                bot.edit_message_caption((c.message.caption or "") + rej_stamp, c.message.chat.id, c.message.message_id)
            else:
                bot.edit_message_text((c.message.text or "") + rej_stamp, c.message.chat.id, c.message.message_id)
        except Exception:
            pass
        try:
            bot.send_message(
                chat_id,
                f"❌ Pembayaran Order Voucher *#{oid}* ditolak admin.\n"
                "Jika terjadi kesalahan, silakan hubungi admin atau buat order ulang.",
                parse_mode="Markdown",
            )
        except Exception:
            pass


@bot.callback_query_handler(func=lambda c: c.data.startswith("paystars:"))
def cb_pay_stars(c):
    uid = c.from_user.id
    _, kind, oid = c.data.split(":")
    tbl_meta = {
        "build": ("orders_v3", f"Recompile Kernel #{oid}", "Compile kernel Android custom (AnyKernel3 ZIP siap flash)."),
        "gki": ("gki_finasu_orders", f"GKI Built-in Kernel #{oid}", "Compile kernel AOSP GKI 5.10-6.12 Built-in SU (AnyKernel3 ZIP)."),
        "smali": ("smali_orders", f"Smali Patcher #{oid}", "Patch services.jar + Auto-Deodex modul ZIP siap flash."),
        "extract": ("extract_orders", f"Extract Partisi ROM #{oid}", "Ekstrak partisi boot/init_boot/vbmeta dari ROM ZIP."),
        "brand": ("brand_orders", f"Custom Brand GKI #{oid}", "Generator modul ZIP Custom Brand GKI 5.10-6.12."),
        "cleanboot": ("clean_boot_orders", f"Create Clean IMG #{oid}", "Unpatch root & AVB footer dari boot.img / init_boot.img."),
        "voucher": ("voucher_orders", f"Voucher Aurora Module #{oid}", "Voucher masa aktif Aurora Module."),
        "digi": ("digi_orders", f"Produk Digital #{oid}", "Transaksi otomatis produk digital AuroraX."),
    }
    if kind not in tbl_meta:
        return bot.answer_callback_query(c.id, "Jenis order tidak dikenal.")
    tbl, title, desc = tbl_meta[kind]
    row = db.execute(f"SELECT user_id, chat_id, amount, status FROM {tbl} WHERE order_id=?", (oid,)).fetchone()
    if not row or row[0] != uid or row[3] != "waiting_payment":
        return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.", show_alert=True)
    inv_key = (kind, oid)
    now_ts = time.time()
    with wallet_lock:
        prev_ts = active_star_invoices.get(inv_key, 0.0)
        if now_ts - prev_ts < 180:
            return bot.answer_callback_query(
                c.id,
                "Invoice Telegram Stars untuk order ini sudah dikirim! Silakan bayar lewat pesan invoice sebelumnya.",
                show_alert=True,
            )
        active_star_invoices[inv_key] = now_ts
    _, chat_id, amt, _ = row
    stars = idr_to_stars(amt)
    bot.answer_callback_query(c.id, f"Membuka invoice {stars} ⭐...")
    try:
        bot.send_invoice(
            chat_id,
            title=title,
            description=desc,
            invoice_payload=f"stars:{kind}:{oid}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=title, amount=stars)],
        )
    except Exception as e:
        with wallet_lock:
            active_star_invoices.pop(inv_key, None)
        bot.send_message(chat_id, f"Gagal membuat invoice Telegram Stars: `{e}`", parse_mode="Markdown")


@bot.pre_checkout_query_handler(func=lambda q: True)
def on_pre_checkout(q):
    try:
        parts = (q.invoice_payload or "").split(":")
        if len(parts) != 3 or parts[0] != "stars":
            return bot.answer_pre_checkout_query(q.id, ok=False, error_message="Payload pembayaran tidak valid.")
        _, kind, oid = parts
        tbl_map = {"build": "orders_v3", "gki": "gki_finasu_orders", "smali": "smali_orders", "extract": "extract_orders", "brand": "brand_orders", "cleanboot": "clean_boot_orders", "voucher": "voucher_orders", "digi": "digi_orders"}
        tbl = tbl_map.get(kind)
        if not tbl:
            return bot.answer_pre_checkout_query(q.id, ok=False, error_message="Jenis order tidak dikenal.")
        row = db.execute(f"SELECT user_id, status FROM {tbl} WHERE order_id=?", (oid,)).fetchone()
        if not row or row[0] != q.from_user.id or row[1] != "waiting_payment":
            return bot.answer_pre_checkout_query(q.id, ok=False, error_message="Order sudah dibayar atau tidak ditemukan.")
        bot.answer_pre_checkout_query(q.id, ok=True)
    except Exception:
        bot.answer_pre_checkout_query(q.id, ok=False, error_message="Terjadi kesalahan validasi order.")


@bot.message_handler(content_types=["successful_payment"])
def on_successful_stars_payment(msg):
    sp = msg.successful_payment
    uid = msg.from_user.id
    chat_id = msg.chat.id
    stars_paid = sp.total_amount
    charge_id = sp.telegram_payment_charge_id

    def _emergency_refund_stars(reason: str, oid_lbl: str = "UNKNOWN"):
        ref_ok = False
        ref_err = ""
        try:
            bot.refund_star_payment(uid, charge_id)
            ref_ok = True
        except Exception as re_err:
            ref_err = str(re_err)
        try:
            bot.send_message(
                chat_id,
                f"⚠️ Pembayaran *{stars_paid} ⭐* untuk Order `#{oid_lbl}` tidak dapat diproses ({reason}).\n"
                + ("✅ Telegram Stars Anda sudah *otomatis dikembalikan*." if ref_ok else "Admin sudah diberi notifikasi untuk pengecekan & pengembalian Stars."),
                parse_mode="Markdown",
            )
        except Exception:
            pass
        try:
            bot.send_message(
                ADMIN_ID,
                f"🚨 [ALERT STARS PAYMENT]\n"
                f"Order: #{oid_lbl} | User: {uid} | Stars: {stars_paid} ⭐\n"
                f"Alasan: {reason}\n"
                f"Charge ID: `{charge_id}`\n"
                f"Auto-Refund: {'BERHASIL ✅' if ref_ok else f'GAGAL ❌ ({ref_err})'}",
                parse_mode="Markdown",
            )
        except Exception:
            pass

    oid = "UNKNOWN"
    try:
        parts = (sp.invoice_payload or "").split(":")
        if len(parts) != 3 or parts[0] != "stars":
            return _emergency_refund_stars("Payload invoice tidak valid")
        _, kind, oid = parts
        tbl_map = {"build": "orders_v3", "gki": "gki_finasu_orders", "smali": "smali_orders", "extract": "extract_orders", "brand": "brand_orders", "cleanboot": "clean_boot_orders", "voucher": "voucher_orders", "digi": "digi_orders"}
        tbl = tbl_map.get(kind)
        if not tbl:
            return _emergency_refund_stars(f"Jenis order tidak dikenal ({kind})", oid)
        next_st = "extracting" if kind == "extract" else "paid"
        with wallet_lock:
            active_star_invoices.pop((kind, oid), None)
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                f"UPDATE {tbl} SET status=? WHERE order_id=? AND user_id=? AND status='waiting_payment'",
                (next_st, oid, uid),
            )
            if cur.rowcount != 1:
                db.rollback()
                return _emergency_refund_stars("Order sudah dibayar sebelumnya / status berubah", oid)
            db.execute(
                "INSERT OR REPLACE INTO star_payments(order_id, user_id, kind, stars, charge_id, created_at) VALUES (?,?,?,?,?,?)",
                (oid, uid, kind, stars_paid, charge_id, int(time.time())),
            )
            db.commit()
        user_state.pop(uid, None)

        def _refund_stars_on_fail():
            try:
                bot.refund_star_payment(uid, charge_id)
                with wallet_lock:
                    db.execute(f"UPDATE {tbl} SET status='refunded' WHERE order_id=?", (oid,))
                    db.commit()
                return True
            except Exception:
                return False

        if kind == "build":
            _, state = enqueue_build(oid)
            if state == "quota_hold":
                bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Order *#{oid}* menunggu penjadwalan kuota admin.", parse_mode="Markdown")
            elif state.startswith("queued:"):
                bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Order *#{oid}* masuk antrean #{state.split(':')[1]}.", parse_mode="Markdown")
            bot.send_message(ADMIN_ID, f"[BAYAR STARS ⭐] Order #{oid} ({stars_paid} ⭐) dari User {uid} → status: {state}.")
        elif kind == "gki":
            ok, state = start_gki_finasu_order(oid)
            if ok and state == "quota_hold":
                bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Order GKI *#{oid}* menunggu konfirmasi kuota admin.", parse_mode="Markdown")
            elif ok:
                bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Order GKI *#{oid}* langsung di-build di GitHub Actions (±12–16 menit).", parse_mode="Markdown")
                bot.send_message(ADMIN_ID, f"[BAYAR STARS ⭐] GKI Order #{oid} ({stars_paid} ⭐) dari User {uid} mulai di-build.")
            else:
                ref_ok = _refund_stars_on_fail()
                bot.send_message(chat_id, f"Gagal trigger server ({state}). {'Stars otomatis dikembalikan.' if ref_ok else 'Hubungi admin untuk refund.'}")
                bot.send_message(ADMIN_ID, f"[GKI STARS TRIGGER GAGAL] Order #{oid} ({state}) | charge_id={charge_id} | refund_stars={ref_ok}")
        elif kind == "smali":
            ok, state = start_smali_order(oid)
            if ok and state == "quota_hold":
                bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Order Smali *#{oid}* menunggu konfirmasi kuota admin.", parse_mode="Markdown")
            elif ok:
                bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Order Smali *#{oid}* langsung diproses di GitHub Actions (±1–2 menit).", parse_mode="Markdown")
                bot.send_message(ADMIN_ID, f"[BAYAR STARS ⭐] Smali Order #{oid} ({stars_paid} ⭐) dari User {uid} mulai diproses.")
            else:
                ref_ok = _refund_stars_on_fail()
                bot.send_message(chat_id, f"Gagal trigger server ({state}). {'Stars otomatis dikembalikan.' if ref_ok else 'Hubungi admin untuk refund.'}")
                bot.send_message(ADMIN_ID, f"[SMALI STARS TRIGGER GAGAL] Order #{oid} ({state}) | charge_id={charge_id} | refund_stars={ref_ok}")
        elif kind == "extract":
            bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Memulai extract partisi Order *#{oid}*...", parse_mode="Markdown")
            bot.send_message(ADMIN_ID, f"[BAYAR STARS ⭐] Extract Order #{oid} ({stars_paid} ⭐) dari User {uid}.")
            threading.Thread(target=run_fcetool_job, args=(oid,), daemon=True).start()
        elif kind == "brand":
            bot.send_message(ADMIN_ID, f"[BAYAR STARS ⭐] Brand GKI Order #{oid} ({stars_paid} ⭐) dari User {uid}.")
            deliver_gki_brand_module(oid)
        elif kind == "cleanboot":
            bot.send_message(ADMIN_ID, f"[BAYAR STARS ⭐] Clean IMG Order #{oid} ({stars_paid} ⭐) dari User {uid}.")
            threading.Thread(target=deliver_clean_boot_order, args=(oid, "stars"), daemon=True).start()
        elif kind == "voucher":
            db.execute("UPDATE voucher_orders SET pay_method=? WHERE order_id=?", (f"Telegram Stars ({stars_paid} ⭐)", oid))
            db.commit()
            bot.send_message(
                chat_id,
                f"⭐ Pembayaran *{stars_paid} Stars* diterima untuk Order Voucher *#{oid}*!\n"
                "Admin sudah menerima notifikasi untuk menginput voucher masa aktif Anda ke server. Anda akan dikabari begitu selesai.",
                parse_mode="Markdown",
            )
            notify_owner_voucher_paid(oid, pay_method=f"Telegram Stars ({stars_paid} ⭐)")
        elif kind == "digi":
            db.execute("UPDATE digi_orders SET pay_method=? WHERE order_id=?", (f"Telegram Stars ({stars_paid} ⭐)", oid))
            db.commit()
            bot.send_message(chat_id, f"⭐ Pembayaran *{stars_paid} Stars* diterima! Memproses Order Digital *#{oid}* secara otomatis...", parse_mode="Markdown")
            execute_digi_order(oid)
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        _emergency_refund_stars(f"Error internal: {e}", oid)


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
        bot.answer_callback_query(c.id, f"Dibayar pakai saldo ({fmt_coin(w_amt)})!")
        if state == "quota_hold":
            bot.send_message(chat_id, f"✅ Dibayar pakai Coin Wallet (*{fmt_coin(w_amt)}* — diskon wallet). Order *#{oid}* menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.", parse_mode="Markdown")
        elif state.startswith("queued:"):
            bot.send_message(chat_id, f"✅ Dibayar pakai Coin Wallet (*{fmt_coin(w_amt)}* — diskon wallet). Order *#{oid}* masuk antrean #{state.split(':')[1]}.", parse_mode="Markdown")
        bot.send_message(ADMIN_ID, f"[BAYAR COIN] Order #{oid} ({fmt_coin(w_amt)} / Rp{w_amt:,}) dari User {uid} → status: {state}.")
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
    elif kind == "cleanboot":
        row = db.execute("SELECT user_id, chat_id, amount, status FROM clean_boot_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[0] != uid or row[3] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, amt, _ = row
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("clean_boot_orders", oid, uid, w_amt, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay, show_alert=True)
        user_state.pop(uid, None)
        bot.answer_callback_query(c.id, f"Dibayar pakai Coin ({fmt_coin(w_amt)})!")
        bot.send_message(ADMIN_ID, f"[BAYAR COIN] Clean IMG Order #{oid} ({fmt_coin(w_amt)} / Rp{w_amt:,}) dari User {uid}.")
        threading.Thread(target=deliver_clean_boot_order, args=(oid, "wallet"), daemon=True).start()
    elif kind == "voucher":
        row = db.execute(
            "SELECT user_id, chat_id, qty, unit_price, role, status FROM voucher_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row or row[0] != uid or row[5] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, qty, unit_price, role, _ = row
        _, base_total, _ = calc_voucher_price(qty, role == "admin")
        ok_pay, err_pay = atomic_charge_order("voucher_orders", oid, uid, base_total, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay, show_alert=True)
        db.execute("UPDATE voucher_orders SET pay_method='Saldo Wallet' WHERE order_id=?", (oid,))
        db.commit()
        user_state.pop(uid, None)
        bot.answer_callback_query(c.id, f"Dibayar pakai saldo ({fmt_coin(base_total)})!")
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Coin Wallet (*{fmt_coin(base_total)}*) diterima untuk Order Voucher *#{oid}* ({qty}x)!\n"
            "Admin sudah menerima notifikasi untuk menginput voucher masa aktif Anda ke server. Anda akan dikabari begitu selesai.",
            parse_mode="Markdown",
        )
        notify_owner_voucher_paid(oid, pay_method="Saldo Wallet")
    elif kind == "digi":
        row = db.execute(
            "SELECT user_id, chat_id, sku, product_name, customer_no, amount, status FROM digi_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row or row[0] != uid or row[6] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, sku, pname, cno, amt, _ = row
        prod = digi.get_product_by_sku(sku)
        sell_price = int(prod["sell_price"]) if prod else ((amt // 1000) * 1000)
        ok_pay, err_pay = atomic_charge_order("digi_orders", oid, uid, sell_price, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay, show_alert=True)
        db.execute("UPDATE digi_orders SET pay_method='Coin Wallet' WHERE order_id=?", (oid,))
        db.commit()
        user_state.pop(uid, None)
        bot.answer_callback_query(c.id, f"Dibayar pakai Coin ({fmt_coin(sell_price)})!")
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Coin Wallet (*{fmt_coin(sell_price)}*) diterima! Memproses Order Digital *#{oid}* ke server...",
            parse_mode="Markdown",
        )
        execute_digi_order(oid)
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
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo ({fmt_coin(w_amt)})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai Coin Wallet (*{fmt_coin(w_amt)}* — diskon wallet). Order Smali Patcher *#{oid}* menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
                parse_mode="Markdown",
            )
        elif ok:
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo ({fmt_coin(w_amt)})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai Coin Wallet (*{fmt_coin(w_amt)}* — diskon wallet). Order Smali Patcher *#{oid}* (API {api}) sedang diproses di GitHub Actions (±1–2 menit). Modul ZIP akan dikirim otomatis ke sini.",
                parse_mode="Markdown",
            )
            bot.send_message(ADMIN_ID, f"[BAYAR COIN] Smali Order #{oid} (API {api} | {fmt_coin(w_amt)} / Rp{w_amt:,}) dari User {uid} mulai diproses.")
        else:
            with wallet_lock:
                db.execute("UPDATE smali_orders SET status='refunded' WHERE order_id=?", (oid,))
                db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (w_amt, uid))
                db.commit()
            bot.answer_callback_query(c.id, f"Gagal trigger server ({state}), saldo dikembalikan.")
            bot.send_message(ADMIN_ID, f"[SMALI TRIGGER GAGAL] Order #{oid} ({state}), saldo user {uid} sudah dikembalikan.")
    elif kind == "gki":
        row = db.execute(
            "SELECT user_id, chat_id, gki_branch, brand, amount, status, COALESCE(su_variant, 'finasu') FROM gki_finasu_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row or row[0] != uid or row[5] != "waiting_payment":
            return bot.answer_callback_query(c.id, "Order tidak valid / sudah dibayar.")
        _, chat_id, gki_branch, brand, amt, _, su_variant = row
        su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
        w_amt = wallet_price(amt)
        ok_pay, err_pay = atomic_charge_order("gki_finasu_orders", oid, uid, w_amt, next_status="paid")
        if not ok_pay:
            return bot.answer_callback_query(c.id, err_pay)
        user_state.pop(uid, None)
        ok, state = start_gki_finasu_order(oid)
        if ok and state == "quota_hold":
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo ({fmt_coin(w_amt)})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai Coin Wallet (*{fmt_coin(w_amt)}* — diskon wallet). Order GKI {su_lbl} *#{oid}* menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
                parse_mode="Markdown",
            )
        elif ok:
            bot.answer_callback_query(c.id, f"Dibayar pakai saldo ({fmt_coin(w_amt)})!")
            bot.send_message(
                chat_id,
                f"✅ Dibayar pakai Coin Wallet (*{fmt_coin(w_amt)}* — diskon wallet). Order GKI {su_lbl} Built-in *#{oid}* ({gki_branch} | {brand}) mulai di-build di GitHub Actions (±12–16 menit). AnyKernel3 ZIP akan dikirim otomatis ke sini.",
                parse_mode="Markdown",
            )
            bot.send_message(ADMIN_ID, f"[BAYAR COIN] GKI {su_lbl} Order #{oid} ({gki_branch} | {brand} | {fmt_coin(w_amt)} / Rp{w_amt:,}) dari User {uid} mulai di-build.")
        else:
            with wallet_lock:
                db.execute("UPDATE gki_finasu_orders SET status='refunded' WHERE order_id=?", (oid,))
                db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (w_amt, uid))
                db.commit()
            bot.answer_callback_query(c.id, f"Gagal trigger server ({state}), saldo dikembalikan.")
            bot.send_message(ADMIN_ID, f"[GKI {su_lbl.upper()} TRIGGER GAGAL] Order #{oid} ({state}), saldo user {uid} sudah dikembalikan.")


@bot.callback_query_handler(func=lambda c: c.data.startswith("refund:"))
def cb_admin_refund(c):
    if c.from_user.id != ADMIN_ID:
        return
    _, kind, oid = c.data.split(":")
    tbl_map = {"build": "orders_v3", "gki": "gki_finasu_orders", "smali": "smali_orders", "extract": "extract_orders", "cleanboot": "clean_boot_orders", "voucher": "voucher_orders", "digi": "digi_orders"}
    tbl = tbl_map.get(kind)
    if not tbl:
        return bot.answer_callback_query(c.id, "Jenis order tidak dikenal.")
    refundable = ("paid", "queued", "building", "patching", "extracting", "processing", "quota_hold", "quota_wait", "failed", "bootloop")
    # 1. Klaim status 'refund_pending' secara atomik & simpan status sebelumnya agar bisa dikembalikan bila API gagal
    with wallet_lock:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(f"SELECT user_id, chat_id, amount, status FROM {tbl} WHERE order_id=?", (oid,)).fetchone()
        if not row:
            db.rollback()
            return bot.answer_callback_query(c.id, "Order tidak ditemukan.")
        uid, chat_id, amt, prev_status = row
        if prev_status == "refund_pending":
            db.rollback()
            return bot.answer_callback_query(c.id, "Refund untuk order ini sedang diproses, tunggu sebentar.", show_alert=True)
        if prev_status not in refundable:
            db.rollback()
            return bot.answer_callback_query(
                c.id,
                f"Order tidak bisa di-refund (status: {prev_status} — hanya order yang sudah dibayar/gagal).",
                show_alert=True,
            )
        ensure_wallet(uid)
        cur = db.execute(
            f"UPDATE {tbl} SET status='refund_pending' WHERE order_id=? AND status=?",
            (oid, prev_status),
        )
        if cur.rowcount != 1:
            db.rollback()
            return bot.answer_callback_query(c.id, "Status order berubah, coba lagi.", show_alert=True)
        db.commit()

    sp_row = db.execute("SELECT stars, charge_id FROM star_payments WHERE order_id=?", (oid,)).fetchone()

    def _finalize_status(new_status: str, credit_wallet: bool = False):
        with wallet_lock:
            db.execute("BEGIN IMMEDIATE")
            c_upd = db.execute(f"UPDATE {tbl} SET status=? WHERE order_id=? AND status='refund_pending'", (new_status, oid))
            if credit_wallet and c_upd.rowcount == 1:
                db.execute("UPDATE wallets SET balance = balance + ? WHERE user_id=?", (amt, uid))
            db.commit()

    # 2. Jalankan refund di luar transaksi DB (mencegah DB lock timeout & anti double-refund)
    if sp_row:
        stars_cnt, charge_id = sp_row
        try:
            bot.refund_star_payment(uid, charge_id)
            _finalize_status("refunded")
            try:
                bot.send_message(
                    chat_id,
                    f"⭐ *Refund Telegram Stars Berhasil — Order #{oid}*\n\n"
                    f"Mohon maaf, proses Order `#{oid}` mengalami kendala.\n"
                    f"Sebanyak *{stars_cnt} ⭐ Telegram Stars* sudah dikembalikan langsung ke saldo Telegram Stars Anda.",
                    parse_mode="Markdown",
                )
            except Exception:
                pass
            ref_tag = f"{stars_cnt} ⭐ Stars"
            bot.answer_callback_query(c.id, f"Refund {ref_tag} terkirim ke User {uid}!")
            try:
                bot.edit_message_text(
                    (c.message.text or "") + f"\n\n✅ *REFUNDED* ({ref_tag} ke User `{uid}`)",
                    c.message.chat.id,
                    c.message.message_id,
                    parse_mode="Markdown",
                )
            except Exception:
                pass
            return
        except Exception as e:
            err_u = str(e).upper()
            if "CHARGE_ALREADY_REFUNDED" in err_u:
                _finalize_status("refunded")
                bot.answer_callback_query(c.id, "Stars untuk order ini sudah pernah di-refund sebelumnya.", show_alert=True)
                try:
                    bot.edit_message_text(
                        (c.message.text or "") + f"\n\nℹ️ *STARS ALREADY REFUNDED* (User `{uid}`, tidak dikredit ganda)",
                        c.message.chat.id,
                        c.message.message_id,
                        parse_mode="Markdown",
                    )
                except Exception:
                    pass
                return
            if any(code in err_u for code in ("CHARGE_ID_INVALID", "CHARGE_NOT_FOUND", "USER_ID_INVALID")):
                # Error pasti bahwa charge tidak valid untuk refund Stars -> fallback kredit Wallet
                _finalize_status("refunded", credit_wallet=True)
                try:
                    bot.send_message(
                        chat_id,
                        f"💸 *Refund ke Saldo Wallet — Order #{oid}*\n\n"
                        f"Refund langsung Stars tidak tersedia; dana sebesar *Rp{amt:,}* dikembalikan ke *Saldo Wallet* Anda (Saldo: *Rp{get_balance(uid):,}*).",
                        parse_mode="Markdown",
                    )
                except Exception:
                    pass
                bot.answer_callback_query(c.id, f"Fallback refund Rp{amt:,} ke Wallet User {uid}.")
                return
            # Error ambigu (timeout / jaringan / 5xx): kembalikan ke prev_status agar tombol refund bisa diulang
            _finalize_status(prev_status)
            bot.answer_callback_query(c.id, "Refund Stars gagal (error jaringan). Status dikembalikan agar bisa diulang.", show_alert=True)
            bot.send_message(
                ADMIN_ID,
                f"⚠️ *[REFUND STARS GAGAL — Order #{oid}]*\n"
                f"User: `{uid}` | Stars: `{stars_cnt} ⭐` | Charge ID: `{charge_id}`\n"
                f"Error API: `{e}`\n"
                f"Status order dikembalikan ke `{prev_status}` sehingga Anda dapat menekan tombol Refund lagi (Telegram akan menolak ganda dengan `CHARGE_ALREADY_REFUNDED` jika sebenarnya sudah terkirim). Saldo Wallet *TIDAK* dikredit otomatis.",
                parse_mode="Markdown",
            )
            return

    # 3. Pembayaran non-Stars (QRIS / Wallet): finalisasi 'refunded' + kredit saldo Wallet atomik
    try:
        _finalize_status("refunded", credit_wallet=True)
    except Exception as e:
        try:
            _finalize_status(prev_status)
        except Exception:
            pass
        return bot.answer_callback_query(c.id, f"Gagal kredit wallet ({e}), silakan ulangi.", show_alert=True)
    try:
        bot.send_message(
            chat_id,
            f"💸 *Refund Otomatis Berhasil — Order #{oid}*\n\n"
            f"Mohon maaf, proses Order `#{oid}` mengalami kendala.\n"
            f"Dana sebesar *🪙 {fmt_coin(amt)}* (`Rp{amt:,}`) sudah dikembalikan ke *Coin Wallet* Anda (Saldo sekarang: *🪙 {fmt_coin(get_balance(uid))}*) dan dapat langsung digunakan kembali kapan saja.",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    ref_tag = f"{fmt_coin(amt)} (Rp{amt:,}) Wallet"
    bot.answer_callback_query(c.id, f"Refund {ref_tag} terkirim ke User {uid}!")
    try:
        bot.edit_message_text(
            (c.message.text or "") + f"\n\n✅ *REFUNDED* ({ref_tag} ke User `{uid}`)",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
        )
    except Exception:
        pass


def _requeue_build_order(oid: str, admin_chat_id: int, note: str = ""):
    row = db.execute(
        "SELECT user_id, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, "
        "COALESCE(commit_sha, ''), COALESCE(device_profile, '{}'), COALESCE(rom_family, ''), "
        "COALESCE(output_fmt, 'zip'), COALESCE(boot_source, '') "
        "FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return False, "Order tidak ditemukan."
    uid, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, commit_sha, device_profile, rom_family, output_fmt, boot_source = row
    ok, code = trigger_gh_build(
        oid,
        chat_id,
        repo,
        branch,
        defconfig,
        image,
        mode,
        brand,
        codename=codename,
        label=label,
        commit_sha=commit_sha,
        device_profile=device_profile,
        rom_family=rom_family,
        output_fmt=output_fmt,
        boot_source=boot_source,
    )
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
        "SELECT user_id, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, status, COALESCE(rom_info, '-') FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, f"Order #{oid} tidak ditemukan.", show_alert=True)
    uid, chat_id, codename, label, repo, branch, defconfig, image, mode, brand, status, rom_info = row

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
            f"• ROM / Kernel Info: `{rom_info[:120]}`\n"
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
            "• `mode=folkpatch` / `ksun` / `bakasu`\n\n"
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


@bot.message_handler(commands=["setprofile"])
def cmd_setprofile(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = (msg.text or "").split(None, 2)
    if len(parts) < 3:
        return bot.reply_to(
            msg,
            "Format: `/setprofile <codename> [rom_family] <json>`\n"
            "Contoh: `/setprofile miatoll {\"include_dtb\":true,\"kcflags\":\"-Wno-error\",\"image\":\"Image.gz\"}`\n"
            "Per-ROM: `/setprofile joyeuse aosp {\"include_dtb\":true}`",
            parse_mode="Markdown",
        )
    code = parts[1].strip().lower()
    rest = parts[2].strip()
    rom_family = ""
    if not rest.startswith("{"):
        sub = rest.split(None, 1)
        if len(sub) == 2 and sub[0].lower() in ROM_TYPE_MAP:
            rom_family = sub[0].lower()
            raw_json = sub[1].strip()
        else:
            raw_json = rest
    else:
        raw_json = rest
    try:
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            raise ValueError("Profil harus berupa JSON object {}.")
        allowed_keys = {
            "extra_patches",
            "kcflags",
            "disable_configs",
            "enable_configs",
            "clang_tag",
            "image",
            "include_dtb",
            "include_dtbo",
            "device_names",
        }
        clean = {k: v for k, v in parsed.items() if k in allowed_keys}
        clean_str = json.dumps(clean, separators=(",", ":"))
    except Exception as e:
        return bot.reply_to(msg, f"JSON profil tidak valid: `{e}`", parse_mode="Markdown")
    if not set_device_profile(code, clean_str, rom_family=rom_family):
        scope_txt = f"`{code}` (`{rom_family}`)" if rom_family else f"`{code}`"
        return bot.reply_to(msg, f"Entri {scope_txt} tidak ditemukan di katalog.", parse_mode="Markdown")
    scope_txt = f"`{code}` (`{rom_family}`)" if rom_family else f"`{code}` (semua ROM)"
    bot.reply_to(msg, f"✅ Profil device {scope_txt} disimpan di `catalog_rom`:\n`{clean_str}`", parse_mode="Markdown")


@bot.callback_query_handler(func=lambda c: c.data.startswith("bootfb:"))
def cb_boot_feedback(c):
    _, act, oid = c.data.split(":", 2)
    row = db.execute(
        "SELECT user_id, codename, repo, branch, COALESCE(commit_sha, ''), COALESCE(rom_family, ''), COALESCE(rom_info, ''), status "
        "FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, "Order tidak ditemukan.")
    uid, codename, repo, branch, commit_sha, rom_family, rom_info, status = row
    if c.from_user.id not in (uid, ADMIN_ID):
        return bot.answer_callback_query(c.id, "Bukan pemesan order ini.", show_alert=True)
    if status not in ("building", "delivered", "done"):
        return bot.answer_callback_query(
            c.id,
            f"Feedback tidak dapat dikirim untuk order berstatus '{status}'.",
            show_alert=True,
        )
    has_doc = bool(getattr(c.message, "document", None))
    has_delivery = db.execute("SELECT 1 FROM deliveries WHERE order_id=?", (oid,)).fetchone() is not None
    if status not in ("delivered", "done") and not has_doc and not has_delivery:
        return bot.answer_callback_query(
            c.id,
            "File hasil build order ini belum tercatat terkirim.",
            show_alert=True,
        )
    rf = (rom_family or "").strip().lower() or infer_rom_family_from_text(rom_info)
    is_ok = act == "ok"
    sha_ref = commit_sha or branch
    recorded, fb_status, stats = record_order_commit_feedback(
        oid,
        c.from_user.id,
        repo,
        sha_ref,
        codename,
        rf,
        is_ok=is_ok,
    )
    if not recorded:
        try:
            bot.edit_message_reply_markup(c.message.chat.id, c.message.message_id, reply_markup=None)
        except Exception:
            pass
        return bot.answer_callback_query(
            c.id,
            "Feedback untuk order ini sudah pernah dikirim (maksimal 1 laporan per order).",
            show_alert=True,
        )
    if has_doc:
        doc = c.message.document
        db.execute(
            "INSERT OR IGNORE INTO deliveries(order_id, user_id, file_id, filename) VALUES (?,?,?,?)",
            (oid, uid, doc.file_id, doc.file_name or f"{oid}.zip"),
        )
    new_order_status = "delivered" if is_ok else "bootloop"
    db.execute("UPDATE orders_v3 SET status=? WHERE order_id=? AND status='building'", (new_order_status, oid))
    db.commit()
    ok_c = stats.get("ok_count", 0)
    fail_c = stats.get("fail_count", 0)
    if is_ok:
        bot.answer_callback_query(c.id, "Terima kasih! Commit ditandai TERVERIFIKASI Boot OK ✅")
        try:
            bot.edit_message_reply_markup(c.message.chat.id, c.message.message_id, reply_markup=None)
        except Exception:
            pass
        bot.send_message(
            c.message.chat.id,
            f"✅ Terima kasih atas laporannya! Order *#{oid}* (`{codename}` / `{rf}`) dicatat sebagai *Boot OK & Terverifikasi*.",
            parse_mode="Markdown",
        )
        promo_txt = "Terverifikasi & SHA dipromosikan ke `catalog_rom`" if stats.get("promoted") else "Terverifikasi di `commit_feedback`"
        bot.send_message(
            ADMIN_ID,
            f"✅ *[FEEDBACK BOOT OK]* Order #{oid}\n"
            f"• Device: `{codename}` | ROM: `{rf}`\n"
            f"• Repo: `{repo}` (`{sha_ref[:12]}`)\n"
            f"• Skor commit: OK={ok_c} / Fail={fail_c}\n"
            f"• Status: *{promo_txt}*",
            parse_mode="Markdown",
        )
    else:
        bot.answer_callback_query(c.id, "Laporan Bootloop diterima! Admin sudah diberi notifikasi.", show_alert=True)
        try:
            bot.edit_message_reply_markup(c.message.chat.id, c.message.message_id, reply_markup=None)
        except Exception:
            pass
        bot.send_message(
            c.message.chat.id,
            f"⚠️ Laporan *Bootloop* untuk Order *#{oid}* (`{codename}` / `{rf}`) sudah dicatat & diteruskan ke admin.\n"
            "Restore backup `boot.img` original Anda, admin akan segera mengecek / memperbaiki atau memproses refund.",
            parse_mode="Markdown",
        )
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("🔧 Perbaiki Error & Re-Queue", callback_data=f"fixbuild:{oid}"))
        kb.add(InlineKeyboardButton("💸 Refund Otomatis ke Wallet User", callback_data=f"refund:build:{oid}"))
        if fb_status == "banned":
            ban_note = f"Commit mencapai ambang blokir (Fail {fail_c} vs OK {ok_c}, selisih ≥ 2) → *DIBLOKIR untuk `{codename}`/`{rf}`*."
        else:
            ban_note = f"Tercatat sebagai peringatan (Fail {fail_c} vs OK {ok_c}); belum diblokir sampai selisih kegagalan ≥ 2 dari sukses untuk `{codename}`/`{rf}`."
        bot.send_message(
            ADMIN_ID,
            f"🚨 *[FEEDBACK BOOTLOOP]* Order #{oid}\n"
            f"• User: `{uid}` | Device: `{codename}` | ROM: `{rf}`\n"
            f"• Repo: `{repo}` (`{sha_ref[:12]}`)\n"
            f"• {ban_note}",
            parse_mode="Markdown",
            reply_markup=kb,
        )


@bot.callback_query_handler(func=lambda c: c.data.startswith("reqrom:"))
def cb_req_rom_type(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "req_rom_type":
        return bot.answer_callback_query(c.id, "Sesi habis, silakan mulai ulang dari /start.")
    rk = c.data.split(":", 1)[1]
    if rk not in ROM_TYPE_MAP:
        return
    st["rom_type"] = rk
    bot.answer_callback_query(c.id)
    if st.get("prefill_rom_info"):
        st["rom_info"] = st["prefill_rom_info"]
        m_kv = re.search(r"\b(4\.14|4\.19|5\.4)\b", st["rom_info"])
        if m_kv:
            st["kernel_ver"] = m_kv.group(1)
            st["step"] = "pick_mode"
            return ask_mode(c.message.chat.id, st["label"], c.message.message_id)
    st["step"] = "req_kver"
    ask_kernel_version(c.message.chat.id, st["codename"], ROM_TYPE_MAP[rk][0], c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("reqkver:"))
def cb_req_kver(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "req_kver":
        return bot.answer_callback_query(c.id, "Sesi habis, silakan mulai ulang dari /start.")
    kv = c.data.split(":", 1)[1]
    if kv not in KERNEL_VERSION_MAP:
        return
    st["kernel_ver"] = kv
    bot.answer_callback_query(c.id)
    if st.get("prefill_rom_info"):
        st["rom_info"] = st["prefill_rom_info"]
        st["step"] = "pick_mode"
        return ask_mode(c.message.chat.id, st["label"], c.message.message_id)
    st["step"] = "req_rom"
    rom_lbl = ROM_TYPE_MAP.get(st.get("rom_type", "other"), ("Lainnya", ()))[0]
    kv_lbl = KERNEL_VERSION_MAP[kv]
    bot.edit_message_text(
        f"ROM: *{rom_lbl}* | Kernel Stock: *{kv_lbl}*\n\n"
        "Sekarang kirim info *versi Android & detail ROM/kernel* Anda (contoh: `MIUI 14, Android 13, 4.14.190` atau ketik `-` jika sudah cukup):",
        c.message.chat.id,
        c.message.message_id,
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["cleanruns"])
def cmd_cleanruns(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    wait_m = bot.reply_to(msg, "🧹 Memeriksa & membersihkan workflow run `failure` / `cancelled` di GitHub Actions...", parse_mode="Markdown")

    def _clean():
        hdrs = {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"}
        to_del = []
        page = 1
        try:
            while page <= 10:
                r = requests.get(
                    f"https://api.github.com/repos/{GH_REPO}/actions/runs?per_page=100&page={page}",
                    headers=hdrs,
                    timeout=15,
                )
                if r.status_code != 200:
                    return bot.edit_message_text(f"Gagal membaca daftar runs (HTTP {r.status_code}).", wait_m.chat.id, wait_m.message_id)
                runs = r.json().get("workflow_runs", [])
                if not runs:
                    break
                for run in runs:
                    if run.get("conclusion") in ("failure", "cancelled"):
                        to_del.append(run["id"])
                if len(runs) < 100:
                    break
                page += 1
            if not to_del:
                return bot.edit_message_text("✨ Tidak ada workflow run `failure` / `cancelled` yang perlu dibersihkan.", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
            ok = 0
            err = 0
            for rid in to_del:
                dr = requests.delete(f"https://api.github.com/repos/{GH_REPO}/actions/runs/{rid}", headers=hdrs, timeout=15)
                if dr.status_code == 204:
                    ok += 1
                else:
                    err += 1
            bot.edit_message_text(
                f"🧹 *Pembersihan Selesai!*\n• Terhapus: `{ok}` run (`failure` / `cancelled`)\n• Gagal hapus: `{err}`\n• Run `success` tetap aman.",
                wait_m.chat.id,
                wait_m.message_id,
                parse_mode="Markdown",
            )
        except Exception as e:
            bot.edit_message_text(f"Error saat `/cleanruns`: `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")

    threading.Thread(target=_clean, daemon=True).start()


@bot.message_handler(commands=["updatebot"])
def cmd_updatebot(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    wait_m = bot.reply_to(msg, "Mengunduh `bot.py` + modul `aurorax/` terbaru dari GitHub API (tanpa cache)...", parse_mode="Markdown")
    url = f"https://api.github.com/repos/{GH_REPO}/tarball/main"
    dst_root = os.path.dirname(os.path.abspath(__file__))
    tmp_dir = tempfile.mkdtemp(prefix="aurorax_upd_")
    try:
        prev_sha = get_setting("bot_commit_sha", "").strip()
        latest_sha = ""
        changelog_lines = []
        changed_files = []
        try:
            commits = gh_get(f"/repos/{GH_REPO}/commits", sha="main", per_page=6) or []
            if isinstance(commits, list) and commits:
                latest_sha = (commits[0].get("sha") or "").strip()
                new_commits = []
                if prev_sha:
                    for cm in commits:
                        if (cm.get("sha") or "").startswith(prev_sha):
                            break
                        new_commits.append(cm)
                show_list = new_commits if new_commits else commits[:3]
                for cm in show_list[:5]:
                    csha = (cm.get("sha") or "")[:7]
                    cmsg = ((cm.get("commit") or {}).get("message") or "").splitlines()[0].strip()
                    cmsg = cmsg.replace("`", "'")[:110]
                    changelog_lines.append(f"• `{csha}` — {cmsg}")
                if prev_sha and latest_sha and prev_sha != latest_sha:
                    cmp_j = gh_get(f"/repos/{GH_REPO}/compare/{prev_sha}...{latest_sha}") or {}
                    changed_files = [f.get("filename", "") for f in (cmp_j.get("files") or []) if f.get("filename")]
                elif latest_sha:
                    det = gh_get(f"/repos/{GH_REPO}/commits/{latest_sha}") or {}
                    changed_files = [f.get("filename", "") for f in (det.get("files") or []) if f.get("filename")]
        except Exception:
            pass

        r = requests.get(
            url,
            headers={
                "Authorization": f"Bearer {GH_TOKEN}",
                "Accept": "application/vnd.github+json",
                "Cache-Control": "no-cache",
            },
            timeout=30,
        )
        if r.status_code != 200 or len(r.content) < 500:
            return bot.edit_message_text(f"Gagal mengunduh update (HTTP {r.status_code}).", wait_m.chat.id, wait_m.message_id)
        extracted = []
        with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as tf:
            for m in tf.getmembers():
                if not m.isfile():
                    continue
                parts = m.name.split("/", 1)
                if len(parts) != 2:
                    continue
                rel = parts[1]
                if rel == "bot.py" or (rel.startswith("aurorax/") and rel.endswith(".py")):
                    out_p = os.path.join(tmp_dir, rel)
                    os.makedirs(os.path.dirname(out_p), exist_ok=True)
                    with tf.extractfile(m) as src_f, open(out_p, "wb") as dst_f:
                        dst_f.write(src_f.read())
                    py_compile.compile(out_p, doraise=True)
                    extracted.append(rel)
        if "bot.py" not in extracted:
            return bot.edit_message_text("Update dibatalkan: `bot.py` tidak ditemukan di tarball.", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
        # Terapkan semua modul aurorax/*.py dulu, baru bot.py secara atomik
        for rel in extracted:
            if rel != "bot.py":
                dst_p = os.path.join(dst_root, rel)
                os.makedirs(os.path.dirname(dst_p), exist_ok=True)
                os.replace(os.path.join(tmp_dir, rel), dst_p)
        bot_tmp = os.path.join(tmp_dir, "bot.py")
        with open(bot_tmp, "rb") as f:
            bot_bytes = f.read()
        h = hashlib.sha256(bot_bytes).hexdigest()[:8]
        os.replace(bot_tmp, os.path.join(dst_root, "bot.py"))
        if latest_sha:
            set_setting("bot_commit_sha", latest_sha)

        if prev_sha and latest_sha and prev_sha != latest_sha:
            ver_line = f"`{prev_sha[:7]}` → `{latest_sha[:7]}`"
        elif latest_sha:
            ver_line = f"`{latest_sha[:7]}`" + (" _(sudah versi terbaru)_" if prev_sha == latest_sha else "")
        else:
            ver_line = f"`{h}`"
        detail_block = "\n".join(changelog_lines) if changelog_lines else "• _(detail commit tidak tersedia)_"
        files_line = ""
        if changed_files:
            f_disp = ", ".join(f"`{fn}`" for fn in changed_files[:6])
            if len(changed_files) > 6:
                f_disp += f" (+{len(changed_files) - 6} lainnya)"
            files_line = f"\n📁 *File berubah:* {f_disp}"
        report = (
            f"✅ *Update Bot Terverifikasi!*\n\n"
            f"🔖 *Versi Commit:* {ver_line}\n"
            f"📦 *Terpasang:* `{len(extracted)}` file (`bot.py` `{h}` + modul `aurorax/`){files_line}\n\n"
            f"📝 *Detail Pembaruan:*\n{detail_block}\n\n"
            "🔄 Bot restart otomatis dalam ±3 detik..."
        )
        try:
            bot.edit_message_text(report, wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
        except Exception:
            bot.edit_message_text(report.replace("`", "").replace("*", "").replace("_", ""), wait_m.chat.id, wait_m.message_id)
    except Exception as e:
        return bot.edit_message_text(f"Update dibatalkan (cek sintaks/unduhan gagal): `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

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
    bot.reply_to(msg, f"Saldo user `{tid}` ditambah `{fmt_coin(amt)}` (`Rp{amt:,}`) → total `{fmt_coin(get_balance(tid))}`.", parse_mode="Markdown")


@bot.message_handler(commands=["addcoin"])
def cmd_addcoin(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 3:
        return bot.reply_to(msg, "Format: `/addcoin user_id jumlah_coin` (contoh: `/addcoin 12345 5` atau `/addcoin 12345 1.5`)", parse_mode="Markdown")
    try:
        tid = int(parts[1])
        coins = float(parts[2].replace(",", "."))
        amt = int(round(coins * COIN_IDR_RATE))
    except ValueError:
        return bot.reply_to(msg, "User ID dan jumlah coin harus berupa angka.")
    add_balance(tid, amt)
    bot.reply_to(msg, f"🪙 Saldo user `{tid}` ditambah `{fmt_coin(amt)}` (`Rp{amt:,}`) → total `{fmt_coin(get_balance(tid))}`.", parse_mode="Markdown")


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


@bot.message_handler(commands=["setbottopic", "delbottopic", "listbottopic"])
def cmd_bottopic(msg):
    if msg.chat.type not in ("group", "supergroup"):
        return bot.reply_to(msg, "Perintah ini khusus dijalankan di dalam Topic grup/supergroup.")
    if not _is_group_admin_or_owner(msg):
        return
    cmd = _extract_command_for_this_bot(msg)
    cid = msg.chat.id
    tid = str(getattr(msg, "message_thread_id", None) or 0)
    allowed = _get_allowed_topics(cid)

    if cmd == "listbottopic":
        if not allowed:
            return bot.reply_to(
                msg,
                "📌 *Filter Topic Bot:* Belum dikunci (bot merespon command admin di semua topic).\n"
                "Ketik `/setbottopic` di dalam topic yang diinginkan untuk mengunci respon bot ke topic tersebut.",
                parse_mode="Markdown",
            )
        tlist = ", ".join(f"`{t}`" + (" (General)" if t == "0" else "") for t in sorted(allowed, key=lambda x: int(x) if x.isdigit() else 0))
        return bot.reply_to(
            msg,
            f"📌 *Topic Diizinkan di Grup Ini:*\n{tlist}\n\n"
            f"• Topic saat ini: `{tid}`\n"
            "• Tambah topic ini: `/setbottopic`\n"
            "• Hapus topic ini: `/delbottopic` | Reset semua: `/delbottopic all`",
            parse_mode="Markdown",
        )

    if cmd == "setbottopic":
        allowed.add(tid)
        _save_allowed_topics(cid, allowed)
        tlist = ", ".join(f"`{t}`" for t in sorted(allowed, key=lambda x: int(x) if x.isdigit() else 0))
        return bot.reply_to(
            msg,
            f"✅ *Topic Bot Dikunci!*\n• Topic ID `{tid}` ditambahkan ke daftar izin grup ini.\n"
            f"• Daftar topic aktif: {tlist}\n\n"
            "Di luar topic di atas, bot tidak akan merespon command apa pun di grup ini (kecuali `/setbottopic`, `/delbottopic`, `/listbottopic`).",
            parse_mode="Markdown",
        )

    if cmd == "delbottopic":
        parts = (msg.text or "").split()
        if len(parts) >= 2 and parts[1].lower() == "all":
            _save_allowed_topics(cid, set())
            return bot.reply_to(msg, "✅ Kunci topic direset. Bot kembali merespon command admin di semua topic grup ini.")
        if tid in allowed:
            allowed.discard(tid)
            _save_allowed_topics(cid, allowed)
            rem = ", ".join(f"`{t}`" for t in sorted(allowed, key=lambda x: int(x) if x.isdigit() else 0)) or "_kosong (semua topic terbuka)_"
            return bot.reply_to(msg, f"✅ Topic ID `{tid}` dihapus dari daftar izin.\nSisa topic aktif: {rem}", parse_mode="Markdown")
        return bot.reply_to(msg, f"Topic ID `{tid}` memang tidak ada di daftar izin.", parse_mode="Markdown")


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
        row = db.execute("SELECT chat_id, gki_branch, brand, status, COALESCE(su_variant, 'finasu') FROM gki_finasu_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[3] not in ("quota_hold", "quota_wait"):
            return bot.answer_callback_query(c.id, "Order sudah diproses.")
        chat_id, gki_branch, brand, _, su_variant = row
        su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
        if act == "wait":
            db.execute("UPDATE gki_finasu_orders SET status='quota_wait' WHERE order_id=?", (oid,))
            db.commit()
            bot.send_message(chat_id, f"⏳ Order GKI {su_lbl} *#{oid}* dijadwalkan otomatis berjalan segera setelah kuota server reset.", parse_mode="Markdown")
            return bot.edit_message_text(f"⏸️ Order GKI {su_lbl} #{oid} ditahan (auto-jalan setelah reset kuota).", c.message.chat.id, c.message.message_id)
        ok, state = start_gki_finasu_order(oid, override_quota=True)
        if ok:
            bot.send_message(chat_id, f"✅ Admin menyetujui penjadwalan! Order GKI {su_lbl} Built-in *#{oid}* ({gki_branch} | {brand}) mulai di-build (±12–16 menit).", parse_mode="Markdown")
            return bot.edit_message_text(f"✅ Order GKI {su_lbl} #{oid} DIIZINKAN (override kuota) & BUILDING...", c.message.chat.id, c.message.message_id)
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
    kb.add(InlineKeyboardButton(f"⚡ Preset: boot.img + vbmeta.img ({fmt_coin(bprice)})", callback_data="exbpreset:boot.img,vbmeta.img"))
    kb.add(InlineKeyboardButton(f"⚡ Preset: init_boot.img + vbmeta.img ({fmt_coin(bprice)})", callback_data="exbpreset:init_boot.img,vbmeta.img"))
    kb.add(InlineKeyboardButton(f"⚡ Preset: boot + dtbo + vbmeta ({fmt_coin(bprice)})", callback_data="exbpreset:boot.img,dtbo.img,vbmeta.img"))
    for i in range(0, len(ALLOWED_PARTS), 2):
        row = []
        for p in ALLOWED_PARTS[i : i + 2]:
            mark = "✅" if p in selected else "⬜"
            row.append(InlineKeyboardButton(f"{mark} {p}", callback_data=f"exbtog:{p}"))
        kb.row(*row)
    if selected:
        kb.add(InlineKeyboardButton(f"🚀 Lanjut Kirim Link ({len(selected)} Partisi — {fmt_coin(price)})", callback_data="exbgo:next"))
    else:
        kb.add(InlineKeyboardButton("⚠️ Pilih minimal 1 partisi dulu", callback_data="exbgo:next"))
    kb.add(InlineKeyboardButton("🗜️ Extract .lz4 → .img (Samsung — Gratis)", callback_data="tool:extractlz4"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    sel_txt = ", ".join(f"`{p}`" for p in selected) if selected else "_(belum dipilih)_"
    text = (
        f"📦 *Extract Partisi dari Link ROM `.zip`* (Multi-Select)\n"
        "_Mendukung Recovery/OTA ROM `.zip` & `payload.bin` (tanpa download ROM penuh)._\n\n"
        "🪙 *Skema Harga:*\n"
        f"• 1 Partisi: `{fmt_coin(PRICE_EXTRACT)}` (kirim langsung `.img`)\n"
        f"• 2–3 Partisi (Bundle): `{fmt_coin(bprice)}` (disatukan jadi 1 file `.zip`)\n"
        f"• 4–{EXTRACT_MAX_PARTS} Partisi: `+{fmt_coin(1000)}`/partisi tambahan (1 file `.zip`)\n\n"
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
        f"• Sudah Deodex (`services.jar`): `{fmt_coin(PRICE_SMALI)}`\n"
        f"• Belum Deodex / Auto-Deodex (`services.vdex` / `.zip`): `{fmt_coin(PRICE_SMALI_DEODEX)}`\n\n"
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
    kb.add(InlineKeyboardButton(f"🚀 Lanjut Bayar ({fmt_coin(price)})", callback_data="smpay:go"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="smback:api"))
    chosen_txt = ", ".join(f"`{p}`" for p in selected) if selected else "_(belum ada yang dipilih)_"
    bot.edit_message_text(
        f"🧩 *Langkah 3: Pilih Patch Smali*\n"
        f"• Mode: *{mode_lbl}* (`{fmt_coin(price)}`)\n"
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


def ask_gki_su_variant(chat_id: int, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    for code, lbl in GKI_SU_VARIANTS:
        kb.add(InlineKeyboardButton(lbl, callback_data=f"gkisu:{code}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = (
        "🔥 *GKI Built-in Root — Khusus Kernel GKI 5.10–6.12*\n"
        "_Compile kernel AOSP GKI resmi (5.10 / 5.15 / 6.1 / 6.6 / 6.12) dengan SU Built-in + output AnyKernel3 ZIP / opsi Odin .tar siap flash._\n\n"
        "• Cocok untuk HP GKI 2.0 (Xiaomi, POCO, Samsung OneUI, OnePlus, Infinix, Realme, dll.) yang banner kernelnya memuat `-android12/13/14/15/16-`.\n"
        "• ⚠️ *Bukan untuk Custom Kernel / Non-GKI Modern* (tanpa tag `-androidXX-Y-`, misal `-HyperNet-`/`-qgki-`) karena berisiko *bootloop*. Cek gratis dulu lewat `/cekboot`!\n"
        f"• Harga: Brand *AuroraX* `{fmt_coin(PRICE_AURORA)}` | *Custom Brand* `{fmt_coin(PRICE_CUSTOM_BRAND)}` | Opsi *Odin .tar*: `+{fmt_coin(PRICE_ODIN_TAR)}`.\n\n"
        "Pilih *varian SU Built-in* yang diinginkan:"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_gki_finasu_branch(chat_id: int, msg_id: int = None, su_variant: str = "finasu", hint_branch: str = ""):
    su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
    kb = InlineKeyboardMarkup()
    for br, lbl in GKI_FINASU_BRANCHES:
        mark = " ✅ (Cocok Scan)" if hint_branch and br == hint_branch else ""
        kb.add(InlineKeyboardButton(f"🔥 {lbl}{mark}", callback_data=f"gkibr:{br}"))
    kb.add(InlineKeyboardButton("⬅️ Ganti Varian SU", callback_data="tool:gkifinasu"))
    text = (
        f"🔥 *GKI {su_lbl} Built-in (5.10–6.12)*\n"
        f"Varian dipilih: *{su_lbl}*\n\n"
        "Pilih versi Android & kernel GKI HP Anda (cek di *Tentang Ponsel → Versi Kernel* atau pakai `🔍 Cek boot.img`):"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def _ask_gki_non_gki_guard(chat_id: int, su_variant: str, ev: dict, msg_id: int = None):
    su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
    safe_ban = (ev.get("banner") or "-").replace("`", "'")[:110]
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("🏷️ Rebrand boot.img In-Place (Aman, Tanpa Recompile)", callback_data="tool:rebrandboot"))
    kb.add(InlineKeyboardButton(f"⚠️ Saya Paham Risikonya, Tetap Lanjut GKI {su_lbl}", callback_data=f"gkiconf:proceed:{su_variant}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    text = (
        "🚨 *PERINGATAN NON-GKI MODERN / CUSTOM KMI*\n\n"
        f"Hasil scan terakhir Anda:\n`{safe_ban}`\n\n"
        "Kernel ini *tidak memuat tag KMI AOSP resmi* (`-android12/13/14/15/16-`). "
        "Mem-flash kernel GKI LTS generik pada device ini *berisiko tinggi BOOTLOOP* karena ketidakcocokan modul vendor (`vendor_dlkm`/`vendor_boot`).\n\n"
        "• Jika FinaSU/KSU sudah terpasang & hanya ingin ganti nama kernel → pilih *Rebrand boot.img In-Place*.\n"
        "• Jika tetap ingin order GKI LTS generik (wajib uji pakai `fastboot boot` dulu), klik tombol konfirmasi di bawah."
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def ask_gki_finasu_brand(chat_id: int, msg_id: int, gki_branch: str, su_variant: str = "finasu"):
    su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"Pakai Brand AuroraX - {fmt_coin(PRICE_AURORA)}", callback_data="gkibrand:aurora"))
    kb.add(InlineKeyboardButton(f"Custom Brand (Nama Sendiri) - {fmt_coin(PRICE_CUSTOM_BRAND)}", callback_data="gkibrand:custom"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"gkisu:{su_variant}"))
    bot.edit_message_text(
        f"Target: *GKI {su_lbl} Built-in (`{gki_branch}`)*\n\nPilih opsi brand `uname` kernel:",
        chat_id,
        msg_id,
        parse_mode="Markdown",
        reply_markup=kb,
    )


def ask_gki_output_format(chat_id: int, st: dict, msg_id: int = None):
    su_lbl = GKI_SU_LABELS.get(st.get("su_variant", "finasu"), "FinaSU")
    base = st.get("brand_base_amount", PRICE_AURORA)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"📦 AnyKernel3 .zip (Standar) — {fmt_coin(base)}", callback_data="gkiout:zip"))
    kb.add(InlineKeyboardButton(f"📲 Odin .tar Siap Flash (+{fmt_coin(PRICE_ODIN_TAR)}) — {fmt_coin(base + PRICE_ODIN_TAR)}", callback_data="gkiout:tar"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"gkibr:{st['gki_branch']}"))
    text = (
        f"Target: *GKI {su_lbl} Built-in* (`{st['gki_branch']}`)\n"
        f"Brand: *{st['brand']}*\n\n"
        "📦 *Pilih Format Output Kernel:*\n"
        "• *AnyKernel3 .zip* — flash lewat TWRP / Kernel Flasher (Xiaomi, POCO, OnePlus, dll.).\n"
        f"• *Odin .tar* (`+{fmt_coin(PRICE_ODIN_TAR)}`) — khusus Samsung / Odin: auto-repack kernel GKI ke `boot.img` stock Anda menjadi `.tar` siap flash di slot *AP* Odin (tetap dapat `.zip` cadangan).\n\n"
        "_Untuk opsi Odin .tar, Anda akan diminta kirim boot.img / boot.img.lz4 bawaan HP._"
    )
    if msg_id:
        try:
            bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
        except Exception:
            bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


def finalize_gki_finasu_order(
    uid: int,
    chat_id: int,
    gki_branch: str,
    brand: str,
    base_amt: int,
    username: str = "",
    su_variant: str = "finasu",
    output_fmt: str = "zip",
    boot_source: str = "",
):
    su_variant = su_variant if su_variant in GKI_SU_LABELS else "finasu"
    su_lbl = GKI_SU_LABELS[su_variant]
    output_fmt = (output_fmt or "zip").strip().lower()
    if output_fmt not in ("zip", "tar"):
        output_fmt = "zip"
    boot_source = (boot_source or "").strip()
    out_lbl = "Odin .tar + AnyKernel3 .zip" if output_fmt == "tar" else "AnyKernel3 .zip"
    oid = f"GF{int(time.time()) % 100000}"
    amt = with_unique_code(base_amt)
    db.execute(
        "INSERT INTO gki_finasu_orders(order_id, user_id, chat_id, gki_branch, brand, amount, status, su_variant, output_fmt, boot_source) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (oid, uid, chat_id, gki_branch, brand, amt, "waiting_payment", su_variant, output_fmt, boot_source),
    )
    db.commit()
    if is_free_tester(username):
        user_state.pop(uid, None)
        ok, state = start_gki_finasu_order(oid)
        if ok and state == "quota_hold":
            return bot.send_message(chat_id, f"⏳ Order GKI {su_lbl} *#{oid}* menunggu konfirmasi kuota admin.", parse_mode="Markdown")
        if ok:
            return bot.send_message(
                chat_id,
                f"Mode Uji Coba (Gratis) aktif untuk `@{username}`!\nOrder GKI {su_lbl} Built-in *#{oid}* (`{gki_branch}` | `{brand}` | `{out_lbl}`) mulai di-build (±12–16 menit).",
                parse_mode="Markdown",
            )
        return bot.send_message(chat_id, f"Gagal trigger GitHub Actions ({state}).")

    user_state[uid] = {"step": "wait_gkifinasu_proof", "order_id": oid}
    bal = get_balance(uid)
    w_amt = wallet_price(amt)
    stars = idr_to_stars(amt)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:gki:{oid}"))
    if bal >= w_amt:
        kb.add(InlineKeyboardButton(f"💳 Bayar Saldo (Hemat → {fmt_coin(w_amt)} | Saldo {fmt_coin(bal)})", callback_data=f"paybal:gki:{oid}"))
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            chat_id,
            q,
            caption=(
                f"Order GKI {su_lbl} Built-in *#{oid}*\n"
                f"Varian SU: *{su_lbl}*\n"
                f"Kernel GKI: `{gki_branch}`\n"
                f"Brand: *{brand}*\n"
                f"Output: *{out_lbl}*\n"
                f"Total: *{fmt_coin(amt, strip_unique=True)}* (Transfer QRIS: *Rp{amt:,}*)\n"
                f"Total Coin Wallet: *{fmt_coin(w_amt)}* _(hemat {fmt_coin(max(0, ((amt // 1000) * 1000) - w_amt))} | Saldo: {fmt_coin(bal)})_\n"
                f"Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_\n\n"
                "⚠️ Jika transfer QRIS, nominal *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Stars / Saldo*).\n"
                "⚠️ *Disclaimer:* Wajib backup `boot.img` / `init_boot.img` original sebelum flash hasil recompile."
            ),
            parse_mode="Markdown",
            reply_markup=kb,
        )


@bot.message_handler(commands=["finasu", "bakasu", "kowsu", "aurorasu"])
def cmd_finasu(msg):
    cmd = (msg.text or "").split()[0].lstrip("/").split("@")[0].lower()
    if cmd in GKI_SU_LABELS:
        user_state[msg.from_user.id] = {"step": "gki_pick_branch", "su_variant": cmd}
        ask_gki_finasu_branch(msg.chat.id, su_variant=cmd)
    else:
        user_state.pop(msg.from_user.id, None)
        ask_gki_su_variant(msg.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:gkifinasu")
def cb_gkifinasu(c):
    user_state.pop(c.from_user.id, None)
    bot.answer_callback_query(c.id)
    ask_gki_su_variant(c.message.chat.id, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkisu:"))
def cb_gkisu(c):
    su = c.data.split(":", 1)[1]
    if su not in GKI_SU_LABELS:
        return
    ev = _get_gki_scan_cache(c.from_user.id)
    bot.answer_callback_query(c.id)
    if ev and ev.get("non_gki_modern"):
        return _ask_gki_non_gki_guard(c.message.chat.id, su, ev, c.message.message_id)
    user_state[c.from_user.id] = {"step": "gki_pick_branch", "su_variant": su}
    hint_br = (ev or {}).get("gki_branch_hint", "")
    ask_gki_finasu_branch(c.message.chat.id, c.message.message_id, su_variant=su, hint_branch=hint_br)


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkiconf:proceed:"))
def cb_gki_non_gki_proceed(c):
    su = c.data.split(":", 2)[2]
    if su not in GKI_SU_LABELS:
        return
    user_state[c.from_user.id] = {"step": "gki_pick_branch", "su_variant": su, "non_gki_confirmed": True}
    bot.answer_callback_query(c.id, "Konfirmasi risiko diterima.")
    ask_gki_finasu_branch(c.message.chat.id, c.message.message_id, su_variant=su)


def ask_rebrand_brand(chat_id: int, msg_id: int = None):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("🏷️ Pakai Brand AuroraX", callback_data="rebrand:aurora"))
    kb.add(InlineKeyboardButton("✏️ Custom Brand (Ketik Nama Sendiri)", callback_data="rebrand:custom"))
    kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:menu"))
    text = (
        "🏷️ *Rebrand `boot.img` In-Place (Gratis & Tanpa Recompile)*\n\n"
        "• Mengganti nama brand kernel (`uname -r` & *Tentang Ponsel → Versi Kernel*) langsung pada `boot.img` yang sudah ada (misal kernel custom/GKI yang sudah tertanam FinaSU/KSU).\n"
        "• *Aman 100% dari bootloop modul vendor:* `VERMAGIC_STRING` dan path `/lib/firmware/` dijaga tetap utuh.\n"
        "• Mendukung `boot.img` Android 12–16 (`Image` mentah, Header v0–v4, maks 135 MB).\n\n"
        "Pilih brand yang ingin dipasang:"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["rebrandboot"])
def cmd_rebrandboot(msg):
    user_state.pop(msg.from_user.id, None)
    ask_rebrand_brand(msg.chat.id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:rebrandboot")
def cb_tool_rebrandboot(c):
    user_state.pop(c.from_user.id, None)
    bot.answer_callback_query(c.id)
    ask_rebrand_brand(c.message.chat.id, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("rebrand:"))
def cb_rebrand_brand(c):
    choice = c.data.split(":", 1)[1]
    bot.answer_callback_query(c.id)
    if choice == "aurora":
        user_state[c.from_user.id] = {"step": "wait_rebrand_boot", "rebrand_name": "AuroraX"}
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:rebrandboot"))
        bot.edit_message_text(
            "🏷️ Brand dipilih: *AuroraX*\n\n"
            "Sekarang kirim file `boot.img` (sebagai *Document/File*, maks 135 MB) ke chat ini.",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )
    elif choice == "custom":
        user_state[c.from_user.id] = {"step": "wait_rebrand_brand"}
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:rebrandboot"))
        bot.edit_message_text(
            "✏️ Ketik *nama brand* yang diinginkan (2–24 karakter: huruf, angka, `-`, `_`, `.`, tanpa spasi).\nContoh: `AuroraX` atau `VortexX`",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )


def ask_clean_boot(chat_id: int, msg_id: int = None, uid: int = None):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("🪙 Top-Up Coin Wallet", callback_data="tool:wallet"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    bal_line = f" (Saldo Anda: `{fmt_coin(get_balance(uid))}`)" if uid else ""
    text = (
        f"🧹 *Create Clean `boot.img` / `init_boot.img`* (`{fmt_coin(PRICE_CLEAN_BOOT)}`)\n\n"
        f"💰 *Biaya:* *{fmt_coin(PRICE_CLEAN_BOOT)}* (`Rp{PRICE_CLEAN_BOOT:,}`){bal_line}\n"
        "🛡️ _Bisa bayar pakai Coin Wallet, QRIS, atau Telegram Stars — otomatis refund jika file gagal diproses._\n\n"
        "Bot akan membersihkan file `boot.img` atau `init_boot.img` yang sudah dipatch root agar kembali bersih siap flash unroot:\n"
        "• *Magisk:* memulihkan `.backup/init` → `init`, menghapus `.backup`, `overlay.d`, dan file sisa Magisk.\n"
        "• *KernelSU / KSUN / YukiSU / AuroraSU LKM:* memulihkan `init.real` → `init`, menghapus `kernelsu.ko` & `ksuinit`.\n"
        "• *APatch / FolkPatch / Aster (`KP1158`):* unpatch kernel ARM64 ke `Image` stock asli (setara `kptools -u`).\n"
        "• *AVB & Header:* menghapus AVB footer (`AVBf`/`AVB0`), boot signature v4, dan menghitung ulang header/SHA-1.\n"
        "• Mendukung `.img`, `.img.lz4` (Samsung), dan `.img.gz` (Header v0–v4, maks `135 MB`).\n\n"
        "📤 Sekarang kirim file `boot.img` / `init_boot.img` Anda sebagai *Document/File* ke chat ini."
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


@bot.message_handler(commands=["cleanboot"])
def cmd_cleanboot(msg):
    user_state[msg.from_user.id] = {"step": "wait_clean_boot"}
    ask_clean_boot(msg.chat.id, uid=msg.from_user.id)


@bot.callback_query_handler(func=lambda c: c.data == "tool:cleanboot")
def cb_tool_cleanboot(c):
    user_state[c.from_user.id] = {"step": "wait_clean_boot"}
    bot.answer_callback_query(c.id)
    ask_clean_boot(c.message.chat.id, c.message.message_id, uid=c.from_user.id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkibr:"))
def cb_gkibr(c):
    br = c.data.split(":", 1)[1]
    if br not in {b[0] for b in GKI_FINASU_BRANCHES}:
        return
    prev = user_state.get(c.from_user.id) or {}
    su = prev.get("su_variant", "finasu")
    user_state[c.from_user.id] = {"step": "gki_pick_brand", "gki_branch": br, "su_variant": su}
    bot.answer_callback_query(c.id)
    ask_gki_finasu_brand(c.message.chat.id, c.message.message_id, br, su_variant=su)


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkibrand:"))
def cb_gkibrand_pick(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "gki_pick_brand":
        return bot.answer_callback_query(c.id, "Sesi habis, pilih menu GKI Built-in lagi.")
    choice = c.data.split(":")[1]
    if choice == "aurora":
        st["brand"] = "AuroraX"
        st["brand_base_amount"] = PRICE_AURORA
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        st["step"] = "gki_pick_outfmt"
        bot.answer_callback_query(c.id)
        ask_gki_output_format(c.message.chat.id, st, c.message.message_id)
    elif choice == "custom":
        st["brand_base_amount"] = PRICE_CUSTOM_BRAND
        st["step"] = "wait_gkifinasu_custom_brand"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"gkibr:{st['gki_branch']}"))
        bot.answer_callback_query(c.id)
        bot.edit_message_text(
            "Ketik *nama brand* yang diinginkan (2-24 karakter: huruf, angka, `-`, `_`, `.`).\nContoh: `MyKernel` atau `VortexX`",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )


@bot.callback_query_handler(func=lambda c: c.data.startswith("gkiout:"))
def cb_gki_outfmt(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") not in ("gki_pick_outfmt", "wait_gki_odin_boot"):
        return bot.answer_callback_query(c.id, "Sesi habis, pilih menu GKI Built-in lagi.")
    fmt = c.data.split(":", 1)[1]
    base = st.get("brand_base_amount", PRICE_AURORA)
    su = st.get("su_variant", "finasu")
    if fmt == "zip":
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        bot.answer_callback_query(c.id, "Membuat order...")
        finalize_gki_finasu_order(
            uid,
            c.message.chat.id,
            st["gki_branch"],
            st["brand"],
            base,
            c.from_user.username or "",
            su_variant=su,
            output_fmt="zip",
            boot_source="",
        )
    elif fmt == "tar":
        st["output_fmt"] = "tar"
        st["step"] = "wait_gki_odin_boot"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("📦 Ganti ke AnyKernel3 .zip Saja", callback_data="gkiout:zip"))
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"gkibr:{st['gki_branch']}"))
        bot.answer_callback_query(c.id)
        bot.edit_message_text(
            f"📲 *Opsi Output Odin .tar (+{fmt_coin(PRICE_ODIN_TAR)})*\n\n"
            "Kirim file `boot.img` atau `boot.img.lz4` bawaan (stock) HP Anda ke chat ini (upload langsung hingga 150 MB, atau kirim link Google Drive / HTTPS publik).\n\n"
            "_Catatan: File ini dipakai untuk auto-repack kernel GKI hasil compile agar boot header & ramdisk 100% cocok dengan HP Samsung Anda._",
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
        "SELECT user_id, chat_id, gki_branch, brand, amount, status, COALESCE(su_variant, 'finasu') FROM gki_finasu_orders WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row or row[5] != "waiting_verify":
        return bot.answer_callback_query(c.id, "Order sudah diproses.")
    uid, chat_id, gki_branch, brand, amt, _, su_variant = row
    su_lbl = GKI_SU_LABELS.get(su_variant, "FinaSU")
    if act == "no":
        db.execute("UPDATE gki_finasu_orders SET status='rejected' WHERE order_id=?", (oid,))
        db.commit()
        bot.send_message(chat_id, f"Order GKI {su_lbl} #{oid} ditolak admin.")
        return bot.edit_message_caption(f"Order GKI {su_lbl} #{oid} DITOLAK.", c.message.chat.id, c.message.message_id)
    reward_referrer(uid, amt)
    ok, state = start_gki_finasu_order(oid)
    if ok and state == "quota_hold":
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Order GKI {su_lbl} *#{oid}* diverifikasi! Order menunggu konfirmasi penjadwalan admin karena kuota server sedang penuh.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order GKI {su_lbl} #{oid} APPROVED (QUOTA HOLD).", c.message.chat.id, c.message.message_id)
    elif ok:
        bot.send_message(
            chat_id,
            f"✅ Pembayaran Order GKI {su_lbl} Built-in *#{oid}* diverifikasi! Build berjalan di GitHub Actions (±12–16 menit). AnyKernel3 ZIP akan dikirim otomatis ke sini.",
            parse_mode="Markdown",
        )
        bot.edit_message_caption(f"Order GKI {su_lbl} #{oid} APPROVED & BUILDING...", c.message.chat.id, c.message.message_id)
    else:
        bot.send_message(ADMIN_ID, f"Gagal trigger GKI {su_lbl} Order #{oid} ({state}).")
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
    stars = idr_to_stars(amt)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:smali:{oid}"))
    if bal >= w_amt:
        kb.add(InlineKeyboardButton(f"💳 Bayar Saldo (Hemat → {fmt_coin(w_amt)} | Saldo {fmt_coin(bal)})", callback_data=f"paybal:smali:{oid}"))
    with open(QRIS_PATH, "rb") as q:
        bot.send_photo(
            c.message.chat.id,
            q,
            caption=(
                f"Order Smali Patcher *#{oid}*\n"
                f"Android API: `{api}`\n"
                f"Patch: `{patches_csv}`\n"
                f"Total: *{fmt_coin(amt, strip_unique=True)}* (Transfer QRIS: *Rp{amt:,}*)\n"
                f"Total Coin Wallet: *{fmt_coin(w_amt)}* _(hemat {fmt_coin(max(0, ((amt // 1000) * 1000) - w_amt))} | Saldo: {fmt_coin(bal)})_\n"
                f"Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_\n\n"
                "⚠️ Jika transfer QRIS, nominal *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Stars / Saldo*).\n"
                "_Catatan: Selalu siapkan akses disable modul (KSU/TWRP/Safe Mode) sebelum flash._"
            ),
            parse_mode="Markdown",
            reply_markup=kb,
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
        f"Partisi dipilih: *`{part}`* (`{fmt_coin(PRICE_EXTRACT)}`)\n\n"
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
        f"🪙 *Tarif:* `{fmt_coin(bprice)}` ({pkg_note})\n\n"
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

    if st and st.get("step") == "wait_tcp_ak3":
        if not fname.endswith(".zip"):
            return bot.reply_to(msg, "Kirim file *AnyKernel3 `.zip`* yang valid (bukan `.img`).", parse_mode="Markdown")
        if doc.file_size and doc.file_size > 65 * 1024 * 1024:
            return bot.reply_to(msg, "File `.zip` terlalu besar (> 65 MB) untuk AnyKernel3.")
        wait_m = bot.reply_to(msg, f"🔍 Memindai kernel & algoritma TCP di `{doc.file_name}`...", parse_mode="Markdown")

        def _scan_ak3_tcp():
            tmp_dir = tempfile.mkdtemp(prefix="tcptweak_")
            try:
                if doc.file_size and doc.file_size > 19 * 1024 * 1024:
                    raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=68 * 1024 * 1024)
                else:
                    fi = bot.get_file(doc.file_id)
                    raw = bot.download_file(fi.file_path)
                info = detect_kernel_tcp_algos(raw)
                if not info.get("ok"):
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return bot.edit_message_text(f"❌ {info.get('error')}", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
                tmp_path = os.path.join(tmp_dir, "orig.zip")
                with open(tmp_path, "wb") as f:
                    f.write(raw)
                del raw
                prev_dir = (user_state.get(uid) or {}).get("ak3_tmp_dir")
                if prev_dir and prev_dir != tmp_dir:
                    shutil.rmtree(prev_dir, ignore_errors=True)
                avail = info["available"]
                rec = info["recommended"]
                user_state[uid] = {
                    "step": "pick_ak3_tcp",
                    "ak3_tmp_dir": tmp_dir,
                    "ak3_tmp_path": tmp_path,
                    "ak3_name": doc.file_name or "AnyKernel3.zip",
                    "tcp_avail": avail,
                    "tcp_rec": rec,
                }
                kb = InlineKeyboardMarkup()
                for alg in avail[:8]:
                    star = " ⭐ (Rekomendasi)" if alg == rec else ""
                    kb.add(InlineKeyboardButton(f"🌐 Terapkan {alg.upper()}{star}", callback_data=f"ak3tcp:{alg}"))
                if "bbr" not in avail:
                    kb.add(InlineKeyboardButton("🔨 BBR Tidak Ada? Recompile Baru (Tanam BBR)", callback_data="tcpmode:recompile"))
                kb.add(InlineKeyboardButton("⬅️ Batal", callback_data="tool:tcptweak"))
                avail_str = ", ".join(f"`{a}`" for a in avail)
                bot.edit_message_text(
                    "🌐 *Hasil Scan TCP Congestion — AnyKernel3*\n\n"
                    f"• File: `{doc.file_name}`\n"
                    f"• Kernel: `{info['banner'][:95]}`\n"
                    f"• Default saat ini: `{info['default_algo']}`\n"
                    f"• Tersedia di kernel: {avail_str}\n\n"
                    f"⭐ *Rekomendasi Terbaik:* *`{rec.upper()}`*\n"
                    f"_{info['rec_reason']}_\n\n"
                    "Pilih algoritma TCP yang ingin diterapkan:",
                    wait_m.chat.id,
                    wait_m.message_id,
                    parse_mode="Markdown",
                    reply_markup=kb,
                )
            except Exception as e:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                bot.edit_message_text(f"❌ Gagal memindai ZIP: `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")

        threading.Thread(target=_scan_ak3_tcp, daemon=True).start()
        return

    if st and st.get("step") == "wait_totar_file":
        if not fname.endswith(".img"):
            return bot.reply_to(msg, "Kirim file berakhiran `.img` (contoh: `boot.img` atau `folk_patched_*.img`).", parse_mode="Markdown")
        if doc.file_size and doc.file_size > 150 * 1024 * 1024:
            return bot.reply_to(msg, "File `.img` terlalu besar (> 150 MB).")
        user_state.pop(uid, None)
        wait_m = bot.reply_to(msg, f"📲 Membungkus `{doc.file_name}` menjadi `.tar` siap Odin...", parse_mode="Markdown")

        def _do_totar():
            tmp_dir = tempfile.mkdtemp(prefix="totar_")
            try:
                in_path = os.path.join(tmp_dir, "input.img")
                if doc.file_size and doc.file_size > 19 * 1024 * 1024:
                    raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=155 * 1024 * 1024)
                    with open(in_path, "wb") as f:
                        f.write(raw)
                    del raw
                else:
                    fi = bot.get_file(doc.file_id)
                    raw = bot.download_file(fi.file_path)
                    with open(in_path, "wb") as f:
                        f.write(raw)
                    del raw
                low = (doc.file_name or "boot.img").lower()
                if "init_boot" in low:
                    arc_name = "init_boot.img"
                elif "vendor_boot" in low:
                    arc_name = "vendor_boot.img"
                elif "recovery" in low:
                    arc_name = "recovery.img"
                elif "vbmeta" in low:
                    arc_name = "vbmeta.img"
                else:
                    arc_name = "boot.img"
                tar_name = f"AuroraX-Odin-{arc_name[:-4]}.tar"
                tar_path = os.path.join(tmp_dir, tar_name)
                with tarfile.open(tar_path, "w", format=tarfile.USTAR_FORMAT) as tf:
                    tf.add(in_path, arcname=arc_name)
                tsize = os.path.getsize(tar_path)
                cap = (
                    f"✅ *File `.tar` Siap Flash Odin!*\n"
                    f"• Isi arsip: `{arc_name}` ({tsize/1024/1024:.2f} MB)\n"
                    f"• Masukkan `{tar_name}` ke slot *AP* di Odin lalu klik *Start*."
                )
                if tsize > 49 * 1024 * 1024:
                    send_large_via_telethon(msg.chat.id, tar_path, cap)
                else:
                    with open(tar_path, "rb") as f:
                        bot.send_document(msg.chat.id, f, caption=cap, parse_mode="Markdown", visible_file_name=tar_name)
                try:
                    bot.delete_message(wait_m.chat.id, wait_m.message_id)
                except Exception:
                    pass
            except Exception as e:
                bot.edit_message_text(f"Gagal membuat `.tar`: `{e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

        threading.Thread(target=_do_totar, daemon=True).start()
        return

    if st and st.get("step") in ("wait_odin_boot", "wait_gki_odin_boot"):
        expected_step = st.get("step")
        if not fname.endswith((".img", ".lz4", ".gz")):
            return bot.reply_to(
                msg,
                "Kirim file `boot.img`, `boot.img.lz4`, atau `boot.img.gz` bawaan HP (atau kirim link Google Drive publik).",
                parse_mode="Markdown",
            )
        wait_m = bot.reply_to(msg, "📲 Memeriksa & menyiapkan `boot.img` stock untuk auto-repack Odin `.tar`...", parse_mode="Markdown")

        def _do_bridge_boot():
            try:
                url = bridge_boot_to_tmpfiles(msg.chat.id, msg.message_id, doc.file_id, doc.file_size or 0, doc.file_name or "boot.img")
                cur_st = user_state.get(uid)
                if not cur_st or cur_st.get("step") != expected_step:
                    return
                cur_st["output_fmt"] = "tar"
                cur_st["boot_source"] = url
                bot.edit_message_text("✅ `boot.img` stock valid & siap untuk auto-repack Odin `.tar`!", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
                if expected_step == "wait_gki_odin_boot":
                    base_amt = cur_st.get("brand_base_amount", PRICE_AURORA) + PRICE_ODIN_TAR
                    finalize_gki_finasu_order(
                        uid,
                        msg.chat.id,
                        cur_st["gki_branch"],
                        cur_st["brand"],
                        base_amt,
                        msg.from_user.username or "",
                        su_variant=cur_st.get("su_variant", "finasu"),
                        output_fmt="tar",
                        boot_source=url,
                    )
                else:
                    cur_st["base_amount"] = cur_st.get("brand_base_amount", cur_st.get("base_amount", PRICE_SAMSUNG_AURORA)) + PRICE_ODIN_TAR
                    cur_st["step"] = "pick_prio"
                    ask_priority(msg.chat.id, cur_st)
            except Exception as e:
                bot.edit_message_text(
                    f"❌ Gagal memproses `boot.img`: `{e}`\n\nCoba kirim ulang file `boot.img` / `boot.img.lz4` yang valid, atau kirim link Google Drive publik.",
                    wait_m.chat.id,
                    wait_m.message_id,
                    parse_mode="Markdown",
                )

        threading.Thread(target=_do_bridge_boot, daemon=True).start()
        return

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
                        head24 = f.read(68 * 1024 * 1024)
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

    if st and st.get("step") == "wait_rebrand_boot":
        if not fname.endswith((".img", ".win")):
            return bot.reply_to(msg, "Kirim file `boot.img` (ekstensi `.img`) sebagai *Document/File*.", parse_mode="Markdown")
        if doc.file_size and doc.file_size > 135 * 1024 * 1024:
            return bot.reply_to(msg, "File `boot.img` terlalu besar (> 135 MB).", parse_mode="Markdown")
        brand_nm = st.get("rebrand_name") or "AuroraX"
        wait_m = bot.reply_to(msg, f"🏷️ Mem-patch brand *{brand_nm}* ke `boot.img` (menjaga `VERMAGIC_STRING` tetap utuh)...", parse_mode="Markdown")

        def _do_rebrand_boot():
            tmp_dir = tempfile.mkdtemp(prefix="rebrand_")
            try:
                if doc.file_size and doc.file_size > 19 * 1024 * 1024:
                    raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=136 * 1024 * 1024)
                else:
                    fi = bot.get_file(doc.file_id)
                    raw = bot.download_file(fi.file_path)
                res = rebrand_boot_image_bytes(raw, brand_nm)
                del raw
                if not res.get("ok"):
                    safe_e = str(res.get("error") or "Gagal patch").replace("`", "'")
                    return bot.edit_message_text(f"❌ Gagal rebrand `boot.img`: {safe_e}", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
                out_name = f"boot_{res['brand']}.img"
                out_path = os.path.join(tmp_dir, out_name)
                with open(out_path, "wb") as f:
                    f.write(res["data"])
                fsize = len(res["data"])
                cap = (
                    f"✅ *Rebrand `boot.img` Selesai!*\n"
                    f"• Release lama: `{res['old_release']}`\n"
                    f"• Release baru: `{res['new_release']}`\n"
                    f"• Builder baru: `{res['new_builder']}`\n"
                    f"• `VERMAGIC_STRING` modul vendor: *Utuh 100%*\n"
                    f"• Ukuran: `{fsize/1024/1024:.2f} MB`\n\n"
                    "🛡️ *Cara Uji & Flash Aman:*\n"
                    f"1. Uji sementara: `fastboot boot {out_name}`\n"
                    f"2. Jika normal: `fastboot flash boot {out_name}`"
                )
                if fsize > 49 * 1024 * 1024:
                    send_large_via_telethon(msg.chat.id, out_path, cap)
                else:
                    with open(out_path, "rb") as f:
                        bot.send_document(msg.chat.id, f, caption=cap, parse_mode="Markdown", visible_file_name=out_name)
                user_state.pop(uid, None)
                try:
                    bot.delete_message(wait_m.chat.id, wait_m.message_id)
                except Exception:
                    pass
            except Exception as e:
                safe_e = str(e).replace("`", "'")[:180]
                bot.edit_message_text(f"❌ Error rebrand `boot.img`: `{safe_e}`", wait_m.chat.id, wait_m.message_id, parse_mode="Markdown")
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

        threading.Thread(target=_do_rebrand_boot, daemon=True).start()
        return

    if st and st.get("step") == "wait_clean_boot":
        if not fname.endswith((".img", ".win", ".lz4", ".gz")):
            return bot.reply_to(
                msg,
                "Kirim file `boot.img` / `init_boot.img` (boleh `.img`, `.img.lz4`, atau `.img.gz`) sebagai *Document/File*.",
                parse_mode="Markdown",
            )
        if doc.file_size and doc.file_size > 135 * 1024 * 1024:
            return bot.reply_to(msg, "File terlalu besar (> 135 MB).", parse_mode="Markdown")
        orig_fname = (doc.file_name or fname).strip() or "boot.img"
        fsize_in = int(doc.file_size or 0)
        oid = f"CB{int(time.time()) % 100000}{random.randint(10, 99)}"
        amt = with_unique_code(PRICE_CLEAN_BOOT)
        db.execute(
            "INSERT INTO clean_boot_orders VALUES (?,?,?,?,?,?,?,?,?)",
            (oid, uid, msg.chat.id, doc.file_id, msg.message_id, orig_fname, fsize_in, amt, "waiting_payment"),
        )
        db.commit()
        uname = msg.from_user.username or ""
        if is_free_tester(uname):
            user_state.pop(uid, None)
            db.execute("UPDATE clean_boot_orders SET status='paid', amount=0 WHERE order_id=?", (oid,))
            db.commit()
            threading.Thread(target=deliver_clean_boot_order, args=(oid, "free"), daemon=True).start()
            return
        user_state[uid] = {"step": "wait_cleanboot_proof", "order_id": oid}
        bal = get_balance(uid)
        w_amt = wallet_price(amt)
        stars = idr_to_stars(amt)
        kb = InlineKeyboardMarkup()
        if bal >= w_amt:
            kb.add(InlineKeyboardButton(f"🪙 Bayar Instan Pakai Coin ({fmt_coin(w_amt)})", callback_data=f"paybal:cleanboot:{oid}"))
        else:
            kb.add(InlineKeyboardButton("🪙 Top-Up Coin Wallet", callback_data="tool:wallet"))
        kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:cleanboot:{oid}"))
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
        safe_fn = orig_fname.replace("`", "'")[:64]
        cap_inv = (
            f"🧹 *Order Create Clean IMG #{oid}*\n"
            f"• File: `{safe_fn}` (`{fsize_in/1024/1024:.2f} MB`)\n"
            f"• Harga: *{fmt_coin(w_amt)}* (Saldo Anda: `{fmt_coin(bal)}`)\n"
            f"• Transfer QRIS: *Rp{amt:,}* | Telegram Stars: *{stars} ⭐*\n\n"
            "🛡️ _Jika file gagal diproses / korup, Coin atau Stars akan otomatis di-refund._\n\n"
            "Klik tombol *Bayar Pakai Coin / Stars* untuk proses instan, atau transfer QRIS *persis sampai 3 digit terakhir* lalu kirim bukti transfer ke chat ini."
        )
        if os.path.exists(QRIS_PATH):
            with open(QRIS_PATH, "rb") as q:
                return bot.send_photo(msg.chat.id, q, caption=cap_inv, parse_mode="Markdown", reply_markup=kb)
        return bot.send_message(msg.chat.id, cap_inv, parse_mode="Markdown", reply_markup=kb)

    if not (st and st.get("step") == "wait_boot_scan") and not fname.endswith((".img", ".win", ".zip")):
        return
    is_zip = fname.endswith(".zip")
    if is_zip and doc.file_size and doc.file_size > 65 * 1024 * 1024:
        return bot.reply_to(msg, "File `.zip` terlalu besar untuk AnyKernel3 (> 65 MB). Jika ini file ROM penuh, gunakan menu *📦 Extract Partisi ROM*.", parse_mode="Markdown")
    wait_m = bot.reply_to(msg, "Memeriksa `AnyKernel3 .zip`..." if is_zip else "Memeriksa `boot.img`...", parse_mode="Markdown")
    try:
        if doc.file_size and doc.file_size > 19 * 1024 * 1024:
            max_b = 68 * 1024 * 1024
            raw = download_large_via_telethon(msg.chat.id, msg.message_id, max_bytes=max_b)
        else:
            fi = bot.get_file(doc.file_id)
            raw = bot.download_file(fi.file_path)
        res = inspect_anykernel_zip_bytes(raw) if is_zip else inspect_boot_bytes(raw)
    except Exception as e:
        res = {"ok": False, "error": str(e)}
    kb = InlineKeyboardMarkup()
    if res["ok"]:
        _save_gki_scan_cache(uid, res)
        user_state[uid] = {
            "step": "scanned",
            "scanned_banner": res["banner"][:150],
            "scanned_codename": res.get("ak3_codename", ""),
        }
        if res["ver_tuple"] < (5, 10):
            kb.add(InlineKeyboardButton("🚀 Lanjut Order Recompile (Pakai Info Ini)", callback_data="fromscan:order"))
        elif res["ver_tuple"] >= (5, 10):
            if res.get("non_gki_modern"):
                kb.add(InlineKeyboardButton("🏷️ Rebrand boot.img In-Place (Aman)", callback_data="tool:rebrandboot"))
                kb.add(InlineKeyboardButton("⚠️ Tetap Order GKI Built-in (Risiko Bootloop)", callback_data="tool:gkifinasu"))
            else:
                kmi_lbl = f" ({res['gki_kmi']})" if res.get("gki_kmi") else " (GKI 5.10–6.12)"
                kb.add(InlineKeyboardButton(f"🔥 Order GKI Built-in{kmi_lbl}", callback_data="tool:gkifinasu"))
                kb.add(InlineKeyboardButton("🏷️ Rebrand boot.img In-Place (Gratis)", callback_data="tool:rebrandboot"))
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


from aurorax.license_api import register_license_handlers  # noqa: E402

register_license_handlers(bot, ADMIN_ID, get_setting, set_setting)


@bot.message_handler(commands=["addvadmin"])
def cmd_add_voucher_admin(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 2:
        return bot.reply_to(msg, "Format: `/addvadmin @username` (contoh: `/addvadmin budi123`)", parse_mode="Markdown")
    u = add_voucher_admin(parts[1])
    bot.reply_to(
        msg,
        f"👑 Username `@{u}` ditambahkan sebagai *Admin Voucher Aurora Module*.\n"
        f"Tarif aktif: Ecer `Rp{PRICE_VOUCHER_ADMIN_RETAIL:,}`, Paket 5–24 `Rp{PRICE_VOUCHER_ADMIN_BULK:,}`/pcs, Paket 25 `Rp{PRICE_VOUCHER_ADMIN_25:,}`.",
        parse_mode="Markdown",
    )


@bot.message_handler(commands=["delvadmin"])
def cmd_del_voucher_admin(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 2:
        return bot.reply_to(msg, "Format: `/delvadmin @username`", parse_mode="Markdown")
    u = parts[1].lstrip("@").lower()
    ok = del_voucher_admin(u)
    if ok:
        bot.reply_to(msg, f"Username `@{u}` dihapus dari daftar *Admin Voucher* (akses pembelian voucher diblokir).", parse_mode="Markdown")
    else:
        bot.reply_to(msg, f"Username `@{u}` tidak ditemukan di daftar Admin Voucher.", parse_mode="Markdown")


@bot.message_handler(commands=["listvadmin"])
def cmd_list_voucher_admins(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    rows = list_voucher_admins()
    text = "\n".join(f"- `@{u}`" for u in rows) or "(kosong)"
    bot.reply_to(msg, "*👑 Daftar Admin Voucher Aurora Module:*\n" + text, parse_mode="Markdown")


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
    code = parts[1].lower()
    db.execute("DELETE FROM catalog WHERE codename=?", (code,))
    db.execute("DELETE FROM catalog_rom WHERE codename=?", (code,))
    db.commit()
    bot.reply_to(msg, f"Codename `{code}` dihapus dari katalog.", parse_mode="Markdown")


@bot.message_handler(commands=["adddevice"])
def add_device(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 6:
        return bot.reply_to(msg, "Format: `/adddevice codename owner/repo branch defconfig Image.gz`", parse_mode="Markdown")
    _, code, repo, branch, defconfig, image = parts
    code = code.lower()
    if not (SAFE_CODENAME.match(code) and SAFE_REPO.match(repo) and SAFE_TOKEN.match(branch) and SAFE_TOKEN.match(defconfig) and image in ("Image", "Image.gz", "Image.gz-dtb")):
        return bot.reply_to(msg, "Parameter tidak valid.")
    c_obj = gh_get(f"/repos/{repo}/commits/{branch}")
    pin_sha = (c_obj or {}).get("sha", "") if isinstance(c_obj, dict) else ""
    if not pin_sha and re.match(r"^[0-9a-fA-F]{40}$", branch):
        pin_sha = branch
    label = f"Device ({code})"
    db.execute(
        """INSERT INTO catalog(codename, label, repo, branch, defconfig, image, commit_sha)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(codename) DO UPDATE SET
             label=excluded.label, repo=excluded.repo, branch=excluded.branch,
             defconfig=excluded.defconfig, image=excluded.image, commit_sha=excluded.commit_sha""",
        (code, label, repo, branch, defconfig, image, pin_sha),
    )
    rf = infer_rom_family(label, repo, branch)
    upsert_catalog_rom(code, rf, label, repo, branch, defconfig, image, commit_sha=pin_sha)
    db.commit()
    bot.reply_to(msg, f"Codename `{code}` (`{rf}`) disimpan ke katalog permanen!", parse_mode="Markdown")


@bot.message_handler(commands=["setrepo"])
def set_repo(msg):
    if msg.from_user.id != ADMIN_ID:
        return
    parts = msg.text.split()
    if len(parts) != 6:
        return bot.reply_to(msg, "Format: `/setrepo ORDER_ID owner/repo branch defconfig Image.gz`", parse_mode="Markdown")
    _, oid, repo, branch, defconfig, image = parts
    if not (SAFE_REPO.match(repo) and SAFE_TOKEN.match(branch) and SAFE_TOKEN.match(defconfig) and image in ("Image", "Image.gz", "Image.gz-dtb")):
        return bot.reply_to(msg, "Parameter tidak valid (image harus `Image`, `Image.gz`, atau `Image.gz-dtb`).", parse_mode="Markdown")
    row = db.execute(
        "SELECT codename, label, rom_info, COALESCE(rom_family, ''), status FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return bot.reply_to(msg, f"Order `{oid}` tidak ditemukan.", parse_mode="Markdown")
    codename, label, rom_info, existing_rf, _ = row
    c_obj = gh_get(f"/repos/{repo}/commits/{branch}")
    pin_sha = (c_obj or {}).get("sha", "") if isinstance(c_obj, dict) else ""
    if not pin_sha and re.match(r"^[0-9a-fA-F]{40}$", branch):
        pin_sha = branch
    db.execute(
        """INSERT INTO catalog(codename, label, repo, branch, defconfig, image, commit_sha)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(codename) DO UPDATE SET
             label=excluded.label, repo=excluded.repo, branch=excluded.branch,
             defconfig=excluded.defconfig, image=excluded.image, commit_sha=excluded.commit_sha""",
        (codename, label, repo, branch, defconfig, image, pin_sha),
    )
    rf = (existing_rf or "").strip().lower() or infer_rom_family_from_text(rom_info)
    upsert_catalog_rom(codename, rf, label, repo, branch, defconfig, image, commit_sha=pin_sha)
    db.execute(
        "UPDATE orders_v3 SET repo=?, branch=?, defconfig=?, image=?, commit_sha=?, rom_family=? WHERE order_id=?",
        (repo, branch, defconfig, image, pin_sha, rf, oid),
    )
    db.commit()
    send_qris_for_order(oid)
    sha_lbl = f" @ `{pin_sha[:7]}`" if pin_sha else ""
    bot.reply_to(msg, f"Repo untuk `{codename}` (`{rf}`{sha_lbl}) disimpan ke katalog permanen (pinned SHA) & tagihan sudah dikirim ke user Order #{oid}!", parse_mode="Markdown")


def _show_rom_family_picker(chat_id: int, uid: int, codename: str, label: str, msg_id: int = None):
    supported_status = get_supported_roms_status(codename)
    kb = InlineKeyboardMarkup()
    for rk, rlbl, _ in ROM_TYPES:
        if rk == "other":
            continue
        if rk in supported_status:
            badge = "✅ Terverifikasi" if supported_status[rk] else "⚠️ Belum diverifikasi"
        else:
            badge = "⛔ Belum didukung"
        kb.add(InlineKeyboardButton(f"{rlbl} — {badge}", callback_data=f"devrom:{codename}:{rk}"))
    kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
    user_state[uid] = {"step": "pick_rom_family", "codename": codename, "label": label}
    text = (
        f"📱 *Device:* `{label}`\n\n"
        "Pilih *keluarga ROM* yang saat ini terpasang di HP Anda:\n"
        "_Kernel selalu disesuaikan per keluarga ROM agar DTB & driver cocok dan tidak bootloop._\n"
        "_Entri bertanda ⚠️ Belum diverifikasi belum memiliki laporan Boot OK — wajib backup `boot.img` & uji `fastboot boot` dulu._"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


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
    codename, label, *_ = row
    _show_rom_family_picker(c.message.chat.id, uid, codename, label, c.message.message_id)


def apply_rom_compat_profile(st: dict, rom_detail: str):
    """Simpan info Custom ROM & otomatis aktifkan EROFS di device_profile untuk ROM modern Android 14–16 (anti-bootloop)."""
    detail = (rom_detail or "").strip()[:160]
    if detail:
        st["rom_info"] = detail
    low = detail.lower()
    needs_erofs = any(
        k in low
        for k in (
            "infinity", "evox", "evolution", "crdroid", "rising", "pixelos",
            "derpfest", "matrixx", "hyperos", "erofs", "openela",
            "lineage 21", "lineage 22", "lineage 23", "lineage 24",
            "los 21", "los 22", "los 23", "los 24",
            "android 14", "android 15", "android 16", "a14", "a15", "a16",
        )
    )
    if needs_erofs:
        try:
            prof = json.loads(st.get("device_profile") or "{}")
            if not isinstance(prof, dict):
                prof = {}
        except Exception:
            prof = {}
        en = list(prof.get("enable_configs") or [])
        for cfg in ("EROFS_FS", "EROFS_FS_XATTR", "EROFS_FS_POSIX_ACL", "EROFS_FS_SECURITY", "EROFS_FS_ZIP"):
            if cfg not in en:
                en.append(cfg)
        prof["enable_configs"] = en
        st["device_profile"] = json.dumps(prof, separators=(",", ":"))
        st["erofs_auto"] = True


def ask_rom_detail(chat_id: int, st: dict, msg_id: int = None):
    rf = (st.get("rom_type") or "aosp").lower()
    rom_lbl = ROM_TYPE_MAP.get(rf, ("ROM", ()))[0]
    kb = InlineKeyboardMarkup()
    if rf == "aosp":
        kb.add(InlineKeyboardButton("⚡ Custom ROM A14–16 (InfinityX / EvoX / Lineage / crDroid)", callback_data="romdet:a14_16"))
        kb.add(InlineKeyboardButton("📱 Custom ROM A11–13 (Lama / Non-EROFS)", callback_data="romdet:a11_13"))
        kb.add(InlineKeyboardButton("✏️ Ketik Nama Custom ROM & Versi Kernel (Disarankan)", callback_data="romdet:custom"))
    else:
        kb.add(InlineKeyboardButton(f"📱 {rom_lbl} Bawaan (Sesuai Katalog)", callback_data="romdet:stock"))
        kb.add(InlineKeyboardButton("✏️ Ketik Versi ROM & Kernel Stock (Disarankan)", callback_data="romdet:custom"))
    kb.add(InlineKeyboardButton("⬅️ Pilih Keluarga ROM Lain", callback_data=f"dev:{st['codename']}"))
    text = (
        f"📱 *Device:* `{st['label']}` (`{rom_lbl}`)\n\n"
        "🛡️ *Detail Custom ROM / Versi Android (Anti-Bootloop):*\n"
        "Banyak Custom ROM Android 14–16 (seperti *Project Infinity X, Evolution X, crDroid, LineageOS 22–24, RisingOS*) wajib memakai *EROFS & BPF* — jika tidak sesuai bisa bootloop.\n\n"
        "Pilih profil ROM Anda atau ketik nama ROM + versi kernel bawaan (contoh: `Project Infinity X 4.3 Android 16, 4.14.357`):"
    )
    if msg_id:
        bot.edit_message_text(text, chat_id, msg_id, parse_mode="Markdown", reply_markup=kb)
    else:
        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("devrom:"))
def cb_pick_device_rom(c):
    uid = c.from_user.id
    _, codename, rk = c.data.split(":", 2)
    if rk not in ROM_TYPE_MAP:
        return
    rom_lbl = ROM_TYPE_MAP[rk][0]
    row = get_device_for_rom(codename, rk)
    if not row:
        # JANGAN arahkan ke kernel keluarga ROM lain!
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton(f"➕ Request Kernel {rom_lbl} untuk {codename}", callback_data=f"reqdevrom:{codename}:{rk}"))
        kb.add(InlineKeyboardButton("⬅️ Pilih ROM Lain", callback_data=f"dev:{codename}"))
        kb.add(InlineKeyboardButton("🏠 Menu Utama", callback_data="back:menu"))
        bot.answer_callback_query(c.id, f"Keluarga ROM {rom_lbl} belum didukung untuk {codename}.", show_alert=True)
        return bot.edit_message_text(
            f"⛔ *Belum Didukung — `{codename}` ({rom_lbl})*\n\n"
            f"Saat ini belum ada kernel untuk `{codename}` pada keluarga ROM *{rom_lbl}*.\n"
            "Demi keamanan (mencegah bootloop / DTB tidak cocok), bot *tidak* mengarahkan ke kernel milik keluarga ROM lain.\n\n"
            "Anda dapat mengajukan request khusus agar admin mencarikan & memverifikasi kernel yang tepat:",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )
    c_code, c_rf, label, repo, branch, defconfig, image, c_sha, c_prof, c_verified = row
    st = {
        "step": "pick_rom_detail",
        "codename": c_code,
        "rom_type": c_rf,
        "rom_info": rom_lbl,
        "label": label,
        "repo": repo,
        "branch": branch,
        "defconfig": defconfig,
        "image": image,
        "commit_sha": c_sha,
        "device_profile": nonempty_profile(c_prof),
        "c_verified": bool(c_verified),
    }
    user_state[uid] = st
    bot.answer_callback_query(c.id)
    ask_rom_detail(c.message.chat.id, st, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("romdet:"))
def cb_pick_rom_detail(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "pick_rom_detail":
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    choice = c.data.split(":", 1)[1]
    bot.answer_callback_query(c.id)
    if choice == "custom":
        st["step"] = "wait_catalog_rom_detail"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data=f"devrom:{st['codename']}:{st['rom_type']}"))
        return bot.edit_message_text(
            f"✏️ *Ketik Info Custom ROM & Versi Kernel (`{st['codename']}`)*\n\n"
            "Contoh:\n"
            "• `Project Infinity X 4.3 Android 16, 4.14.357-openela`\n"
            "• `crDroid 11 Android 15, 4.19.325`\n"
            "• `One UI 6.1 Android 14, 4.19.152`\n\n"
            "_Tips: Anda bisa menyalin info persis dari Pengaturan → Tentang Ponsel → Versi Kernel atau hasil `/cekboot`._",
            c.message.chat.id,
            c.message.message_id,
            parse_mode="Markdown",
            reply_markup=kb,
        )
    if choice == "a14_16":
        apply_rom_compat_profile(st, "AOSP Android 14-16 (EROFS / InfinityX / EvoX / Lineage)")
    elif choice == "a11_13":
        apply_rom_compat_profile(st, "AOSP Android 11-13")
    else:
        rom_lbl = ROM_TYPE_MAP.get(st.get("rom_type", ""), ("Stock ROM", ()))[0]
        apply_rom_compat_profile(st, f"{rom_lbl} (Bawaan)")
    st["step"] = "pick_mode"
    v_note = (
        "✅ *Status Katalog:* Terverifikasi Boot OK oleh pengguna."
        if st.get("c_verified")
        else "⚠️ *Status Katalog: Belum diverifikasi* (belum ada laporan Boot OK untuk ROM ini). Wajib backup `boot.img` & uji dulu dengan `fastboot boot`!"
    )
    if st.get("erofs_auto"):
        v_note += "\n🛡️ *Auto-EROFS:* `CONFIG_EROFS_FS=y` otomatis diaktifkan untuk kompatibilitas ROM A14–16."
    ask_mode(c.message.chat.id, f"{st['label']} [{st['rom_info'][:40]}]", c.message.message_id, note=v_note)


@bot.callback_query_handler(func=lambda c: c.data.startswith("reqdevrom:"))
def cb_req_device_rom(c):
    uid = c.from_user.id
    _, codename, rk = c.data.split(":", 2)
    if rk not in ROM_TYPE_MAP:
        return
    rom_lbl = ROM_TYPE_MAP[rk][0]
    user_state[uid] = {
        "step": "req_kver",
        "codename": codename,
        "label": f"Device ({codename})",
        "rom_type": rk,
    }
    bot.answer_callback_query(c.id)
    ask_kernel_version(c.message.chat.id, codename, rom_lbl, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("pickmode:"))
def pick_mode_cb(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st:
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    mode = c.data.split(":")[1]
    if mode not in ("folkpatch", "ksun", "bakasu", "finasu"):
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
        base = PRICE_SAMSUNG_AURORA if is_sam else PRICE_AURORA
        st["brand_base_amount"] = base
        st["base_amount"] = base
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        st["step"] = "pick_tcp"
        ask_tcp_algo(c.message.chat.id, st, c.message.message_id)
    elif choice == "custom":
        base = PRICE_SAMSUNG_CUSTOM if is_sam else PRICE_CUSTOM_BRAND
        st["brand_base_amount"] = base
        st["base_amount"] = base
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


@bot.callback_query_handler(func=lambda c: c.data.startswith("ordtcp:"))
def pick_order_tcp_cb(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") != "pick_tcp":
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    alg = c.data.split(":", 1)[1].strip().lower()
    if alg != "default" and alg not in TCP_CONG_ALLOWED:
        return bot.answer_callback_query(c.id, "Algoritma TCP tidak valid.", show_alert=True)
    try:
        prof = json.loads(st.get("device_profile") or "{}")
        if not isinstance(prof, dict):
            prof = {}
    except Exception:
        prof = {}
    if alg == "default":
        prof.pop("tcp_cong", None)
    else:
        prof["tcp_cong"] = alg
    st["device_profile"] = json.dumps(prof, separators=(",", ":"))
    st["tcp_cong"] = alg
    bot.answer_callback_query(c.id, f"TCP: {alg.upper()}" if alg != "default" else "TCP: Bawaan Kernel")
    if is_samsung_state(st):
        st["step"] = "pick_outfmt"
        ask_output_format(c.message.chat.id, st, c.message.message_id)
    else:
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        st["step"] = "pick_prio"
        ask_priority(c.message.chat.id, st, c.message.message_id)


@bot.callback_query_handler(func=lambda c: c.data.startswith("outfmt:"))
def pick_outfmt_cb(c):
    uid = c.from_user.id
    st = user_state.get(uid)
    if not st or st.get("step") not in ("pick_outfmt", "wait_odin_boot"):
        return bot.answer_callback_query(c.id, "Sesi habis, ketik /start lagi.")
    fmt = c.data.split(":")[1]
    base = st.get("brand_base_amount", st.get("base_amount", PRICE_SAMSUNG_AURORA))
    if fmt == "zip":
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        st["base_amount"] = base
        st["step"] = "pick_prio"
        bot.answer_callback_query(c.id)
        ask_priority(c.message.chat.id, st, c.message.message_id)
    elif fmt == "tar":
        st["output_fmt"] = "tar"
        st["step"] = "wait_odin_boot"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("📦 Ganti ke AnyKernel3 .zip Saja", callback_data="outfmt:zip"))
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="back:brand"))
        bot.answer_callback_query(c.id)
        bot.edit_message_text(
            f"📲 *Opsi Output Odin `.tar` (+{fmt_coin(PRICE_ODIN_TAR)})*\n\n"
            "Kirim file *`boot.img`* atau *`boot.img.lz4`* bawaan (stock) HP Samsung Anda ke chat ini (upload langsung hingga 150 MB, atau kirim link Google Drive / HTTPS publik).\n\n"
            "_Catatan: File ini dipakai untuk auto-repack kernel hasil compile agar ramdisk & DTB 100% cocok dengan One UI HP Anda._",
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
        if txt == "🎟️ Beli Voucher":
            user_state.pop(uid, None)
            text, kb = build_voucher_menu(msg.from_user.username or "")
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
        if ("repo" in updates or "branch" in updates) and "commit_sha" not in updates:
            updates["commit_sha"] = ""
        set_clause = ", ".join(f"{k}=?" for k in updates)
        db.execute(f"UPDATE orders_v3 SET {set_clause} WHERE order_id=?", (*updates.values(), oid))
        db.commit()
        user_state.pop(uid, None)
        changed = ", ".join(f"`{k}={v}`" for k, v in updates.items())
        ok, info = _requeue_build_order(oid, msg.chat.id, note=f"\n• Update: {changed}")
        if not ok:
            bot.reply_to(msg, f"Parameter tersimpan, tapi {info}")
        return

    if step == "wait_digi_target":
        target = txt.strip().replace(" ", "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{4,40}", target):
            return bot.reply_to(msg, "Format nomor tujuan / ID game tidak valid. Gunakan 4–40 karakter huruf/angka tanpa spasi.")
        prod = digi.get_product_by_sku(st.get("sku", ""))
        if not prod:
            user_state.pop(uid, None)
            return bot.reply_to(msg, "Produk sedang tidak tersedia. Silakan pilih produk lain di `/toko`.", parse_mode="Markdown")
        user_state.pop(uid, None)
        return create_digi_order_and_invoice(uid, msg.chat.id, prod, target)

    if step == "wait_voucher_qty":
        if not is_voucher_admin(msg.from_user.username or ""):
            user_state.pop(uid, None)
            return bot.reply_to(msg, "🔒 Akses ditolak. Layanan pembelian voucher hanya untuk *Admin terdaftar*.", parse_mode="Markdown")
        if not txt.isdigit():
            return bot.reply_to(msg, "Masukkan angka jumlah voucher yang valid (contoh: `2` atau `10`).", parse_mode="Markdown")
        qty = int(txt)
        if qty < 1 or qty > 25:
            return bot.reply_to(msg, "Jumlah voucher harus antara `1` sampai `25`.", parse_mode="Markdown")
        user_state.pop(uid, None)
        return create_voucher_order_and_invoice(uid, msg.chat.id, msg.from_user.username or "", qty)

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
        stars = idr_to_stars(amt)
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:brand:{oid}"))
        if bal >= amt:
            kb.add(InlineKeyboardButton(f"💳 Bayar Instan Pakai Coin ({fmt_coin(bal)})", callback_data=f"paybal:brand:{oid}"))
        with open(QRIS_PATH, "rb") as q:
            return bot.send_photo(
                msg.chat.id,
                q,
                caption=(
                    f"Order Modul Brand GKI *#{oid}*\nBrand: *{txt}*\n"
                    f"Total: *{fmt_coin(amt, strip_unique=True)}* (Transfer QRIS: *Rp{amt:,}* | Saldo: `{fmt_coin(bal)}`)\n"
                    f"Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_\n\n"
                    "⚠️ Transfer *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Stars / Saldo*)."
                ),
                parse_mode="Markdown",
                reply_markup=kb,
            )

    if step == "wait_stack_text":
        user_state.pop(uid, None)
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("🩺 Cek Stack Lagi", callback_data="tool:cekstack"))
        kb.add(InlineKeyboardButton("⬅️ Kembali ke Menu Utama", callback_data="back:menu"))
        return bot.reply_to(msg, analyze_root_stack(txt), parse_mode="Markdown", reply_markup=kb)

    if step == "wait_rebrand_brand":
        if not SAFE_BRAND.match(txt):
            return bot.reply_to(msg, "Nama brand tidak valid. Gunakan 2–24 karakter (huruf/angka/`-`/`_`/`.`), tanpa spasi.")
        st["rebrand_name"] = txt
        st["step"] = "wait_rebrand_boot"
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("⬅️ Kembali", callback_data="tool:rebrandboot"))
        return bot.reply_to(
            msg,
            f"🏷️ Brand dipilih: *{txt}*\n\nSekarang kirim file `boot.img` (sebagai *Document/File*, maks 135 MB) ke chat ini.",
            parse_mode="Markdown",
            reply_markup=kb,
        )

    if step == "wait_gkifinasu_custom_brand":
        if not SAFE_BRAND.match(txt):
            return bot.reply_to(msg, "Nama brand tidak valid. Gunakan 2-24 karakter (huruf/angka/`-`/`_`/`.`), tanpa spasi.")
        st["brand"] = txt
        st["brand_base_amount"] = PRICE_CUSTOM_BRAND
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        st["step"] = "gki_pick_outfmt"
        return ask_gki_output_format(msg.chat.id, st)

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
        stars = idr_to_stars(amt)
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton(f"⭐ Bayar Instan via Telegram Stars ({stars} ⭐)", callback_data=f"paystars:extract:{oid}"))
        if bal >= amt:
            kb.add(InlineKeyboardButton(f"💳 Bayar Instan Pakai Coin ({fmt_coin(bal)})", callback_data=f"paybal:extract:{oid}"))
        with open(QRIS_PATH, "rb") as q:
            return bot.send_photo(
                msg.chat.id,
                q,
                caption=(
                    f"Order Extract *#{oid}*\n"
                    f"Partisi: *`{part_name}`*{' (1 Paket .zip)' if len(wanted_parts) > 1 else ''}\n"
                    f"Total: *{fmt_coin(amt, strip_unique=True)}* (Transfer QRIS: *Rp{amt:,}* | Saldo: `{fmt_coin(bal)}`)\n"
                    f"Total Telegram Stars: *{stars} ⭐* _(bayar instan 1-klik)_"
                    f"{preflight_note}\n"
                    "⚠️ Transfer *HARUS persis sampai 3 digit terakhir*, lalu kirim bukti transfer (atau klik *Bayar Stars / Saldo*)."
                ),
                parse_mode="Markdown",
                reply_markup=kb,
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
            r, _ = safe_http_request("GET", url, headers={"Range": "bytes=0-71303167"}, stream=True, timeout=30)
            buf = bytearray()
            for chunk in r.iter_content(chunk_size=131072):
                buf.extend(chunk)
                if len(buf) >= 71303168:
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
            codename, label, *_ = existing
            return _show_rom_family_picker(msg.chat.id, uid, codename, label)
        st["codename"] = code
        st["label"] = f"Device ({code})"
        st["step"] = "req_rom_type"
        kb = InlineKeyboardMarkup()
        for rk, rlbl, _ in ROM_TYPES:
            kb.add(InlineKeyboardButton(rlbl, callback_data=f"reqrom:{rk}"))
        return bot.reply_to(
            msg,
            f"Codename `{code}` belum ada di katalog.\n"
            "Pilih *jenis ROM* yang terpasang di HP Anda (agar bot menyaring branch kernel yang cocok):",
            parse_mode="Markdown",
            reply_markup=kb,
        )

    if step == "wait_catalog_rom_detail":
        apply_rom_compat_profile(st, txt)
        st["step"] = "pick_mode"
        v_note = (
            "✅ *Status Katalog:* Terverifikasi Boot OK oleh pengguna."
            if st.get("c_verified")
            else "⚠️ *Status Katalog: Belum diverifikasi*. Wajib backup `boot.img` & uji dulu dengan `fastboot boot`!"
        )
        if st.get("erofs_auto"):
            v_note += "\n🛡️ *Auto-EROFS:* `CONFIG_EROFS_FS=y` otomatis diaktifkan untuk kompatibilitas ROM A14–16."
        return ask_mode(msg.chat.id, f"{st['label']} [{st['rom_info'][:40]}]", note=v_note)

    if step == "req_rom":
        apply_rom_compat_profile(st, txt)
        if not st.get("kernel_ver") or st.get("kernel_ver") == "auto":
            m_kv = re.search(r"\b(4\.14|4\.19|5\.4)\b", txt)
            if m_kv:
                st["kernel_ver"] = m_kv.group(1)
        st["step"] = "pick_mode"
        note = "🛡️ *Auto-EROFS:* `CONFIG_EROFS_FS=y` otomatis disiapkan untuk ROM A14–16." if st.get("erofs_auto") else ""
        return ask_mode(msg.chat.id, st["label"], note=note)

    if step == "custom_brand_input":
        if not SAFE_BRAND.match(txt):
            return bot.reply_to(msg, "Nama brand tidak valid. Gunakan 2-24 karakter (huruf/angka/`-`/`_`/`.`), tanpa spasi.")
        st["brand"] = txt
        st["output_fmt"] = "zip"
        st["boot_source"] = ""
        st["step"] = "pick_tcp"
        return ask_tcp_algo(msg.chat.id, st)

    if step in ("wait_odin_boot", "wait_gki_odin_boot"):
        url = txt
        gm = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?.*id=)([A-Za-z0-9_-]{15,})", url)
        if gm:
            url = f"https://drive.usercontent.google.com/download?id={gm.group(1)}&export=download&confirm=t"
        tm = re.match(r"https?://tmpfiles\.org/(\d+/.+)", url)
        if tm:
            url = f"https://tmpfiles.org/dl/{tm.group(1)}"
        if not is_safe_public_url(url):
            return bot.reply_to(
                msg,
                "Kirim file `boot.img` / `boot.img.lz4` langsung sebagai dokumen, atau kirim link HTTP/HTTPS publik (Google Drive / tmpfiles.org) yang valid.",
                parse_mode="Markdown",
            )
        st["output_fmt"] = "tar"
        st["boot_source"] = url
        if step == "wait_gki_odin_boot":
            base_amt = st.get("brand_base_amount", PRICE_AURORA) + PRICE_ODIN_TAR
            return finalize_gki_finasu_order(
                uid,
                msg.chat.id,
                st["gki_branch"],
                st["brand"],
                base_amt,
                msg.from_user.username or "",
                su_variant=st.get("su_variant", "finasu"),
                output_fmt="tar",
                boot_source=url,
            )
        st["base_amount"] = st.get("brand_base_amount", st.get("base_amount", PRICE_SAMSUNG_AURORA)) + PRICE_ODIN_TAR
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
    if st.get("step") == "wait_digi_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT product_name, customer_no, amount, status FROM digi_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[3] != "waiting_payment":
            return
        db.execute("UPDATE digi_orders SET status='waiting_verify', pay_method='QRIS' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("✅ Approve & Proses Digiflazz", callback_data=f"dgadm:ok:{oid}"),
            InlineKeyboardButton("❌ Tolak", callback_data=f"dgadm:no:{oid}"),
        )
        bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=f"Bukti Bayar Toko Digital #{oid}\nUser: {uid}\nProduk: {row[0]}\nTujuan: {row[1]}\nTotal QRIS: Rp{row[2]:,}",
            reply_markup=kb,
        )
        return bot.reply_to(msg, f"✅ Bukti transfer Order Digital *#{oid}* diterima. Menunggu verifikasi admin.", parse_mode="Markdown")
    if st.get("step") == "wait_voucher_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT status FROM voucher_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[0] != "waiting_payment":
            return
        db.execute("UPDATE voucher_orders SET status='waiting_verify', pay_method='QRIS' WHERE order_id=?", (oid,))
        db.commit()
        notify_owner_voucher_paid(oid, pay_method="QRIS", proof_file_id=msg.photo[-1].file_id)
        return bot.reply_to(
            msg,
            f"✅ Bukti transfer Order Voucher *#{oid}* diterima!\n"
            "Admin sedang memverifikasi pembayaran dan menginput voucher masa aktif Anda ke server. Bot akan mengirim notifikasi setelah selesai.",
            parse_mode="Markdown",
        )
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
    if st.get("step") == "wait_cleanboot_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute("SELECT filename, amount, status FROM clean_boot_orders WHERE order_id=?", (oid,)).fetchone()
        if not row or row[2] != "waiting_payment":
            return
        db.execute("UPDATE clean_boot_orders SET status='waiting_verify' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve & Proses Clean IMG", callback_data=f"cbadm:ok:{oid}"),
            InlineKeyboardButton("Tolak", callback_data=f"cbadm:no:{oid}"),
        )
        bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=f"Bukti Bayar Create Clean IMG #{oid}\nUser: {uid}\nFile: {row[0]}\nTotal: {fmt_coin(row[1], strip_unique=True)} (Rp{row[1]:,})",
            reply_markup=kb,
        )
        return bot.reply_to(msg, f"✅ Bukti transfer Order Clean IMG *#{oid}* diterima. Menunggu verifikasi admin.", parse_mode="Markdown")
    if st.get("step") == "wait_gkifinasu_proof":
        oid = st["order_id"]
        user_state.pop(uid, None)
        row = db.execute(
            "SELECT gki_branch, brand, amount, COALESCE(su_variant, 'finasu'), COALESCE(output_fmt, 'zip') FROM gki_finasu_orders WHERE order_id=?",
            (oid,),
        ).fetchone()
        if not row:
            return
        db.execute("UPDATE gki_finasu_orders SET status='waiting_verify' WHERE order_id=?", (oid,))
        db.commit()
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("Approve & Build", callback_data=f"gkiadm:ok:{oid}"),
            InlineKeyboardButton("Tolak", callback_data=f"gkiadm:no:{oid}"),
        )
        su_lbl = GKI_SU_LABELS.get(row[3], "FinaSU")
        out_lbl = "Odin .tar + AnyKernel3 .zip" if row[4] == "tar" else "AnyKernel3 .zip"
        bot.send_photo(
            ADMIN_ID,
            msg.photo[-1].file_id,
            caption=f"Bukti Bayar GKI {su_lbl} #{oid}\nUser: {uid}\nBranch: {row[0]}\nBrand: {row[1]}\nOutput: {out_lbl}\nTotal: Rp{row[2]:,}",
            reply_markup=kb,
        )
        return bot.reply_to(msg, f"Bukti transfer Order GKI {su_lbl} #{oid} diterima. Menunggu verifikasi admin.")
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
    cand = cands[idx]
    if isinstance(cand, dict):
        repo, branch, sha, defconfig, image = cand["repo"], cand["branch"], cand.get("sha", ""), cand["defconfig"], cand["image"]
    else:
        repo, branch, defconfig, image = cand
        sha = ""
    row = db.execute(
        "SELECT codename, label, COALESCE(rom_info, ''), COALESCE(rom_family, '') FROM orders_v3 WHERE order_id=?",
        (oid,),
    ).fetchone()
    if not row:
        return bot.answer_callback_query(c.id, "Order tidak ditemukan.")
    codename, label, rom_info, existing_rf = row
    rf = (existing_rf or "").strip().lower() or infer_rom_family_from_text(rom_info)
    pending_candidates.pop(oid, None)
    db.execute(
        """INSERT INTO catalog(codename, label, repo, branch, defconfig, image, commit_sha)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(codename) DO UPDATE SET
             label=excluded.label, repo=excluded.repo, branch=excluded.branch,
             defconfig=excluded.defconfig, image=excluded.image, commit_sha=excluded.commit_sha""",
        (codename, label, repo, branch, defconfig, image, sha),
    )
    upsert_catalog_rom(codename, rf, label, repo, branch, defconfig, image, commit_sha=sha)
    db.execute(
        "UPDATE orders_v3 SET repo=?, branch=?, defconfig=?, image=?, commit_sha=?, rom_family=? WHERE order_id=?",
        (repo, branch, defconfig, image, sha, rf, oid),
    )
    db.commit()
    send_qris_for_order(oid)
    sha_lbl = f" @ `{sha[:7]}`" if sha else ""
    bot.edit_message_text(
        f"Order #{oid} (`{codename}` / `{rf}`) diset ke:\n`{repo}` (`{branch}`{sha_lbl}) | `{defconfig}` | `{image}`\n\nTersimpan di katalog permanen (pinned SHA) & tagihan sudah dikirim ke user!",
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
