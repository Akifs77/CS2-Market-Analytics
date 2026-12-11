"""Alarm bildirimlerini Discord ve Telegram'a gönderir.

Yerel modda kanal ayarları veritabanında (notify_settings) durur ve
alarm izleyici tetiklenen alarmları buradan gönderir. Herkese açık
modda ayarlar ziyaretçinin tarayıcısında kalır; tarayıcı alarm
tetiklenince ayarları /public/notify/... uç noktalarına gönderir,
sunucu mesajı kendisi yazar, gönderir ve hiçbir şey saklamaz.

Sunucu yalnızca Discord webhook ve Telegram Bot API adreslerine istek
atar (adresler sıkı biçimde doğrulanır), başka bir yere değil.
"""

from __future__ import annotations

import re
from typing import Any

import requests

from .db import get_connection

TIMEOUT_SECONDS = 8

DISCORD_RE = re.compile(
    r"^https://(?:(?:ptb|canary)\.)?(?:discord\.com|discordapp\.com)/api/webhooks/\d{5,25}/[A-Za-z0-9_\-]{20,100}$"
)
TELEGRAM_TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_\-]{30,50}$")
TELEGRAM_CHAT_RE = re.compile(r"^(?:-?\d{3,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")

SETTING_KEYS = ("discord_webhook", "telegram_token", "telegram_chat_id", "lang")


class ChannelError(ValueError):
    """Geçersiz kanal ayarı."""


# --------------------------------------------------
# AYARLAR
# --------------------------------------------------

def clean_settings(raw: dict[str, Any] | None) -> dict[str, str]:
    """Ayarları doğrular; boş alanlar kanalı kapatır. Hatalıysa ChannelError."""

    raw = raw or {}
    out = {key: str(raw.get(key) or "").strip() for key in SETTING_KEYS}
    out["lang"] = "en" if out["lang"] == "en" else "tr"

    if out["discord_webhook"] and not DISCORD_RE.match(out["discord_webhook"]):
        raise ChannelError(
            "Discord webhook adresi geçersiz (https://discord.com/api/webhooks/... olmalı)."
        )

    token, chat = out["telegram_token"], out["telegram_chat_id"]
    if token or chat:
        if not TELEGRAM_TOKEN_RE.match(token):
            raise ChannelError("Telegram bot token geçersiz (BotFather'ın verdiği 123456:ABC... biçiminde).")
        if not TELEGRAM_CHAT_RE.match(chat):
            raise ChannelError("Telegram chat ID geçersiz (sayı ya da @kanaladi).")

    return out


def active_channels(settings: dict[str, str]) -> list[str]:
    channels = []
    if settings.get("discord_webhook"):
        channels.append("discord")
    if settings.get("telegram_token") and settings.get("telegram_chat_id"):
        channels.append("telegram")
    return channels


def _mask(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    return "•" * 8 + value[-keep:]


def public_view(settings: dict[str, str]) -> dict[str, Any]:
    """Tarayıcıya gönderilecek hali: gizli değerler maskelenir."""
    return {
        "discord_webhook": _mask(settings.get("discord_webhook", "")),
        "telegram_token": _mask(settings.get("telegram_token", "")),
        "telegram_chat_id": settings.get("telegram_chat_id", ""),
        "lang": settings.get("lang", "tr"),
        "channels": active_channels(settings),
    }


def init_notify_table() -> None:
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notify_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)


def load_settings() -> dict[str, str]:
    with get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM notify_settings").fetchall()
    stored = {row["key"]: row["value"] for row in rows}
    return {key: stored.get(key, "") for key in SETTING_KEYS} | {"lang": stored.get("lang") or "tr"}


def save_settings(incoming: dict[str, Any]) -> dict[str, str]:
    """Maskeli (değiştirilmemiş) alanlar eski değerini korur."""

    current = load_settings()
    merged = dict(current)
    for key in SETTING_KEYS:
        if key not in incoming or incoming[key] is None:
            continue
        value = str(incoming[key]).strip()
        if value.startswith("•"):
            continue                    # maskeli değer geri geldi: dokunma
        merged[key] = value

    cleaned = clean_settings(merged)
    with get_connection() as conn:
        for key, value in cleaned.items():
            conn.execute(
                "INSERT INTO notify_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
    return cleaned


# --------------------------------------------------
# MESAJ
# --------------------------------------------------

def _money(value) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "--"


def alert_message(item_name: str, condition: str, target_price, triggered_price,
                  lang: str = "tr") -> str:
    if lang == "en":
        verb = "fell below" if condition == "below" else "rose above"
        return (
            f"🔔 CS2 price alert: {item_name}\n"
            f"Price {verb} your target {_money(target_price)}.\n"
            f"Current price: {_money(triggered_price)}"
        )
    verb = "altına düştü" if condition == "below" else "üstüne çıktı"
    return (
        f"🔔 CS2 fiyat alarmı: {item_name}\n"
        f"Fiyat hedefin olan {_money(target_price)} {verb}.\n"
        f"Güncel fiyat: {_money(triggered_price)}"
    )


def test_message(lang: str = "tr") -> str:
    if lang == "en":
        return "✅ CS2 Market Analytics: notifications are working. Price alerts will arrive here."
    return "✅ CS2 Market Analytics: bildirimler çalışıyor. Fiyat alarmların buraya gelecek."


# --------------------------------------------------
# GÖNDERİM
# --------------------------------------------------

def _send_discord(url: str, text: str) -> None:
    response = requests.post(
        url,
        json={"content": text[:1900], "username": "CS2 Market Analytics",
              "allowed_mentions": {"parse": []}},
        timeout=TIMEOUT_SECONDS,
        allow_redirects=False,
    )
    if response.status_code not in (200, 204):
        raise RuntimeError(f"Discord {response.status_code}")


def _send_telegram(token: str, chat_id: str, text: str) -> None:
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text[:3500], "disable_web_page_preview": True},
        timeout=TIMEOUT_SECONDS,
        allow_redirects=False,
    )
    if response.status_code != 200:
        description = ""
        try:
            description = response.json().get("description", "")
        except ValueError:
            pass
        raise RuntimeError(f"Telegram {response.status_code} {description}".strip())


def send(settings: dict[str, str], text: str) -> dict[str, dict[str, Any]]:
    """Aktif her kanala gönderir. Sonuç: {"discord": {"ok": True}, ...}

    Ayarlar burada yeniden doğrulanır; doğrulanmamış adrese istek atılmaz.
    """

    settings = clean_settings(settings)
    results: dict[str, dict[str, Any]] = {}

    for channel in active_channels(settings):
        try:
            if channel == "discord":
                _send_discord(settings["discord_webhook"], text)
            else:
                _send_telegram(settings["telegram_token"], settings["telegram_chat_id"], text)
            results[channel] = {"ok": True}
        except requests.Timeout:
            results[channel] = {"ok": False, "error": "zaman aşımı"}
        except requests.RequestException:
            # Ayrıntı (adres, token) metne girmesin.
            results[channel] = {"ok": False, "error": "bağlantı kurulamadı"}
        except Exception as error:      # yanlış token, silinmiş webhook...
            message = str(error)
            for secret in (settings.get("telegram_token"), settings.get("discord_webhook")):
                if secret:
                    message = message.replace(secret, "***")
            results[channel] = {"ok": False, "error": message[:200]}

    return results


def notify_triggered(alerts: list[dict[str, Any]]) -> None:
    """Yerel mod: alarm izleyicinin tetiklediği alarmları gönderir."""

    if not alerts:
        return
    try:
        settings = load_settings()
    except Exception:
        return
    if not active_channels(settings):
        return
    for alert in alerts:
        text = alert_message(
            alert["item_name"], alert["condition"], alert["target_price"],
            alert["triggered_price"], settings.get("lang", "tr"),
        )
        results = send(settings, text)
        failed = {k: v["error"] for k, v in results.items() if not v["ok"]}
        if failed:
            print(f"Bildirim gönderilemedi: {failed}")
