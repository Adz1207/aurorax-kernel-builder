# AuroraX Kernel Builder

GitHub Actions cloud builder for Android Linux 4.19 kernels (`CONFIG_KALLSYMS_ALL=y` for FolkPatch/APatch & KernelSU-Next `legacy`).

## Required Repository Secrets
Go to **Settings -> Secrets and variables -> Actions -> New repository secret**:
- `TELEGRAM_BOT_TOKEN`: Telegram bot token for automatic ZIP delivery.
- `ADMIN_CHAT_ID`: Admin Telegram user ID for build failure alerts.
