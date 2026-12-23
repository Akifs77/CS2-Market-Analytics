"""Telefon / masaüstü anlık bildirimleri (Web Push) — uygulama kapalıyken de.

Nasıl çalışır:
  1. Tarayıcı (pwa.js) bildirim izni alınca bir "abonelik" oluşturur ve onu,
     ziyaretçinin aktif fiyat alarmlarıyla birlikte POST /push/sync'e gönderir.
  2. Sunucu birkaç dakikada bir bu alarmları güncel fiyatla karşılaştırır.
     Tetiklenen alarm için telefona/bilgisayara bildirim yollar (sw.js gösterir).
  3. Ziyaretçi siteyi tekrar açınca /push/sync cevabındaki "fired" listesi
     tarayıcıdaki alarmı da kapatır ve bildirim geçmişine ekler.

Yerelde (herkese açık mod kapalıyken) alarmlar market.db'de durur; o zaman
abonelik "server" modunda kaydolur ve pricing.py bir alarm tetiklediğinde
tüm yerel abonelere bildirim gider.

Ek kütüphane gerekmez: şifreleme (RFC 8291, aes128gcm) ve VAPID imzası
(RFC 8292) `cryptography` ile burada yapılır, gönderim `requests` ile.

Ortam değişkenleri (hepsi isteğe bağlı):
    CS2_VAPID_PUBLIC_KEY / CS2_VAPID_PRIVATE_KEY
        Sabit anahtar çifti (tools/make_vapid.py üretir). Ayarlanmazsa sunucu
        kendisi üretip veritabanında saklar; anahtar değişirse tarayıcılar
        siteyi açtıklarında kendiliğinden yeniden abone olur.
    CS2_VAPID_SUBJECT   İletişim adresi (mailto:... veya https://...).
                        Boşsa sitenin adresi kullanılır.
    CS2_PUSH_INTERVAL   Alarm kontrol aralığı, saniye (varsayılan 180).
    CS2_PUSH_DISABLED=1 Anlık bildirimleri tamamen kapatır.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import struct
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from .db import get_connection

MAX_SUBSCRIPTIONS = 5000
MAX_ALERTS = 200
MAX_FIRED_KEEP = 200
MAX_ITEM_ID = 2 ** 63 - 1      # SQLite tam sayı sınırı
DEFAULT_INTERVAL = 180

# Sadece bilinen tarayıcı bildirim servislerine istek atılır (SSRF koruması).
PUSH_HOST_SUFFIXES = (
    "fcm.googleapis.com",            # Chrome, Edge (Android), Opera, Samsung
    "android.googleapis.com",
    "push.services.mozilla.com",     # Firefox
    "notify.windows.com",            # Edge (Windows)
    "push.apple.com",                # Safari / iPhone (ana ekrana eklenmiş)
)


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _has_crypto() -> bool:
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:          # pip install -r requirements.txt
        return False


def enabled() -> bool:
    return not _flag("CS2_PUSH_DISABLED") and _has_crypto()


def interval() -> int:
    try:
        return max(30, int(os.environ.get("CS2_PUSH_INTERVAL", DEFAULT_INTERVAL)))
    except ValueError:
        return DEFAULT_INTERVAL


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    text = (text or "").strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# --------------------------------------------------
# TABLOLAR
# --------------------------------------------------


def init_tables() -> None:
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                endpoint TEXT PRIMARY KEY,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'browser',
                alerts TEXT NOT NULL DEFAULT '[]',
                fired TEXT NOT NULL DEFAULT '{}',
                lang TEXT NOT NULL DEFAULT 'tr',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_sent_at TEXT,
                fail_count INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS push_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)


# --------------------------------------------------
# VAPID ANAHTARLARI
# --------------------------------------------------

_keys_lock = threading.Lock()
_keys_cache: dict = {}


def generate_keypair() -> tuple[str, str]:
    """(public, private) — ikisi de base64url. public 65 bayt, private 32 bayt."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64u(public), b64u(private)


def _load_private(private_b64: str):
    from cryptography.hazmat.primitives.asymmetric import ec

    value = int.from_bytes(b64u_decode(private_b64), "big")
    return ec.derive_private_key(value, ec.SECP256R1())


def vapid_keys() -> dict:
    """{'public': ..., 'private': ..., 'source': 'env'|'db'}"""
    with _keys_lock:
        if _keys_cache:
            return dict(_keys_cache)
        pub = os.environ.get("CS2_VAPID_PUBLIC_KEY", "").strip()
        priv = os.environ.get("CS2_VAPID_PRIVATE_KEY", "").strip()
        source = "env"
        if not (pub and priv):
            source = "db"
            with get_connection() as conn:
                rows = dict(conn.execute(
                    "SELECT key, value FROM push_meta WHERE key IN ('vapid_public', 'vapid_private')"
                ).fetchall())
                pub, priv = rows.get("vapid_public", ""), rows.get("vapid_private", "")
                if not (pub and priv):
                    pub, priv = generate_keypair()
                    conn.execute("INSERT OR REPLACE INTO push_meta VALUES ('vapid_public', ?)", (pub,))
                    conn.execute("INSERT OR REPLACE INTO push_meta VALUES ('vapid_private', ?)", (priv,))
                    print("Web Push: yeni VAPID anahtarı üretildi (veritabanında).")
        _keys_cache.update(public=pub, private=priv, source=source)
        return dict(_keys_cache)


def reset_key_cache() -> None:
    with _keys_lock:
        _keys_cache.clear()


def vapid_subject() -> str:
    subject = os.environ.get("CS2_VAPID_SUBJECT", "").strip()
    if subject.startswith(("mailto:", "https://")):
        return subject
    from . import site
    return site.site_url()


def vapid_header(endpoint: str, keys: dict | None = None, ttl_hours: int = 12) -> str:
    """Authorization başlığı: 'vapid t=<JWT>, k=<public>' (RFC 8292)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    keys = keys or vapid_keys()
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "exp": int(time.time()) + ttl_hours * 3600,
        "sub": vapid_subject(),
    }
    header = {"typ": "JWT", "alg": "ES256"}
    signing_input = (b64u(json.dumps(header, separators=(",", ":")).encode()) + "." +
                     b64u(json.dumps(claims, separators=(",", ":")).encode()))
    der = _load_private(keys["private"]).sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"vapid t={signing_input}.{b64u(signature)}, k={keys['public']}"


# --------------------------------------------------
# ŞİFRELEME (RFC 8291, aes128gcm)
# --------------------------------------------------


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    import hashlib
    import hmac

    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            server_private=None) -> bytes:
    """Bildirim içeriğini tarayıcının açık anahtarıyla şifreler (tek kayıt)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    ua_public = b64u_decode(p256dh)
    auth_secret = b64u_decode(auth)
    if len(ua_public) != 65 or len(auth_secret) < 16:
        raise ValueError("bad subscription keys")

    server_private = server_private or ec.generate_private_key(ec.SECP256R1())
    as_public = server_private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = server_private.exchange(ec.ECDH(), ua_key)

    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)

    record_size = 4096
    if len(payload) + 1 + 16 > record_size:
        raise ValueError("payload too large")
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", record_size, len(as_public)) + as_public + body


# --------------------------------------------------
# GÖNDERME
# --------------------------------------------------


def valid_endpoint(endpoint: str) -> bool:
    # Ters bölü, boşluk ve ASCII dışı karakter yok: "https://kotu.com\\.fcm.googleapis.com"
    # adresini urlsplit izinli, requests ise "kotu.com" olarak okur.
    if not endpoint or len(endpoint) > 1000 or not re.fullmatch(r"[!-\[\]-~]+", endpoint):
        return False
    try:
        parts = urlsplit(endpoint)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or port not in (None, 443) or "@" in parts.netloc:
        return False
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        return False
    return any(host == s or host.endswith("." + s) for s in PUSH_HOST_SUFFIXES)


def send(sub: dict, message: dict, ttl: int = 6 * 3600, urgency: str = "high") -> int:
    """Tek aboneliğe bildirim gönderir. HTTP durum kodunu döner (hata: 0)."""
    import requests

    endpoint = sub["endpoint"]
    if not valid_endpoint(endpoint):
        return 0
    try:
        body = encrypt(json.dumps(message, ensure_ascii=False).encode("utf-8"),
                       sub["p256dh"], sub["auth"])
        response = requests.post(endpoint, data=body, timeout=10, allow_redirects=False, headers={
            "Authorization": vapid_header(endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(ttl),
            "Urgency": urgency,
        })
        status = response.status_code
    except Exception as error:   # ağ hatası: sonra tekrar denenir
        # adres gizli sayılır (bilen bildirim gönderebilir): günlüğe yazılmaz
        print(f"Web Push gönderilemedi: {type(error).__name__}")
        status = 0
    _after_send(endpoint, status)
    return status


def _after_send(endpoint: str, status: int) -> None:
    with get_connection() as conn:
        if status in (404, 410):
            # Tarayıcı aboneliği bitirmiş (uygulama silinmiş / izin kapatılmış).
            conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))
        elif 200 <= status < 300:
            conn.execute("UPDATE push_subscriptions SET last_sent_at = ?, fail_count = 0 "
                         "WHERE endpoint = ?", (now_iso(), endpoint))
        else:
            conn.execute("UPDATE push_subscriptions SET fail_count = fail_count + 1 "
                         "WHERE endpoint = ?", (endpoint,))
            conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ? AND fail_count >= 20",
                         (endpoint,))


# --------------------------------------------------
# ABONELİKLER
# --------------------------------------------------


def _row(conn, endpoint: str) -> dict | None:
    row = conn.execute("SELECT * FROM push_subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
    return dict(row) if row else None


def _loads(text, default):
    try:
        value = json.loads(text or "")
        return value if isinstance(value, type(default)) else default
    except ValueError:
        return default


def _clean_alerts(alerts) -> list[dict]:
    from . import skin_prices

    out = []
    for alert in (alerts or [])[:MAX_ALERTS]:
        try:
            name = None if alert.get("item_id") else str(alert.get("market_hash_name") or "")[:skin_prices.MAX_NAME]
            skin = {"market_hash_name": name} if name else {"item_id": int(alert["item_id"])}
            out.append({
                "id": str(alert["id"])[:40],
                **skin,
                "condition": "below" if alert["condition"] == "below" else "above",
                "target_price": float(alert["target_price"]),
                "is_active": 1 if alert.get("is_active", 1) else 0,
            })
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    names = {a["market_hash_name"] for a in out if "market_hash_name" in a}
    if names and skin_prices.ready():
        known = skin_prices.rows(names)          # uydurma adlar saklanmaz
        out = [a for a in out if "market_hash_name" not in a or a["market_hash_name"] in known]
    return [a for a in out if ("market_hash_name" in a or 0 < a["item_id"] <= MAX_ITEM_ID)
            and a["target_price"] > 0 and math.isfinite(a["target_price"])]


def subscribe(endpoint: str, p256dh: str, auth: str, *, mode: str = "browser",
              alerts: list | None = None, lang: str = "tr", old_endpoint: str | None = None) -> dict:
    """Aboneliği kaydeder/günceller. Sunucunun tetiklediği (tarayıcının henüz
    bilmediği) alarmları döner. alerts=None: mevcut alarm listesi korunur."""
    if not valid_endpoint(endpoint):
        raise ValueError("endpoint")
    encrypt(b"x", p256dh, auth)          # anahtarlar geçerli mi? (değilse ValueError)
    lang = "en" if lang == "en" else "tr"
    mode = "server" if mode == "server" else "browser"
    stamp = now_iso()

    with get_connection() as conn:
        row = _row(conn, endpoint)
        if row is None and old_endpoint and old_endpoint != endpoint:
            row = _row(conn, old_endpoint)       # tarayıcı aboneliği yeniledi
            if row is not None:
                conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (old_endpoint,))
                row["endpoint"] = endpoint
                row["created_at"] = stamp
                conn.execute(
                    "INSERT INTO push_subscriptions (endpoint, p256dh, auth, mode, alerts, fired, lang,"
                    " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (endpoint, p256dh, auth, row["mode"], row["alerts"], row["fired"], row["lang"],
                     stamp, stamp))
        if row is None:
            total = conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0]
            if total >= MAX_SUBSCRIPTIONS:
                # En eski, uzun süredir güncellenmeyen abonelik yer açar.
                conn.execute("DELETE FROM push_subscriptions WHERE endpoint IN (SELECT endpoint FROM "
                             "push_subscriptions ORDER BY updated_at LIMIT 1)")
            conn.execute(
                "INSERT INTO push_subscriptions (endpoint, p256dh, auth, mode, alerts, fired, lang,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, '[]', '{}', ?, ?, ?)",
                (endpoint, p256dh, auth, mode, lang, stamp, stamp))
            row = _row(conn, endpoint)

        fired = _loads(row["fired"], {})
        if alerts is None:
            stored = _loads(row["alerts"], [])
        else:
            stored = _clean_alerts(alerts)
            for alert in stored:
                if alert["id"] in fired:
                    alert["is_active"] = 0       # sunucu zaten bildirdi
            # Tarayıcı artık bilmediği (silinmiş) alarmların kaydını tutma.
            known = {a["id"] for a in stored}
            fired = {k: v for k, v in fired.items() if k in known}

        conn.execute(
            "UPDATE push_subscriptions SET p256dh = ?, auth = ?, mode = ?, alerts = ?, fired = ?,"
            " lang = ?, updated_at = ? WHERE endpoint = ?",
            (p256dh, auth, mode, json.dumps(stored), json.dumps(fired), lang, stamp, endpoint))

    return {"fired": list(fired.values()), "active": sum(1 for a in stored if a["is_active"]),
            "mode": mode}


def unsubscribe(endpoint: str) -> bool:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))
        return cur.rowcount > 0


def get_subscription(endpoint: str) -> dict | None:
    with get_connection() as conn:
        return _row(conn, endpoint)


def stats() -> dict:
    with get_connection() as conn:
        rows = conn.execute("SELECT mode, COUNT(*) AS n FROM push_subscriptions GROUP BY mode").fetchall()
    return {row["mode"]: row["n"] for row in rows}


# --------------------------------------------------
# MESAJLAR
# --------------------------------------------------


def _money(value) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "-"


def alert_message(entry: dict, lang: str = "tr") -> dict:
    name = entry.get("item_name") or ("Skin" if lang == "en" else "Skin")
    target, now = _money(entry.get("target_price")), _money(entry.get("triggered_price"))
    below = entry.get("condition") == "below"
    if lang == "en":
        title = f"Price alert: {name}"
        body = (f"Dropped below your target. Target {target}, now {now}." if below
                else f"Rose above your target. Target {target}, now {now}.")
    else:
        title = f"Fiyat alarmı: {name}"
        body = (f"Fiyat hedefin altına düştü. Hedef {target}, şu an {now}." if below
                else f"Fiyat hedefin üstüne çıktı. Hedef {target}, şu an {now}.")
    item_id = int(entry.get("item_id") or 0)
    skin = entry.get("market_hash_name")
    return {
        "title": title,
        "body": body,
        "tag": f"cs2-alert-{entry.get('alert_id') or entry.get('id')}",
        "url": (f"/item.html?id={item_id}" if item_id else
                f"/market.html#skin={quote(skin, safe='')}" if skin else "/market.html#alerts"),
        "kind": "alert",
        "alert": entry,
    }


def test_message(lang: str = "tr") -> dict:
    if lang == "en":
        return {"title": "SkinPulse", "body": "Notifications work. You'll get price alerts here even "
                "when the app is closed.", "tag": "cs2-test", "url": "/market.html", "kind": "test"}
    return {"title": "SkinPulse", "body": "Bildirimler çalışıyor. Uygulama kapalıyken de fiyat "
            "alarmları buraya gelecek.", "tag": "cs2-test", "url": "/market.html", "kind": "test"}


# --------------------------------------------------
# ALARM KONTROLÜ
# --------------------------------------------------


def _item_names(ids) -> dict:
    if not ids:
        return {}
    # Tek ziyaretçinin bozuk ya da çok sayıda numarası herkesin alarm kontrolünü durdurmasın.
    ids = [i for i in ids if isinstance(i, int) and 0 < i <= MAX_ITEM_ID]
    names = {}
    with get_connection() as conn:
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            marks = ",".join("?" * len(part))
            for row in conn.execute(f"SELECT id, name FROM items WHERE id IN ({marks})", part):
                names[row["id"]] = row["name"]
    return names


def check_browser_alerts(price_of=None) -> int:
    """Tarayıcı alarmlarını (herkese açık mod) güncel fiyatla karşılaştırır,
    tetiklenenleri bildirir. Gönderilen bildirim sayısını döner."""
    if not enabled():
        return 0
    if price_of is None:
        from .pricing import current_item_price as price_of

    with get_connection() as conn:
        subs = [dict(r) for r in conn.execute(
            "SELECT * FROM push_subscriptions WHERE mode = 'browser' AND alerts LIKE '%\"is_active\": 1%'"
        ).fetchall()]
    if not subs:
        return 0

    from . import skin_prices

    active = [a for s in subs for a in _loads(s["alerts"], []) if a.get("is_active")]
    names = _item_names({a["item_id"] for a in active if a.get("item_id")})
    # Takip edilmeyen skinler: Skinport tablosu (bayatsa hiçbiri tetiklenmez).
    skins = skin_prices.rows({a.get("market_hash_name") for a in active})
    if skins and not skin_prices.fresh():
        skins = {}
    prices = {}
    sent = 0
    stamp = now_iso()

    for sub in subs:
        alerts = _loads(sub["alerts"], [])
        fired = _loads(sub["fired"], {})
        new = []
        for alert in alerts:
            if not alert.get("is_active"):
                continue
            item_id, skin = alert.get("item_id"), alert.get("market_hash_name")
            if skin:
                price = skin_prices.price(skins.get(skin))
            elif item_id not in names:
                continue
            else:
                if item_id not in prices:
                    try:
                        prices[item_id] = price_of(item_id)
                    except Exception:
                        prices[item_id] = None
                price = prices[item_id]
            if not price:
                continue
            hit = ((alert["condition"] == "below" and price <= alert["target_price"]) or
                   (alert["condition"] == "above" and price >= alert["target_price"]))
            if not hit:
                continue
            alert["is_active"] = 0
            entry = {
                "alert_id": alert["id"], "item_id": item_id, "market_hash_name": skin,
                "item_name": skin or names[item_id], "condition": alert["condition"],
                "target_price": alert["target_price"], "triggered_price": round(float(price), 2),
                "triggered_at": stamp,
            }
            fired[alert["id"]] = entry
            new.append(entry)
        if not new:
            continue
        if len(fired) > MAX_FIRED_KEEP:
            fired = dict(list(fired.items())[-MAX_FIRED_KEEP:])
        with get_connection() as conn:
            conn.execute("UPDATE push_subscriptions SET alerts = ?, fired = ? WHERE endpoint = ?",
                         (json.dumps(alerts), json.dumps(fired), sub["endpoint"]))
        for entry in new[:5]:            # bir turda en fazla 5 bildirim
            if 200 <= send(sub, alert_message(entry, sub["lang"])) < 300:
                sent += 1
    return sent


def notify_server_alerts(entries: list[dict]) -> int:
    """Yerel mod: market.db'deki alarm tetiklenince tüm 'server' abonelerine."""
    if not enabled() or not entries:
        return 0
    with get_connection() as conn:
        subs = [dict(r) for r in conn.execute(
            "SELECT * FROM push_subscriptions WHERE mode = 'server'").fetchall()]
    sent = 0
    for sub in subs:
        for entry in entries[:5]:
            if 200 <= send(sub, alert_message(entry, sub["lang"])) < 300:
                sent += 1
    return sent


def notify_server_alerts_async(entries: list[dict]) -> None:
    """pricing.py'den çağrılır; fiyat güncellemesini bekletmesin diye ayrı iş parçacığında."""
    if not entries or not enabled():
        return
    try:
        with get_connection() as conn:
            has = conn.execute("SELECT 1 FROM push_subscriptions WHERE mode = 'server' LIMIT 1").fetchone()
    except Exception:
        return
    if has:
        threading.Thread(target=notify_server_alerts, args=(entries,), daemon=True).start()


async def automatic_push_watcher():
    """Arka plan görevi: tarayıcı alarmlarını düzenli kontrol eder."""
    import asyncio

    await asyncio.sleep(60)
    while True:
        try:
            sent = await asyncio.to_thread(check_browser_alerts)
            if sent:
                print(f"Web Push: {sent} alarm bildirimi gönderildi.")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Web Push alarm kontrolü hatası: {error}")
        await asyncio.sleep(interval())
