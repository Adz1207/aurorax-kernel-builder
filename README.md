# AuroraX Kernel Builder & Telegram Bot

Automated Telegram bot (`bot.py`) + GitHub Actions cloud builders for:
- **Android Kernel Builder (`4.14` / `4.19` / `5.4`)** — FolkPatch/APatch (`CONFIG_KALLSYMS_ALL=y`) & KernelSU-Next `legacy` ([`universal-builder.yml`](.github/workflows/universal-builder.yml))
- **GKI FinaSU Built-in Builder (`5.10`–`6.12`)** — Official AOSP GKI LTS branches ([`gki-finasu-builder.yml`](.github/workflows/gki-finasu-builder.yml))
- **Smali Patcher + Auto-Deodex (`Android 10–17`)** — Headless `SmaliPatcherReborn` CLI ([`smali-patcher.yml`](.github/workflows/smali-patcher.yml))
- **ROM Partition Extractor (`fcetool`)**, **Samsung `.lz4` Batch Extractor**, **Boot Image Scanner (`/cekboot`)**, and **Root Stack Conflict Checker (`/cekstack`)**.

---

## 1. GitHub Repository Secrets
Go to **Settings -> Secrets and variables -> Actions -> New repository secret**:
- `TELEGRAM_BOT_TOKEN`: Telegram bot token for automatic ZIP delivery (used only in isolated delivery/notify jobs).
- `ADMIN_CHAT_ID`: Admin Telegram user ID for build alerts & delivery copies.

---

## 2. Bot Environment Variables (`.env` on VPS)

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Yes | — | Bot token from `@BotFather`. |
| `KERNEL_ADMIN_ID` | Yes | — | Numeric Telegram user ID of the bot admin. |
| `GH_BUILDER_REPO` | Yes | — | Target GitHub repo (`owner/repo`), e.g. `Adz1207/aurorax-kernel-builder`. |
| `GH_BUILDER_TOKEN` | Yes | — | **Fine-grained PAT** scoped **only** to this repository with **Actions (Read & Write)** and **Contents (Read)** permissions. |
| `QRIS_PATH` | No | `<bot_dir>/qris.png` | Path to QRIS payment image file. |
| `MAX_CONCURRENT_BUILDS` | No | `2` | Maximum simultaneous GitHub Actions kernel builds. |
| `TG_API_ID` | No | `0` | Telegram MTProto API ID (optional, for files `> 20 MB` via Telethon). |
| `TG_API_HASH` | No | `""` | Telegram MTProto API Hash (optional, for files `> 20 MB` via Telethon). |
| `MTPROTO_SESSION_PATH` | No | `<bot_dir>/mtproto_bot` | Telethon session file prefix (without `.session`). |
| `FCETOOL_BIN` | No | auto-detect | Custom path to `fcetool` binary (falls back to `PATH` / `<bot_dir>/venv/bin/fcetool`). |

---

## 3. Quick VPS Setup

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
# Optional: install fcetool in the same venv for ROM partition extraction
# Create .env with the variables above, then run:
./venv/bin/python bot.py
```
