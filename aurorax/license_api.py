import html
import re
import threading
import time
import requests
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

from aurorax.config import LICENSE_API_BASE_URL, LICENSE_API_SECRET

DEFAULT_MEMBER_CLAIM_DAYS = 30
MEMBER_SYNC_INTERVAL_SEC = 6 * 60 * 60  # 6 hours


def _esc(val) -> str:
    return html.escape(str(val if val is not None else ""))


def _resolve_api_url(get_setting_fn) -> str:
    saved = (get_setting_fn("license_api_url", "") or "").strip().rstrip("/")
    return saved or LICENSE_API_BASE_URL


def _resolve_api_secret(get_setting_fn) -> str:
    saved = (get_setting_fn("license_api_secret", "") or "").strip()
    return saved or LICENSE_API_SECRET


def _resolve_member_group(get_setting_fn) -> str:
    return (get_setting_fn("aurora_member_group", "") or "").strip()


def _resolve_member_days(get_setting_fn) -> int:
    raw = (get_setting_fn("aurora_member_days", str(DEFAULT_MEMBER_CLAIM_DAYS)) or "").strip()
    try:
        days = int(raw)
        return max(1, min(365, days))
    except Exception:
        return DEFAULT_MEMBER_CLAIM_DAYS


def _parse_chat_ref(raw: str):
    cleaned = (raw or "").strip()
    if re.match(r"^-?\d+$", cleaned):
        return int(cleaned)
    return cleaned


def _check_is_active_group_member(bot, group_ref_raw: str, user_id: int) -> tuple[bool, str]:
    """Cek apakah user_id adalah member aktif di grup/channel privat member Aurora.
    Return: (is_member, status_or_error)
    """
    if not group_ref_raw:
        return False, "GROUP_NOT_CONFIGURED"
    try:
        member = bot.get_chat_member(_parse_chat_ref(group_ref_raw), int(user_id))
        status = getattr(member, "status", "")
        if status in ("member", "administrator", "creator"):
            return True, status
        if status == "restricted":
            is_still_member = bool(getattr(member, "is_member", False))
            return is_still_member, status
        return False, status or "left"
    except Exception as e:
        msg = str(e).lower()
        if "user not found" in msg or "participant" in msg or "not a member" in msg:
            return False, "left"
        return False, f"CHECK_ERROR: {e}"


def _api_call(method: str, path: str, get_setting_fn, payload=None, params=None) -> tuple[bool, dict]:
    secret = _resolve_api_secret(get_setting_fn)
    if not secret:
        return False, {
            "error": "ADMIN_API_SECRET belum diset. Jalankan /setlicsecret <secret> atau isi AURORAX_LICENSE_API_SECRET di .env."
        }
    url = f"{_resolve_api_url(get_setting_fn)}{path}"
    headers = {
        "Authorization": f"Bearer {secret}",
        "Accept": "application/json",
    }
    try:
        resp = requests.request(
            method=method,
            url=url,
            headers=headers,
            json=payload,
            params=params,
            timeout=15,
        )
        try:
            data = resp.json()
        except Exception:
            data = {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
        if resp.status_code == 200 and data.get("ok"):
            return True, data
        err = data.get("error") or f"HTTP {resp.status_code}"
        return False, {"error": err, "status": resp.status_code}
    except requests.RequestException as e:
        return False, {"error": f"Gagal terhubung ke server lisensi: {e}"}


def _sync_revoked_members(bot, get_setting_fn) -> tuple[bool, dict]:
    """Cek semua lisensi tier=member aktif; otomatis revoke jika sudah keluar/di-kick dari grup member."""
    group_ref = _resolve_member_group(get_setting_fn)
    if not group_ref:
        return False, {"error": "Grup member belum diatur. Gunakan /setmembergroup terlebih dahulu."}
    ok, data = _api_call("GET", "/v1/admin/licenses/members", get_setting_fn)
    if not ok:
        return False, data

    members = data.get("members") or []
    checked = 0
    revoked_keys = []
    skipped_errors = 0

    for item in members:
        tg_uid_raw = str(item.get("telegramUserId") or "").strip()
        key_code = str(item.get("keyCode") or "").strip()
        if not tg_uid_raw.isdigit() or not key_code:
            continue
        checked += 1
        is_member, status = _check_is_active_group_member(bot, group_ref, int(tg_uid_raw))
        if is_member:
            continue
        if status.startswith("CHECK_ERROR:"):
            # Jangan cabut jika API Telegram error sementara (mis. bot tidak punya izin di grup / rate limit)
            skipped_errors += 1
            continue
        # Status pasti 'left' / 'kicked' / 'restricted(not member)' -> auto-revoke!
        rok, _ = _api_call("POST", "/v1/admin/licenses/revoke", get_setting_fn, payload={"licenseKey": key_code})
        if rok:
            revoked_keys.append((key_code, item.get("note") or tg_uid_raw, status))
        time.sleep(0.15)

    return True, {
        "checked": checked,
        "revoked": revoked_keys,
        "skippedErrors": skipped_errors,
    }


def _build_panel_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("➕ Buat 7 Hari", callback_data="lic:gen:7"),
        InlineKeyboardButton("➕ Buat 30 Hari", callback_data="lic:gen:30"),
        InlineKeyboardButton("➕ Buat 90 Hari", callback_data="lic:gen:90"),
        InlineKeyboardButton("➕ Buat 365 Hari", callback_data="lic:gen:365"),
    )
    kb.add(
        InlineKeyboardButton("📋 Aktif", callback_data="lic:list:active"),
        InlineKeyboardButton("⏳ Expired", callback_data="lic:list:expired"),
        InlineKeyboardButton("🚫 Revoked", callback_data="lic:list:revoked"),
        InlineKeyboardButton("📊 Statistik", callback_data="lic:stats"),
    )
    kb.add(InlineKeyboardButton("🔄 Sync Member Grup Sekarang", callback_data="lic:syncmembers"))
    kb.add(InlineKeyboardButton("🚀 Kelola Force OTA Update", callback_data="lic:ota"))
    return kb


def _build_ota_keyboard() -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(InlineKeyboardButton("⛔ Nonaktifkan Force Update (min=0)", callback_data="lic:ota_disable"))
    kb.add(InlineKeyboardButton("⬅️ Panel Lisensi", callback_data="lic:panel"))
    return kb


def _format_ota_text(ota: dict) -> str:
    min_vc = int(ota.get("minVersionCode") or 0)
    latest_vc = int(ota.get("latestVersionCode") or 0)
    latest_vn = _esc(ota.get("latestVersionName") or "-")
    url = _esc(ota.get("downloadUrl") or "-")
    sha = _esc(ota.get("sha256") or "-")
    changelog = _esc(ota.get("changelog") or "-")
    mode = "🔒 <b>WAJIB UPDATE AKTIF</b>" if (min_vc > 0 and ota.get("downloadUrl")) else "ℹ️ Opsional / Nonaktif"
    return "\n".join([
        "<b>🚀 Kontrol Force OTA AuroraX Installer</b>",
        f"Mode: {mode}",
        f"Min VersionCode (Wajib): <code>{min_vc}</code>",
        f"Latest VersionCode: <code>{latest_vc}</code> ({latest_vn})",
        f"APK URL: <code>{url}</code>",
        f"SHA-256: <code>{sha}</code>",
        f"Changelog: {changelog}",
        "",
        "<b>Perintah Admin OTA:</b>",
        "• <code>/setota &lt;minCode&gt; &lt;latestCode&gt; &lt;verName&gt; &lt;apkUrl&gt; [| changelog]</code>",
        "• <code>/setotamin &lt;minCode&gt;</code> (isi <code>0</code> untuk mematikan blokir wajib)",
        "• <code>/setotasha &lt;sha256|clear&gt;</code>",
    ])


def _build_license_action_keyboard(key_code: str, status: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("⏩ +30 Hari", callback_data=f"lic:extend:{key_code}:30"),
        InlineKeyboardButton("📱 Lepas HP", callback_data=f"lic:reset:{key_code}"),
    )
    if status == "REVOKED":
        kb.add(InlineKeyboardButton("✅ Aktifkan Lagi", callback_data=f"lic:unrevoke:{key_code}"))
    else:
        kb.add(InlineKeyboardButton("🚫 Cabut Lisensi", callback_data=f"lic:revoke:{key_code}"))
    kb.add(InlineKeyboardButton("⬅️ Panel Lisensi", callback_data="lic:panel"))
    return kb


def _format_panel_text(get_setting_fn) -> str:
    configured = bool(_resolve_api_secret(get_setting_fn))
    status_line = "✅ Terkonfigurasi" if configured else "⚠️ Secret belum diset (gunakan /setlicsecret &lt;secret&gt;)"
    grp = _resolve_member_group(get_setting_fn)
    grp_line = f"<code>{_esc(grp)}</code> ({_resolve_member_days(get_setting_fn)} hari/klaim)" if grp else "<i>Belum diset (/setmembergroup)</i>"
    return "\n".join([
        "<b>🔑 Panel Lisensi AuroraX Installer</b>",
        f"Server: <code>{_esc(_resolve_api_url(get_setting_fn))}</code>",
        f"Status API: {status_line}",
        f"Grup Member: {grp_line}",
        "",
        "<b>Perintah Admin:</b>",
        "• <code>/ota</code> · <code>/setota</code> · <code>/setotamin</code> — Kontrol Force OTA Update",
        "• <code>/setmembergroup [chat_id]</code> — Set grup privat member (bisa langsung di dalam grup)",
        "• <code>/setmemberdays &lt;hari&gt;</code> — Durasi per klaim member (default 30)",
        "• <code>/licsyncmembers</code> — Cabut otomatis member yg keluar/di-kick",
        "• <code>/licgen &lt;hari&gt; [catatan]</code> — Buat 1 kode non-member",
        "• <code>/licbulk &lt;jml&gt; &lt;hari&gt; [catatan]</code> — Buat 1–20 kode",
        "• <code>/licextend &lt;kode&gt; &lt;hari&gt;</code> — Perpanjang",
        "• <code>/licinfo &lt;kode&gt;</code> — Cek detail &amp; device aktif",
        "• <code>/licreset &lt;kode&gt;</code> — Lepas HP terikat",
        "• <code>/licrevoke &lt;kode&gt;</code> / <code>/licunrevoke &lt;kode&gt;</code>",
        "• <code>/liclist [active|expired|revoked|all]</code> · <code>/licstats</code>",
        "",
        "<b>Perintah Member:</b>",
        "• <code>/klaim</code> — Klaim/perpanjang kode akses gratis khusus member grup privat Aurora",
    ])


def _format_info_text(lic: dict) -> str:
    dev = _esc(lic.get("activeDeviceName")) if lic.get("activeDeviceName") else "<i>Belum terikat</i>"
    last_seen = _esc(lic.get("lastSeenAtWib")) if lic.get("lastSeenAtWib") else "-"
    note = _esc(lic.get("note")) if lic.get("note") else "-"
    tier_lbl = "Member Aurora" if lic.get("tier") == "member" else "Langganan Non-Member"
    return "\n".join([
        "<b>🔎 Detail Lisensi AuroraX</b>",
        f"Kode: <code>{_esc(lic.get('keyCode'))}</code>",
        f"Tipe: <b>{tier_lbl}</b>",
        f"Status: <b>{_esc(lic.get('status'))}</b>",
        f"Berlaku s/d: <b>{_esc(lic.get('expiresAtWib'))}</b> ({lic.get('remainingDays', 0)} hari lagi)",
        f"Device aktif: {dev}",
        f"Total pindah HP: <b>{lic.get('switchCount', 0)}x</b>",
        f"Terakhir aktif: {last_seen}",
        f"Catatan: {note}",
    ])


def _format_list_text(data: dict) -> str:
    flt = _esc(data.get("filter", "active"))
    items = data.get("licenses") or []
    if not items:
        return f"Tidak ada lisensi untuk filter <b>{flt}</b>."
    lines = [f"<b>📋 Daftar Lisensi ({flt}) — {len(items)} terbaru</b>"]
    for idx, item in enumerate(items, 1):
        st = item.get("status", "ACTIVE")
        tag = st if st != "ACTIVE" else f"{item.get('remainingDays', 0)}h"
        tier_icon = "⭐" if item.get("tier") == "member" else "💳"
        note = f" · {_esc(item['note'])}" if item.get("note") else ""
        lines.append(f"{idx}. {tier_icon} <code>{_esc(item.get('keyCode'))}</code> [{tag}]{note}")
    return "\n".join(lines)


def _format_stats_text(data: dict) -> str:
    st = data.get("stats") or {}
    return "\n".join([
        "<b>📊 Statistik Lisensi AuroraX</b>",
        f"Total: <b>{st.get('total', 0)}</b>",
        f"Aktif: <b>{st.get('active', 0)}</b> (terikat HP: <b>{st.get('bound', 0)}</b>)",
        f"Expired: <b>{st.get('expired', 0)}</b>",
        f"Revoked: <b>{st.get('revoked', 0)}</b>",
    ])


def _start_member_sync_thread(bot, admin_id: int, get_setting_fn):
    def _loop():
        # Tunggu 2 menit setelah startup agar bot stabil terlebih dahulu
        time.sleep(120)
        while True:
            try:
                if _resolve_member_group(get_setting_fn) and _resolve_api_secret(get_setting_fn):
                    ok, res = _sync_revoked_members(bot, get_setting_fn)
                    if ok and res.get("revoked"):
                        revoked = res["revoked"]
                        lines = [f"🔄 <b>Auto-Sync Member AuroraX</b>: {len(revoked)} akses member dicabut otomatis (keluar/di-kick dari grup):"]
                        for kc, note, st in revoked[:15]:
                            lines.append(f"• <code>{_esc(kc)}</code> ({_esc(note)} — {_esc(st)})")
                        try:
                            bot.send_message(admin_id, "\n".join(lines), parse_mode="HTML")
                        except Exception:
                            pass
            except Exception:
                pass
            time.sleep(MEMBER_SYNC_INTERVAL_SEC)

    t = threading.Thread(target=_loop, name="aurorax-member-sync", daemon=True)
    t.start()


def handle_member_claim(bot, msg, get_setting_fn):
    """Verifikasi keanggotaan grup privat member Aurora lalu terbitkan/perpanjang kode akses personal."""
    if msg.chat.type != "private":
        bot.reply_to(
            msg,
            "🔒 Demi keamanan kode akses pribadi Anda, silakan kirim perintah <code>/klaim</code> langsung lewat <b>chat pribadi (PM)</b> ke bot ini.",
            parse_mode="HTML",
        )
        return

    group_ref = _resolve_member_group(get_setting_fn)
    if not group_ref:
        bot.reply_to(msg, "⚠️ Fitur klaim member sedang dalam pengaturan admin. Silakan coba lagi nanti.")
        return

    uid = msg.from_user.id
    uname = (msg.from_user.username or "").strip()
    is_member, status = _check_is_active_group_member(bot, group_ref, uid)

    if not is_member:
        if status.startswith("CHECK_ERROR:"):
            bot.reply_to(
                msg,
                "⚠️ Gagal memverifikasi keanggotaan grup member saat ini. Pastikan bot adalah admin di grup member Aurora lalu coba lagi.",
            )
        else:
            bot.reply_to(
                msg,
                "⛔ <b>Akses Khusus Member Aktif Aurora</b>\n\n"
                "Akun Telegram Anda belum terdaftar di grup privat Member Aurora.\n"
                "• Jika Anda member Aurora, pastikan sudah bergabung di grup privat member lalu ketik <code>/klaim</code> lagi.\n"
                "• Jika bukan member Aurora, hubungi admin untuk mendapatkan lisensi berlangganan non-member.",
                parse_mode="HTML",
            )
        return

    days = _resolve_member_days(get_setting_fn)
    ok, data = _api_call(
        "POST",
        "/v1/admin/licenses/member-claim",
        get_setting_fn,
        payload={
            "telegramUserId": str(uid),
            "telegramUsername": uname,
            "durationDays": days,
        },
    )
    if not ok:
        bot.reply_to(msg, f"❌ Gagal memproses klaim akses: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
        return

    lic = data.get("license") or {}
    action = data.get("action", "existing")
    header = {
        "created": "✅ <b>Kode Akses Member Aurora Berhasil Dibuat</b>",
        "renewed": "🔄 <b>Kode Akses Member Aurora Diperpanjang</b>",
    }.get(action, "🔑 <b>Kode Akses Member Aurora Anda</b>")

    bot.reply_to(
        msg,
        "\n".join([
            header,
            "",
            f"Kode: <code>{_esc(lic.get('keyCode'))}</code>",
            f"Berlaku s/d: <b>{_esc(lic.get('expiresAtWib'))}</b> ({lic.get('remainingDays', 0)} hari lagi)",
            "",
            "<b>Cara pakai di AuroraX Installer:</b>",
            "1. Tap kode di atas untuk menyalin.",
            "2. Buka <b>AuroraX Installer</b> → tempel di kolom <i>Kode akses / lisensi</i> → ketuk <b>Aktifkan Akses</b>.",
            "",
            "<i>⚠️ 1 kode hanya untuk 1 HP aktif (bebas pindah HP) dan terikat dengan status keanggotaan grup member Anda.</i>",
        ]),
        parse_mode="HTML",
    )


def register_license_handlers(bot, admin_id: int, get_setting_fn, set_setting_fn):
    """Daftarkan seluruh command member (/klaim), Force OTA, & panel admin lisensi AuroraX Installer ke instance bot."""

    _start_member_sync_thread(bot, admin_id, get_setting_fn)

    # -----------------------------------------------------------------------
    # Member Command: /klaim — verifikasi keanggotaan grup privat member Aurora
    # -----------------------------------------------------------------------
    @bot.message_handler(commands=["klaim", "klaimakses"])
    def cmd_member_claim(msg):
        handle_member_claim(bot, msg, get_setting_fn)

    # -----------------------------------------------------------------------
    # Admin Setup & Management Commands
    # -----------------------------------------------------------------------
    @bot.message_handler(commands=["setmembergroup"])
    def cmd_set_member_group(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split(maxsplit=1)
        if len(parts) >= 2 and parts[1].strip():
            target = parts[1].strip()
        elif msg.chat.type in ("group", "supergroup", "channel"):
            target = str(msg.chat.id)
        else:
            bot.reply_to(
                msg,
                "Format:\n"
                "• Ketik <code>/setmembergroup</code> langsung <b>di dalam grup privat member Aurora</b> (otomatis ambil Chat ID), ATAU\n"
                "• Ketik <code>/setmembergroup -100xxxxxxxxxx</code> dari chat pribadi.\n\n"
                "<i>Pastikan bot sudah menjadi Admin di grup tersebut agar bisa mengecek keanggotaan member.</i>",
                parse_mode="HTML",
            )
            return

        set_setting_fn("aurora_member_group", target)
        # Uji apakah bot bisa mengecek admin sendiri di grup tersebut
        ok_test, status_test = _check_is_active_group_member(bot, target, admin_id)
        test_note = (
            f"✅ Uji cek grup berhasil (status Anda: <b>{_esc(status_test)}</b>)."
            if ok_test
            else f"⚠️ Grup tersimpan, namun uji cek gagal (<code>{_esc(status_test)}</code>). Pastikan bot sudah menjadi Admin di grup tersebut."
        )
        bot.reply_to(
            msg,
            f"Grup Member Aurora diset ke: <code>{_esc(target)}</code>\n{test_note}",
            parse_mode="HTML",
        )

    @bot.message_handler(commands=["setmemberdays"])
    def cmd_set_member_days(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2 or not parts[1].isdigit():
            bot.reply_to(
                msg,
                f"Durasi saat ini: <b>{_resolve_member_days(get_setting_fn)} hari</b>.\n"
                "Ubah dengan: <code>/setmemberdays &lt;1-365&gt;</code>",
                parse_mode="HTML",
            )
            return
        days = max(1, min(365, int(parts[1])))
        set_setting_fn("aurora_member_days", str(days))
        bot.reply_to(msg, f"✅ Durasi klaim member diset ke <b>{days} hari</b>.", parse_mode="HTML")

    @bot.message_handler(commands=["licsyncmembers"])
    def cmd_lic_sync_members(msg):
        if msg.from_user.id != admin_id:
            return
        wait_m = bot.reply_to(msg, "🔄 Memeriksa seluruh lisensi member terhadap grup privat Aurora...")
        ok, res = _sync_revoked_members(bot, get_setting_fn)
        if not ok:
            bot.edit_message_text(
                f"❌ Sync gagal: <code>{_esc(res.get('error'))}</code>",
                wait_m.chat.id,
                wait_m.message_id,
                parse_mode="HTML",
            )
            return
        revoked = res.get("revoked") or []
        lines = [
            "<b>🔄 Hasil Sync Member AuroraX</b>",
            f"Diperiksa: <b>{res.get('checked', 0)}</b> lisensi member aktif",
            f"Dicabut (keluar/di-kick): <b>{len(revoked)}</b>",
        ]
        if res.get("skippedErrors"):
            lines.append(f"Dilewati (error cek Telegram): <b>{res['skippedErrors']}</b>")
        for kc, note, st in revoked[:20]:
            lines.append(f"• <code>{_esc(kc)}</code> ({_esc(note)} — {_esc(st)})")
        bot.edit_message_text(
            "\n".join(lines),
            wait_m.chat.id,
            wait_m.message_id,
            parse_mode="HTML",
            reply_markup=_build_panel_keyboard(),
        )

    @bot.message_handler(commands=["lic", "license"])
    def cmd_lic_panel(msg):
        if msg.from_user.id != admin_id:
            return
        bot.reply_to(
            msg,
            _format_panel_text(get_setting_fn),
            parse_mode="HTML",
            reply_markup=_build_panel_keyboard(),
        )

    @bot.message_handler(commands=["setlicsecret"])
    def cmd_set_lic_secret(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            bot.reply_to(msg, "Format: <code>/setlicsecret &lt;ADMIN_API_SECRET&gt;</code>", parse_mode="HTML")
            return
        secret = parts[1].strip()
        set_setting_fn("license_api_secret", secret)
        try:
            bot.delete_message(msg.chat.id, msg.message_id)
        except Exception:
            pass
        ok, data = _api_call("GET", "/v1/admin/licenses/stats", get_setting_fn)
        if ok:
            bot.send_message(
                msg.chat.id,
                "✅ <code>ADMIN_API_SECRET</code> tersimpan &amp; koneksi ke server lisensi <b>BERHASIL</b>!\n\n"
                + _format_stats_text(data),
                parse_mode="HTML",
                reply_markup=_build_panel_keyboard(),
            )
        else:
            bot.send_message(
                msg.chat.id,
                f"⚠️ Secret tersimpan, tetapi uji koneksi gagal: <code>{_esc(data.get('error'))}</code>\n"
                "Pastikan secret di Cloudflare Worker <code>aurorax-installer</code> sama persis.",
                parse_mode="HTML",
            )

    @bot.message_handler(commands=["licgen"])
    def cmd_lic_gen(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2 or not parts[1].isdigit():
            bot.reply_to(msg, "Format: <code>/licgen &lt;hari&gt; [catatan]</code>\nContoh: <code>/licgen 30 Budi</code>", parse_mode="HTML")
            return
        days = int(parts[1])
        note = " ".join(parts[2:]).strip()[:120]
        ok, data = _api_call("POST", "/v1/admin/licenses/generate", get_setting_fn, payload={"days": days, "count": 1, "note": note})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal membuat lisensi: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        lic = (data.get("licenses") or [{}])[0]
        key_code = lic.get("keyCode", "")
        lines = [
            "<b>✅ Lisensi AuroraX Dibuat</b>",
            f"Kode: <code>{_esc(key_code)}</code>",
            f"Durasi: <b>{days} hari</b>",
            f"Berlaku s/d: <b>{_esc(lic.get('expiresAtWib'))}</b>",
        ]
        if note:
            lines.append(f"Catatan: {_esc(note)}")
        lines.append("\n<i>Tap kode di atas untuk menyalin.</i>")
        bot.reply_to(
            msg,
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=_build_license_action_keyboard(key_code, "ACTIVE"),
        )

    @bot.message_handler(commands=["licbulk"])
    def cmd_lic_bulk(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            bot.reply_to(msg, "Format: <code>/licbulk &lt;jumlah 1-20&gt; &lt;hari&gt; [catatan]</code>", parse_mode="HTML")
            return
        count = int(parts[1])
        days = int(parts[2])
        note = " ".join(parts[3:]).strip()[:120]
        ok, data = _api_call("POST", "/v1/admin/licenses/generate", get_setting_fn, payload={"days": days, "count": count, "note": note})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal membuat lisensi: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        items = data.get("licenses") or []
        exp = items[0].get("expiresAtWib", "-") if items else "-"
        lines = [f"<b>✅ {len(items)} Lisensi Dibuat ({days} hari)</b>", f"Berlaku s/d: <b>{_esc(exp)}</b>"]
        if note:
            lines.append(f"Catatan: {_esc(note)}")
        lines.append("")
        for item in items:
            lines.append(f"<code>{_esc(item.get('keyCode'))}</code>")
        bot.reply_to(msg, "\n".join(lines), parse_mode="HTML")

    @bot.message_handler(commands=["licextend"])
    def cmd_lic_extend(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 3 or not parts[2].isdigit():
            bot.reply_to(msg, "Format: <code>/licextend &lt;kode&gt; &lt;hari&gt;</code>", parse_mode="HTML")
            return
        key_code = parts[1].strip().upper()
        days = int(parts[2])
        ok, data = _api_call("POST", "/v1/admin/licenses/extend", get_setting_fn, payload={"licenseKey": key_code, "days": days})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal perpanjang: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(
            msg,
            f"<b>⏩ Lisensi Diperpanjang (+{days} hari)</b>\n"
            f"Kode: <code>{_esc(data.get('keyCode'))}</code>\n"
            f"Berlaku s/d: <b>{_esc(data.get('expiresAtWib'))}</b>",
            parse_mode="HTML",
        )

    @bot.message_handler(commands=["licinfo"])
    def cmd_lic_info(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2:
            bot.reply_to(msg, "Format: <code>/licinfo &lt;kode&gt;</code>", parse_mode="HTML")
            return
        key_code = parts[1].strip().upper()
        ok, data = _api_call("GET", "/v1/admin/licenses/info", get_setting_fn, params={"key": key_code})
        if not ok:
            bot.reply_to(msg, f"❌ Tidak ditemukan / error: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        lic = data.get("license") or {}
        bot.reply_to(
            msg,
            _format_info_text(lic),
            parse_mode="HTML",
            reply_markup=_build_license_action_keyboard(lic.get("keyCode", key_code), lic.get("status", "ACTIVE")),
        )

    @bot.message_handler(commands=["licreset"])
    def cmd_lic_reset(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2:
            bot.reply_to(msg, "Format: <code>/licreset &lt;kode&gt;</code>", parse_mode="HTML")
            return
        key_code = parts[1].strip().upper()
        ok, data = _api_call("POST", "/v1/admin/licenses/reset", get_setting_fn, payload={"licenseKey": key_code})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal reset device: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(msg, f"📱 Perangkat terikat dilepas untuk: <code>{_esc(data.get('keyCode'))}</code>", parse_mode="HTML")

    @bot.message_handler(commands=["licrevoke"])
    def cmd_lic_revoke(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2:
            bot.reply_to(msg, "Format: <code>/licrevoke &lt;kode&gt;</code>", parse_mode="HTML")
            return
        key_code = parts[1].strip().upper()
        ok, data = _api_call("POST", "/v1/admin/licenses/revoke", get_setting_fn, payload={"licenseKey": key_code})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal mencabut lisensi: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(msg, f"🚫 Lisensi dicabut: <code>{_esc(data.get('keyCode'))}</code>", parse_mode="HTML")

    @bot.message_handler(commands=["licunrevoke"])
    def cmd_lic_unrevoke(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2:
            bot.reply_to(msg, "Format: <code>/licunrevoke &lt;kode&gt;</code>", parse_mode="HTML")
            return
        key_code = parts[1].strip().upper()
        ok, data = _api_call("POST", "/v1/admin/licenses/unrevoke", get_setting_fn, payload={"licenseKey": key_code})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal mengaktifkan kembali: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(msg, f"✅ Lisensi diaktifkan kembali: <code>{_esc(data.get('keyCode'))}</code>", parse_mode="HTML")

    @bot.message_handler(commands=["liclist"])
    def cmd_lic_list(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        flt = parts[1].strip().lower() if len(parts) >= 2 else "active"
        ok, data = _api_call("GET", "/v1/admin/licenses/list", get_setting_fn, params={"filter": flt, "limit": 20})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal memuat daftar: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(msg, _format_list_text(data), parse_mode="HTML", reply_markup=_build_panel_keyboard())

    @bot.message_handler(commands=["licstats"])
    def cmd_lic_stats(msg):
        if msg.from_user.id != admin_id:
            return
        ok, data = _api_call("GET", "/v1/admin/licenses/stats", get_setting_fn)
        if not ok:
            bot.reply_to(msg, f"❌ Gagal memuat statistik: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(msg, _format_stats_text(data), parse_mode="HTML", reply_markup=_build_panel_keyboard())

    @bot.message_handler(commands=["ota"])
    def cmd_ota_status(msg):
        if msg.from_user.id != admin_id:
            return
        ok, data = _api_call("GET", "/v1/admin/ota", get_setting_fn)
        if not ok:
            bot.reply_to(msg, f"❌ Gagal memuat status OTA: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(
            msg,
            _format_ota_text(data.get("ota") or {}),
            parse_mode="HTML",
            reply_markup=_build_ota_keyboard(),
        )

    @bot.message_handler(commands=["setota"])
    def cmd_set_ota(msg):
        if msg.from_user.id != admin_id:
            return
        raw = (msg.text or "").strip()
        cmd_parts = raw.split(maxsplit=1)
        if len(cmd_parts) < 2:
            bot.reply_to(
                msg,
                "Format:\n"
                "<code>/setota &lt;minVersionCode&gt; &lt;latestVersionCode&gt; &lt;versionName&gt; &lt;httpsApkUrl&gt; [| changelog]</code>\n\n"
                "Contoh Force Update:\n"
                "<code>/setota 66 66 2.4.1 https://dl.getauroramodule.my.id/app/AuroraX-Installer.apk | Verifikasi member baru &amp; perbaikan bug</code>\n\n"
                "<i>Tips: isi minVersionCode = 0 jika hanya ingin notif update opsional (tidak memblokir app).</i>",
                parse_mode="HTML",
            )
            return

        arg_body = cmd_parts[1]
        if "|" in arg_body:
            head, changelog = arg_body.split("|", 1)
            changelog = changelog.strip()
        else:
            head, changelog = arg_body, ""

        tokens = head.strip().split()
        if len(tokens) < 4 or not tokens[0].isdigit() or not tokens[1].isdigit():
            bot.reply_to(
                msg,
                "❌ Parameter tidak valid.\nFormat: <code>/setota &lt;minCode&gt; &lt;latestCode&gt; &lt;verName&gt; &lt;httpsApkUrl&gt; [| changelog]</code>",
                parse_mode="HTML",
            )
            return

        min_vc = int(tokens[0])
        latest_vc = int(tokens[1])
        ver_name = tokens[2].strip()
        apk_url = tokens[3].strip()
        if not apk_url.startswith("https://"):
            bot.reply_to(msg, "❌ URL APK harus diawali <code>https://</code>", parse_mode="HTML")
            return

        payload = {
            "minVersionCode": min_vc,
            "latestVersionCode": latest_vc,
            "latestVersionName": ver_name,
            "downloadUrl": apk_url,
            "changelog": changelog,
        }
        ok, data = _api_call("POST", "/v1/admin/ota", get_setting_fn, payload=payload)
        if not ok:
            bot.reply_to(msg, f"❌ Gagal menyimpan OTA: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(
            msg,
            "✅ <b>Konfigurasi Force OTA Berhasil Diperbarui!</b>\n\n" + _format_ota_text(data.get("ota") or {}),
            parse_mode="HTML",
            reply_markup=_build_ota_keyboard(),
        )

    @bot.message_handler(commands=["setotamin"])
    def cmd_set_ota_min(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2 or not parts[1].isdigit():
            bot.reply_to(msg, "Format: <code>/setotamin &lt;minVersionCode&gt;</code> (isi 0 untuk menonaktifkan Force Update)", parse_mode="HTML")
            return
        min_vc = int(parts[1])
        ok, data = _api_call("POST", "/v1/admin/ota", get_setting_fn, payload={"minVersionCode": min_vc})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal memperbarui minVersionCode: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(
            msg,
            "✅ <b>Min VersionCode OTA Diperbarui!</b>\n\n" + _format_ota_text(data.get("ota") or {}),
            parse_mode="HTML",
            reply_markup=_build_ota_keyboard(),
        )

    @bot.message_handler(commands=["setotasha"])
    def cmd_set_ota_sha(msg):
        if msg.from_user.id != admin_id:
            return
        parts = (msg.text or "").strip().split()
        if len(parts) < 2:
            bot.reply_to(msg, "Format: <code>/setotasha &lt;sha256_64_hex|clear&gt;</code>", parse_mode="HTML")
            return
        val = "" if parts[1].lower() in ("clear", "none", "-") else parts[1].strip().lower()
        if val and (len(val) != 64 or any(c not in "0123456789abcdef" for c in val)):
            bot.reply_to(msg, "❌ SHA-256 harus tepat 64 karakter hex (atau ketik <code>/setotasha clear</code>).", parse_mode="HTML")
            return
        ok, data = _api_call("POST", "/v1/admin/ota", get_setting_fn, payload={"sha256": val})
        if not ok:
            bot.reply_to(msg, f"❌ Gagal menyimpan SHA-256 OTA: <code>{_esc(data.get('error'))}</code>", parse_mode="HTML")
            return
        bot.reply_to(
            msg,
            "✅ <b>SHA-256 OTA Diperbarui!</b>\n\n" + _format_ota_text(data.get("ota") or {}),
            parse_mode="HTML",
            reply_markup=_build_ota_keyboard(),
        )

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("lic:"))
    def cb_lic_action(c):
        if c.from_user.id != admin_id:
            bot.answer_callback_query(c.id, "Khusus admin.")
            return
        parts = (c.data or "").split(":")
        action = parts[1] if len(parts) > 1 else ""

        if action == "panel":
            bot.answer_callback_query(c.id)
            bot.edit_message_text(
                _format_panel_text(get_setting_fn),
                c.message.chat.id,
                c.message.message_id,
                parse_mode="HTML",
                reply_markup=_build_panel_keyboard(),
            )
            return

        if action == "ota":
            ok, data = _api_call("GET", "/v1/admin/ota", get_setting_fn)
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id)
            bot.edit_message_text(
                _format_ota_text(data.get("ota") or {}),
                c.message.chat.id,
                c.message.message_id,
                parse_mode="HTML",
                reply_markup=_build_ota_keyboard(),
            )
            return

        if action == "ota_disable":
            ok, data = _api_call("POST", "/v1/admin/ota", get_setting_fn, payload={"minVersionCode": 0})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id, "Force Update dinonaktifkan (min=0)")
            bot.edit_message_text(
                _format_ota_text(data.get("ota") or {}),
                c.message.chat.id,
                c.message.message_id,
                parse_mode="HTML",
                reply_markup=_build_ota_keyboard(),
            )
            return

        if action == "syncmembers":
            bot.answer_callback_query(c.id, "Menyinkronkan member...")
            ok, res = _sync_revoked_members(bot, get_setting_fn)
            if not ok:
                bot.send_message(c.message.chat.id, f"❌ Sync gagal: <code>{_esc(res.get('error'))}</code>", parse_mode="HTML")
                return
            revoked = res.get("revoked") or []
            lines = [
                "<b>🔄 Hasil Sync Member AuroraX</b>",
                f"Diperiksa: <b>{res.get('checked', 0)}</b> · Dicabut: <b>{len(revoked)}</b>",
            ]
            for kc, note, st in revoked[:20]:
                lines.append(f"• <code>{_esc(kc)}</code> ({_esc(note)} — {_esc(st)})")
            bot.edit_message_text(
                "\n".join(lines),
                c.message.chat.id,
                c.message.message_id,
                parse_mode="HTML",
                reply_markup=_build_panel_keyboard(),
            )
            return

        if action == "gen" and len(parts) >= 3 and parts[2].isdigit():
            days = int(parts[2])
            ok, data = _api_call("POST", "/v1/admin/licenses/generate", get_setting_fn, payload={"days": days, "count": 1, "note": ""})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            lic = (data.get("licenses") or [{}])[0]
            key_code = lic.get("keyCode", "")
            bot.answer_callback_query(c.id, f"Lisensi {days} hari dibuat!")
            bot.send_message(
                c.message.chat.id,
                f"<b>✅ Lisensi AuroraX ({days} hari)</b>\n"
                f"Kode: <code>{_esc(key_code)}</code>\n"
                f"Berlaku s/d: <b>{_esc(lic.get('expiresAtWib'))}</b>\n\n"
                "<i>Tap kode untuk menyalin.</i>",
                parse_mode="HTML",
                reply_markup=_build_license_action_keyboard(key_code, "ACTIVE"),
            )
            return

        if action == "list" and len(parts) >= 3:
            flt = parts[2]
            ok, data = _api_call("GET", "/v1/admin/licenses/list", get_setting_fn, params={"filter": flt, "limit": 20})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id)
            bot.edit_message_text(
                _format_list_text(data),
                c.message.chat.id,
                c.message.message_id,
                parse_mode="HTML",
                reply_markup=_build_panel_keyboard(),
            )
            return

        if action == "stats":
            ok, data = _api_call("GET", "/v1/admin/licenses/stats", get_setting_fn)
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id)
            bot.edit_message_text(
                _format_stats_text(data),
                c.message.chat.id,
                c.message.message_id,
                parse_mode="HTML",
                reply_markup=_build_panel_keyboard(),
            )
            return

        if action == "extend" and len(parts) >= 4 and parts[3].isdigit():
            key_code, days = parts[2], int(parts[3])
            ok, data = _api_call("POST", "/v1/admin/licenses/extend", get_setting_fn, payload={"licenseKey": key_code, "days": days})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id, f"Diperpanjang +{days} hari!")
        elif action == "reset" and len(parts) >= 3:
            key_code = parts[2]
            ok, data = _api_call("POST", "/v1/admin/licenses/reset", get_setting_fn, payload={"licenseKey": key_code})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id, "Perangkat dilepas!")
        elif action == "revoke" and len(parts) >= 3:
            key_code = parts[2]
            ok, data = _api_call("POST", "/v1/admin/licenses/revoke", get_setting_fn, payload={"licenseKey": key_code})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id, "Lisensi dicabut!")
        elif action == "unrevoke" and len(parts) >= 3:
            key_code = parts[2]
            ok, data = _api_call("POST", "/v1/admin/licenses/unrevoke", get_setting_fn, payload={"licenseKey": key_code})
            if not ok:
                bot.answer_callback_query(c.id, f"Gagal: {data.get('error')}"[:180], show_alert=True)
                return
            bot.answer_callback_query(c.id, "Lisensi diaktifkan kembali!")
        else:
            bot.answer_callback_query(c.id)
            return

        ok_info, info_data = _api_call("GET", "/v1/admin/licenses/info", get_setting_fn, params={"key": key_code})
        if ok_info:
            lic = info_data.get("license") or {}
            try:
                bot.edit_message_text(
                    _format_info_text(lic),
                    c.message.chat.id,
                    c.message.message_id,
                    parse_mode="HTML",
                    reply_markup=_build_license_action_keyboard(lic.get("keyCode", key_code), lic.get("status", "ACTIVE")),
                )
            except Exception:
                pass
