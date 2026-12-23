"""Telegram ve Discord botları: fiyat sorma, fiyat alarmı, günlük piyasa özeti.

Hepsi isteğe bağlıdır; ortam değişkeni yoksa ilgili bot hiç çalışmaz.

Telegram (BotFather'dan alınan anahtar):
    TELEGRAM_BOT_TOKEN        bot anahtarı (zorunlu)
    TELEGRAM_CHANNEL_ID       günlük özetin gideceği kanal, ör. @skinpulse_gunluk (isteğe bağlı)
    TELEGRAM_ADMIN_CHAT_ID    senin sohbet numaran (/id yazınca bot söyler). Abonelik ve
                              alarmların yedeği buraya sabitlenmiş dosya olarak konur;
                              Render yeniden başlayınca oradan geri yüklenir.
    TELEGRAM_WEBHOOK_SECRET   isteğe bağlı; boşsa anahtardan türetilir.

Discord:
    DISCORD_WEBHOOK_URL       kanal webhook adresi: günlük özet buraya (en kolay yol)
    DISCORD_APP_ID, DISCORD_PUBLIC_KEY, DISCORD_BOT_TOKEN
                              eğik çizgi komutları (/fiyat, /alarm ...) ve alarm bildirimi

Genel:
    CS2_BOT_DAILY_HOUR        günlük özet saati, Türkiye saati (varsayılan 10)
    CS2_BOT_ALERT_MINUTES     alarm kontrol aralığı (varsayılan 10)

Render ücretsiz planında sunucu uyumasın diye cron-job.org /healthz'e 10 dakikada bir
istek atıyor; bot döngüsü bu sayede çalışır. Sunucu uyuyup kalkarsa günlük özet o gün
henüz gönderilmediyse kalkınca gönderilir (gönderim günü yedekte saklanır).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

from . import market_all, site
from .db import get_connection
from .deploy import RateLimiter

TR_TZ = timezone(timedelta(hours=3))      # Türkiye 2016'dan beri sabit UTC+3
TG_API = "https://api.telegram.org"
DC_API = "https://discord.com/api/v10"
MAX_ALERTS_PER_USER = 20
MAX_TARGET = 10_000_000
BACKUP_NAME = "skinpulse-bot-yedek.json"
HTTP_TIMEOUT = 12


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(_env(name) or default)
    except ValueError:
        value = default
    return max(lo, min(hi, value))


def tg_token() -> str:
    return _env("TELEGRAM_BOT_TOKEN")


def tg_enabled() -> bool:
    return bool(re.match(r"^\d+:[A-Za-z0-9_-]{20,}$", tg_token()))


def tg_secret() -> str:
    """Telegram webhook isteklerinde gelen gizli başlık (yabancı istekleri eler)."""
    secret = _env("TELEGRAM_WEBHOOK_SECRET")
    if secret and re.match(r"^[A-Za-z0-9_-]{8,256}$", secret):
        return secret
    return hashlib.sha256(("skinpulse-tg:" + tg_token()).encode()).hexdigest()[:48]


def dc_commands_enabled() -> bool:
    return bool(_env("DISCORD_APP_ID") and _env("DISCORD_PUBLIC_KEY") and _env("DISCORD_BOT_TOKEN"))


def dc_webhook() -> str:
    url = _env("DISCORD_WEBHOOK_URL")
    if re.match(r"^https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$", url):
        return url
    return ""


def daily_hour() -> int:
    return _int_env("CS2_BOT_DAILY_HOUR", 10, 0, 23)


def alert_minutes() -> int:
    return _int_env("CS2_BOT_ALERT_MINUTES", 10, 2, 120)


# --------------------------------------------------
# METİNLER (TR / EN)
# --------------------------------------------------

T = {
    "help": (
        "<b>SkinPulse botu</b> 📈\n"
        "CS2 skin fiyatları, fiyat alarmı ve günlük piyasa özeti.\n\n"
        "<b>Komutlar</b>\n"
        "/fiyat <i>skin</i> – güncel fiyat ve değişim (ör. /fiyat ak redline ft)\n"
        "/alarm <i>skin fiyat</i> – fiyat o seviyeye gelince haber ver (ör. /alarm awp asiimov ft 95)\n"
        "/alarmlar – kurduğun alarmlar\n"
        "/sil <i>no</i> – alarmı sil (/sil hepsi)\n"
        "/ozet – bugünün piyasa özeti\n"
        "/gunluk – her gün özet gönder (aç/kapat)\n"
        "/dil en – English\n\n"
        "Komut yazmadan skin adı da yazabilirsin. Fiyatlar Skinport verisidir, yatırım tavsiyesi değildir.",
        "<b>SkinPulse bot</b> 📈\n"
        "CS2 skin prices, price alerts and a daily market summary.\n\n"
        "<b>Commands</b>\n"
        "/price <i>skin</i> – current price and change (e.g. /price ak redline ft)\n"
        "/alert <i>skin price</i> – notify me when the price gets there (e.g. /alert awp asiimov ft 95)\n"
        "/alerts – your alerts\n"
        "/delete <i>no</i> – delete an alert (/delete all)\n"
        "/summary – today's market summary\n"
        "/daily – send me the summary every day (on/off)\n"
        "/lang tr – Türkçe\n\n"
        "You can also just type a skin name. Prices come from Skinport; not investment advice.",
    ),
    "not_found": ("“{q}” için skin bulamadım. Biraz farklı yazmayı dene (ör. <i>ak redline ft</i>).",
                  "No skin found for “{q}”. Try another spelling (e.g. <i>ak redline ft</i>)."),
    "need_skin": ("Hangi skin? Ör: /fiyat awp asiimov ft", "Which skin? e.g. /price awp asiimov ft"),
    "no_data": ("Piyasa verisi şu an hazır değil, birkaç dakika sonra tekrar dene.",
                "Market data isn't ready yet, try again in a few minutes."),
    "price": ("Fiyat", "Price"),
    "start_alarm_hint": ("🔔 Alarm kurmak için hedef fiyatla yaz, ör:\n<code>/alarm {name} {p}</code>\nGünlük piyasa özeti için: /gunluk",
                         "🔔 To set an alert, send a target price, e.g.:\n<code>/alert {name} {p}</code>\nDaily market summary: /daily"),
    "no_listing": ("<b>{name}</b> için tek bir piyasa fiyatı yok (Doppler gibi skinlerde fiyat faza göre değişir). "
                   "Faz fiyatları ve analiz: {url}",
                   "<b>{name}</b> has no single market price (for Doppler-style skins the price depends on the phase). "
                   "Phase prices and analysis: {url}"),
    "no_price": ("şu an satışta yok", "not listed right now"),
    "open_site": ("Sitede aç", "Open on site"),
    "alarm_usage": ("Kullanım: /alarm <i>skin fiyat</i>\nÖr: /alarm awp asiimov ft 95  ·  /alarm karambit doppler fn 800 altı  ·  /alarm redline 1200 tl",
                    "Usage: /alert <i>skin price</i>\ne.g. /alert awp asiimov ft 95  ·  /alert karambit doppler fn below 800  ·  /alert redline 1200 tl"),
    "alarm_set": ("✅ Alarm kuruldu: <b>{name}</b> <b>{target}</b> {dir} haber vereceğim.\nŞu an: {now}",
                  "✅ Alert set: I'll tell you when <b>{name}</b> goes {dir} <b>{target}</b>.\nNow: {now}"),
    "above": ("üstüne çıkınca", "above"),
    "below": ("altına düşünce", "below"),
    "above_s": ("≥", "≥"),
    "below_s": ("≤", "≤"),
    "alarm_limit": ("En fazla {n} alarm kurabilirsin. /alarmlar ile bakıp /sil ile yer aç.",
                    "You can have at most {n} alerts. Check /alerts and free a slot with /delete."),
    "alarm_list_empty": ("Hiç alarmın yok. Kurmak için: /alarm awp asiimov ft 95",
                         "You have no alerts. Set one: /alert awp asiimov ft 95"),
    "alarm_list": ("<b>Alarmların</b>", "<b>Your alerts</b>"),
    "deleted": ("🗑 {n} alarm silindi.", "🗑 {n} alert(s) deleted."),
    "delete_usage": ("Hangi alarm? /alarmlar listesindeki numarayı yaz: /sil 2 (ya da /sil hepsi)",
                     "Which alert? Use the number from /alerts: /delete 2 (or /delete all)"),
    "fired": ("🔔 <b>Fiyat alarmı</b>\n<b>{name}</b> şu an <b>{now}</b> (hedefin {dir} {target}).",
              "🔔 <b>Price alert</b>\n<b>{name}</b> is now <b>{now}</b> (your target: {dir} {target})."),
    "fired_tail": ("Alarm kapandı; tekrar kurmak için /alarm.", "This alert is now off; set a new one with /alert."),
    "daily_on": ("📬 Günlük özet açıldı. Her gün saat {h}:00'da (TSİ) gelecek. Kapatmak için tekrar /gunluk.",
                 "📬 Daily summary on. It arrives every day at {h}:00 (Turkey time). Send /daily again to turn off."),
    "daily_off": ("Günlük özet kapatıldı.", "Daily summary turned off."),
    "lang_set": ("Dil Türkçe oldu.", "Language set to English."),
    "your_id": ("Bu sohbetin numarası: <code>{id}</code>", "This chat's id: <code>{id}</code>"),
    "slow": ("Biraz yavaş 🙂 bir dakika sonra tekrar dene.", "Slow down a bit 🙂 try again in a minute."),
    "unknown": ("Bu komutu bilmiyorum. /yardim yazarak komutlara bakabilirsin.",
                "I don't know that command. Type /help for the list."),
    "sum_title": ("📊 <b>SkinPulse günlük piyasa özeti</b> · {date}", "📊 <b>SkinPulse daily market summary</b> · {date}"),
    "sum_mood": ("Piyasa ruh hali: <b>{score}/100 {level}</b> (24s {d1} · 30g {d30})",
                 "Market mood: <b>{score}/100 {level}</b> (24h {d1} · 30d {d30})"),
    "sum_breadth": ("Son 7 gün: {up} skin yükseldi, {down} düştü · medyan {med}",
                    "Last 7 days: {up} skins up, {down} down · median {med}"),
    "sum_up": ("🚀 <b>En çok yükselenler (7g)</b>", "🚀 <b>Top gainers (7d)</b>"),
    "sum_down": ("📉 <b>En çok düşenler (7g)</b>", "📉 <b>Top losers (7d)</b>"),
    "sum_traded": ("🔥 <b>En çok işlem görenler</b>", "🔥 <b>Most traded</b>"),
    "sum_weekly": ("⭐ <b>Haftanın skinleri</b>", "⭐ <b>Skins of the week</b>"),
    "sum_foot": ("Detaylı analiz ve tahminler: {url}\nYatırım tavsiyesi değildir.",
                 "Full analysis and forecasts: {url}\nNot investment advice."),
    "level_extreme_fear": ("aşırı korku", "extreme fear"),
    "level_fear": ("korku", "fear"),
    "level_neutral": ("nötr", "neutral"),
    "level_greed": ("coşku", "greed"),
    "level_extreme_greed": ("aşırı coşku", "extreme greed"),
    "signal_cheap": ("ucuz görünüyor", "looks cheap"),
    "signal_expensive": ("pahalı görünüyor", "looks expensive"),
    "signal_neutral": ("makul fiyat", "fair price"),
    "dc_help": ("**SkinPulse botu** 📈\n`/fiyat` skin fiyatı · `/alarm` fiyat alarmı (bu kanalda etiketlerim) · "
                "`/alarmlar` · `/sil` · `/ozet` bugünün piyasa özeti · `/gunluk` bu kanala her gün özet.\n"
                "Fiyatlar Skinport verisidir, yatırım tavsiyesi değildir.",
                "**SkinPulse bot** 📈\n`/fiyat` skin price · `/alarm` price alert (I'll ping you here) · "
                "`/alarmlar` · `/sil` · `/ozet` today's market summary · `/gunluk` daily summary in this channel.\n"
                "Prices come from Skinport; not investment advice."),
    "dc_only_server": ("Bu komut bir sunucu kanalında çalışır.", "This command works in a server channel."),
}


def t(key: str, lang: str, **kw) -> str:
    pair = T.get(key)
    text = key if pair is None else pair[1 if lang == "en" else 0]
    return text.format(**kw) if kw else text


def lang_of(code: str | None) -> str:
    return "tr" if (code or "tr").lower().startswith("tr") else "en"


# --------------------------------------------------
# FİYAT BİÇİMLERİ
# --------------------------------------------------

def _fx_rate() -> float | None:
    try:
        from .routes.fx import get_usdtry
        rate = (get_usdtry() or {}).get("rate")
        return float(rate) if rate else None
    except Exception:
        return None


def usd(value) -> str:
    if value is None:
        return "–"
    return f"${value:,.2f}" if value < 1000 else f"${value:,.0f}"


def money(value, rate: float | None = None) -> str:
    if value is None:
        return "–"
    text = usd(value)
    if rate:
        text += f" (≈{value * rate:,.0f} TL)".replace(",", ".")
    return text


def pct(value) -> str:
    if value is None:
        return "–"
    arrow = "▲" if value > 0.05 else ("▼" if value < -0.05 else "•")
    return f"{arrow}{value:+.1f}%"


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=False)


def market_link(market_hash_name: str) -> str:
    return site.site_url() + "/market.html#skin=" + quote(market_hash_name, safe="")


# --------------------------------------------------
# PİYASA VERİSİ
# --------------------------------------------------

def _ready() -> bool:
    try:
        market_all._load_index()
    except Exception:
        return False
    return bool(market_all._state.get("rows"))


def _row(market_hash_name: str) -> dict | None:
    return (market_all._state.get("by_name") or {}).get(market_hash_name)


def find_skin(query: str) -> dict | None:
    """Serbest yazılmış skin adından en iyi eşleşen piyasa satırı."""
    query = (query or "").strip()[:120]
    if len(query) < 2 or not _ready():
        return None
    exact = _row(query)
    if exact:
        return exact
    try:
        hits = market_all.search(query, limit=1).get("results") or []
    except Exception:
        return None
    if not hits:
        return None
    if not hits[0].get("market_hash_name"):
        # Skinport'ta tek fiyatı olmayan skin (ör. Doppler: fiyat faza göre değişir)
        return {"base_name": hits[0].get("base_name"), "market_hash_name": None, "no_listing": True}
    return _row(hits[0]["market_hash_name"]) or hits[0]


def suggest(query: str, limit: int = 20) -> list[dict]:
    """Discord otomatik tamamlama: ad + market_hash_name."""
    if not _ready():
        return []
    out, seen = [], set()
    try:
        results = market_all.search((query or "").strip()[:80] or "ak", limit=limit).get("results") or []
    except Exception:
        return []
    for hit in results:
        for wear in (hit.get("wears") or [{"market_hash_name": hit.get("market_hash_name"), "price": hit.get("price")}]):
            name = wear.get("market_hash_name")
            if not name or name in seen:
                continue
            seen.add(name)
            label = name if wear.get("price") is None else f"{name} · {usd(wear['price'])}"
            out.append({"name": label[:100], "value": name[:100]})
            if len(out) >= 25:
                return out
    return out


_NUM_RE = re.compile(r"^(?P<num>\d+(?:[.,]\d+)?)(?P<cur>\$|usd|tl|₺|try)?$", re.I)
_BELOW = {"<", "<=", "alti", "altı", "altina", "altına", "below", "under", "asagi", "aşağı", "dusunce", "düşünce"}
_ABOVE = {">", ">=", "ustu", "üstü", "ustune", "üstüne", "above", "over", "yukari", "yukarı", "cikinca", "çıkınca"}


def parse_alarm(text: str):
    """"awp asiimov ft 95", "redline 1200 tl", "karambit fn 800 altı" -> (sorgu, hedef, yön?, tl_mi).
    Hedef = son sayı; TL yazıldıysa tl_mi=True (dolara çeviri çağıranın işi)."""
    tokens = (text or "").replace("$", " $ ").split()
    direction, currency, target_idx = None, None, None
    parsed = []
    for tok in tokens:
        low = tok.lower()
        if low in _BELOW:
            direction = "below"
            continue
        if low in _ABOVE:
            direction = "above"
            continue
        if low in ("$", "usd", "dolar"):
            currency = currency or "usd"
            continue
        if low in ("tl", "₺", "try", "lira"):
            currency = "tl"
            continue
        m = _NUM_RE.match(low.lstrip("<>="))
        if m:
            if low.startswith("<"):
                direction = "below"
            elif low.startswith(">"):
                direction = "above"
            if (m.group("cur") or "").lower() in ("tl", "₺", "try"):
                currency = "tl"
            target_idx = len(parsed)
            parsed.append(float(m.group("num").replace(",", ".")))
            continue
        parsed.append(tok)
    if target_idx is None:
        return " ".join(str(p) for p in parsed).strip(), None, direction, currency == "tl"
    target = parsed.pop(target_idx)
    query = " ".join(str(int(p)) if isinstance(p, float) and p.is_integer() else str(p) for p in parsed)
    return query.strip(), target, direction, currency == "tl"


# --------------------------------------------------
# VERİTABANI: sohbetler, alarmlar, ayarlar
# --------------------------------------------------

_db_lock = threading.Lock()


def init_tables() -> None:
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_chats (
                platform TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                lang TEXT DEFAULT 'tr',
                daily INTEGER DEFAULT 0,
                created_at TEXT,
                PRIMARY KEY (platform, chat_id)
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                owner TEXT NOT NULL,
                market_hash_name TEXT NOT NULL,
                direction TEXT NOT NULL,
                target REAL NOT NULL,
                lang TEXT DEFAULT 'tr',
                created_at TEXT
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )""")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def meta_get(key: str) -> str | None:
    with get_connection() as conn:
        row = conn.execute("SELECT value FROM bot_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def meta_set(key: str, value: str | None) -> None:
    with get_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO bot_meta (key, value) VALUES (?, ?)", (key, value))


def chat_get(platform: str, chat_id: str, lang_hint: str | None = None) -> dict:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM bot_chats WHERE platform = ? AND chat_id = ?",
                           (platform, str(chat_id))).fetchone()
    if row:
        return dict(row)
    return {"platform": platform, "chat_id": str(chat_id), "lang": lang_of(lang_hint), "daily": 0}


def chat_save(chat: dict) -> None:
    with get_connection() as conn:
        conn.execute("""INSERT INTO bot_chats (platform, chat_id, lang, daily, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(platform, chat_id) DO UPDATE SET lang = excluded.lang, daily = excluded.daily""",
                     (chat["platform"], str(chat["chat_id"]), chat.get("lang") or "tr",
                      int(bool(chat.get("daily"))), chat.get("created_at") or _now()))
    mark_dirty()


def _chat_exists(platform: str, chat_id: str) -> bool:
    with get_connection() as conn:
        return conn.execute("SELECT 1 FROM bot_chats WHERE platform = ? AND chat_id = ?",
                            (platform, str(chat_id))).fetchone() is not None


def chat_drop(platform: str, chat_id: str) -> None:
    """Bot engellendiyse / kanal silindiyse: sohbet ve alarmları kaldır."""
    with get_connection() as conn:
        conn.execute("DELETE FROM bot_chats WHERE platform = ? AND chat_id = ?", (platform, str(chat_id)))
        conn.execute("DELETE FROM bot_alerts WHERE platform = ? AND chat_id = ?", (platform, str(chat_id)))
    mark_dirty()


def alerts_of(platform: str, chat_id: str, owner: str) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("""SELECT * FROM bot_alerts WHERE platform = ? AND chat_id = ? AND owner = ?
                               ORDER BY id""", (platform, str(chat_id), str(owner))).fetchall()
    return [dict(r) for r in rows]


def alert_add(platform: str, chat_id: str, owner: str, market_hash_name: str,
              direction: str, target: float, lang: str) -> int:
    with get_connection() as conn:
        cur = conn.execute("""INSERT INTO bot_alerts (platform, chat_id, owner, market_hash_name, direction,
                              target, lang, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                           (platform, str(chat_id), str(owner), market_hash_name, direction,
                            round(float(target), 2), lang, _now()))
        new_id = cur.lastrowid
    mark_dirty()
    return new_id


def _alert_exists(alert_id: int) -> bool:
    with get_connection() as conn:
        return conn.execute("SELECT 1 FROM bot_alerts WHERE id = ?", (alert_id,)).fetchone() is not None


def alert_delete(ids: list[int]) -> int:
    if not ids:
        return 0
    with get_connection() as conn:
        n = conn.execute(f"DELETE FROM bot_alerts WHERE id IN ({','.join('?' * len(ids))})", ids).rowcount
    mark_dirty()
    return n


# --------------------------------------------------
# YEDEK: Render'ın diski kalıcı değil. Sohbet + alarm listesi, yöneticinin Telegram
# sohbetine sabitlenmiş küçük bir JSON dosyası olarak saklanır ve açılışta geri okunur.
# --------------------------------------------------

_dirty = {"flag": False}


def mark_dirty() -> None:
    _dirty["flag"] = True


def export_state() -> dict:
    with get_connection() as conn:
        chats = [dict(r) for r in conn.execute("SELECT * FROM bot_chats ORDER BY platform, chat_id")]
        alerts = [dict(r) for r in conn.execute("SELECT * FROM bot_alerts ORDER BY id")]
    return {"version": 1, "chats": chats, "alerts": alerts, "last_daily": meta_get("last_daily")}


def import_state(data: dict) -> int:
    if not isinstance(data, dict) or data.get("version") != 1:
        return 0
    chats = [c for c in data.get("chats") or [] if isinstance(c, dict)][:20000]
    alerts = [a for a in data.get("alerts") or [] if isinstance(a, dict)][:50000]
    with get_connection() as conn:
        for c in chats:
            conn.execute("""INSERT OR IGNORE INTO bot_chats (platform, chat_id, lang, daily, created_at)
                            VALUES (?, ?, ?, ?, ?)""",
                         (str(c.get("platform"))[:10], str(c.get("chat_id"))[:40], lang_of(c.get("lang")),
                          int(bool(c.get("daily"))), str(c.get("created_at") or "")[:40]))
        for a in alerts:
            try:
                direction = "below" if a.get("direction") == "below" else "above"
                conn.execute("""INSERT INTO bot_alerts (platform, chat_id, owner, market_hash_name, direction,
                                target, lang, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                             (str(a["platform"])[:10], str(a["chat_id"])[:40], str(a["owner"])[:40],
                              str(a["market_hash_name"])[:200], direction, float(a["target"]),
                              lang_of(a.get("lang")), str(a.get("created_at") or "")[:40]))
            except (KeyError, TypeError, ValueError):
                continue
    if data.get("last_daily") and not meta_get("last_daily"):
        meta_set("last_daily", str(data["last_daily"])[:10])
    return len(chats) + len(alerts)


def _backup_chat() -> str:
    value = _env("TELEGRAM_ADMIN_CHAT_ID")
    return value if re.match(r"^-?\d{3,20}$", value) else ""


def backup_enabled() -> bool:
    return tg_enabled() and bool(_backup_chat())


def save_backup(force: bool = False) -> bool:
    if not backup_enabled() or not (force or _dirty["flag"]):
        return False
    _dirty["flag"] = False
    payload = json.dumps(export_state(), ensure_ascii=False, separators=(",", ":")).encode()
    digest = hashlib.sha256(payload).hexdigest()
    if not force and meta_get("backup_digest") == digest:
        return False
    chat = _backup_chat()
    res = tg_call("sendDocument", {
        "chat_id": chat, "disable_notification": "true",
        "caption": "SkinPulse bot yedeği (silme, sabit kalsın). / Bot backup, keep it pinned.",
    }, files={"document": (BACKUP_NAME, payload, "application/json")})
    msg_id = (res or {}).get("message_id")
    if not msg_id:
        mark_dirty()
        return False
    tg_call("pinChatMessage", {"chat_id": chat, "message_id": msg_id, "disable_notification": True})
    old = meta_get("backup_message_id")
    if old and old != str(msg_id):
        tg_call("deleteMessage", {"chat_id": chat, "message_id": int(old)})
    meta_set("backup_message_id", str(msg_id))
    meta_set("backup_digest", digest)
    return True


def restore_backup() -> int:
    """Veritabanında hiç bot kaydı yoksa sabitlenmiş yedekten geri yükler."""
    if not backup_enabled():
        return 0
    with get_connection() as conn:
        has = conn.execute("SELECT (SELECT COUNT(*) FROM bot_chats) + (SELECT COUNT(*) FROM bot_alerts)").fetchone()[0]
    if has:
        return 0
    info = tg_call("getChat", {"chat_id": _backup_chat()}) or {}
    pinned = info.get("pinned_message") or {}
    doc = pinned.get("document") or {}
    if doc.get("file_name") != BACKUP_NAME or not doc.get("file_id"):
        return 0
    file_info = tg_call("getFile", {"file_id": doc["file_id"]}) or {}
    path = file_info.get("file_path")
    if not path:
        return 0
    try:
        resp = requests.get(f"{TG_API}/file/bot{tg_token()}/{path}", timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = json.loads(resp.content[:5_000_000])
    except Exception as error:
        print(f"Bot yedeği okunamadı: {type(error).__name__}")
        return 0
    restored = import_state(data)
    meta_set("backup_message_id", str(pinned.get("message_id") or ""))
    print(f"Bot yedeği geri yüklendi ({restored} kayıt).")
    _dirty["flag"] = False
    return restored


# --------------------------------------------------
# TELEGRAM
# --------------------------------------------------

class SendBlocked(Exception):
    """Kullanıcı botu engelledi / kanal yok: bir daha gönderme."""


def tg_call(method: str, params: dict, files: dict | None = None, raise_blocked: bool = False):
    if not tg_enabled():
        return None
    url = f"{TG_API}/bot{tg_token()}/{method}"
    try:
        if files:
            resp = requests.post(url, data=params, files=files, timeout=HTTP_TIMEOUT)
        else:
            resp = requests.post(url, json=params, timeout=HTTP_TIMEOUT)
        data = resp.json()
    except Exception as error:
        # anahtar adreste olduğu için hata metni yazdırılmaz
        print(f"Telegram {method} başarısız: {type(error).__name__}")
        return None
    if not data.get("ok"):
        code = data.get("error_code")
        if raise_blocked and code in (400, 403) and re.search(
                r"blocked|chat not found|kicked|deactivated|not enough rights", str(data.get("description")), re.I):
            raise SendBlocked(str(data.get("description")))
        print(f"Telegram {method}: {code} {str(data.get('description'))[:120]}")
        return None
    return data.get("result")


def tg_send(chat_id, text: str, raise_blocked: bool = False, photo: str | None = None) -> bool:
    if photo:
        res = tg_call("sendPhoto", {"chat_id": chat_id, "photo": photo, "caption": text[:1024],
                                    "parse_mode": "HTML"}, raise_blocked=raise_blocked)
        if res:
            return True
    res = tg_call("sendMessage", {"chat_id": chat_id, "text": text[:4096], "parse_mode": "HTML",
                                  "disable_web_page_preview": True}, raise_blocked=raise_blocked)
    return bool(res)


def setup_telegram() -> bool:
    """Webhook adresini ve komut menüsünü Telegram'a bildirir (her açılışta)."""
    if not tg_enabled():
        return False
    url = site.site_url() + "/bot/telegram"
    ok = tg_call("setWebhook", {"url": url, "secret_token": tg_secret(),
                                "allowed_updates": ["message"], "drop_pending_updates": False})
    tr_cmds = [("fiyat", "Skin fiyatı"), ("alarm", "Fiyat alarmı kur"), ("alarmlar", "Alarmlarım"),
               ("sil", "Alarm sil"), ("ozet", "Bugünün piyasa özeti"), ("gunluk", "Günlük özet aç/kapat"),
               ("yardim", "Yardım")]
    en_cmds = [("price", "Skin price"), ("alert", "Set a price alert"), ("alerts", "My alerts"),
               ("delete", "Delete an alert"), ("summary", "Today's market summary"),
               ("daily", "Daily summary on/off"), ("help", "Help")]
    tg_call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in tr_cmds]})
    tg_call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in en_cmds],
                              "language_code": "en"})
    me = tg_call("getMe", {}) or {}
    if me.get("username"):
        meta_set("tg_username", me["username"])
    return bool(ok)


COMMANDS = {
    "start": "help", "help": "help", "yardim": "help", "yardım": "help",
    "fiyat": "price", "price": "price", "f": "price", "p": "price",
    "alarm": "alarm", "alert": "alarm",
    "alarmlar": "alarms", "alerts": "alarms",
    "sil": "delete", "delete": "delete", "del": "delete",
    "ozet": "summary", "özet": "summary", "summary": "summary",
    "gunluk": "daily", "günlük": "daily", "daily": "daily",
    "dil": "lang", "lang": "lang", "language": "lang",
    "id": "id",
}

_tg_limiter = RateLimiter(per_ip=20, window=60, total=600)


def price_text(row: dict, lang: str, rate: float | None = None) -> str:
    name = row.get("market_hash_name") or row.get("base_name") or "?"
    lines = [f"<b>{esc(name)}</b>"]
    price = row.get("price")
    lines.append(f"{t('price', lang)}: <b>{money(price, rate)}</b>" if price else
                 f"{t('price', lang)}: {t('no_price', lang)}")
    parts = []
    for key, label in (("change_24h", "24h" if lang == "en" else "24s"), ("change_7d", "7d" if lang == "en" else "7g"),
                       ("change_30d", "30d" if lang == "en" else "30g")):
        if row.get(key) is not None:
            parts.append(f"{label} {pct(row[key])}")
    if parts:
        lines.append(" · ".join(parts))
    sig = (row.get("signal") or {}).get("key") if isinstance(row.get("signal"), dict) else row.get("signal")
    if sig in ("cheap", "expensive", "neutral"):
        lines.append("📍 " + t("signal_" + sig, lang))
    fc = ((row.get("forecast") or {}).get("d30") or {}).get("change")
    if fc is not None:
        lines.append(("🔮 30 gün tahmini: " if lang == "tr" else "🔮 30-day forecast: ") + pct(fc))
    if row.get("volume_7d") is not None:
        lines.append(("7 günde satış: " if lang == "tr" else "Sales in 7d: ") + str(int(row["volume_7d"])))
    lines.append(f'<a href="{esc(market_link(name))}">{t("open_site", lang)} →</a>')
    return "\n".join(lines)


_slug_index: dict = {}


def skin_by_slug(slug: str) -> dict | None:
    """Sitedeki "Telegram'da aç" bağlantısının skin kısaltması (seo.slugify) -> satır."""
    slug = (slug or "").strip().lower()[:80]
    if not re.match(r"^[a-z0-9-]{3,80}$", slug):
        return None
    by_name = market_all._state.get("by_name") or {}
    key = market_all._state.get("loaded_at")
    if _slug_index.get("key") != key or "map" not in _slug_index:
        from .seo import slugify
        _slug_index.clear()
        _slug_index["map"] = {slugify(name)[:62]: name for name in by_name}
        _slug_index["key"] = key
    name = _slug_index["map"].get(slug)
    return by_name.get(name) if name else None


def _round_target(price) -> str:
    if not price:
        return "10"
    target = price * 0.9
    return str(int(round(target))) if target >= 10 else f"{target:.2f}"


def no_listing_text(row: dict, lang: str) -> str:
    from .seo import skin_url, slugify
    return t("no_listing", lang, name=esc(row.get("base_name")),
             url=esc(skin_url(slugify(row.get("base_name") or ""), lang)))


def _owner_alert_text(alerts: list[dict], lang: str, rate: float | None) -> str:
    if not alerts:
        return t("alarm_list_empty", lang)
    lines = [t("alarm_list", lang)]
    for i, a in enumerate(alerts, 1):
        now = (_row(a["market_hash_name"]) or {}).get("price")
        sym = t("above_s" if a["direction"] == "above" else "below_s", lang)
        lines.append(f"{i}. {esc(a['market_hash_name'])} {sym} {usd(a['target'])} · "
                     + ("şu an " if lang == "tr" else "now ") + money(now, rate))
    return "\n".join(lines)


def handle_command(platform: str, chat_id: str, owner: str, cmd: str, arg: str,
                   lang_hint: str | None = None) -> dict:
    """Platformdan bağımsız komut işleyici. {"text": html, "photo": url?, "row": dict?} döner."""
    chat = chat_get(platform, chat_id, lang_hint)
    lang = chat["lang"]
    action = COMMANDS.get(cmd, "unknown")
    arg = (arg or "").strip()[:200]

    if action == "help":
        if cmd == "start" and platform == "telegram":
            chat_save(chat)
            # Siteden gelen bağlantı: t.me/<bot>?start=s-<skin-slug> -> o skinin fiyatı
            if arg.startswith("s-") and _ready():
                row = skin_by_slug(arg[2:])
                if row:
                    text = price_text(row, lang, _fx_rate() if lang == "tr" else None)
                    hint = t("start_alarm_hint", lang, name=esc(row["market_hash_name"]),
                             p=_round_target(row.get("price")))
                    return {"text": text + "\n\n" + hint,
                            "photo": market_all.sized_image(row.get("image")) if row.get("image") else None,
                            "row": row}
        return {"text": t("help", lang)}

    if action == "id":
        return {"text": t("your_id", lang, id=esc(chat_id))}

    if action == "lang":
        chat["lang"] = "en" if arg.lower().startswith("en") else ("tr" if arg else ("en" if lang == "tr" else "tr"))
        chat_save(chat)
        return {"text": t("lang_set", chat["lang"])}

    if action == "price":
        if not arg:
            return {"text": t("need_skin", lang)}
        if not _ready():
            return {"text": t("no_data", lang)}
        row = find_skin(arg)
        if not row:
            return {"text": t("not_found", lang, q=esc(arg))}
        if row.get("no_listing"):
            return {"text": no_listing_text(row, lang)}
        return {"text": price_text(row, lang, _fx_rate() if lang == "tr" else None),
                "photo": market_all.sized_image(row.get("image")) if row.get("image") else None, "row": row}

    if action == "summary":
        return {"text": daily_summary(lang)}

    if action == "daily":
        chat["daily"] = 0 if chat.get("daily") else 1
        chat_save(chat)
        return {"text": t("daily_on", lang, h=daily_hour()) if chat["daily"] else t("daily_off", lang)}

    if action == "alarms":
        return {"text": _owner_alert_text(alerts_of(platform, chat_id, owner), lang,
                                          _fx_rate() if lang == "tr" else None)}

    if action == "delete":
        mine = alerts_of(platform, chat_id, owner)
        low = arg.lower()
        if low in ("hepsi", "tümü", "tumu", "all", "*"):
            ids = [a["id"] for a in mine]
        else:
            nums = [int(n) for n in re.findall(r"\d+", arg)]
            ids = [mine[n - 1]["id"] for n in nums if 1 <= n <= len(mine)]
        if not ids:
            return {"text": t("delete_usage", lang)}
        return {"text": t("deleted", lang, n=alert_delete(ids))}

    if action == "alarm":
        query, target, direction, in_tl = parse_alarm(arg)
        return set_alarm(platform, chat, owner, query, target, direction, in_tl)

    return {"text": t("unknown", lang)}


def set_alarm(platform: str, chat: dict, owner: str, query: str, target, direction: str | None,
              in_tl: bool = False) -> dict:
    lang = chat["lang"]
    chat_id = chat["chat_id"]
    if not query or not target or target <= 0:
        return {"text": t("alarm_usage", lang)}
    if not _ready():
        return {"text": t("no_data", lang)}
    row = find_skin(query)
    if not row:
        return {"text": t("not_found", lang, q=esc(query))}
    if row.get("no_listing"):
        return {"text": no_listing_text(row, lang)}
    rate = _fx_rate()
    if in_tl:
        if not rate:
            return {"text": t("no_data", lang)}
        target = target / rate
    target = round(float(target), 2)
    if not 0 < target <= MAX_TARGET:             # "0,001" sıfıra yuvarlanır; 400 haneli sayı sonsuz olur
        return {"text": t("alarm_usage", lang)}
    if len(alerts_of(platform, chat_id, owner)) >= MAX_ALERTS_PER_USER:
        return {"text": t("alarm_limit", lang, n=MAX_ALERTS_PER_USER)}
    now = row.get("price")
    if direction not in ("above", "below"):
        direction = "below" if (now and target < now) else "above"
    name = row["market_hash_name"]
    chat_save(chat)
    alert_add(platform, chat_id, owner, name, direction, target, lang)
    shown = rate if lang == "tr" else None
    return {"text": t("alarm_set", lang, name=esc(name), dir=t(direction, lang),
                      target=money(target, shown), now=money(now, shown)), "row": row}


_CMD_RE = re.compile(r"^/([A-Za-zÇĞİÖŞÜçğıöşü_]+)(?:@(\w+))?\s*(.*)$", re.S)


def handle_telegram_update(update: dict) -> None:
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    if not text or not chat.get("id") or sender.get("is_bot"):
        return
    chat_id = str(chat["id"])
    owner = str(sender.get("id") or chat_id)
    private = chat.get("type") == "private"
    m = _CMD_RE.match(text)
    if m:
        cmd, bot_name, arg = m.group(1).lower(), m.group(2), m.group(3)
        me = meta_get("tg_username")
        if bot_name and me and bot_name.lower() != me.lower():
            return                         # başka bir botun komutu
    elif private:
        cmd, arg = "fiyat", text           # komutsuz yazı: skin adı say
    else:
        return
    if not _tg_limiter.allow(owner):
        tg_send(chat_id, t("slow", chat_get("telegram", chat_id, sender.get("language_code"))["lang"]))
        return
    try:
        out = handle_command("telegram", chat_id, owner, cmd, arg, sender.get("language_code"))
    except Exception as error:   # pragma: no cover - beklenmeyen hata kullanıcıya kısa döner
        print(f"Telegram komutu hata verdi: {type(error).__name__}: {error}")
        out = {"text": t("no_data", lang_of(sender.get("language_code")))}
    tg_send(chat_id, out["text"], photo=out.get("photo"))


def verify_telegram(header_value: str | None) -> bool:
    return tg_enabled() and bool(header_value) and hmac.compare_digest(
        header_value.encode("latin-1", "replace"), tg_secret().encode())


# --------------------------------------------------
# DISCORD (etkileşim uç noktası: Discord komutu sunucumuza POST eder)
# --------------------------------------------------

def verify_discord(signature: str | None, timestamp: str | None, body: bytes) -> bool:
    key = _env("DISCORD_PUBLIC_KEY")
    if not (key and signature and timestamp):
        return False
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(signature), timestamp.encode() + body)
    except Exception:
        return False
    try:
        if abs(time.time() - int(timestamp)) > 300:
            return False
    except ValueError:
        return False
    return True


def html_to_md(text: str) -> str:
    """Telegram HTML metnini Discord markdown'una çevirir."""
    text = re.sub(r'<a href="([^"]+)">(.*?)</a>', lambda m: f"[{m.group(2)}]({html.unescape(m.group(1))})", text)
    text = re.sub(r"</?b>", "**", text)
    text = re.sub(r"</?i>", "*", text)
    text = re.sub(r"</?code>", "`", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def _dc_color(row: dict | None) -> int:
    ch = (row or {}).get("change_7d")
    if ch is None:
        return 0xF5B800
    return 0x2ECC71 if ch >= 0 else 0xE74C3C


def discord_commands() -> list[dict]:
    skin = {"type": 3, "name": "skin", "description": "Skin adı (ör. ak redline ft)", "required": True,
            "autocomplete": True, "description_localizations": {"en-US": "Skin name (e.g. ak redline ft)",
                                                               "en-GB": "Skin name (e.g. ak redline ft)"}}

    def cmd(name, tr, en, options=None):
        out = {"name": name, "type": 1, "description": tr,
               "description_localizations": {"en-US": en, "en-GB": en},
               "integration_types": [0], "contexts": [0]}
        if options:
            out["options"] = options
        return out

    return [
        cmd("fiyat", "CS2 skin fiyatı ve değişimi", "CS2 skin price and change", [skin]),
        cmd("alarm", "Fiyat o seviyeye gelince bu kanalda haber ver", "Notify in this channel at a price", [
            skin,
            {"type": 10, "name": "fiyat", "description": "Hedef fiyat (USD)", "required": True, "min_value": 0.01,
             "description_localizations": {"en-US": "Target price (USD)", "en-GB": "Target price (USD)"}},
            {"type": 3, "name": "yon", "description": "Yön (boşsa otomatik)", "required": False,
             "choices": [{"name": "altına düşünce / below", "value": "below"},
                         {"name": "üstüne çıkınca / above", "value": "above"}]},
        ]),
        cmd("alarmlar", "Bu kanaldaki alarmların", "Your alerts in this channel"),
        cmd("sil", "Alarm sil (numara ya da hepsi)", "Delete an alert (number or all)", [
            {"type": 3, "name": "no", "description": "Numara ya da 'hepsi'", "required": True}]),
        cmd("ozet", "Bugünün CS2 piyasa özeti", "Today's CS2 market summary"),
        cmd("gunluk", "Bu kanala her gün piyasa özeti gönder (aç/kapat)", "Daily market summary here (on/off)"),
        cmd("yardim", "SkinPulse botu yardım", "SkinPulse bot help"),
    ]


def setup_discord() -> bool:
    if not dc_commands_enabled():
        return False
    try:
        resp = requests.put(f"{DC_API}/applications/{_env('DISCORD_APP_ID')}/commands",
                            json=discord_commands(), timeout=HTTP_TIMEOUT,
                            headers={"Authorization": "Bot " + _env("DISCORD_BOT_TOKEN")})
        if resp.status_code >= 300:
            print(f"Discord komutları kaydedilemedi: {resp.status_code} {resp.text[:160]}")
            return False
    except Exception as error:
        print(f"Discord komutları kaydedilemedi: {type(error).__name__}")
        return False
    return True


def dc_invite_url() -> str | None:
    app_id = _env("DISCORD_APP_ID")
    if not re.match(r"^\d{5,25}$", app_id):
        return None
    # izinler: Kanalları Gör + Mesaj Gönder + Bağlantı Ekle = 1024 + 2048 + 16384
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot+applications.commands&permissions=19456"


def handle_discord(interaction: dict) -> dict:
    kind = interaction.get("type")
    if kind == 1:                                    # PING
        return {"type": 1}
    data = interaction.get("data") or {}
    options = {o.get("name"): o for o in data.get("options") or []}
    lang = lang_of(interaction.get("locale") or interaction.get("guild_locale"))

    if kind == 4:                                    # otomatik tamamlama
        focused = next((o for o in options.values() if o.get("focused")), None)
        return {"type": 8, "data": {"choices": suggest(str((focused or {}).get("value") or ""))}}

    if kind != 2:
        return {"type": 4, "data": {"content": "?", "flags": 64}}

    name = data.get("name") or ""
    channel_id = str(interaction.get("channel_id") or (interaction.get("channel") or {}).get("id") or "")
    user = (interaction.get("member") or {}).get("user") or interaction.get("user") or {}
    owner = str(user.get("id") or "0")
    if not interaction.get("guild_id") and name in ("alarm", "gunluk"):
        return {"type": 4, "data": {"content": t("dc_only_server", lang), "flags": 64}}

    # Discord'da sohbet dili, komutu yazanın Discord dilidir.
    chat = chat_get("discord", channel_id, lang)
    chat["lang"] = lang
    arg = str((options.get("skin") or options.get("no") or {}).get("value") or "")
    if name == "alarm":
        try:
            target = float((options.get("fiyat") or {}).get("value"))
        except (TypeError, ValueError):
            target = None
        out = set_alarm("discord", chat, owner, arg, target, (options.get("yon") or {}).get("value"))
        return {"type": 4, "data": {"content": html_to_md(out["text"])[:1990], "flags": 64,
                                    "allowed_mentions": {"parse": []}}}
    if _chat_exists("discord", channel_id):
        chat_save(chat)                              # dili güncel tut
    if name == "yardim":
        return {"type": 4, "data": {"content": t("dc_help", lang), "flags": 64}}

    cmd = {"fiyat": "fiyat", "alarmlar": "alarmlar", "sil": "sil", "ozet": "ozet",
           "gunluk": "gunluk", "yardim": "yardim"}.get(name, "?")
    out = handle_command("discord", channel_id, owner, cmd, arg, lang)
    text = html_to_md(out["text"])
    private = name in ("alarmlar", "sil", "yardim", "gunluk")
    row = out.get("row")
    if row and name == "fiyat":
        lines = text.split("\n")
        embed = {"title": row.get("market_hash_name", "")[:250], "url": market_link(row["market_hash_name"]),
                 "description": "\n".join(lines[1:])[:3900], "color": _dc_color(row),
                 "footer": {"text": "SkinPulse · Skinport"}}
        if out.get("photo"):
            embed["thumbnail"] = {"url": out["photo"]}
        return {"type": 4, "data": {"embeds": [embed], "allowed_mentions": {"parse": []}}}
    data_out = {"content": text[:1990], "allowed_mentions": {"parse": []}}
    if private:
        data_out["flags"] = 64
    return {"type": 4, "data": data_out}


def dc_send_channel(channel_id: str, text: str, mention: str | None = None) -> bool:
    if not dc_commands_enabled():
        return False
    content = (f"<@{mention}> " if mention else "") + html_to_md(text)
    try:
        resp = requests.post(f"{DC_API}/channels/{channel_id}/messages", timeout=HTTP_TIMEOUT,
                             headers={"Authorization": "Bot " + _env("DISCORD_BOT_TOKEN")},
                             json={"content": content[:1990],
                                   "allowed_mentions": {"users": [mention] if mention else []}})
    except Exception as error:
        print(f"Discord mesajı gönderilemedi: {type(error).__name__}")
        return False
    if resp.status_code in (403, 404):
        raise SendBlocked(f"discord {resp.status_code}")
    return resp.status_code < 300


def dc_send_webhook(text: str) -> bool:
    url = dc_webhook()
    if not url:
        return False
    try:
        resp = requests.post(url, json={"content": html_to_md(text)[:1990], "username": "SkinPulse",
                                        "allowed_mentions": {"parse": []}}, timeout=HTTP_TIMEOUT)
        return resp.status_code < 300
    except Exception as error:
        print(f"Discord webhook gönderilemedi: {type(error).__name__}")
        return False


# --------------------------------------------------
# GÜNLÜK ÖZET
# --------------------------------------------------

def _short(r: dict) -> str:
    name = r.get("base_name") or r.get("market_hash_name") or "?"
    if r.get("wear_short"):
        name += f" ({r['wear_short']})"
    if r.get("variant") == "stattrak":
        name = "ST " + name
    return name


def daily_summary(lang: str = "tr", today: datetime | None = None) -> str:
    if not _ready():
        return t("no_data", lang)
    from . import vitrin
    now = today or datetime.now(TR_TZ)
    months_tr = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül",
                 "Ekim", "Kasım", "Aralık"]
    date = (f"{now.day} {months_tr[now.month - 1]} {now.year}" if lang == "tr"
            else now.strftime("%b %d, %Y").replace(" 0", " "))
    lines = [t("sum_title", lang, date=date), ""]
    try:
        mood = vitrin.mood()
    except Exception:
        mood = {}
    if mood.get("score") is not None:
        readings = mood.get("readings") or {}

        def rd(p):
            r = readings.get(p) or {}
            return "–" if r.get("score") is None else str(round(r["score"]))
        lines.append(t("sum_mood", lang, score=round(mood["score"]),
                       level=t("level_" + (mood.get("level") or "neutral"), lang), d1=rd("24h"), d30=rd("30d")))
    try:
        # $2 altı, az satılan skinlerin %100'lük sıçramaları özeti doldurmasın
        mv = market_all.movers(limit=3, list_min=2.0)
    except Exception:
        mv = {}
    if mv.get("liquid"):
        lines.append(t("sum_breadth", lang, up=f"{mv['up']:,}".replace(",", "."),
                       down=f"{mv['down']:,}".replace(",", "."), med=pct(mv.get("median_change_7d"))))

    def block(title_key, rows, value_key="change_7d"):
        if not rows:
            return
        lines.append("")
        lines.append(t(title_key, lang))
        for r in rows[:3]:
            extra = pct(r.get(value_key)) if value_key != "volume_30d" else (
                f"{int(r.get('volume_30d') or 0)} " + ("satış/30g" if lang == "tr" else "sales/30d"))
            lines.append(f"• <a href=\"{esc(market_link(r['market_hash_name']))}\">{esc(_short(r))}</a> "
                         f"{usd(r.get('price'))} · {extra}")

    block("sum_up", mv.get("gainers"))
    block("sum_down", mv.get("losers"))
    block("sum_traded", mv.get("most_traded"), "volume_30d")
    if now.weekday() == 0:                       # pazartesi: haftanın skinleri
        try:
            cards = (market_all.weekly() or {}).get("cards") or []
        except Exception:
            cards = []
        block("sum_weekly", cards)
    lines.append("")
    lines.append(t("sum_foot", lang, url=site.site_url() + ("/market.html" if lang == "tr" else "/market.html?lang=en")))
    return "\n".join(lines)


def send_daily(force: bool = False) -> dict:
    """Günlük özeti kanallara ve abonelere gönderir (günde bir kez)."""
    today = datetime.now(TR_TZ).date().isoformat()
    if not force and meta_get("last_daily") == today:
        return {"sent": 0, "skipped": "already"}
    if not _ready():
        return {"sent": 0, "skipped": "no_data"}
    meta_set("last_daily", today)
    mark_dirty()
    texts = {"tr": daily_summary("tr"), "en": None}
    sent = 0

    def text_for(lang):
        if texts.get(lang) is None:
            texts[lang] = daily_summary(lang)
        return texts[lang]

    channel = _env("TELEGRAM_CHANNEL_ID")
    if channel and re.match(r"^(@\w{4,64}|-?\d{5,20})$", channel) and tg_send(channel, text_for("tr")):
        sent += 1
    if dc_send_webhook(text_for("tr")):
        sent += 1
    with get_connection() as conn:
        subs = [dict(r) for r in conn.execute("SELECT * FROM bot_chats WHERE daily = 1")]
    for sub in subs:
        try:
            if sub["platform"] == "telegram":
                ok = tg_send(sub["chat_id"], text_for(sub["lang"]), raise_blocked=True)
            elif sub["platform"] == "discord":
                ok = dc_send_channel(sub["chat_id"], text_for(sub["lang"]))
            else:
                ok = False
        except SendBlocked:
            chat_drop(sub["platform"], sub["chat_id"])
            ok = False
        sent += int(bool(ok))
        time.sleep(0.05)                         # Telegram: saniyede ~30 mesaj sınırı
    return {"sent": sent, "subscribers": len(subs)}


# --------------------------------------------------
# ALARM KONTROLÜ
# --------------------------------------------------

def check_alerts() -> int:
    if not (tg_enabled() or dc_commands_enabled()) or not _ready():
        return 0
    from . import skin_prices
    with get_connection() as conn:
        alerts = [dict(r) for r in conn.execute("SELECT * FROM bot_alerts ORDER BY id")]
    if not alerts or not skin_prices.fresh():      # günler öncesinin fiyatıyla mesaj gitmesin
        return 0
    fired = 0
    rate = None
    dropped = set()
    for a in alerts:
        row = _row(a["market_hash_name"])
        price = (row or {}).get("price")
        if not price:
            continue
        hit = price <= a["target"] if a["direction"] == "below" else price >= a["target"]
        if not hit:
            continue
        if (a["platform"], a["chat_id"]) in dropped or not _alert_exists(a["id"]):
            continue                     # tur sürerken sohbet kapandı ya da alarm silindi
        lang = a.get("lang") or "tr"
        if lang == "tr" and rate is None:
            rate = _fx_rate() or 0
        r = rate if lang == "tr" else None
        text = (t("fired", lang, name=esc(a["market_hash_name"]), now=money(price, r),
                  dir=t(a["direction"] + "_s", lang), target=usd(a["target"]))
                + "\n" + f'<a href="{esc(market_link(a["market_hash_name"]))}">{t("open_site", lang)} →</a>'
                + "\n" + t("fired_tail", lang))
        try:
            if a["platform"] == "telegram":
                ok = tg_send(a["chat_id"], text, raise_blocked=True)
            else:
                ok = dc_send_channel(a["chat_id"], text, mention=a["owner"] if a["owner"].isdigit() else None)
        except SendBlocked:
            chat_drop(a["platform"], a["chat_id"])
            dropped.add((a["platform"], a["chat_id"]))
            continue
        if ok:
            alert_delete([a["id"]])      # hemen: tur yarıda kalırsa aynı mesaj yinelenmesin
            fired += 1
    return fired


# --------------------------------------------------
# ARKA PLAN DÖNGÜSÜ
# --------------------------------------------------

def status() -> dict:
    username = meta_get("tg_username") if tg_enabled() else None
    return {
        "telegram": {"enabled": tg_enabled(), "url": f"https://t.me/{username}" if username else None,
                     "channel": (_env("TELEGRAM_CHANNEL_ID") if tg_enabled() and
                                 re.match(r"^@\w{4,64}$", _env("TELEGRAM_CHANNEL_ID")) else None)},
        "discord": {"enabled": dc_commands_enabled() or bool(dc_webhook()),
                    "commands": dc_commands_enabled(), "invite": dc_invite_url() if dc_commands_enabled() else None,
                    "server": _env("DISCORD_SERVER_INVITE") if re.match(
                        r"^https://(discord\.gg|discord\.com/invite)/[\w-]{2,40}$", _env("DISCORD_SERVER_INVITE")) else None},
        "daily_hour": daily_hour(),
        "backup": backup_enabled(),
    }


def enabled() -> bool:
    return tg_enabled() or dc_commands_enabled() or bool(dc_webhook())


async def bot_loop():
    """Açılışta kurulum + yedekten dönüş; sonra her dakika: yedek, alarm, günlük özet."""
    if not enabled():
        return
    await asyncio.sleep(5)
    for step in (restore_backup, setup_telegram, setup_discord):
        try:
            await asyncio.to_thread(step)
        except Exception as error:
            print(f"Bot kurulum adımı atlandı ({step.__name__}): {type(error).__name__}")
    last_alert = 0.0
    while True:
        try:
            await asyncio.to_thread(save_backup)
            if time.monotonic() - last_alert >= alert_minutes() * 60:
                last_alert = time.monotonic()
                await asyncio.to_thread(check_alerts)
            if datetime.now(TR_TZ).hour >= daily_hour():
                await asyncio.to_thread(send_daily)
            await asyncio.to_thread(save_backup)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Bot döngüsü hatası: {type(error).__name__}: {error}")
        await asyncio.sleep(60)
