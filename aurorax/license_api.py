import html
import requests
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

from aurorax.config import LICENSE_API_BASE_URL, LICENSE_API_SECRET


def _esc(val) -> str:
    return html.escape(str(val if val is not None else ""))


def _resolve_api_url(get_setting_fn) -> str:
    saved = (get_setting_fn("license_api_url", "") or "").strip().rstrip("/")
    return saved or LICENSE_API_BASE_URL


def _resolve_api_secret(get_setting_fn) -> str:
    saved = (get_setting_fn("license_api_secret", "") or "").strip()
    return saved or LICENSE_API_SECRET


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
    return kb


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
    return "\n".join([
        "<b>🔑 Panel Lisensi AuroraX Installer (Non-Member)</b>",
        f"Server: <code>{_esc(_resolve_api_url(get_setting_fn))}</code>",
        f"Status API: {status_line}",
        "",
        "<b>Perintah Cepat:</b>",
        "• <code>/licgen &lt;hari&gt; [catatan]</code> — Buat 1 kode",
        "• <code>/licbulk &lt;jml&gt; &lt;hari&gt; [catatan]</code> — Buat 1–20 kode",
        "• <code>/licextend &lt;kode&gt; &lt;hari&gt;</code> — Perpanjang",
        "• <code>/licinfo &lt;kode&gt;</code> — Cek detail &amp; device aktif",
        "• <code>/licreset &lt;kode&gt;</code> — Lepas HP terikat",
        "• <code>/licrevoke &lt;kode&gt;</code> / <code>/licunrevoke &lt;kode&gt;</code>",
        "• <code>/liclist [active|expired|revoked|all]</code>",
        "• <code>/licstats</code> — Statistik ringkas",
    ])


def _format_info_text(lic: dict) -> str:
    dev = _esc(lic.get("activeDeviceName")) if lic.get("activeDeviceName") else "<i>Belum terikat</i>"
    last_seen = _esc(lic.get("lastSeenAtWib")) if lic.get("lastSeenAtWib") else "-"
    note = _esc(lic.get("note")) if lic.get("note") else "-"
    return "\n".join([
        "<b>🔎 Detail Lisensi AuroraX</b>",
        f"Kode: <code>{_esc(lic.get('keyCode'))}</code>",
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
        note = f" · {_esc(item['note'])}" if item.get("note") else ""
        lines.append(f"{idx}. <code>{_esc(item.get('keyCode'))}</code> [{tag}]{note}")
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


def register_license_handlers(bot, admin_id: int, get_setting_fn, set_setting_fn):
    """Daftarkan seluruh command & inline panel admin lisensi AuroraX Installer ke instance bot."""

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

        # Refresh card after extend/reset/revoke/unrevoke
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
