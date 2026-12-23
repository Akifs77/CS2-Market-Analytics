"""Sunucudaki (yerel kip) fiyat alarmları: kayıt, değiştirme ve tetikleme.

İki tablo aynı alanları taşır:
  price_alerts   takip listesindeki skin (item_id), fiyatı Steam ya da tahmini
  skin_alerts    takip edilmeyen skin (market_hash_name), fiyatı Skinport
skin_alerts numaraları NAMED_START'tan başlar; böylece alarm numarası hem iki
tabloda hem bildirim geçmişinde (alert_id) tektir ve tabloyu da belli eder.

Durum ayrı saklanmaz, alanlardan çıkar: triggered_at doluysa tetiklendi,
değilse is_active = 0 duraklatıldı, değilse aktif.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .db import get_connection

NAMED_START = 1_000_000_000
MAX_ALERTS = 200                 # tarayıcı kipiyle (public-store.js) aynı
MAX_TARGET = 10_000_000
MAX_NOTE = 80

TABLES = ("price_alerts", "skin_alerts")

_COLUMNS = ("a.id, a.condition, a.target_price, a.note, a.is_active, a.created_at, "
            "a.triggered_at, a.triggered_price, a.start_price")
_SELECT = {
    "price_alerts": f"SELECT {_COLUMNS}, a.item_id, NULL AS market_hash_name, i.name AS item_name "
                    "FROM price_alerts a JOIN items i ON i.id = a.item_id",
    "skin_alerts": f"SELECT {_COLUMNS}, NULL AS item_id, a.market_hash_name, "
                   "a.market_hash_name AS item_name FROM skin_alerts a",
}


class AlertError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def not_found() -> AlertError:
    return AlertError(404, "Alarm bulunamadı.")


def table_of(alert_id: int) -> str:
    return "skin_alerts" if alert_id >= NAMED_START else "price_alerts"


# --------------------------------------------------
# TABLOLAR
# --------------------------------------------------


def _add_columns(conn, table: str, columns: dict) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def migrate(conn) -> None:
    """Yalnızca ekler: eski alarmlar ve bildirim geçmişi olduğu gibi kalır."""
    _add_columns(conn, "price_alerts", {"note": "TEXT", "start_price": "REAL"})
    _add_columns(conn, "notification_history", {"market_hash_name": "TEXT"})
    conn.execute("""
        CREATE TABLE IF NOT EXISTS skin_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_hash_name TEXT NOT NULL,
            condition TEXT NOT NULL,
            target_price REAL NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            triggered_at TEXT,
            triggered_price REAL,
            note TEXT,
            start_price REAL
        )
    """)
    if not conn.execute("SELECT 1 FROM sqlite_sequence WHERE name = 'skin_alerts'").fetchone():
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('skin_alerts', ?)", (NAMED_START - 1,))


# --------------------------------------------------
# FİYAT
# --------------------------------------------------


def skin_ref(alert: dict) -> tuple[str, object]:
    return (("item_id", alert["item_id"]) if alert["item_id"] else
            ("market_hash_name", alert["market_hash_name"]))


def price_info(ref: tuple[str, object]) -> tuple[float | None, bool]:
    """(bilinen son fiyat, alarm tetikleyecek kadar yeni mi)"""
    column, value = ref
    if column == "item_id":
        from .pricing import item_price_info
        return item_price_info(value)
    from . import skin_prices
    price = skin_prices.price(skin_prices.rows({value}).get(value))
    return price, price is not None and skin_prices.fresh()


def is_hit(condition: str, target: float, price: float | None) -> bool:
    if not price:
        return False
    return price <= target if condition == "below" else price >= target


# --------------------------------------------------
# OKUMA
# --------------------------------------------------


def _get(conn, alert_id: int) -> dict:
    row = conn.execute(f"{_SELECT[table_of(alert_id)]} WHERE a.id = ?", (alert_id,)).fetchone()
    if row is None:
        raise not_found()
    return dict(row)


def _with_price(alert: dict, info: tuple[float | None, bool]) -> dict:
    price, fresh = info
    alert["current_price"] = round(price, 2) if price else None
    alert["price_stale"] = bool(price) and not fresh      # eski fiyat gösterilir ama tetiklemez
    return alert


def list_all() -> list[dict]:
    with get_connection() as conn:
        alerts = [dict(r) for table in TABLES for r in conn.execute(_SELECT[table])]
    prices: dict = {}
    for alert in alerts:
        ref = skin_ref(alert)
        if ref not in prices:
            prices[ref] = price_info(ref)
        _with_price(alert, prices[ref])
    alerts.sort(key=lambda a: (a["created_at"] or "", a["id"]), reverse=True)
    return alerts


def _finish(alert_id: int, ref: tuple[str, object], info: tuple[float | None, bool]) -> dict:
    """Değişen alarm: hedef zaten geçilmişse hemen tetiklenir (30 dk beklemesin)."""
    price, fresh = info
    fired = check(ref, price) if price and fresh else []
    with get_connection() as conn:
        alert = _get(conn, alert_id)
    return {**_with_price(alert, info), "triggered_now": alert_id in fired}


def existing_ids(conn, ids: list[int]) -> set[int]:
    return {i for i in ids if conn.execute(
        f"SELECT 1 FROM {table_of(i)} WHERE id = ?", (i,)).fetchone()}


# --------------------------------------------------
# DEĞİŞTİRME
# --------------------------------------------------


def _no_duplicate(conn, ref, condition: str, target: float, skip: int | None = None) -> None:
    column, value = ref
    table = "price_alerts" if column == "item_id" else "skin_alerts"
    if conn.execute(
        f"SELECT 1 FROM {table} WHERE {column} = ? AND condition = ? AND target_price = ?"
        " AND is_active = 1 AND triggered_at IS NULL AND id IS NOT ?",
        (value, condition, target, skip),
    ).fetchone():
        raise AlertError(409, "Bu alarm zaten kurulu: aynı skin, aynı koşul ve aynı hedef fiyat.")


def _insert(conn, ref, condition, target, note, start_price) -> int:
    column, value = ref
    table = "price_alerts" if column == "item_id" else "skin_alerts"
    return conn.execute(
        f"INSERT INTO {table} ({column}, condition, target_price, created_at, note, start_price)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (value, condition, target, datetime.now(timezone.utc).isoformat(), note,
         round(start_price, 2) if start_price else None),
    ).lastrowid


def create(ref: tuple[str, object], condition: str, target: float, note: str | None) -> dict:
    column, value = ref
    if column == "market_hash_name":
        from . import skin_prices
        if not skin_prices.ready():
            raise AlertError(503, "Fiyatlar hazırlanıyor, biraz sonra tekrar dene.")
        if value not in skin_prices.rows({value}):
            raise AlertError(404, "Skin bulunamadı.")
    info = price_info(ref)

    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")      # aynı anda gelen iki istek iki alarm kurmasın
        if column == "item_id" and not conn.execute(
                "SELECT 1 FROM items WHERE id = ?", (value,)).fetchone():
            raise AlertError(404, "Skin bulunamadı.")
        _no_duplicate(conn, ref, condition, target)
        if sum(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES) >= MAX_ALERTS:
            raise AlertError(400, f"En fazla {MAX_ALERTS} alarm kurabilirsin.")
        alert_id = _insert(conn, ref, condition, target, note, info[0])
    return _finish(alert_id, ref, info)


def update(alert_id: int, changes: dict) -> dict:
    """changes: target_price, condition, note, is_active alanlarından gelenler."""
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        alert = _get(conn, alert_id)
        if alert["triggered_at"]:
            raise AlertError(409, "Tetiklenmiş alarm değiştirilemez; yeniden kurabilirsin.")
        new = {**alert, **changes}
        ref = skin_ref(alert)
        if new["is_active"]:
            _no_duplicate(conn, ref, new["condition"], new["target_price"], skip=alert_id)
        conn.execute(
            f"UPDATE {table_of(alert_id)} SET target_price = ?, condition = ?, note = ?, is_active = ?"
            " WHERE id = ?",
            (new["target_price"], new["condition"], new["note"], new["is_active"], alert_id))
    return _finish(alert_id, ref, price_info(ref))


def rearm(alert_id: int, changes: dict) -> dict:
    """Tetiklenmiş alarmın yerine aynı ayarlarla YENİ numaralı alarm koyar."""
    with get_connection() as conn:
        ref = skin_ref(_get(conn, alert_id))
    info = price_info(ref)
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = _get(conn, alert_id)
        if not old["triggered_at"]:
            raise AlertError(409, "Bu alarm henüz tetiklenmedi, yeniden kurmaya gerek yok.")
        condition = changes.get("condition", old["condition"])
        target = changes.get("target_price", old["target_price"])
        if is_hit(condition, target, info[0]):
            raise AlertError(409, "Fiyat bu hedefe zaten ulaşmış. Yeniden kurmak için hedefi değiştir.")
        _no_duplicate(conn, ref, condition, target)
        new_id = _insert(conn, ref, condition, target, old["note"], info[0])
        conn.execute(f"DELETE FROM {table_of(alert_id)} WHERE id = ?", (alert_id,))
    return _finish(new_id, ref, info)


def delete(alert_id: int) -> None:
    with get_connection() as conn:
        if not conn.execute(f"DELETE FROM {table_of(alert_id)} WHERE id = ?", (alert_id,)).rowcount:
            raise not_found()


def delete_triggered() -> int:
    with get_connection() as conn:
        return sum(conn.execute(f"DELETE FROM {t} WHERE triggered_at IS NOT NULL").rowcount for t in TABLES)


# --------------------------------------------------
# TETİKLEME
# --------------------------------------------------


def check(ref: tuple[str, object], price: float) -> list[int]:
    """Skinin aktif alarmlarını fiyatla karşılaştırır, tetiklenenlerin numaralarını döner.

    Alarmın kapanması, bildirim geçmişi ve gönderilecek bildirim tek işlemde
    yazılır: sunucu arada kapanırsa ya hepsi vardır ya hiçbiri."""
    from . import push

    column, value = ref
    table = "price_alerts" if column == "item_id" else "skin_alerts"
    now = datetime.now(timezone.utc).isoformat()
    entries = []

    with get_connection() as conn:
        alerts = [dict(r) for r in conn.execute(
            f"{_SELECT[table]} WHERE a.{column} = ? AND a.is_active = 1 AND a.triggered_at IS NULL", (value,))]
        for alert in alerts:
            if not is_hit(alert["condition"], alert["target_price"], price):
                continue
            # Okuma ile yazma arasında duraklatıldı, değişti ya da başka iş tetiklediyse atla.
            done = conn.execute(
                f"UPDATE {table} SET is_active = 0, triggered_at = ?, triggered_price = ?"
                " WHERE id = ? AND is_active = 1 AND triggered_at IS NULL"
                " AND condition = ? AND target_price = ?",
                (now, price, alert["id"], alert["condition"], alert["target_price"]))
            if not done.rowcount:
                continue
            conn.execute("""
                INSERT OR IGNORE INTO notification_history (alert_id, item_id, market_hash_name, item_name,
                    condition, target_price, triggered_price, triggered_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (alert["id"], alert["item_id"] or 0, alert["market_hash_name"], alert["item_name"],
                  alert["condition"], alert["target_price"], price, now, now))
            entries.append({
                "alert_id": alert["id"], "item_id": alert["item_id"],
                "market_hash_name": alert["market_hash_name"], "item_name": alert["item_name"],
                "condition": alert["condition"], "target_price": alert["target_price"],
                "triggered_price": price, "triggered_at": now,
            })
        queued = False
        if entries:
            try:
                queued = push.queue_server_alerts(conn, entries)
            except sqlite3.OperationalError as error:      # bildirim tablosu yok: alarm yine de tetiklenir
                print(f"Bildirim sıraya alınamadı: {error}")

    for entry in entries:
        print(f"Fiyat alarmı tetiklendi: #{entry['alert_id']}")
    if queued:
        push.deliver_in_background()
    return [entry["alert_id"] for entry in entries]


def check_named() -> int:
    """Takip edilmeyen skinlerin alarmları (Skinport tablosu bayatsa hiçbiri tetiklenmez)."""
    with get_connection() as conn:
        names = {r[0] for r in conn.execute(
            "SELECT DISTINCT market_hash_name FROM skin_alerts WHERE is_active = 1 AND triggered_at IS NULL")}
    if not names:
        return 0
    from . import skin_prices
    if not skin_prices.fresh():
        return 0
    fired = 0
    for name, row in skin_prices.rows(names).items():
        price = skin_prices.price(row)
        if price:
            fired += len(check(("market_hash_name", name), price))
    return fired
