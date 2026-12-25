"""Steam'e ulaşılamayınca takip edilen skinler için Skinport'tan güncel fiyat.

Canlı sunucudan (Render) Steam istekleri bazen geçiyor, bazen geçmiyor. Bu
modül, Steam yanıt vermediğinde ve yakın tarihli gerçek fiyat da yoksa, fiyatı Skinport'un 7 günlük
medyanından hesaplar (24 saatte 5-10 satış var; tek günün medyanı %30 oynayabiliyor).

Steam fiyatları Skinport'tan genelde %15-30 yüksektir (Steam bakiyesi nakde
çevrilemez). Grafik ve değişim yüzdeleri kopmasın diye Skinport fiyatı, o
skinin "Steam / Skinport" oranıyla çarpılır. Steam her yanıt verdiğinde oran
o anki iki fiyattan yenilenir (learn_ratio). Kayıtlı oran yoksa ya da son günlerin gerçek
Steam fiyatıyla uyuşmuyorsa oran o fiyattan alınır. Yakın tarihli gerçek fiyat da yoksa:

    oran = son 7 gerçek Steam günlük fiyatının medyanı
           / Skinport'un 30 günlük medyanı (yoksa o günlerin kaydı, o da yoksa güncel fiyat)

Son Steam verisi bir haftadan eskiyse o günlerin Skinport kaydıyla karşılaştırılır;
böylece oran, aradan geçen zamandaki fiyat değişimini içermez. O günlerin kaydı
yoksa ve veri 21 günden eskiyse (ör. M4A4 Howl, Steam'de neredeyse hiç satılmıyor)
oran 1 alınır, yani Skinport fiyatı olduğu gibi kullanılır.
"""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta, timezone

from .db import get_connection

RATIO_MIN, RATIO_MAX = 0.75, 2.0
# Aynı anda görülen iki fiyatta sınır geniş: az satılan eldivenlerde Steam ilanı 2,5 kat olabiliyor.
SEEN_RATIO_MIN, SEEN_RATIO_MAX = 0.5, 3.0
RECENT_STEAM_DAYS = 7
STALE_STEAM_DAYS = 21
FRESH_STEAM_DAYS = 3            # bu kadar yeni gerçek fiyat varsa oran doğrudan ondan alınır
MIN_SNAPS = 3
MARKET_MAX_AGE_HOURS = 24      # bundan eski Skinport tablosu "güncel fiyat" sayılmaz


def init_tables() -> None:
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skinport_ratio (
                item_id INTEGER PRIMARY KEY,
                ratio REAL NOT NULL,
                steam_ref REAL,
                skinport_ref REAL,
                steam_last_date TEXT,
                computed_at TEXT NOT NULL
            )
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(steam_cache)")}
        if "source" not in columns:
            conn.execute("ALTER TABLE steam_cache ADD COLUMN source TEXT")


def _market_row(market_hash_name: str) -> dict | None:
    try:
        from . import market_all
        with get_connection() as conn:
            age = market_all._age_minutes(market_all._meta_get(conn, "market_fetched_at"))
        if age is None or age > MARKET_MAX_AGE_HOURS * 60:
            return None      # ör. tohumdaki günler öncesi: şimdiki zamanla kaydedilmesin
        market_all._load_index()
        return (market_all._state.get("by_name") or {}).get(market_hash_name)
    except Exception:
        return None


def _base_price(row: dict) -> float | None:
    """Tahminin dayandığı Skinport fiyatı: gerçek satış varsa ilan fiyatı kullanılmaz."""
    return row.get("avg_7d") or row.get("avg_30d") or row.get("avg_90d") or row.get("price")


def _steam_reference(conn, item_id: int):
    """Son gerçek Steam günlük fiyatlarının medyanı ve son günü.

    Tahminler (source='skinport') hesaba katılmaz."""
    points = {}
    for r in conn.execute(
            "SELECT substr(recorded_at, 1, 10) AS day, price FROM price_history "
            "WHERE item_id = ? AND price > 0 AND source IS NULL ORDER BY recorded_at DESC LIMIT 14", (item_id,)):
        points.setdefault(r["day"], float(r["price"]))
    for r in conn.execute(
            "SELECT date, price FROM price_daily WHERE item_id = ? AND price > 0 "
            "ORDER BY date DESC LIMIT 14", (item_id,)):
        points.setdefault(r["date"][:10], float(r["price"]))
    if not points:
        return None, None
    days = sorted(points)[-7:]
    return statistics.median(points[d] for d in days), days[-1]


def _skinport_reference(conn, market_hash_name: str, last_day: str, age: int, row: dict) -> float | None:
    if row.get("avg_30d") and age <= RECENT_STEAM_DAYS:
        return row["avg_30d"]
    try:
        start = (date.fromisoformat(last_day) - timedelta(days=6)).isoformat()
        snaps = [float(r["price"]) for r in conn.execute(
            "SELECT price FROM market_snap_daily WHERE market_hash_name = ? "
            "AND date BETWEEN ? AND ? AND price > 0", (market_hash_name, start, last_day))]
    except Exception:
        snaps = []
    month = (row.get("avg_30d") or _base_price(row)) if age <= STALE_STEAM_DAYS else None
    # Tek günün satışı %30 oynayabilir: az kayıt varsa 30 günlük medyan daha güvenilir.
    if snaps and (len(snaps) >= MIN_SNAPS or not month):
        return statistics.median(snaps)
    return month


def _fresh_steam_price(conn, item_id: int):
    """Son günlerde Steam'den gelmiş en yeni gerçek fiyat: (fiyat, gün) ya da None."""
    start = (datetime.now(timezone.utc).date() - timedelta(days=FRESH_STEAM_DAYS - 1)).isoformat()
    r = conn.execute(
        "SELECT substr(recorded_at, 1, 10) AS day, price FROM price_history "
        "WHERE item_id = ? AND price > 0 AND source IS NULL AND substr(recorded_at, 1, 10) >= ? "
        "ORDER BY recorded_at DESC LIMIT 1", (item_id, start)).fetchone()
    return (float(r["price"]), r["day"]) if r else None


def _seen_ratio(steam_price: float, skinport_price: float) -> float:
    return min(SEEN_RATIO_MAX, max(SEEN_RATIO_MIN, steam_price / skinport_price))


def _matches(saved, fresh) -> bool:
    """Kayıtlı oran en az bu gerçek fiyat kadar yeni ve aynı fiyattan mı hesaplanmış?"""
    price, day = fresh
    saved_day = saved["steam_last_date"] or ""
    if saved_day != day:
        return saved_day > day
    steam, skin = float(saved["steam_ref"] or 0), float(saved["skinport_ref"] or 0)
    # Eski sürüm oranı 2'de kesiyordu; öyle kaydedilmiş oran da yeniden hesaplanır.
    return (abs(steam / price - 1) < 0.001 and skin > 0
            and abs(float(saved["ratio"]) / _seen_ratio(steam, skin) - 1) < 0.001)


def ratio_for(item_id: int, market_hash_name: str, row: dict) -> float:
    with get_connection() as conn:
        saved = conn.execute(
            "SELECT ratio, steam_ref, skinport_ref, steam_last_date FROM skinport_ratio WHERE item_id = ?",
            (item_id,)).fetchone()
        # Yedi günün ortancası, fiyat yeni sıçradıysa eski seviyede kalır: başlıkta
        # 279 $, aynı günün grafiğinde 395 $ görünüyordu.
        fresh = _fresh_steam_price(conn, item_id)
        if saved and (fresh is None or _matches(saved, fresh)):
            return float(saved["ratio"])

        ratio, skin_ref = 1.0, None
        steam_ref, last_day = fresh or _steam_reference(conn, item_id)
        if fresh:
            skin_ref = _base_price(row)
            if skin_ref:
                ratio = _seen_ratio(steam_ref, skin_ref)
        elif steam_ref and last_day:
            age = (datetime.now(timezone.utc).date() - date.fromisoformat(last_day)).days
            skin_ref = _skinport_reference(conn, market_hash_name, last_day, age, row)
            if skin_ref:
                ratio = min(RATIO_MAX, max(RATIO_MIN, steam_ref / skin_ref))
        conn.execute(
            "INSERT OR REPLACE INTO skinport_ratio "
            "(item_id, ratio, steam_ref, skinport_ref, steam_last_date, computed_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (item_id, ratio, steam_ref, skin_ref, last_day, datetime.now(timezone.utc).isoformat()))
    return ratio


def learn_ratio(item_id: int, market_hash_name: str, steam_price: float) -> None:
    """Gerçek Steam fiyatı gelince oranı o anki Skinport fiyatıyla yeniler."""
    row = _market_row(market_hash_name)
    if not row or not row.get("price") or not steam_price or steam_price <= 0:
        return
    skin = float(_base_price(row))
    ratio = _seen_ratio(steam_price, skin)
    now = datetime.now(timezone.utc)
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO skinport_ratio "
            "(item_id, ratio, steam_ref, skinport_ref, steam_last_date, computed_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (item_id, ratio, steam_price, skin, now.date().isoformat(), now.isoformat()))


def estimate(item_id: int, market_hash_name: str) -> dict | None:
    """Skinport'a dayalı güncel fiyat (Steam ölçeğinde) ya da None."""
    if not market_hash_name:
        return None
    row = _market_row(market_hash_name)
    if not row or not row.get("price"):
        return None
    ratio = ratio_for(item_id, market_hash_name, row)
    base = float(_base_price(row))
    price = round(base * ratio, 2)
    return {
        "price": price,
        "skinport_price": round(base, 2),
        "ratio": round(ratio, 3),
        "volume": row.get("volume_24h"),
    }


def save(item_id: int, est: dict) -> str:
    """Tahmini fiyatı önbelleğe ve günlük seriye yazar; zaman damgasını döndürür."""
    now_text = datetime.now(timezone.utc).isoformat()
    text = f"${est['price']:,.2f}"
    with get_connection() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO steam_cache
            (item_id, fetched_at, lowest_price, median_price, volume, source)
            VALUES (?, ?, ?, ?, ?, 'skinport')
        """, (item_id, now_text, text, text, str(est.get("volume") or "")))
        conn.execute("UPDATE items SET price = ? WHERE id = ?", (est["price"], item_id))
    return now_text
