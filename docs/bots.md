# Telegram and Discord bots

[Back to the README](../README.md)

Türkçe: [turkce.md](turkce.md#telegram-ve-discord-botu)

Everything is switched on by environment variables (Render: *Environment*). Unset = off.

| Variable | What it does |
|---|---|
| `TELEGRAM_BOT_TOKEN` | token from [@BotFather](https://t.me/BotFather); the webhook (`/bot/telegram`) and command menu are set up on start |
| `TELEGRAM_CHANNEL_ID` | optional `@channel` that gets the daily summary (add the bot to the channel as an admin) |
| `TELEGRAM_ADMIN_CHAT_ID` | your own chat id (send `/id` to the bot). Subscriptions and alerts are backed up as a pinned file in this chat and restored after a restart, because Render's free disk is wiped |
| `DISCORD_WEBHOOK_URL` | channel webhook: the daily summary is posted there (simplest option) |
| `DISCORD_APP_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_BOT_TOKEN` | slash commands (`/fiyat`, `/alarm`, `/alarmlar`, `/sil`, `/ozet`, `/gunluk`, `/yardim`); set the app's *Interactions Endpoint URL* to `https://<site>/bot/discord` |
| `DISCORD_SERVER_INVITE` | optional invite link of your Discord server, shown in the site footer |
| `CS2_BOT_DAILY_HOUR` | hour of the daily summary, Turkey time (default 10) |
| `CS2_BOT_ALERT_MINUTES` | alert check interval (default 10) |
| `TELEGRAM_WEBHOOK_SECRET` | optional; the secret header for Telegram requests (8-256 letters, digits, `_`, `-`). Derived from the bot token when empty |

Telegram commands: `/fiyat` (`/price`), `/alarm` (`/alert`), `/alarmlar`, `/sil`, `/ozet`, `/gunluk`, `/dil en`, `/id`; in a private chat a plain skin name also works. Prices are Skinport prices. Requests are checked with Telegram's secret header and Discord's Ed25519 signature.
