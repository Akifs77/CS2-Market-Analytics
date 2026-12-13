"""Hız: pahalı uç noktalar için kısa süreli cevap önbelleği.

Ücretsiz sunucuda (0.1 CPU) /signals ve /analytics/overview her ziyarette
bütün skinlerin geçmişini baştan hesaplıyordu (sunucuda 1-2 sn). Veri
değişmediği sürece (fiyat tabloları aynıysa) ve TTL dolmadıysa önceki cevap
aynen döner. Veri değişince (yeni fiyat kaydı, skin ekleme/silme) önbellek
kendiliğinden geçersiz olur.
"""

from __future__ import annotations

import functools
import threading
import time

from .db import get_connection

DEFAULT_TTL = 120

_lock = threading.Lock()
_store: dict = {}


def data_stamp() -> tuple:
    """Fiyat verisinin 'parmak izi': herhangi bir tablo değişince değişir."""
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


def clear() -> None:
    with _lock:
        _store.clear()


def cached(ttl: int = DEFAULT_TTL):
    """Uç nokta fonksiyonunu (argümanlar + veri parmak izi) ile önbellekler.

    Dönen değer paylaşılır: çağıran onu değiştirmemeli (FastAPI sadece
    JSON'a çevirir, değiştirmez)."""

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            key = (func.__module__, func.__name__, args, tuple(sorted(kwargs.items())))
            stamp = data_stamp()
            now = time.monotonic()
            with _lock:
                hit = _store.get(key)
                if hit and hit[0] == stamp and now - hit[1] < ttl:
                    return hit[2]
            value = func(*args, **kwargs)
            with _lock:
                if len(_store) > 500:
                    _store.clear()
                _store[key] = (stamp, now, value)
            return value

        return wrapper

    return decorator
