"""Hız: pahalı uç noktalar için kısa süreli cevap önbelleği.

Ücretsiz sunucuda (0.1 CPU) /signals ve /analytics/overview her ziyarette
bütün skinlerin geçmişini baştan hesaplıyordu (sunucuda 1-2 sn). Veri
değişmediği sürece (fiyat tabloları aynıysa) ve TTL dolmadıysa önceki cevap
aynen döner. Veri değişince (yeni fiyat kaydı, skin ekleme/silme) önbellek
kendiliğinden geçersiz olur.

Aynı anda gelen aynı istekler tek hesap yapar (remember): ilk gelen hesaplar,
diğerleri onun sonucunu bekler. Her uç noktanın kendi üst sınırı vardır; dolunca
en uzun süredir kullanılmayan cevap atılır (bellek şişmez).

Eskiyi göster, arkada tazele (stale): fiyat güncelleyici yarım dakikada bir yeni
kayıt yazdığı için "veri değişti" neredeyse her ziyarette doğruydu. Yayındaki
sitede ziyaretçi son cevabı hemen alır, yenisi arkada hesaplanır.
"""

from __future__ import annotations

import functools
import sqlite3
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future
from datetime import datetime, timezone

from . import config
from .db import get_connection

DEFAULT_TTL = 120
DEFAULT_MAX_ENTRIES = 64

_lock = threading.Lock()
_store: dict[str, OrderedDict] = {}     # uç nokta -> {anahtar: (damga, bitiş, değer, hesaplandığı an)}
_running: dict[tuple, Future] = {}      # şu an hesaplananlar
_refreshing: set = set()                # arkada tazelenenler
_stale: dict[str, float] = {}           # uç nokta -> eski cevap en fazla kaç saniye gösterilir

_MISSING = object()


# --------------------------------------------------
# VERİ DAMGASI
# --------------------------------------------------

class _Watcher:
    """Veritabanına yazıldı mı? PRAGMA data_version, başka bir bağlantı kayıt
    yapınca değişir. Tek açık bağlantıdan sormak tabloları saymaktan çok ucuzdur."""

    def __init__(self):
        self._lock = threading.Lock()
        self._path = None
        self._conn = None

    def version(self):
        path = str(config.DB_PATH)
        with self._lock:
            try:
                if self._conn is None or self._path != path:
                    self._close()
                    self._conn = sqlite3.connect(path, timeout=5, check_same_thread=False)
                    self._path = path
                return path, id(self._conn), self._conn.execute("PRAGMA data_version").fetchone()[0]
            except sqlite3.Error:
                self._close()
                return None              # bilinmiyor: damga her seferinde baştan hesaplanır

    def _close(self):
        if self._conn is not None:
            self._conn.close()
        self._conn = self._path = None

    def close(self):
        with self._lock:
            self._close()


_watcher = _Watcher()
_stamps: dict = {}          # damga adı -> (veritabanı sürümü, damga)


def _stamp_once(name, build):
    """Veritabanına hiç yazılmadıysa damgayı yeniden hesaplamaz."""
    version = _watcher.version()        # hesaptan ÖNCE: arada yazılırsa bir sonraki istek yeniler
    if version is not None:
        hit = _stamps.get(name)
        if hit and hit[0] == version:
            return hit[1]
    value = build()
    if version is not None:
        if len(_stamps) > 500:
            _stamps.clear()
        _stamps[name] = (version, value)
    return value


def data_stamp() -> tuple:
    """Fiyat verisinin 'parmak izi': herhangi bir tablo değişince değişir."""
    return _stamp_once("all", _build_data_stamp)


def _build_data_stamp() -> tuple:
    parts = []
    with get_connection() as conn:
        for table, extra in (("items", ""), ("price_daily", ", TOTAL(price), TOTAL(volume)"),
                             ("price_history", ", TOTAL(price)"), ("steam_cache", "")):
            # TOTAL(...): yerinde güncellenen (upsert) satırları da yakalar.
            try:
                parts.append(tuple(conn.execute(
                    f"SELECT COUNT(*), MAX(rowid){extra} FROM {table}").fetchone()))
            except Exception:
                parts.append(None)
        for sql in (
            "SELECT MAX(fetched_at) FROM steam_cache",
            # İsim/aşınma/görsel düzenlemeleri de önbelleği yenilesin (tablo küçük).
            "SELECT group_concat(id || ':' || name || ':' || COALESCE(wear, '') || ':' "
            "|| COALESCE(image_url, ''), '|') FROM items",
        ):
            try:
                parts.append(conn.execute(sql).fetchone()[0])
            except Exception:
                parts.append(None)
    return tuple(parts)


def item_stamp(item_id: int) -> tuple | None:
    """Tek skinin fiyat serisinin parmak izi; skin yoksa None.

    Başka bir skinin fiyatı güncellenince bu skinin tahmini yeniden hesaplanmaz."""
    return _stamp_once(("item", item_id), lambda: _build_item_stamp(item_id))


def remember_item(space: str, item_id: int, options: tuple, compute, ttl: float = 3600,
                  max_entries: int = DEFAULT_MAX_ENTRIES):
    """Tek skine bağlı cevap: yalnızca O skinin fiyatı (ya da gün) değişince hesaplanır.

    Damga hesaptan önce alınır; olmayan skinde compute'un kendi 404'ü döner."""
    stamp = item_stamp(item_id)
    if stamp is None:
        return compute()
    day = datetime.now(timezone.utc).date().isoformat()
    return remember(space, (item_id, *options), (day, stamp), compute, ttl, max_entries)


def _build_item_stamp(item_id: int) -> tuple | None:
    with get_connection() as conn:
        item = conn.execute("SELECT name FROM items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            return None
        daily = conn.execute(
            "SELECT COUNT(*), MAX(date), TOTAL(price), TOTAL(volume) FROM price_daily WHERE item_id = ?",
            (item_id,)).fetchone()
        live = conn.execute(
            "SELECT COUNT(*), MAX(id), substr(MAX(recorded_at), 1, 10), TOTAL(price) "
            "FROM price_history WHERE item_id = ?", (item_id,)).fetchone()
    return item["name"], tuple(daily), tuple(live)


# --------------------------------------------------
# ÖNBELLEK
# --------------------------------------------------

def clear() -> None:
    with _lock:
        _store.clear()
    _stamps.clear()


def drop_expired() -> None:
    """Süresi dolan cevapları atar; aynı adres bir daha istenmezse bellekte kalırlardı."""
    now = time.monotonic()
    with _lock:
        for space, entries in _store.items():
            for key in [k for k, hit in entries.items()
                        if now >= max(hit[1], hit[3] + _stale.get(space, 0))]:
                del entries[key]


def close() -> None:
    """Kapanışta izleme bağlantısını bırakır."""
    _watcher.close()


def _lookup(space: str, key, stamp):
    """_lock tutulurken çağrılır."""
    entries = _store.get(space)
    hit = entries.get(key) if entries else None
    if hit is None or hit[0] != stamp or time.monotonic() >= hit[1]:
        return _MISSING
    entries.move_to_end(key)
    return hit[2]


def peek(space: str, key, stamp):
    """Hazır cevap; yoksa None (hesaplamaz)."""
    with _lock:
        value = _lookup(space, key, stamp)
    return None if value is _MISSING else value


def _recent(space: str, key, max_age: float):
    """Verisi değişmiş ama en fazla max_age saniye önce hesaplanmış cevap."""
    with _lock:
        hit = (_store.get(space) or {}).get(key)
        if hit is None or time.monotonic() - hit[3] > max_age:
            return _MISSING
        return hit[2]


def _refresh(space, key, stamp, compute, ttl, max_entries) -> None:
    """Cevabı arkada tazeler; aynısı zaten hesaplanıyorsa bir şey yapmaz."""
    with _lock:
        if (space, key) in _refreshing:
            return
        _refreshing.add((space, key))

    def work():
        try:
            remember(space, key, stamp, compute, ttl, max_entries)
        except Exception as error:
            print(f"Arka planda tazeleme hatası ({space}): {error}")
        finally:
            with _lock:
                _refreshing.discard((space, key))

    threading.Thread(target=work, name="tazele", daemon=True).start()


def remember(space: str, key, stamp, compute, ttl: float = DEFAULT_TTL,
             max_entries: int = DEFAULT_MAX_ENTRIES):
    """Hazır cevabı döndürür, yoksa bir kez hesaplar (aynı anda gelenler bekler)."""
    flight = (space, key, stamp)
    with _lock:
        value = _lookup(space, key, stamp)
        if value is not _MISSING:
            return value
        future = _running.get(flight)
        leader = future is None
        if leader:
            future = _running[flight] = Future()
    if not leader:
        return future.result()

    try:
        value = compute()
    except BaseException as error:
        with _lock:
            _running.pop(flight, None)
        future.set_exception(error)
        raise
    with _lock:
        entries = _store.setdefault(space, OrderedDict())
        now = time.monotonic()
        entries[key] = (stamp, now + ttl, value, now)
        entries.move_to_end(key)
        while len(entries) > max_entries:
            entries.popitem(last=False)
        _running.pop(flight, None)
    future.set_result(value)
    return value


def cached(ttl: int = DEFAULT_TTL, max_entries: int = DEFAULT_MAX_ENTRIES, stale: float = 0):
    """Uç nokta fonksiyonunu (argümanlar + veri parmak izi) ile önbellekler.

    stale: yayındaki sitede, veri değişmiş olsa da bu kadar saniyeden yeni cevap
    hemen verilir ve arkada tazelenir. Kendi bilgisayarında hep güncel cevap döner.

    Dönen değer paylaşılır: çağıran onu değiştirmemeli (FastAPI sadece
    JSON'a çevirir, değiştirmez)."""

    def decorator(func):
        space = f"{func.__module__}.{func.__qualname__}"
        if stale:
            _stale[space] = stale

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            key = (args, tuple(sorted(kwargs.items())))
            stamp = data_stamp()

            def compute():
                return func(*args, **kwargs)

            if stale and _public():
                value = peek(space, key, stamp)
                if value is not None:
                    return value
                value = _recent(space, key, stale)
                if value is not _MISSING:
                    _refresh(space, key, stamp, compute, ttl, max_entries)
                    return value
            return remember(space, key, stamp, compute, ttl=ttl, max_entries=max_entries)

        def warm(*args, **kwargs):
            """Cevabı şimdi günceller (ziyaretçi beklemesin diye arka plan işleri çağırır)."""
            return remember(space, (args, tuple(sorted(kwargs.items()))), data_stamp(),
                            lambda: func(*args, **kwargs), ttl=ttl, max_entries=max_entries)

        wrapper.warm = warm
        return wrapper

    return decorator


def _public() -> bool:
    from . import deploy
    return bool(deploy.PUBLIC_MODE)
