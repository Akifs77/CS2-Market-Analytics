"""SQLite bağlantısı, tablo oluşturma ve fiyat serisi yükleme."""

from fastapi import HTTPException
from contextlib import contextmanager
from datetime import date
import sqlite3
import time

import analysis
import steam_history

from . import config


@contextmanager
def get_connection():
    conn = sqlite3.connect(config.DB_PATH, timeout=config.SQLITE_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row

    # SQLite foreign key kontrollerini etkinleştir.
    conn.execute("PRAGMA foreign_keys = ON")
    if config.SQLITE_WAL:
        conn.execute("PRAGMA synchronous = NORMAL")     # WAL ile güvenli, daha az disk bekler

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def write_in_chunks(sql: str, rows: list, size: int = 1000, pause: float = 0.05) -> None:
    """Büyük tabloyu parça parça yazar; her parça ayrı işlemdir.

    Yazma kilidi tektir: ücretsiz sunucunun yavaş işlemcisinde 16 bin satırlık tek işlem
    15 saniyeyi aşıyor, o sırada bir şey kaydetmek isteyen ziyaretçi hata alıyordu."""
    for start in range(0, len(rows), size):
        if start:
            time.sleep(pause)              # bekleyen yazmalar araya girebilsin
        with get_connection() as conn:
            conn.executemany(sql, rows[start:start + size])


# --------------------------------------------------
# VERİTABANI TABLOLARI
# --------------------------------------------------


def drop_orphan_journal() -> None:
    """Veritabanı silinmiş ama -wal / -shm dosyaları kalmışsa temizler.

    Yeni kurulan (tohum) veritabanı eski günlükle açılırsa bozulabilir."""
    if config.DB_PATH.exists():
        return
    for suffix in ("-wal", "-shm", "-journal"):
        config.DB_PATH.with_name(config.DB_PATH.name + suffix).unlink(missing_ok=True)


def enable_wal() -> None:
    """Kip dosyada kalıcıdır; açılışta bir kez ayarlamak yeter."""
    if not config.SQLITE_WAL:
        return
    conn = sqlite3.connect(config.DB_PATH, timeout=config.SQLITE_TIMEOUT_SECONDS)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError as error:      # dosya sistemi desteklemiyorsa eski kip
        print(f"SQLite WAL açılamadı: {error}")
    finally:
        conn.close()


def init_db():
    enable_wal()

    with get_connection() as conn:

        # --------------------------------------------------
        # ITEMS TABLOSU
        # --------------------------------------------------

        conn.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                price REAL NOT NULL,
                change TEXT NOT NULL
            )
        """)

        # Mevcut veritabanına katalog sütunlarını ekle.
        # Eski kayıtlar ve fiyat geçmişi korunur.

        existing_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(items)"
            ).fetchall()
        }

        catalog_columns = {
            "wear": "TEXT",
            "market_hash_name": "TEXT",
            "image_url": "TEXT",
            "weapon": "TEXT",
            "rarity": "TEXT"
        }

        for column_name, column_type in catalog_columns.items():
            if column_name not in existing_columns:
                conn.execute(
                    f"ALTER TABLE items ADD COLUMN "
                    f"{column_name} {column_type}"
                )

        # --------------------------------------------------
        # PRICE HISTORY TABLOSU
        # --------------------------------------------------

        conn.execute("""
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                price REAL NOT NULL,
                FOREIGN KEY (item_id) REFERENCES items(id)
            )
        """)

        # source: NULL = gerçek fiyat, 'skinport' = tahmin.
        if "source" not in {
            row["name"] for row in conn.execute("PRAGMA table_info(price_history)")
        }:
            conn.execute("ALTER TABLE price_history ADD COLUMN source TEXT")

        # --------------------------------------------------
        # STEAM CACHE TABLOSU
        # --------------------------------------------------

        conn.execute("""
            CREATE TABLE IF NOT EXISTS steam_cache (
                item_id INTEGER PRIMARY KEY,
                fetched_at TEXT NOT NULL,
                lowest_price TEXT,
                median_price TEXT,
                volume TEXT,
                FOREIGN KEY (item_id) REFERENCES items(id)
            )
        """)

        # --------------------------------------------------
        # PRICE ALERT TABLOSU
        # --------------------------------------------------

        conn.execute("""
            CREATE TABLE IF NOT EXISTS price_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                condition TEXT NOT NULL,
                target_price REAL NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                triggered_at TEXT,
                triggered_price REAL,
                FOREIGN KEY (item_id) REFERENCES items(id)
            )
        """)

        # --------------------------------------------------
        # KALICI BİLDİRİM GEÇMİŞİ
        # --------------------------------------------------

        conn.execute("""
            CREATE TABLE IF NOT EXISTS notification_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id INTEGER NOT NULL UNIQUE,
                item_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                condition TEXT NOT NULL,
                target_price REAL NOT NULL,
                triggered_price REAL NOT NULL,
                triggered_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        # Alarm notu, başlangıç fiyatı ve takip edilmeyen skin alarmları (server/alert_store.py).
        from . import alert_store
        alert_store.migrate(conn)

        # --------------------------------------------------
        # BAŞLANGIÇ SKINLERİ
        # --------------------------------------------------

        # Fiyat 0 = henüz bilinmiyor (ekranda "--"). Eskiden burada uydurma fiyatlar vardı;
        # ilk güncellemeye kadar gerçek sanılıyordu (Howl 1.200 $, gerçeği ~3.700 $).
        target_items = {
            "AK-47 | Redline": 24.50,
            "AWP | Asiimov": 45.00,
            "M4A4 | Howl": 1200.00,
            "USP-S | Kill Confirmed": 49.90,
        }

        for name, placeholder in target_items.items():

            # Eski veritabanında kalan uydurma fiyat: hiç gerçek kaydı yoksa silinir.
            conn.execute("""
                UPDATE items SET price = 0
                WHERE name = ? AND price = ?
                  AND NOT EXISTS (SELECT 1 FROM price_history h WHERE h.item_id = items.id)
            """, (name, placeholder))

            existing = conn.execute(
                "SELECT id FROM items WHERE name = ?",
                (name,)
            ).fetchone()

            if existing is None:
                conn.execute("""
                    INSERT INTO items (name, price, change)
                    VALUES (?, 0, '0.00%')
                """, (name,))

        # --------------------------------------------------
        # ESKİ M4A4 KAYDINI DÜZELT
        # --------------------------------------------------

        old_item = conn.execute("""
            SELECT id FROM items
            WHERE name = 'M4A4 | Desolate Space'
        """).fetchone()

        howl_item = conn.execute("""
            SELECT id FROM items
            WHERE name = 'M4A4 | Howl'
        """).fetchone()

        if old_item and howl_item is None:
            conn.execute("""
                UPDATE items
                SET name = 'M4A4 | Howl'
                WHERE id = ?
            """, (old_item["id"],))


def ensure_history_table():
    with get_connection() as conn:
        steam_history.ensure_table(conn)


ESTIMATE_GAP_DAYS = 21      # son gerçek fiyat bundan eskiyse tahminler seriyi sürdürür


def drop_past_estimates(daily_days, live_rows) -> list:
    """Geçmiş günlerdeki Skinport tahminlerini seriden ayıklar.

    Tahmin gerçek Steam kaydı değildir: yalnızca en son gün (gösterilen fiyat) ya da
    yakında hiç gerçek fiyat yokken (ör. Howl) seride kalır."""
    def day(text):
        return date.fromisoformat(str(text)[:10])

    real = sorted({day(d) for d in daily_days} | {day(r["recorded_at"]) for r in live_rows if not r["source"]})
    last = max((day(r["recorded_at"]) for r in live_rows), default=None)
    kept = []
    for row in live_rows:
        at = day(row["recorded_at"])
        if row["source"] and at != last:
            before = [d for d in real if d <= at]
            if before and (at - before[-1]).days <= ESTIMATE_GAP_DAYS:
                continue
        kept.append(row)
    return kept


def load_item_series(item_id: int):
    """Skini ve birleşik günlük fiyat serisini döndürür; yoksa 404."""

    with get_connection() as conn:
        item = conn.execute(
            "SELECT id, name FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

        if item is None:
            raise HTTPException(
                status_code=404,
                detail="Skin bulunamadı."
            )

        daily_rows = conn.execute("""
            SELECT date, price, volume
            FROM price_daily
            WHERE item_id = ?
            ORDER BY date
        """, (item_id,)).fetchall()

        live_rows = conn.execute("""
            SELECT recorded_at, price, source
            FROM price_history
            WHERE item_id = ?
            ORDER BY recorded_at ASC, id ASC
        """, (item_id,)).fetchall()

    live_rows = drop_past_estimates([row["date"] for row in daily_rows[-400:]], live_rows)
    series = analysis.build_series(
        [(row["date"], row["price"], row["volume"]) for row in daily_rows],
        [(row["recorded_at"], row["price"]) for row in live_rows]
    )

    return item, series


def estimate_days(item_id: int) -> dict:
    """Steam fiyatı alınamayan günlerin Skinport tahminleri: {gün: fiyat}. Gerçek kaydı olan gün girmez."""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT substr(recorded_at, 1, 10) AS day, price, source FROM price_history
            WHERE item_id = ? AND price > 0 ORDER BY recorded_at, id
        """, (item_id,)).fetchall()
        real = {r["day"] for r in rows if not r["source"]} | {r["day"] for r in conn.execute(
            "SELECT substr(date, 1, 10) AS day FROM price_daily WHERE item_id = ?", (item_id,))}
    return {r["day"]: float(r["price"]) for r in rows if r["source"] and r["day"] not in real}


def init_feature_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS inventory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 1,
                buy_price REAL NOT NULL,
                buy_date TEXT,
                note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (item_id) REFERENCES items(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wear_daily (
                base_name TEXT NOT NULL,
                wear TEXT NOT NULL,
                date TEXT NOT NULL,
                price REAL NOT NULL,
                volume INTEGER,
                PRIMARY KEY (base_name, wear, date)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wear_meta (
                base_name TEXT NOT NULL,
                wear TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                status TEXT NOT NULL,
                current_price REAL,
                volume INTEGER,
                has_history INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (base_name, wear)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS fx_cache (
                pair TEXT PRIMARY KEY,
                rate REAL NOT NULL,
                source TEXT,
                fetched_at TEXT NOT NULL
            )
        """)
