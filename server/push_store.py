"""Bildirim aboneliklerini kalıcı Postgres'te saklar (Render'ın diski her açılışta silinir).

Site aboneliklerle yine yerel SQLite üzerinden çalışır (server/push.py). Bu dosya
herkese açık sitede, DATABASE_URL varsa:

    açılışta          kayıtlı abonelikleri ve VAPID anahtarını geri yükler
    değişiklik olunca yalnızca değişen abonelikleri yazar, silinenleri siler
    kapanırken        son durumu bir kez daha yazar

Anahtar da kalıcı olmak zorunda: tarayıcı aboneliği anahtara bağlıdır, yeni
anahtarla eski aboneliğe bildirim gönderilemez.

Sadece bu sürecin okuduğu ya da yazdığı kayıt silinir; açılışta veritabanına
ulaşılamadıysa kimsenin aboneliği "yerelde yok" diye silinmez.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from contextlib import contextmanager

from . import accounts, deploy, history_store
from .db import get_connection

RETRY_SECONDS = 30          # ulaşılamayan veritabanı her istekte yeniden beklenmesin
COLUMNS = ("endpoint", "p256dh", "auth", "mode", "alerts", "fired", "lang", "created_at",
           "updated_at", "last_sent_at", "fail_count", "pending", "retry_at")

_lock = threading.Lock()
_seen: dict[str, str] = {}      # endpoint -> bu süreçte okunan/yazılan özet
_gone: set[str] = set()         # kullanıcının kapattıkları (geri yüklenmeden önce olabilir)
_state = {"restored": False, "retry_at": 0.0}


def enabled() -> bool:
    # Yerelde çalışan kopya canlı sitenin aboneliklerine dokunmaz.
    return deploy.PUBLIC_MODE and history_store.enabled()


@contextmanager
def _remote():
    with accounts._connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS sp_push (endpoint TEXT PRIMARY KEY, data TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS sp_push_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        yield conn


def shared_keys(candidate: tuple[str, str]) -> tuple[str, str]:
    """Kalıcı VAPID çifti; henüz yoksa verilen çift kaydedilir. Ulaşılamazsa hata verir."""
    if time.monotonic() < _state["retry_at"]:
        raise ConnectionError("kalıcı veritabanı")
    try:
        with _remote() as remote:
            remote.execute("INSERT INTO sp_push_meta (key, value) VALUES ('vapid', ?) "
                           "ON CONFLICT (key) DO NOTHING", (json.dumps(candidate),))
            public, private = json.loads(
                remote.one("SELECT value FROM sp_push_meta WHERE key = ?", ("vapid",))[0])
        return public, private
    except Exception:
        _state["retry_at"] = time.monotonic() + RETRY_SECONDS
        raise


def _pack(row: dict) -> tuple[str, str]:
    text = json.dumps({c: row[c] for c in COLUMNS}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), text


def _local_changes() -> tuple[set[str], dict[str, tuple[str, str]]]:
    """(yereldeki bütün adresler, son yazılandan farklı olanların içeriği)"""
    present, changed = set(), {}
    with get_connection() as conn:
        for row in conn.execute("SELECT * FROM push_subscriptions WHERE mode = 'browser'"):
            endpoint, packed = row["endpoint"], _pack(dict(row))
            present.add(endpoint)
            if _seen.get(endpoint) != packed[0]:
                changed[endpoint] = packed
    return present, changed


def _restore() -> None:
    with _remote() as remote:
        stored = remote.execute("SELECT endpoint, data FROM sp_push").fetchall()
    marks = ", ".join("?" * len(COLUMNS))
    count = 0
    with get_connection() as conn:
        for endpoint, text in stored:
            row = json.loads(text)
            _seen[endpoint] = _pack(row)[0]
            if endpoint in _gone:
                continue
            # OR IGNORE: bu arada siteyi açan ziyaretçinin yeni listesi ezilmez.
            count += conn.execute(
                f"INSERT OR IGNORE INTO push_subscriptions ({', '.join(COLUMNS)}) VALUES ({marks})",
                [row[c] for c in COLUMNS]).rowcount
    _state["restored"] = True
    print(f"Web Push: {count} abonelik geri yüklendi.")


def forget(endpoint: str) -> None:
    if enabled():
        _gone.add(endpoint)


def sync(lock_timeout: float = 30, force: bool = False) -> int:
    """Gerekirse geri yükler, sonra değişenleri yazar. Yazılan + silinen sayısını döner.

    Hata vermez: yazılamayan değişiklik bir sonraki çağrıda yeniden denenir."""
    # Veritabanı az önce cevap vermediyse her istek yeniden bekleyip iş parçacığı tutmasın.
    if not enabled() or (not force and time.monotonic() < _state["retry_at"]):
        return 0
    if not _lock.acquire(timeout=lock_timeout):
        return 0
    try:
        if not _state["restored"]:
            _restore()
        gone = set(_gone)
        present, changed = _local_changes()
        removed = (set(_seen) | gone) - present
        if changed or removed:             # değişiklik yoksa veritabanı uyandırılmaz
            with _remote() as remote:
                for endpoint, (_, text) in changed.items():
                    remote.execute("INSERT INTO sp_push (endpoint, data) VALUES (?, ?) "
                                   "ON CONFLICT (endpoint) DO UPDATE SET data = excluded.data",
                                   (endpoint, text))
                for endpoint in removed:
                    remote.execute("DELETE FROM sp_push WHERE endpoint = ?", (endpoint,))
            _seen.update({e: digest for e, (digest, _) in changed.items()})
            for endpoint in removed:
                _seen.pop(endpoint, None)
        _gone.difference_update(gone)
        return len(changed) + len(removed)
    except Exception as error:  # noqa: BLE001
        _state["retry_at"] = time.monotonic() + RETRY_SECONDS
        # Adres ya da bağlantı bilgisi günlüğe yazılmaz.
        print(f"Web Push: kalıcı kayıt yapılamadı ({type(error).__name__}).")
        return 0
    finally:
        _lock.release()
