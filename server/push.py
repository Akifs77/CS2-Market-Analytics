"""Telefon / masaüstü anlık bildirimleri (Web Push) — uygulama kapalıyken de.

Nasıl çalışır:
  1. Tarayıcı (pwa.js) bildirim izni alınca bir "abonelik" oluşturur ve onu,
     ziyaretçinin aktif fiyat alarmlarıyla birlikte POST /push/sync'e gönderir.
  2. Sunucu birkaç dakikada bir bu alarmları güncel fiyatla karşılaştırır.
     Tetiklenen alarm için telefona/bilgisayara bildirim yollar (sw.js gösterir).
     Gönderilemeyen bildirim abonelikteki "pending" sırasında bekler ve
     aralığı uzayarak yeniden denenir (en çok MAX_TRIES kez, EXPIRE_HOURS saat).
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
        kendisi üretip veritabanında saklar (yayında kalıcı Postgres'te, bkz. push_store.py); anahtar değişirse tarayıcılar
        siteyi açtıklarında kendiliğinden yeniden abone olur.
    CS2_VAPID_SUBJECT   İletişim adresi (mailto:... veya https://...).
                        Boşsa sitenin adresi kullanılır.
    CS2_PUSH_INTERVAL   Alarm kontrol aralığı, saniye (varsayılan 180).
    CS2_PUSH_DISABLED=1 Anlık bildirimleri tamamen kapatır.
"""

from __future__ import annotations

import base64
import hashlib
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
CHECK_BATCH = 200              # alarm kontrolünde bir seferde okunan abonelik
MAX_FIRED_KEEP = 200
MAX_ITEM_ID = 2 ** 63 - 1      # SQLite tam sayı sınırı
DEFAULT_INTERVAL = 180
MAX_SINGLES = 5                # bir turda ayrı ayrı gönderilen; fazlası tek özet bildirimi
MAX_TRIES = 10                 # 1, 2, 4 ... 60 dakika arayla (toplam ~5 saat)
EXPIRE_HOURS = 24              # bundan eski tetiklenme artık haber değildir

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
                fail_count INTEGER NOT NULL DEFAULT 0,
                pending TEXT NOT NULL DEFAULT '[]',
                retry_at REAL NOT NULL DEFAULT 0
            )
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(push_subscriptions)")}
        if "pending" not in columns:       # gönderilmeyi bekleyen bildirimler
            conn.execute("ALTER TABLE push_subscriptions ADD COLUMN pending TEXT NOT NULL DEFAULT '[]'")
        if "retry_at" not in columns:      # bu andan (epoch) önce yeniden denenmez
            conn.execute("ALTER TABLE push_subscriptions ADD COLUMN retry_at REAL NOT NULL DEFAULT 0")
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
                fresh = not (pub and priv)
                if fresh:
                    pub, priv = generate_keypair()
                from . import push_store
                if push_store.enabled():       # yayında disk silinir: anahtar Postgres'te durur
                    pub, priv = push_store.shared_keys((pub, priv))
                    fresh = True
                if fresh:
                    conn.execute("INSERT OR REPLACE INTO push_meta VALUES ('vapid_public', ?)", (pub,))
                    conn.execute("INSERT OR REPLACE INTO push_meta VALUES ('vapid_private', ?)", (priv,))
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
        headers = {
            "Authorization": vapid_header(endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(ttl),
            "Urgency": urgency,
        }
        if message.get("kind") in ("alert", "alerts"):
            # Cevabı kaybolan gönderim yinelenirse telefona ulaşmamış ilk kopyanın yerine geçer.
            headers["Topic"] = b64u(hashlib.sha256(message["tag"].encode()).digest())[:32]
        response = requests.post(endpoint, data=body, timeout=10, allow_redirects=False, headers=headers)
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
        elif status:           # 0 = bizim ağ hatamız: abonelik suçlu değil, silinmesin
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


def _same_settings(a: dict, b: dict) -> bool:
    return a["condition"] == b["condition"] and a["target_price"] == b["target_price"]


def _merge_fired(stored: list[dict], fired: dict, pending: list, paused: set) -> tuple[dict, list, list]:
    """Tarayıcının listesi ile sunucunun tetikledikleri: (fired, pending, bildirilecekler).

    Tarayıcı alarmı sildi, düzenledi ya da duraklattıysa sunucudaki tetiklenme
    düşer; düzenlenen alarm yeni ayarıyla izlenmeye devam eder."""
    by_id = {a["id"]: a for a in stored}
    fired = {k: v for k, v in fired.items()
             if k in by_id and k not in paused and _same_settings(by_id[k], v)}
    unknown = []
    for key, entry in fired.items():
        if by_id[key]["is_active"]:
            by_id[key]["is_active"] = 0          # sunucu zaten tetikledi, bir daha tetiklenmez
            unknown.append(entry)
    # Tarayıcı tetiklendiğini zaten biliyorsa bekleyen bildirimin anlamı kalmadı.
    waiting = {e["alert_id"] for e in unknown}
    return fired, [e for e in pending if e.get("alert_id") in waiting], unknown


def subscribe(endpoint: str, p256dh: str, auth: str, *, mode: str | None = None,
              alerts: list | None = None, lang: str | None = None, old_endpoint: str | None = None) -> dict:
    """Aboneliği kaydeder/günceller. Sunucunun tetiklediği (tarayıcının henüz
    bilmediği) alarmları döner. alerts=None: mevcut alarm listesi korunur;
    mode / lang boşsa kayıtlı olan (yeni abonelikte browser / tr) kalır."""
    if not valid_endpoint(endpoint):
        raise ValueError("endpoint")
    encrypt(b"x", p256dh, auth)          # anahtarlar geçerli mi? (değilse ValueError)
    # Uydurma ad denetimi piyasa tablosunu okur; yazma kilidi alınmadan önce yapılır.
    clean = None if alerts is None else _clean_alerts(alerts)
    paused = {str(a.get("id"))[:40] for a in alerts or [] if a.get("paused")}
    stamp = now_iso()

    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")      # aynı anda alarm tetikleyen iş bu listeyi ezmesin
        row = _row(conn, endpoint)
        if row is None and old_endpoint and old_endpoint != endpoint:
            row = _row(conn, old_endpoint)       # tarayıcı aboneliği yeniledi
            if row is not None:
                conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (old_endpoint,))
                row["endpoint"] = endpoint
                row["created_at"] = stamp
                conn.execute(
                    "INSERT INTO push_subscriptions (endpoint, p256dh, auth, mode, alerts, fired, lang,"
                    " created_at, updated_at, pending) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (endpoint, p256dh, auth, row["mode"], row["alerts"], row["fired"], row["lang"],
                     stamp, stamp, row["pending"]))
        if row is None:
            total = conn.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0]
            if total >= MAX_SUBSCRIPTIONS:
                # En eski, uzun süredir güncellenmeyen abonelik yer açar.
                conn.execute("DELETE FROM push_subscriptions WHERE endpoint IN (SELECT endpoint FROM "
                             "push_subscriptions ORDER BY updated_at LIMIT 1)")
            conn.execute(
                "INSERT INTO push_subscriptions (endpoint, p256dh, auth, mode, alerts, fired, lang,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, '[]', '{}', ?, ?, ?)",
                (endpoint, p256dh, auth, mode or "browser", lang or "tr", stamp, stamp))
            row = _row(conn, endpoint)

        mode = "server" if (mode or row["mode"]) == "server" else "browser"
        lang = "en" if (lang or row["lang"]) == "en" else "tr"
        fired = _loads(row["fired"], {})
        pending = _loads(row["pending"], [])
        if clean is None:
            stored = _loads(row["alerts"], [])
            unknown = list(fired.values())
        else:
            stored = clean
            fired, pending, unknown = _merge_fired(stored, fired, pending, paused)

        conn.execute(
            "UPDATE push_subscriptions SET p256dh = ?, auth = ?, mode = ?, alerts = ?, fired = ?,"
            " pending = ?, lang = ?, updated_at = ? WHERE endpoint = ?",
            (p256dh, auth, mode, json.dumps(stored), json.dumps(fired), json.dumps(pending), lang,
             stamp, endpoint))

    return {"fired": unknown, "active": sum(1 for a in stored if a["is_active"]),
            "mode": mode}


def unsubscribe(endpoint: str) -> bool:
    from . import push_store
    push_store.forget(endpoint)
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
        "lang": lang,
        "alert": {k: v for k, v in entry.items() if k != "tries"},
    }


def summary_message(entries: list[dict], lang: str = "tr") -> dict:
    """Bir turda çok alarm tetiklendiyse kalanların tek bildirimi."""
    names = ", ".join(str(e.get("item_name") or "Skin") for e in entries[:3])
    more = len(entries) - 3
    if lang == "en":
        title = f"{len(entries)} more price alerts triggered"
        body = names + (f" and {more} more." if more > 0 else ".")
    else:
        title = f"{len(entries)} fiyat alarmı daha tetiklendi"
        body = names + (f" ve {more} skin daha." if more > 0 else ".")
    return {"title": title, "body": body, "tag": f"cs2-alerts-{entries[0].get('alert_id')}",
            "url": "/market.html#alerts", "kind": "alerts", "lang": lang}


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


def _entry(alert: dict, name: str, price: float, stamp: str) -> dict:
    return {
        "alert_id": alert["id"], "item_id": alert.get("item_id"),
        "market_hash_name": alert.get("market_hash_name"), "item_name": name,
        "condition": alert["condition"], "target_price": alert["target_price"],
        "triggered_price": round(float(price), 2), "triggered_at": stamp,
    }


def check_browser_alerts(price_of=None) -> int:
    """Tarayıcı alarmlarını (herkese açık mod) güncel fiyatla karşılaştırır,
    tetiklenenleri sıraya koyar ve bekleyen bildirimleri gönderir.
    Gönderilen bildirim sayısını döner."""
    if not enabled():
        return 0
    if price_of is None:
        from .pricing import item_price_info

        def price_of(item_id):
            price, fresh = item_price_info(item_id)
            return price if fresh else None          # eski fiyat alarm tetiklemez

    with get_connection() as conn:
        endpoints = [r["endpoint"] for r in conn.execute(
            "SELECT endpoint FROM push_subscriptions WHERE mode = 'browser' AND alerts LIKE '%\"is_active\": 1%'")]
    for start in range(0, len(endpoints), CHECK_BATCH):      # hepsi aynı anda belleğe alınmaz
        part = endpoints[start:start + CHECK_BATCH]
        with get_connection() as conn:
            subs = [dict(r) for r in conn.execute(
                f"SELECT * FROM push_subscriptions WHERE endpoint IN ({','.join('?' * len(part))})", part)]
        _fire_browser_alerts(subs, price_of)
    return deliver_pending()


def _fire_browser_alerts(subs: list[dict], price_of) -> None:
    from . import skin_prices
    from .alert_store import is_hit

    active = [a for s in subs for a in _loads(s["alerts"], []) if a.get("is_active")]
    names = _item_names({a["item_id"] for a in active if a.get("item_id")})
    # Takip edilmeyen skinler: Skinport tablosu (bayatsa hiçbiri tetiklenmez).
    skins = skin_prices.rows({a.get("market_hash_name") for a in active})
    if skins and not skin_prices.fresh():
        skins = {}
    prices = {}

    def price(alert):
        if alert.get("market_hash_name"):
            return skin_prices.price(skins.get(alert["market_hash_name"]))
        item_id = alert.get("item_id")
        if item_id not in names:
            return None
        if item_id not in prices:
            try:
                prices[item_id] = price_of(item_id)
            except Exception:
                prices[item_id] = None
        return prices[item_id]

    def hits(alerts):
        return [a for a in alerts if a.get("is_active")
                and is_hit(a["condition"], a["target_price"], price(a))]

    stamp = now_iso()
    for sub in subs:
        if not hits(_loads(sub["alerts"], [])):
            continue
        with get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Yeniden oku: fiyatlara bakılırken tarayıcı alarmı silmiş,
            # duraklatmış ya da değiştirmiş olabilir.
            row = _row(conn, sub["endpoint"])
            if row is None:
                continue
            alerts = _loads(row["alerts"], [])
            fired, pending = _loads(row["fired"], {}), _loads(row["pending"], [])
            for alert in hits(alerts):
                alert["is_active"] = 0
                name = alert.get("market_hash_name") or names[alert["item_id"]]
                entry = _entry(alert, name, price(alert), stamp)
                fired[alert["id"]] = entry
                pending.append(entry)
            if len(fired) > MAX_FIRED_KEEP:
                fired = dict(list(fired.items())[-MAX_FIRED_KEEP:])
            conn.execute("UPDATE push_subscriptions SET alerts = ?, fired = ?, pending = ? WHERE endpoint = ?",
                         (json.dumps(alerts), json.dumps(fired), json.dumps(pending), sub["endpoint"]))


# --------------------------------------------------
# GÖNDERİM SIRASI
# --------------------------------------------------

# İki iş aynı bekleyen bildirimi aynı anda göndermesin.
_deliver_lock = threading.Lock()


def queue_server_alerts(conn, entries: list[dict]) -> bool:
    """Yerel mod: alarmı tetikleyen işlemin içinde, tüm 'server' abonelerinin sırasına ekler."""
    if not enabled():
        return False
    subs = conn.execute("SELECT endpoint, pending FROM push_subscriptions WHERE mode = 'server'").fetchall()
    for sub in subs:
        conn.execute("UPDATE push_subscriptions SET pending = ? WHERE endpoint = ?",
                     (json.dumps(_loads(sub["pending"], []) + entries), sub["endpoint"]))
    return bool(subs)


def deliver_in_background() -> None:
    """Fiyat güncellemesini bekletmesin diye ayrı iş parçacığında."""
    threading.Thread(target=deliver_pending, daemon=True).start()


def deliver_pending() -> int:
    """Sırası gelen bildirimleri gönderir; gönderilen sayısını döner."""
    if not enabled():
        return 0
    with _deliver_lock:
        with get_connection() as conn:
            endpoints = [r["endpoint"] for r in conn.execute(
                "SELECT endpoint FROM push_subscriptions WHERE pending != '[]' AND retry_at <= ?",
                (time.time(),))]
        return sum(_deliver(endpoint) for endpoint in endpoints)


def _expired(entry: dict) -> bool:
    try:
        moment = datetime.fromisoformat(entry["triggered_at"])
        age = (datetime.now(timezone.utc) - moment).total_seconds()
    except (KeyError, TypeError, ValueError):
        return True
    return age > EXPIRE_HOURS * 3600 or entry.get("tries", 0) >= MAX_TRIES


def _start_try(endpoint: str, singles: int) -> tuple[dict | None, list[dict]]:
    """Sıradaki bildirimi alır ve denemeyi göndermeden ÖNCE sayar: sunucu
    gönderirken kapanırsa sonsuza dek yinelenmez."""
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        sub = _row(conn, endpoint)
        if sub is None:
            return None, []
        queue = [e for e in _loads(sub["pending"], []) if not _expired(e)]
        if sub["mode"] == "server":
            from .alert_store import existing_ids      # bu arada silinen alarm bildirilmez
            alive = existing_ids(conn, [e["alert_id"] for e in queue])
            queue = [e for e in queue if e["alert_id"] in alive]
        # Son hakta tek kalan varsa özet yerine kendisi gider.
        batch = queue[:1] if singles < MAX_SINGLES or len(queue) == 1 else queue[:]
        tries = 0
        for entry in batch:
            entry["tries"] = entry.get("tries", 0) + 1
            tries = max(tries, entry["tries"])
        wait = min(60 * 2 ** (tries - 1), 3600) if batch else 0
        conn.execute("UPDATE push_subscriptions SET pending = ?, retry_at = ? WHERE endpoint = ?",
                     (json.dumps(queue), time.time() + wait if batch else 0, endpoint))
    return sub, batch


def _finish_try(endpoint: str, batch: list[dict]) -> None:
    done = {e["alert_id"] for e in batch}
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        sub = _row(conn, endpoint)
        if sub is None:
            return
        fired = _loads(sub["fired"], {})
        for alert_id in done:
            if alert_id in fired:
                fired[alert_id]["sent"] = 1      # sayfa aynı bildirimi yeniden göstermesin
        queue = [e for e in _loads(sub["pending"], []) if e["alert_id"] not in done]
        conn.execute("UPDATE push_subscriptions SET pending = ?, fired = ?, retry_at = 0 WHERE endpoint = ?",
                     (json.dumps(queue), json.dumps(fired), endpoint))


def _deliver(endpoint: str) -> int:
    sent = 0
    while sent <= MAX_SINGLES:                   # en çok 5 tekil + 1 özet
        sub, batch = _start_try(endpoint, sent)
        if not batch:
            break
        message = (alert_message(batch[0], sub["lang"]) if len(batch) == 1
                   else summary_message(batch, sub["lang"]))
        if not 200 <= send(sub, message) < 300:
            break                                # kalanlar da sırada, retry_at gelince yeniden
        _finish_try(endpoint, batch)
        sent += 1
    return sent


async def automatic_push_watcher():
    """Arka plan görevi: tarayıcı alarmlarını düzenli kontrol eder."""
    import asyncio

    from . import push_store

    await asyncio.to_thread(push_store.sync)     # sunucu yeniden başladıysa abonelikleri geri al
    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.to_thread(push_store.sync)
            sent = await asyncio.to_thread(check_browser_alerts)
            await asyncio.to_thread(push_store.sync)
            if sent:
                print(f"Web Push: {sent} alarm bildirimi gönderildi.")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Web Push alarm kontrolü hatası: {error}")
        await asyncio.sleep(interval())
