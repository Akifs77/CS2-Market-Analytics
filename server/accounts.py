"""Kullanıcı hesapları ve cihazlar arası senkron.

Ziyaretçi bir kullanıcı adı + şifreyle hesap açar. Favoriler, alarmlar,
hedef fiyat/notlar, kayıtlı filtreler, envanter ve ayarlar (tarayıcıdaki
cs2* kayıtları) hesaba yüklenir; başka cihazda giriş yapınca geri gelir.

Depolama:
    DATABASE_URL (postgres://...)  varsa: kalıcı Postgres (Neon, Supabase...).
        Render'ın ücretsiz diski her yayında sıfırlandığı için yayında
        bu kullanılmalı.
    yoksa: SQLite dosyası CS2_ACCOUNTS_DB (varsayılan: proje kökünde
        accounts.db). Yerel kullanım ve testler için.

Güvenlik:
    - Şifre ve kurtarma kodu scrypt ile özetlenir (düz metin saklanmaz).
    - Oturum anahtarı rastgele 32 bayt; veritabanında yalnızca SHA-256 özeti
      durur. İstemci "Authorization: Bearer <anahtar>" gönderir (çerez yok,
      CSRF riski yok).
    - Kayıt/giriş/kurtarma IP başına hız sınırlı (server/deploy.py).
    - E-posta istenmez. Şifre unutulursa kayıtta verilen kurtarma koduyla
      yeni şifre belirlenir.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import config

# --------------------------------------------------
# AYARLAR
# --------------------------------------------------

DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()
ACCOUNTS_DB = Path(os.environ.get("CS2_ACCOUNTS_DB", config.BASE_DIR / "accounts.db"))

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,24}$")
PASSWORD_MIN = 8
PASSWORD_MAX = 128

# Senkron verisi en fazla bu kadar bayt olabilir (JSON metni).
MAX_DATA_BYTES = int(os.environ.get("CS2_SYNC_MAX_BYTES", 512 * 1024))
MAX_KEYS = 80
MAX_SESSIONS_PER_USER = 20
# Bu kadar gün hiç kullanılmayan oturum geçersiz olur.
SESSION_IDLE_DAYS = int(os.environ.get("CS2_SESSION_DAYS", 90))

# Senkronlanabilecek tarayıcı kayıtları: yalnızca cs2 ile başlayanlar,
# yönetici anahtarı / önbellek / cihaza özel olanlar hariç.
SYNC_KEY_RE = re.compile(r"^cs2[A-Za-z0-9_]{1,60}$")
NEVER_SYNC = {
    "cs2AdminToken", "cs2StoreMode", "cs2i18n", "cs2VisitBase",
    "cs2PubAlertCheck", "cs2LastNotificationId", "cs2ToastBox",
    "cs2Account", "cs2SyncMeta", "cs2SyncState", "cs2LastVisit",
    # Bildirim aboneliği cihaza özeldir: başka cihaza taşınırsa o cihaz abone
    # olurken ilk cihazın aboneliğini siler.
    "cs2PushEndpoint", "cs2PushKey", "cs2PushOff", "cs2PwaDismissUntil",
}

# scrypt ayarları (~16 MB bellek, ~50 ms). Değişirse eski özetler de
# çalışsın diye ayarlar özetin içinde saklanır.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1


class AccountError(Exception):
    """Kullanıcıya gösterilecek hata (status: HTTP kodu, code: makine kodu)."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# --------------------------------------------------
# VERİTABANI (Postgres ya da SQLite)
# --------------------------------------------------

# Tek başına kalmış vekil karakterler (yarım emoji) UTF-8'e çevrilemez; NUL'u
# Postgres metin alanı kabul etmez.
_BAD_CHARS = re.compile("[\ud800-\udfff\x00]")


def clean_text(text: str) -> str:
    return _BAD_CHARS.sub("\ufffd", text)


_init_lock = threading.Lock()
_ready = False


def backend_name() -> str:
    return "postgres" if DATABASE_URL else "sqlite"


def is_persistent() -> bool:
    """Yayında veriler kalıcı mı? (Postgres varsa ya da yerel çalışıyorsa)."""
    return bool(DATABASE_URL) or not os.environ.get("RENDER")


class _Conn:
    """sqlite3 ve psycopg için ortak, küçük arayüz ("?" yer tutucu)."""

    def __init__(self, raw, pg: bool):
        self.raw = raw
        self.pg = pg

    def execute(self, sql: str, params: tuple = ()):
        if self.pg:
            sql = sql.replace("?", "%s")
            cur = self.raw.cursor()
            cur.execute(sql, params)
            return cur
        return self.raw.execute(sql, params)

    def one(self, sql: str, params: tuple = ()):
        row = self.execute(sql, params).fetchone()
        return tuple(row) if row is not None else None


@contextmanager
def _connect():
    if DATABASE_URL:
        import psycopg  # yalnızca Postgres kullanılınca gerekir

        try:
            raw = psycopg.connect(DATABASE_URL, connect_timeout=10)
        except psycopg.OperationalError as error:       # bağlantı bilgisi hataya yazılmaz
            print(f"Hesap veritabanına ulaşılamadı: {type(error).__name__}")
            raise AccountError("unavailable", "Hesap sistemi şu an cevap vermiyor, biraz sonra tekrar dene. "
                               "/ Accounts are unavailable right now, try again shortly.", 503) from None
        conn = _Conn(raw, True)
    else:
        ACCOUNTS_DB.parent.mkdir(parents=True, exist_ok=True)
        raw = sqlite3.connect(ACCOUNTS_DB, timeout=10)
        raw.execute("PRAGMA foreign_keys = ON")
        conn = _Conn(raw, False)
    try:
        yield conn
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


def init_tables() -> None:
    global _ready
    with _init_lock:
        if _ready:
            return
        pk = "BIGSERIAL PRIMARY KEY" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with _connect() as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS sp_users (
                    id {pk},
                    username TEXT NOT NULL,
                    username_key TEXT NOT NULL UNIQUE,
                    pw_hash TEXT NOT NULL,
                    recovery_hash TEXT NOT NULL,
                    created_at BIGINT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sp_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id BIGINT NOT NULL REFERENCES sp_users(id) ON DELETE CASCADE,
                    device TEXT NOT NULL DEFAULT '',
                    created_at BIGINT NOT NULL,
                    last_seen BIGINT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sp_user_data (
                    user_id BIGINT PRIMARY KEY REFERENCES sp_users(id) ON DELETE CASCADE,
                    data TEXT NOT NULL,
                    version BIGINT NOT NULL,
                    updated_at BIGINT NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS sp_sessions_user ON sp_sessions(user_id)")
        _ready = True


def _ensure():
    if not _ready:
        init_tables()


# --------------------------------------------------
# ŞİFRE / ANAHTAR YARDIMCILARI
# --------------------------------------------------

# Her özet ~16 MB bellek ister: aynı anda gelen girişler 512 MB'lık sunucuyu taşırmasın.
_scrypt_slots = threading.BoundedSemaphore(2)


def _scrypt(secret: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    with _scrypt_slots:
        return hashlib.scrypt(secret.encode("utf-8", "surrogatepass"), salt=salt, n=n, r=r, p=p,
                              maxmem=64 * 1024 * 1024, dklen=dklen)


def hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(secret, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, 32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_secret(secret: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        calc = _scrypt(secret, bytes.fromhex(salt), int(n), int(r), int(p), len(bytes.fromhex(digest)))
        return hmac.compare_digest(calc, bytes.fromhex(digest))
    except (ValueError, TypeError):
        return False


# Bilinmeyen kullanıcı adında da aynı süre harcansın (kullanıcı adı tahmini zorlaşsın).
_DUMMY_HASH = None


def _dummy_verify(secret: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_secret("yok-boyle-bir-sifre")
    verify_secret(secret, _DUMMY_HASH)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_recovery_code() -> str:
    # 20 karakter, karışmayan harf/rakamlar, 4'lü gruplar: ABCD-EFGH-...
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(20))
    return "-".join(raw[i:i + 4] for i in range(0, 20, 4))


def _norm_recovery(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def _now() -> int:
    return int(time.time())


# --------------------------------------------------
# DOĞRULAMA
# --------------------------------------------------

def _check_username(username: str) -> str:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AccountError(
            "bad_username",
            "Kullanıcı adı 3-24 karakter olmalı; harf, rakam, _ . - kullanılabilir.",
        )
    return username


def _check_password(password: str, username: str = "") -> str:
    password = password or ""
    if len(password) < PASSWORD_MIN:
        raise AccountError("weak_password", f"Şifre en az {PASSWORD_MIN} karakter olmalı.")
    if len(password) > PASSWORD_MAX:
        raise AccountError("weak_password", f"Şifre en fazla {PASSWORD_MAX} karakter olabilir.")
    if username and password.lower() == username.lower():
        raise AccountError("weak_password", "Şifre kullanıcı adıyla aynı olamaz.")
    if len(set(password)) < 4:
        raise AccountError("weak_password", "Şifre çok basit, farklı karakterler kullan.")
    return password


def clean_data(data) -> dict:
    """Senkron verisini doğrular: {anahtar: {"v": metin|None, "t": zaman}}."""
    if not isinstance(data, dict):
        raise AccountError("bad_data", "Senkron verisi geçersiz.")
    if len(data) > MAX_KEYS:
        raise AccountError("too_large", "Çok fazla kayıt var.", 413)
    out = {}
    for key, entry in data.items():
        if not isinstance(key, str) or not SYNC_KEY_RE.match(key) or key in NEVER_SYNC:
            continue
        if not isinstance(entry, dict):
            continue
        value = entry.get("v")
        if value is not None and not isinstance(value, str):
            continue
        try:
            stamp = int(entry.get("t") or 0)
        except (TypeError, ValueError, OverflowError):
            stamp = 0
        stamp = max(0, min(stamp, (_now() + 86400) * 1000))
        out[key] = {"v": None if value is None else clean_text(value), "t": stamp}
    if len(json.dumps(out, ensure_ascii=False).encode("utf-8")) > MAX_DATA_BYTES:
        raise AccountError("too_large", "Senkron verisi çok büyük (en fazla 512 KB).", 413)
    return out


# --------------------------------------------------
# HESAP İŞLEMLERİ
# --------------------------------------------------

def _create_session(conn: _Conn, user_id: int, device: str) -> str:
    token = secrets.token_urlsafe(32)
    now = _now()
    conn.execute(
        "INSERT INTO sp_sessions (token_hash, user_id, device, created_at, last_seen) VALUES (?, ?, ?, ?, ?)",
        (_token_hash(token), user_id, clean_text(device or "")[:80], now, now),
    )
    # Çok eski / fazla oturumları temizle.
    conn.execute("DELETE FROM sp_sessions WHERE last_seen < ?", (now - SESSION_IDLE_DAYS * 86400,))
    rows = conn.execute(
        "SELECT token_hash FROM sp_sessions WHERE user_id = ? ORDER BY last_seen DESC", (user_id,)
    ).fetchall()
    for row in rows[MAX_SESSIONS_PER_USER:]:
        conn.execute("DELETE FROM sp_sessions WHERE token_hash = ?", (row[0],))
    return token


def _user_info(conn: _Conn, user_id: int, username: str, created_at: int) -> dict:
    row = conn.one("SELECT version, updated_at FROM sp_user_data WHERE user_id = ?", (user_id,))
    return {
        "username": username,
        "created_at": created_at,
        "data_version": row[0] if row else 0,
        "data_updated_at": row[1] if row else None,
    }


def register(username: str, password: str, device: str = "") -> dict:
    _ensure()
    username = _check_username(username)
    password = _check_password(password, username)
    recovery = _new_recovery_code()
    pw_hash = hash_secret(password)
    rec_hash = hash_secret(_norm_recovery(recovery))
    with _connect() as conn:
        if conn.one("SELECT id FROM sp_users WHERE username_key = ?", (username.lower(),)):
            raise AccountError("taken", "Bu kullanıcı adı alınmış.", 409)
        now = _now()
        try:
            cur = conn.execute(
                "INSERT INTO sp_users (username, username_key, pw_hash, recovery_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?)" + (" RETURNING id" if conn.pg else ""),
                (username, username.lower(), pw_hash, rec_hash, now),
            )
        except Exception as exc:  # aynı anda iki kayıt
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise AccountError("taken", "Bu kullanıcı adı alınmış.", 409)
            raise
        user_id = cur.fetchone()[0] if conn.pg else cur.lastrowid
        token = _create_session(conn, user_id, device)
        return {"token": token, "user": _user_info(conn, user_id, username, now),
                "recovery_code": recovery}


def login(username: str, password: str, device: str = "") -> dict:
    _ensure()
    username = (username or "").strip()
    with _connect() as conn:
        row = conn.one(
            "SELECT id, username, pw_hash, created_at FROM sp_users WHERE username_key = ?",
            (username.lower(),),
        ) if USERNAME_RE.match(username) else None
        if not row:
            _dummy_verify(password or "")
            raise AccountError("bad_login", "Kullanıcı adı ya da şifre yanlış.", 401)
        if not verify_secret(password or "", row[2]):
            raise AccountError("bad_login", "Kullanıcı adı ya da şifre yanlış.", 401)
        token = _create_session(conn, row[0], device)
        return {"token": token, "user": _user_info(conn, row[0], row[1], row[3])}


def recover(username: str, recovery_code: str, new_password: str, device: str = "") -> dict:
    """Kurtarma koduyla yeni şifre. Eski oturumlar kapanır, yeni kod verilir."""
    _ensure()
    username = (username or "").strip()
    with _connect() as conn:
        row = conn.one(
            "SELECT id, username, recovery_hash, created_at FROM sp_users WHERE username_key = ?",
            (username.lower(),),
        ) if USERNAME_RE.match(username) else None
        if not row:
            _dummy_verify(recovery_code or "")
            raise AccountError("bad_recovery", "Kullanıcı adı ya da kurtarma kodu yanlış.", 401)
        if not verify_secret(_norm_recovery(recovery_code), row[2]):
            raise AccountError("bad_recovery", "Kullanıcı adı ya da kurtarma kodu yanlış.", 401)
        new_password = _check_password(new_password, row[1])
        new_code = _new_recovery_code()
        conn.execute(
            "UPDATE sp_users SET pw_hash = ?, recovery_hash = ? WHERE id = ?",
            (hash_secret(new_password), hash_secret(_norm_recovery(new_code)), row[0]),
        )
        conn.execute("DELETE FROM sp_sessions WHERE user_id = ?", (row[0],))
        token = _create_session(conn, row[0], device)
        return {"token": token, "user": _user_info(conn, row[0], row[1], row[3]),
                "recovery_code": new_code}


def user_for_token(token: str) -> dict | None:
    """Geçerli oturumun kullanıcısı: {"id", "username", "created_at", "token_hash"}."""
    if not token or len(token) > 200:
        return None
    _ensure()
    th = _token_hash(token)
    now = _now()
    with _connect() as conn:
        row = conn.one(
            "SELECT u.id, u.username, u.created_at, s.last_seen FROM sp_sessions s "
            "JOIN sp_users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (th,),
        )
        if not row:
            return None
        if row[3] < now - SESSION_IDLE_DAYS * 86400:
            conn.execute("DELETE FROM sp_sessions WHERE token_hash = ?", (th,))
            return None
        if now - row[3] > 300:          # her istekte yazmasın
            conn.execute("UPDATE sp_sessions SET last_seen = ? WHERE token_hash = ?", (now, th))
        return {"id": row[0], "username": row[1], "created_at": row[2], "token_hash": th}


def me(user: dict) -> dict:
    _ensure()
    with _connect() as conn:
        info = _user_info(conn, user["id"], user["username"], user["created_at"])
        info["sessions"] = conn.one(
            "SELECT COUNT(*) FROM sp_sessions WHERE user_id = ?", (user["id"],)
        )[0]
        info["storage"] = backend_name()
        info["persistent"] = is_persistent()
        return info


def logout(user: dict, everywhere: bool = False) -> None:
    _ensure()
    with _connect() as conn:
        if everywhere:
            conn.execute("DELETE FROM sp_sessions WHERE user_id = ?", (user["id"],))
        else:
            conn.execute("DELETE FROM sp_sessions WHERE token_hash = ?", (user["token_hash"],))


def change_password(user: dict, old_password: str, new_password: str) -> None:
    _ensure()
    with _connect() as conn:
        row = conn.one("SELECT pw_hash FROM sp_users WHERE id = ?", (user["id"],))
        if not row or not verify_secret(old_password or "", row[0]):
            raise AccountError("bad_login", "Mevcut şifre yanlış.", 401)
        new_password = _check_password(new_password, user["username"])
        conn.execute("UPDATE sp_users SET pw_hash = ? WHERE id = ?", (hash_secret(new_password), user["id"]))
        # Diğer cihazlardaki oturumlar kapansın, bu cihaz açık kalsın.
        conn.execute("DELETE FROM sp_sessions WHERE user_id = ? AND token_hash <> ?",
                     (user["id"], user["token_hash"]))


def delete_account(user: dict, password: str) -> None:
    _ensure()
    with _connect() as conn:
        row = conn.one("SELECT pw_hash FROM sp_users WHERE id = ?", (user["id"],))
        if not row or not verify_secret(password or "", row[0]):
            raise AccountError("bad_login", "Şifre yanlış.", 401)
        conn.execute("DELETE FROM sp_user_data WHERE user_id = ?", (user["id"],))
        conn.execute("DELETE FROM sp_sessions WHERE user_id = ?", (user["id"],))
        conn.execute("DELETE FROM sp_users WHERE id = ?", (user["id"],))


# --------------------------------------------------
# SENKRON VERİSİ
# --------------------------------------------------

def get_data(user: dict) -> dict:
    _ensure()
    with _connect() as conn:
        row = conn.one("SELECT data, version, updated_at FROM sp_user_data WHERE user_id = ?", (user["id"],))
    if not row:
        return {"data": {}, "version": 0, "updated_at": None}
    try:
        data = json.loads(row[0])
    except ValueError:
        data = {}
    return {"data": data, "version": row[1], "updated_at": row[2]}


def put_data(user: dict, data, base_version: int) -> dict:
    """Veriyi kaydeder. base_version sunucudakiyle aynı değilse 409 (başka cihaz
    daha önce yazmış): istemci güncel veriyi alıp birleştirir, yeniden dener."""
    _ensure()
    clean = clean_data(data)
    text = json.dumps(clean, ensure_ascii=False, separators=(",", ":"))
    now = _now()
    with _connect() as conn:
        row = conn.one(
            "SELECT version FROM sp_user_data WHERE user_id = ?" + (" FOR UPDATE" if conn.pg else ""),
            (user["id"],),
        )
        current = row[0] if row else 0
        if int(base_version or 0) != current:
            raise AccountError("conflict", "Veri başka bir cihazda değişti.", 409)
        new_version = current + 1
        if row:
            cur = conn.execute(
                "UPDATE sp_user_data SET data = ?, version = ?, updated_at = ? WHERE user_id = ? AND version = ?",
                (text, new_version, now, user["id"], current),
            )
            if cur.rowcount != 1:
                raise AccountError("conflict", "Veri başka bir cihazda değişti.", 409)
        else:
            try:
                conn.execute(
                    "INSERT INTO sp_user_data (user_id, data, version, updated_at) VALUES (?, ?, ?, ?)",
                    (user["id"], text, new_version, now),
                )
            except Exception as exc:  # aynı anda iki ilk yazma
                if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                    raise AccountError("conflict", "Veri başka bir cihazda değişti.", 409)
                raise
    return {"version": new_version, "updated_at": now, "keys": len(clean)}
