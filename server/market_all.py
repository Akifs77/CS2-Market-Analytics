"""Tüm CS2 skinleri için piyasa verisi, akıllı arama ve analiz.

Takip listesindeki birkaç skin Steam'den tek tek izlenir. Bu modül ise
Steam'i yormadan TÜM skinleri kapsar:

  * Skinport'un ücretsiz API'si tek istekte bütün eşyaların son 24 saat /
    7 / 30 / 90 günlük satış özetini (min, max, ortalama, medyan, adet)
    verir. Limit: 5 dakikada 8 istek. Biz en fazla 15 dakikada bir, 2 istek
    atıyoruz (sales/history + items) ve sonucu SQLite'a yazıyoruz.
  * Skin adı, resmi, silahı, nadirliği ByMykel CSGO-API kataloğundan gelir
    (haftada bir yenilenir).
  * Her yenilemede günün fiyatı market_snap_daily tablosuna yazılır; böylece
    zamanla tüm skinler için kendi fiyat geçmişimiz de oluşur.
  * Tek bir skinin derin analizi istenirse (skin penceresi) Steam
    pricehistory talep üzerine, sırayla ve 12 saat önbellekli çekilir.

Not: Skinport cevapları Brotli ile sıkıştırılmış gelir; Python'da
`pip install brotli` gerekir (requirements.txt'e eklendi).
"""

from __future__ import annotations

import copy
import functools
import math
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone, timedelta, date

import requests

import analysis
import market_events
import steam_history

from .db import get_connection

# --------------------------------------------------
# AYARLAR
# --------------------------------------------------

SKINPORT_HISTORY_URL = "https://api.skinport.com/v1/sales/history"
SKINPORT_ITEMS_URL = "https://api.skinport.com/v1/items"
CATALOG_URL = (
    "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"
)

MARKET_REFRESH_MINUTES = 15        # Skinport verisi bu kadar dakika taze sayılır
SKINPORT_MIN_GAP_SECONDS = 2       # iki Skinport isteği arası (limit 8 istek / 5 dk)
FORCE_MIN_SECONDS = 90             # elle YENİLE en sık bu kadar saniyede bir Skinport'a gider
CATALOG_REFRESH_DAYS = 7
SNAPSHOT_KEEP_DAYS = 800           # kendi günlük kayıtlarımızı bu kadar gün tut
DEEP_HISTORY_CACHE_HOURS = 12      # tek skin Steam geçmişi önbelleği
STEAM_MIN_GAP_SECONDS = 4          # talep üzerine Steam geçmişi istekleri arası

WEARS = ["Factory New", "Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred"]
WEAR_SHORT = {"Factory New": "FN", "Minimal Wear": "MW", "Field-Tested": "FT",
              "Well-Worn": "WW", "Battle-Scarred": "BS"}
SHORT_WEAR = {v.lower(): k for k, v in WEAR_SHORT.items()}

HEADERS = {
    "Accept-Encoding": "br",
    "User-Agent": "CS2-Market-Analytics/1.0 (hobby project)",
}

_WEAR_RE = re.compile(r"\s*\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$")

_lock = threading.Lock()          # yenileme aynı anda iki kez çalışmasın
_steam_lock = threading.Lock()    # talep üzerine Steam istekleri sıraya girsin
_state = {
    "last_skinport_call": 0.0,
    "last_steam_call": 0.0,
    "last_error": None,
    "rows": None,          # bellekteki analizli satırlar (liste)
    "by_name": None,       # market_hash_name -> satır
    "bases": None,         # temel skin adı -> arama kaydı
    "loaded_at": None,     # DB'den belleğe yüklenme zamanı (fetched_at)
}


def brotli_available() -> bool:
    try:
        import brotli  # noqa: F401
        return True
    except ImportError:
        try:
            import brotlicffi  # noqa: F401
            return True
        except ImportError:
            return False


# --------------------------------------------------
# TABLOLAR
# --------------------------------------------------


def init_market_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skin_catalog (
                base_name TEXT PRIMARY KEY,
                weapon TEXT,
                category TEXT,
                rarity TEXT,
                rarity_color TEXT,
                image TEXT,
                stattrak INTEGER NOT NULL DEFAULT 0,
                souvenir INTEGER NOT NULL DEFAULT 0,
                min_float REAL,
                max_float REAL,
                collection TEXT,
                crate TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS market_items (
                market_hash_name TEXT PRIMARY KEY,
                base_name TEXT NOT NULL,
                wear TEXT,
                variant TEXT NOT NULL,
                min_price REAL,
                suggested_price REAL,
                quantity INTEGER,
                h24_avg REAL, h24_med REAL, h24_vol INTEGER,
                d7_avg REAL, d7_med REAL, d7_vol INTEGER,
                d30_avg REAL, d30_med REAL, d30_min REAL, d30_max REAL, d30_vol INTEGER,
                d90_avg REAL, d90_med REAL, d90_vol INTEGER,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_market_items_base ON market_items(base_name)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS market_snap_daily (
                market_hash_name TEXT NOT NULL,
                date TEXT NOT NULL,
                price REAL NOT NULL,
                volume INTEGER,
                PRIMARY KEY (market_hash_name, date)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS market_meta (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)


def _meta_get(conn, key):
    row = conn.execute("SELECT value FROM market_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _meta_set(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO market_meta (key, value) VALUES (?, ?)", (key, value))


def _age_minutes(text):
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - moment).total_seconds() / 60


# --------------------------------------------------
# İSİM ÇÖZÜMLEME
# --------------------------------------------------


def parse_market_name(market_hash_name: str):
    """'★ StatTrak™ Karambit | Fade (Factory New)' ->
    ('★ Karambit | Fade', 'Factory New', 'stattrak')."""

    name = market_hash_name.strip()
    wear = None
    match = _WEAR_RE.search(name)
    if match:
        wear = match.group(1)
        name = name[:match.start()].strip()

    variant = "normal"
    if "StatTrak™ " in name:
        variant = "stattrak"
        name = name.replace("StatTrak™ ", "")
    elif name.startswith("Souvenir "):
        variant = "souvenir"
        name = name[len("Souvenir "):]

    return name.strip(), wear, variant


def build_market_name(base_name: str, wear: str | None, variant: str) -> str:
    name = base_name
    if variant == "stattrak":
        if name.startswith("★ "):
            name = "★ StatTrak™ " + name[2:]
        else:
            name = "StatTrak™ " + name
    elif variant == "souvenir":
        name = "Souvenir " + name
    return f"{name} ({wear})" if wear else name


# --------------------------------------------------
# DIŞ VERİ: KATALOG + SKINPORT
# --------------------------------------------------


def refresh_catalog(force: bool = False) -> int:
    """ByMykel kataloğunu indirip skin_catalog tablosuna yazar."""

    with get_connection() as conn:
        last = _meta_get(conn, "catalog_fetched_at")
        count = conn.execute("SELECT COUNT(*) FROM skin_catalog").fetchone()[0]

    age = _age_minutes(last)
    if not force and count > 0 and age is not None and age < CATALOG_REFRESH_DAYS * 24 * 60:
        return count

    response = requests.get(CATALOG_URL, timeout=60, headers={"User-Agent": HEADERS["User-Agent"]})
    response.raise_for_status()
    data = response.json()

    rows = {}
    for skin in data:
        name = (skin.get("name") or "").strip()
        if not name or name in rows:
            continue  # Doppler fazları aynı adla tekrar eder: ilkini al
        collections = skin.get("collections") or []
        crates = skin.get("crates") or []
        rows[name] = (
            name,
            (skin.get("weapon") or {}).get("name"),
            (skin.get("category") or {}).get("name"),
            (skin.get("rarity") or {}).get("name"),
            (skin.get("rarity") or {}).get("color"),
            skin.get("image"),
            1 if skin.get("stattrak") else 0,
            1 if skin.get("souvenir") else 0,
            skin.get("min_float"),
            skin.get("max_float"),
            collections[0]["name"] if collections else None,
            crates[0]["name"] if crates else None,
        )

    with get_connection() as conn:
        conn.execute("DELETE FROM skin_catalog")
        conn.executemany("""
            INSERT INTO skin_catalog (base_name, weapon, category, rarity, rarity_color,
                image, stattrak, souvenir, min_float, max_float, collection, crate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, list(rows.values()))
        _meta_set(conn, "catalog_fetched_at", datetime.now(timezone.utc).isoformat())

    _state["loaded_at"] = None  # bellek dizinini yeniden kur
    return len(rows)


def _skinport_get(url: str):
    wait = SKINPORT_MIN_GAP_SECONDS - (time.time() - _state["last_skinport_call"])
    if wait > 0:
        time.sleep(wait)
    _state["last_skinport_call"] = time.time()
    response = requests.get(
        url,
        params={"app_id": 730, "currency": "USD"},
        headers=HEADERS,
        timeout=60,
    )
    if response.status_code == 429:
        raise RuntimeError("Skinport istek limiti doldu, birkaç dakika sonra tekrar denenecek.")
    if response.status_code == 406:
        raise RuntimeError("Skinport Brotli sıkıştırması istiyor: 'pip install brotli' çalıştırın.")
    response.raise_for_status()
    try:
        return response.json()
    except ValueError:
        if not brotli_available():
            raise RuntimeError("Skinport cevabı çözülemedi: 'pip install brotli' çalıştırın.")
        raise


def _friendly_error(error: Exception) -> str:
    """Ham istisna metnini (proxy/URL ayrıntıları) kullanıcıya göstermeden kısa bir mesaja çevirir."""
    if isinstance(error, (requests.ConnectionError, requests.Timeout)):
        return "Skinport'a bağlanılamadı, birkaç dakika sonra tekrar denenecek."
    if isinstance(error, requests.HTTPError):
        code = getattr(error.response, "status_code", "?")
        return f"Skinport hata verdi (HTTP {code}), birkaç dakika sonra tekrar denenecek."
    if isinstance(error, RuntimeError):
        return str(error)[:160]
    return "Skinport verisi alınamadı, birkaç dakika sonra tekrar denenecek."


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def refresh_market(force: bool = False) -> dict:
    """Skinport'tan tüm skinlerin satış özetini çekip market_items'a yazar."""

    # Başka bir yenileme sürüyorsa bekleme: hemen dön (istekler asılı kalmasın).
    if not _lock.acquire(blocking=False):
        return {"refreshed": False, "loading": True}
    try:
        return _refresh_market_locked(force)
    finally:
        _lock.release()


def _refresh_market_locked(force: bool) -> dict:
    if True:
        with get_connection() as conn:
            last = _meta_get(conn, "market_fetched_at")
        age = _age_minutes(last)
        # Bilgisayar saati kayıksa yaş negatif çıkabilir: eski say.
        if age is not None and age < 0:
            age = None
        if not force and age is not None and age < MARKET_REFRESH_MINUTES:
            return {"refreshed": False, "fetched_at": last}
        if time.time() - _state.get("last_attempt", 0) < FORCE_MIN_SECONDS:
            return {"refreshed": False, "fetched_at": last, "throttled": True}
        _state["last_attempt"] = time.time()

        try:
            refresh_catalog()
        except Exception as error:  # katalog olmadan da devam edilebilir
            print(f"Skin kataloğu yenilenemedi: {error}")

        with get_connection() as conn:
            catalog = {row["base_name"] for row in conn.execute("SELECT base_name FROM skin_catalog")}

        # Kasalar / kapsüller aynı Skinport cevabından ayrılır (ekstra istek yok).
        from . import cases
        try:
            cases.refresh_case_catalog()
        except Exception as error:
            print(f"Kasa kataloğu yenilenemedi: {error}")
        case_names = cases.case_names()

        try:
            history = _skinport_get(SKINPORT_HISTORY_URL)
            try:
                listings = _skinport_get(SKINPORT_ITEMS_URL)
            except Exception as error:
                print(f"Skinport items alınamadı (özet yine de kaydedilecek): {error}")
                listings = []
        except Exception as error:
            message = _friendly_error(error)
            _state["last_error"] = message
            with get_connection() as conn:
                _meta_set(conn, "market_last_error", message)
            raise

        now_text = datetime.now(timezone.utc).isoformat()
        today = datetime.now(timezone.utc).date().isoformat()

        listing_by_name = {}
        for entry in listings or []:
            if entry.get("version"):
                continue  # Doppler fazları gibi sürümleri ayrı tutmuyoruz
            listing_by_name[entry.get("market_hash_name")] = entry

        rows = []
        snaps = []
        case_entries = []
        version_entries = []
        for entry in history or []:
            if entry.get("version"):
                version_entries.append(entry)  # Doppler fazları: pros.store_versions
                continue
            mhn = entry.get("market_hash_name") or ""
            if cases.is_container(mhn, case_names):
                case_entries.append(entry)
                continue
            base, wear, variant = parse_market_name(mhn)
            if catalog and base not in catalog:
                continue  # yalnızca silah/bıçak/eldiven skinleri
            h24 = entry.get("last_24_hours") or {}
            d7 = entry.get("last_7_days") or {}
            d30 = entry.get("last_30_days") or {}
            d90 = entry.get("last_90_days") or {}
            listing = listing_by_name.get(mhn) or {}
            row = (
                mhn, base, wear, variant,
                _num(listing.get("min_price")), _num(listing.get("suggested_price")),
                _int(listing.get("quantity")),
                _num(h24.get("avg")), _num(h24.get("median")), _int(h24.get("volume")),
                _num(d7.get("avg")), _num(d7.get("median")), _int(d7.get("volume")),
                _num(d30.get("avg")), _num(d30.get("median")), _num(d30.get("min")),
                _num(d30.get("max")), _int(d30.get("volume")),
                _num(d90.get("avg")), _num(d90.get("median")), _int(d90.get("volume")),
                now_text,
            )
            rows.append(row)
            snap_price = _num(h24.get("median")) or _num(d7.get("median"))
            if snap_price:
                snaps.append((mhn, today, snap_price, _int(h24.get("volume"))))

        if not rows:
            raise RuntimeError("Skinport boş veri döndürdü.")

        with get_connection() as conn:
            conn.execute("DELETE FROM market_items")
            conn.executemany(f"""
                INSERT OR REPLACE INTO market_items VALUES ({", ".join(["?"] * 22)})
            """, rows)
            conn.executemany("""
                INSERT OR REPLACE INTO market_snap_daily (market_hash_name, date, price, volume)
                VALUES (?, ?, ?, ?)
            """, snaps)
            cutoff = (datetime.now(timezone.utc).date() - timedelta(days=SNAPSHOT_KEEP_DAYS)).isoformat()
            conn.execute("DELETE FROM market_snap_daily WHERE date < ?", (cutoff,))
            _meta_set(conn, "market_fetched_at", now_text)
            _meta_set(conn, "market_last_error", "")

        try:
            cases.store_market(case_entries, listing_by_name, now_text, today)
        except Exception as error:
            print(f"Kasa fiyatları kaydedilemedi: {error}")

        try:
            from . import pros  # döngüsel içe aktarmayı önlemek için burada
            pros.store_versions(version_entries, now_text)
        except Exception as error:
            print(f"Doppler faz fiyatları kaydedilemedi: {error}")

        _state["last_error"] = None
        _state["loaded_at"] = None
        return {"refreshed": True, "fetched_at": now_text, "count": len(rows)}


# --------------------------------------------------
# ANALİZ (satış özetlerinden)
# --------------------------------------------------


def _bucket(avg_long, vol_long, avg_short, vol_short):
    """Uzun pencereden kısa pencereyi çıkarıp aradaki dönemin ortalamasını bulur.
    Örn. 30 günlük ortalama ve 7 günlük ortalamadan '8-30 gün önce' ortalaması."""
    if not avg_long or not vol_long:
        return None, 0
    if not avg_short or not vol_short:
        return avg_long, vol_long
    rest = vol_long - vol_short
    if rest <= 0:
        return None, 0
    value = (avg_long * vol_long - avg_short * vol_short) / rest
    if value <= 0:
        return None, 0
    return value, rest


def _pct(new, old):
    if not new or not old:
        return None
    return round((new / old - 1) * 100, 2)


_EVENT_CACHE: dict = {}


def _quick_event_factor(category: str, horizon: int):
    """Skinport hızlı tahmini için olay etkisi (sadece skin türüne göre varsayım).
    Gün + tür + ufuk başına önbelleklenir (16 bin satırda tekrar hesaplanmaz)."""
    today = datetime.now(timezone.utc).date()
    key = (today, category, horizon)
    hit = _EVENT_CACHE.get(key)
    if hit is None:
        if len(_EVENT_CACHE) > 200:
            _EVENT_CACHE.clear()
        up = market_events.upcoming_effects(today, horizon, category, {})
        hit = (up["log_factors"][-1] if up["log_factors"] else 0.0, up["sigma_mult"])
        _EVENT_CACHE[key] = hit
    return hit


def analyze_row(r: dict) -> dict:
    """Bir skinin satış özetinden fiyat, trend, oynaklık, tahmin ve sinyal üretir."""

    h24_vol = r.get("h24_vol") or 0
    price = (
        (r.get("h24_med") if h24_vol >= 1 else None)
        or r.get("d7_med") or r.get("min_price") or r.get("d30_med") or r.get("d90_med")
    )

    # Çakışmayan dönemler: [son 24s] [1-7 gün] [7-30 gün] [30-90 gün]
    b0, v0 = (r.get("h24_avg"), h24_vol) if h24_vol else (None, 0)
    b1, v1 = _bucket(r.get("d7_avg"), r.get("d7_vol"), r.get("h24_avg"), h24_vol)
    b2, v2 = _bucket(r.get("d30_avg"), r.get("d30_vol"), r.get("d7_avg"), r.get("d7_vol"))
    b3, v3 = _bucket(r.get("d90_avg"), r.get("d90_vol"), r.get("d30_avg"), r.get("d30_vol"))

    change_7d = _pct(r.get("d7_avg"), b2) if r.get("d7_vol") else None
    # Ortalamalar tek tük aşırı satışlarla bozulabilir (ör. nadir desen, çıkartmalı ürün).
    # Medyanlarla bakılan değişim çok farklıysa medyana güven.
    change_7d_med = None
    if r.get("d7_med") and r.get("d30_med") and (r.get("d7_vol") or 0) >= 2:
        change_7d_med = _pct(r["d7_med"], r["d30_med"])
    if change_7d is not None and change_7d_med is not None:
        if abs(change_7d - change_7d_med) > max(15.0, abs(change_7d_med) * 0.75):
            change_7d = change_7d_med
    change_30d = _pct(r.get("d30_avg"), b3) if r.get("d30_vol") else None
    change_24h = _pct(r.get("h24_avg"), b1) if h24_vol else None
    # Aynı medyan kontrolü 24 saat ve 30 gün için de (ör. Redline: 24 saatte tek bir
    # $58'lik satış ortalamayı şişirip -%5 gösteriyordu; medyanlar yatay).
    if change_24h is not None and r.get("h24_med") and r.get("d7_med") and h24_vol >= 3:
        med = _pct(r["h24_med"], r["d7_med"])
        if med is not None and abs(change_24h - med) > max(10.0, abs(med) * 0.75):
            change_24h = med
    if change_30d is not None and r.get("d30_med") and r.get("d90_med") and (r.get("d30_vol") or 0) >= 3:
        med = _pct(r["d30_med"], r["d90_med"])
        if med is not None and abs(change_30d - med) > max(15.0, abs(med) * 0.75):
            change_30d = med

    vol30 = r.get("d30_vol") or 0
    per_day = vol30 / 30
    if per_day >= 10:
        liquidity = "high"
    elif per_day >= 1:
        liquidity = "medium"
    elif vol30 > 0:
        liquidity = "low"
    else:
        liquidity = "none"

    # Oynaklık: 30 günlük min-max aralığından kaba günlük sapma.
    # Tek tük aşırı satışlar (nadir desen, çıkartma) aralığı bozmasın: medyanın
    # 3 katından yüksek / üçte birinden düşük uçlar kırpılır.
    lo30, hi30 = r.get("d30_min"), r.get("d30_max")
    med30 = r.get("d30_med")
    range_trimmed = False
    if med30 and hi30 and hi30 > 3 * med30:
        hi30, range_trimmed = 3 * med30, True
    if med30 and lo30 and lo30 < med30 / 3:
        lo30, range_trimmed = med30 / 3, True
    sigma = None
    if lo30 and hi30 and hi30 > lo30:
        sigma = math.log(hi30 / lo30) / (4 * math.sqrt(30))
        sigma = min(max(sigma, 0.004), 0.08)

    # Trend: dönem ortalamalarına hacim ağırlıklı log-doğrusal eğim.
    points = [(p, a, v) for p, a, v in (
        (b0, -0.5, v0), (b1, -4.0, v1), (b2, -18.5, v2), (b3, -60.0, v3)
    ) if p and v]
    slope = None
    if len(points) >= 2:
        weights = [math.sqrt(v) for _, _, v in points]
        xs = [a for _, a, _ in points]
        ys = [math.log(p) for p, _, _ in points]
        sw = sum(weights)
        mx = sum(w * x for w, x in zip(weights, xs)) / sw
        my = sum(w * y for w, y in zip(weights, ys)) / sw
        sxx = sum(w * (x - mx) ** 2 for w, x in zip(weights, xs))
        if sxx > 0:
            slope = sum(w * (x - mx) * (y - my) for w, x, y in zip(weights, xs, ys)) / sxx

    forecast = None
    if price and slope is not None:
        damp = 0.5  # trendin yarısı devam eder varsayımı (aşırı iyimserliği önler)
        category = market_events.item_category(r.get("market_hash_name"))
        def project(h):
            trend = math.exp(slope * damp * h) - 1
            trend = max(min(trend, 0.35), -0.35)
            ev_log, ev_sigma = _quick_event_factor(category, h)
            change = (1 + trend) * math.exp(ev_log) - 1
            mid = price * (1 + change)
            spread = 1.645 * (sigma or 0.03) * math.sqrt(h) * ev_sigma
            return {
                "price": round(mid, 2),
                "low": round(mid * math.exp(-spread), 2),
                "high": round(mid * math.exp(spread), 2),
                "change": round(change * 100, 2),
                "trend_change": round(trend * 100, 2),
                "event_change": round((math.exp(ev_log) - 1) * 100, 2),
            }
        if vol30 >= 60 and len(points) >= 3:
            confidence = "high"
        elif vol30 >= 15 and len(points) >= 3:
            confidence = "medium"
        else:
            confidence = "low"
        forecast = {"d7": project(7), "d30": project(30), "confidence": confidence,
                    "slope_per_day": round(slope, 6), "periods": len(points),
                    "sigma": round(sigma, 5) if sigma else None}

    # Sinyal: pozitif = ucuz görünüyor (mevcut site sinyaliyle aynı yön).
    score = 0.0
    factors = []
    ref30 = r.get("d30_med") or r.get("d30_avg")
    ref90 = r.get("d90_med") or r.get("d90_avg")
    if price and ref30:
        dev = (price / ref30 - 1) * 100
        pts = 1.5 if dev <= -12 else 0.75 if dev <= -5 else -1.5 if dev >= 12 else -0.75 if dev >= 5 else 0
        score += pts
        factors.append({"key": "vs30", "value": round(dev, 1), "points": pts})
    if price and ref90:
        dev = (price / ref90 - 1) * 100
        pts = 1.0 if dev <= -15 else 0.5 if dev <= -6 else -1.0 if dev >= 15 else -0.5 if dev >= 6 else 0
        score += pts
        factors.append({"key": "vs90", "value": round(dev, 1), "points": pts})
    if forecast:
        ch = forecast["d30"]["change"]
        pts = 1.0 if ch >= 5 else 0.5 if ch >= 2 else -1.0 if ch <= -5 else -0.5 if ch <= -2 else 0
        if forecast["confidence"] == "low":
            pts /= 2
        score += pts
        factors.append({"key": "forecast", "value": ch, "points": pts})
    if liquidity in ("low", "none"):
        score *= 0.5
    score = round(score, 2)
    signal_key = "cheap" if score >= 1.25 else "expensive" if score <= -1.25 else "neutral"
    if liquidity == "none" or not price:
        signal_key = "unknown"

    trend_key = "flat"
    if change_7d is not None:
        if change_7d >= 3:
            trend_key = "up"
        elif change_7d <= -3:
            trend_key = "down"

    # Önem puanı: hem çok işlem gören hem değerli skinler üstte (Redline, Asiimov, bıçaklar...)
    importance = 0.0
    if price and vol30:
        importance = round(1.5 * math.log10(1 + (r.get("d90_vol") or 0) / 3 + vol30) + 0.9 * math.log10(1 + price), 3)

    return {
        "price": round(price, 2) if price else None,
        "importance": importance,
        "change_24h": change_24h,
        "change_7d": change_7d,
        "change_30d": change_30d,
        "volume_24h": h24_vol,
        "volume_7d": r.get("d7_vol") or 0,
        "volume_30d": vol30,
        "volume_90d": r.get("d90_vol") or 0,
        "liquidity": liquidity,
        "volatility": round(sigma * math.sqrt(30) * 100, 1) if sigma else None,
        "forecast": forecast,
        "signal": {"key": signal_key, "score": score, "factors": factors},
        "trend": trend_key,
        "listings": r.get("quantity") or 0,
        "min_price": r.get("min_price"),
        "suggested_price": r.get("suggested_price"),
        "range_30d": [round(lo30, 2) if lo30 else None, round(hi30, 2) if hi30 else None],
        "range_30d_trimmed": range_trimmed,
        "range_30d_raw": [r.get("d30_min"), r.get("d30_max")],
        # "ortalama" yerine medyan: tek bir pahalı satış ortalamayı ikiye katlayabiliyor.
        "avg_7d": r.get("d7_med") or r.get("d7_avg"),
        "avg_30d": r.get("d30_med") or r.get("d30_avg"),
        "avg_90d": r.get("d90_med") or r.get("d90_avg"),
    }


# --------------------------------------------------
# BELLEK DİZİNİ + AKILLI ARAMA
# --------------------------------------------------

# Türkçe / kısa takma adlar -> aranacak kelime
ALIASES = {
    "deagle": "desert eagle", "deag": "desert eagle", "kelebek": "butterfly",
    "bicak": "knife", "bıçak": "knife", "eldiven": "gloves", "eldivenler": "gloves",
    "sargi": "wraps", "sargı": "wraps", "karambit": "karambit", "bayo": "bayonet",
    "m4": "m4", "ak": "ak47", "usp": "usps", "m4a1": "m4a1s", "glock": "glock18",
    "cz": "cz75auto", "dualies": "dual berettas", "tec9": "tec9", "five7": "fiveseven",
    "57": "fiveseven", "scout": "ssg 08", "krieg": "sg 553", "aug": "aug",
    "kasa": "case", "hatira": "souvenir", "hatıra": "souvenir",
    "shadow": "shadow daggers", "huntsman": "huntsman", "flip": "flip",
    # topluluk kısaltmaları
    "bfk": "butterfly knife", "dlore": "dragon lore", "tt": "tiger tooth", "ch": "case hardened",
    "mf": "marble fade", "gd": "gamma doppler", "kc": "kill confirmed", "hb": "hyper beast",
    "ump": "ump45", "mac": "mac10", "galil": "galil",
}
VARIANT_WORDS = {
    "st": "stattrak", "stat": "stattrak", "stattrak": "stattrak", "stattrak™": "stattrak",
    "souvenir": "souvenir", "hatira": "souvenir", "hatıra": "souvenir",
}
WEAR_WORDS = {
    "fn": "Factory New", "mw": "Minimal Wear", "ft": "Field-Tested",
    "ww": "Well-Worn", "bs": "Battle-Scarred",
    "fabrika": "Factory New", "yeni": "Factory New",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    text = text.replace("ı", "i").replace("™", "").replace("★", " ")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[|()\[\]]", " ", text)
    text = re.sub(r"(?<=[a-z0-9])-(?=[a-z0-9])", "", text)  # ak-47 -> ak47
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _edit_distance(a: str, b: str, limit: int) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            current.append(value)
            best = min(best, value)
        if best > limit:
            return limit + 1
        previous = current
    return previous[-1]


def _token_score(q: str, tokens: list[str], joined: str) -> float:
    best = 0.0
    for tok in tokens:
        if tok == q:
            return 3.0
        if tok.startswith(q):
            best = max(best, 2.2 if len(q) >= 2 else 1.2)
        elif len(q) >= 3 and q in tok:
            best = max(best, 1.5)
    if best:
        return best
    if len(q) >= 3 and q in joined:
        return 1.3
    if len(q) >= 4:
        for tok in tokens:
            if _fuzzy_hit(q, tok):
                return 0.9
    return 0.0


@functools.lru_cache(maxsize=200_000)
def _fuzzy_hit(q: str, tok: str) -> bool:
    """Yazım hatası toleransı (q, tok) çifti için bir kez hesaplanır: aynı silah/skin
    kelimesi yüzlerce skinde geçtiği için arama ve AI sorularında büyük hız kazancı."""
    if len(tok) < 2 or not (q[0] == tok[0] or q[1] == tok[1] or q[0] == tok[1] or q[1] == tok[0]):
        return False   # 1 harf hatası ilk iki harfin ikisini birden bozamaz: hızlı ele
    limit = 1 if len(q) < 7 else 2
    target = tok[:len(q) + 1] if len(tok) > len(q) + 1 else tok
    return _edit_distance(q, target, limit) <= limit


def parse_query(query: str):
    """Sorgudan aşınma ve StatTrak/Souvenir kelimelerini ayıklar."""
    words = normalize(query).split()
    wear = None
    variant = None
    rest = []
    raw = str(query or "").lower()
    for long_wear in WEARS:
        if long_wear.lower() in raw:
            wear = long_wear
    for word in words:
        if word in WEAR_WORDS and (word not in ("yeni",) or wear is None):
            wear = WEAR_WORDS[word]
            continue
        if word in VARIANT_WORDS:
            variant = VARIANT_WORDS[word]
            continue
        if word in ALIASES:
            rest.extend(normalize(ALIASES[word]).split())
            continue
        rest.append(word)
    if wear:
        for part in normalize(wear).split():
            if part in rest:
                rest.remove(part)
    return rest, wear, variant


_STEAM_SIZE_RE = re.compile(r"/\d+fx\d+f?$")


def sized_image(url, size: str = "256fx192f"):
    """Steam görsel adresine boyut ekler. Çıplak adres 512x384 PNG döndürür
    (~100-200 KB); sitede en büyük gösterim ~240x170 olduğundan 256x192 yeter
    (~4 kat daha az veri). Boyutu olan ya da Steam dışı adreslere dokunmaz."""
    if not url or "/economy/image/" not in url or _STEAM_SIZE_RE.search(url):
        return url
    return url.rstrip("/") + "/" + size


def _memo(name, fn, *args):
    """Bellek dizini değişmedikçe (loaded_at) aynı sonucu döndürür.
    Haftanın skinleri / piyasa özeti her istekte 16 bin satırı yeniden sıralamasın."""
    key = (name, args)
    cache = _state.setdefault("memo", {})
    stamp = _state.get("loaded_at")
    hit = cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    value = fn(*args)
    if len(cache) > 200:
        cache.clear()
    cache[key] = (stamp, value)
    return value


def _load_index(force: bool = False):
    """market_items + skin_catalog'u okuyup analizli satırları belleğe alır."""

    with get_connection() as conn:
        fetched_at = _meta_get(conn, "market_fetched_at")
        catalog_at = _meta_get(conn, "catalog_fetched_at")
        tracked_stamp = tuple(conn.execute("SELECT COUNT(*), MAX(id) FROM items").fetchone())
    stamp = f"{fetched_at}|{catalog_at}|{tracked_stamp}"

    if not force and _state["rows"] is not None and _state["loaded_at"] == stamp:
        return

    with get_connection() as conn:
        catalog = {row["base_name"]: dict(row) for row in conn.execute("SELECT * FROM skin_catalog")}
        items = [dict(row) for row in conn.execute("SELECT * FROM market_items")]
        tracked = {
            row["market_hash_name"]: row["id"]
            for row in conn.execute("SELECT id, market_hash_name FROM items WHERE market_hash_name IS NOT NULL")
        }
    for info in catalog.values():
        info["image"] = sized_image(info.get("image"))

    rows = []
    by_name = {}
    bases = {}
    for item in items:
        info = catalog.get(item["base_name"], {})
        analysed = analyze_row(item)
        row = {
            "market_hash_name": item["market_hash_name"],
            "base_name": item["base_name"],
            "wear": item["wear"],
            "wear_short": WEAR_SHORT.get(item["wear"] or "", ""),
            "variant": item["variant"],
            "weapon": info.get("weapon"),
            "category": info.get("category"),
            "rarity": info.get("rarity"),
            "rarity_color": info.get("rarity_color"),
            "image": info.get("image"),
            "tracked_id": tracked.get(item["market_hash_name"]),
            **analysed,
        }
        rows.append(row)
        by_name[row["market_hash_name"]] = row
        base = bases.get(item["base_name"])
        if base is None:
            norm = normalize(item["base_name"])
            weapon_norm = normalize(info.get("weapon") or "")
            category_norm = normalize(info.get("category") or "")
            tokens = sorted(set(norm.split() + weapon_norm.split() + category_norm.split()))
            base = bases[item["base_name"]] = {
                "base_name": item["base_name"],
                "tokens": tokens,
                "joined": norm.replace(" ", ""),
                "variants": [],
            }
        base["variants"].append(row)

    # Katalogda olup Skinport'ta hiç satılmayan skinler de aramada çıksın.
    for name, info in catalog.items():
        if name in bases:
            continue
        norm = normalize(name)
        tokens = sorted(set(norm.split() + normalize(info.get("weapon") or "").split()
                            + normalize(info.get("category") or "").split()))
        bases[name] = {"base_name": name, "tokens": tokens, "joined": norm.replace(" ", ""),
                       "variants": [], "info": info}

    for base in bases.values():
        base["volume"] = sum(v["volume_30d"] for v in base["variants"])
        base["importance"] = max((v.get("importance") or 0 for v in base["variants"]), default=0)

    _state["rows"] = rows
    _state["by_name"] = by_name
    _state["bases"] = bases
    _state["catalog"] = catalog
    _state["loaded_at"] = stamp


FAIL_BACKOFF_SECONDS = 5 * 60


def _try_refresh():
    try:
        refresh_market()
    except Exception as error:
        _state["last_fail"] = time.time()
        print(f"Tüm skin verisi yenilenemedi: {error}")


def ensure_data(allow_fetch: bool = True):
    """Veri hiç yoksa ilk istekte çeker. Veri varsa isteği bekletmez:
    eskiyse yenilemeyi arka planda başlatır. Hata sonrası 5 dk bekler."""
    now = time.time()
    if (allow_fetch and now - _state.get("last_fail", 0) > FAIL_BACKOFF_SECONDS
            and now - _state.get("last_stale_check", 0) > 15):
        _state["last_stale_check"] = now   # sayfa açılışındaki 6-7 istek aynı kontrolü tekrarlamasın
        with get_connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM market_items").fetchone()[0]
            age = _age_minutes(_meta_get(conn, "market_fetched_at"))
        stale = count == 0 or age is None or age < 0 or age >= MARKET_REFRESH_MINUTES
        # İsteği asla bekletme: yenilemeyi arka planda başlat, eldekini döndür.
        if stale and not _lock.locked():
            threading.Thread(target=_try_refresh, daemon=True).start()
    _load_index()


_search_cache: dict = {}
_SEARCH_CACHE_MAX = 512


def search(query: str, limit: int = 8, wear: str | None = None, variant: str | None = None):
    """Hata toleranslı, takma adlı, resimli otomatik tamamlama sonuçları.
    Aynı sorgu (veri değişmedikçe) önbellekten gelir: arama kutusu ve AI asistanı
    her harfte / her soruda binlerce skini baştan puanlamasın."""

    _load_index()
    key = (query, limit, wear, variant, _state.get("loaded_at"))
    hit = _search_cache.get(key)
    if hit is not None:
        return copy.deepcopy(hit)
    result = _search(query, limit, wear, variant)
    if len(_search_cache) >= _SEARCH_CACHE_MAX:
        _search_cache.clear()
    _search_cache[key] = result
    return copy.deepcopy(result)


def _search(query: str, limit: int = 8, wear: str | None = None, variant: str | None = None):
    words, q_wear, q_variant = parse_query(query)
    wear = wear or q_wear
    variant = variant or q_variant
    bases = _state["bases"] or {}

    scored = []
    for base in bases.values():
        if words:
            total = 0.0
            for word in words:
                s = _token_score(word, base["tokens"], base["joined"])
                if s == 0:
                    total = -1
                    break
                total += s
            if total < 0:
                continue
            # tam ifade bonusu
            if " ".join(words) in normalize(base["base_name"]):
                total += 1.5
            # Adında sorulmayan fazladan kelime olan skinler biraz geriye: "talon fade"
            # -> Talon Knife | Fade, Marble Fade değil.
            skin_toks = base.get("_skin_tokens")
            if skin_toks is None:
                name = base["base_name"]
                skin_toks = base["_skin_tokens"] = normalize(name.split("|", 1)[1]).split() if "|" in name else []
            if skin_toks:
                extra = sum(1 for tok in skin_toks
                            if not any(tok == w or tok.startswith(w) or (len(w) >= 4 and _fuzzy_hit(w, tok)) for w in words))
                total -= 0.25 * extra
            else:
                total -= 0.6   # skin adı olmayan "vanilla" bıçak, adı geçen skinlerin önüne geçmesin
        else:
            if not (wear or variant):
                continue
            total = 0.1
        # Popüler ve değerli skinler (önem puanı) eşit eşleşmelerde üste çıkar.
        popularity = base.get("importance") or math.log10(1 + base.get("volume", 0))
        scored.append((total + popularity * 0.3, base))

    scored.sort(key=lambda pair: pair[0], reverse=True)

    results = []
    for score, base in scored:
        variants = base["variants"]
        want_variant = variant or "normal"
        pool = [v for v in variants if v["variant"] == want_variant] or (
            [] if variant else variants
        )
        if variant and not pool and variants:
            continue
        wears = sorted(
            [{"wear": v["wear"], "short": v["wear_short"], "price": v["price"],
              "market_hash_name": v["market_hash_name"]}
             for v in pool if v["wear"]],
            key=lambda w: WEARS.index(w["wear"]) if w["wear"] in WEARS else 9,
        )
        prices = [v["price"] for v in pool if v["price"]]
        if wear:
            pool_w = [v for v in pool if v["wear"] == wear]
            if not pool_w and variants:
                continue
            pool = pool_w
        info = base.get("info") or (_state.get("catalog") or {}).get(base["base_name"], {})
        best = max(pool, key=lambda v: (v["volume_30d"], v["price"] or 0)) if pool else None
        results.append({
            "base_name": base["base_name"],
            "market_hash_name": best["market_hash_name"] if best else None,
            "wear": best["wear"] if best else None,
            "variant": best["variant"] if best else want_variant,
            "price": best["price"] if best else None,
            "change_7d": best["change_7d"] if best else None,
            "price_min": min(prices) if prices else None,
            "price_max": max(prices) if prices else None,
            "image": (best or {}).get("image") or info.get("image"),
            "weapon": (best or {}).get("weapon") or info.get("weapon"),
            "rarity": (best or {}).get("rarity") or info.get("rarity"),
            "rarity_color": (best or {}).get("rarity_color") or info.get("rarity_color"),
            "wears": wears,
            "tracked_id": best["tracked_id"] if best else None,
            "score": round(score, 2),
        })
        if len(results) >= limit:
            break

    return {"query": query, "wear": wear, "variant": variant, "results": results}


SORT_KEYS = {
    "importance": lambda r: r.get("importance") or 0,
    "volume": lambda r: r["volume_30d"],
    "price": lambda r: r["price"] or 0,
    "change_7d": lambda r: r["change_7d"] if r["change_7d"] is not None else -1e9,
    "change_30d": lambda r: r["change_30d"] if r["change_30d"] is not None else -1e9,
    "forecast": lambda r: (r["forecast"] or {}).get("d30", {}).get("change", -1e9) if r["forecast"] else -1e9,
    "signal": lambda r: r["signal"]["score"],
    "name": lambda r: r["market_hash_name"].lower(),
}


def list_rows(q: str = "", wear: str | None = None, variant: str | None = None,
              category: str | None = None, rarity: str | None = None,
              min_price: float | None = None, max_price: float | None = None,
              min_volume: int = 0, signal: str | None = None, trend: str | None = None,
              sort: str = "importance", order: str = "desc", page: int = 1, page_size: int = 25):
    _load_index()
    data = _memo("list", _list_rows_build, q, wear, variant, category, rarity, min_price, max_price,
                 min_volume, signal, trend, sort, order, page, page_size)
    return dict(data)   # üst sözlük kopyası: rota "status" ekliyor


def _list_rows_build(q, wear, variant, category, rarity, min_price, max_price,
                     min_volume, signal, trend, sort, order, page, page_size):
    rows = _state["rows"] or []
    words, q_wear, q_variant = parse_query(q) if q else ([], None, None)
    wear = wear or q_wear
    variant = variant or q_variant

    matching_bases = None
    if words:
        matching_bases = set()
        for base in (_state["bases"] or {}).values():
            if all(_token_score(w, base["tokens"], base["joined"]) > 0 for w in words):
                matching_bases.add(base["base_name"])

    def keep(r):
        if matching_bases is not None and r["base_name"] not in matching_bases:
            return False
        if wear and r["wear"] != wear:
            return False
        if variant and r["variant"] != variant:
            return False
        if category and (r["category"] or "") != category:
            return False
        if rarity and (r["rarity"] or "") != rarity:
            return False
        if min_price is not None and (r["price"] or 0) < min_price:
            return False
        if max_price is not None and (r["price"] or 0) > max_price:
            return False
        if min_volume and r["volume_30d"] < min_volume:
            return False
        if signal and r["signal"]["key"] != signal:
            return False
        if trend and r["trend"] != trend:
            return False
        return True

    filtered = [r for r in rows if keep(r)]
    key = SORT_KEYS.get(sort, SORT_KEYS["importance"])
    filtered.sort(key=key, reverse=(order != "asc"))

    page_size = max(5, min(page_size, 100))
    total = len(filtered)
    pages = max(1, math.ceil(total / page_size))
    page = max(1, min(page, pages))
    start = (page - 1) * page_size
    return {
        "total": total,
        "page": page,
        "pages": pages,
        "page_size": page_size,
        "wear": wear,
        "variant": variant,
        "rows": filtered[start:start + page_size],
    }


def movers(limit: int = 6, min_volume: int = 20, min_price: float = 0.5,
           list_min: float | None = None, list_max: float | None = None):
    _load_index()
    return copy.deepcopy(_memo("movers", _movers_build, limit, min_volume, min_price, list_min, list_max))


def _movers_build(limit, min_volume, min_price, list_min, list_max):
    """Tüm piyasa özeti: kaç skin, yükselen/düşen, en çok kazanan/kaybeden.
    list_min / list_max: kullanıcının seçtiği fiyat aralığı; sadece listeleri
    (yükselen, düşen, en çok işlem gören) daraltır, genel sayılar değişmez."""
    _load_index()
    rows = _state["rows"] or []
    liquid = [r for r in rows if r["volume_30d"] >= min_volume and (r["price"] or 0) >= min_price
              and r["change_7d"] is not None]
    # Yükselen/düşen listeleri için haftalık satışı az olanlar elenir (2-3 satışla %+500 gibi saçma değerler).
    movable = [r for r in liquid if r["volume_7d"] >= 5 and abs(r["change_7d"]) <= 300]

    def in_range(r):
        price = r["price"] or 0
        if list_min is not None and price < list_min:
            return False
        if list_max is not None and price > list_max:
            return False
        return True

    listed = [r for r in movable if in_range(r)]
    traded = [r for r in rows if in_range(r)]
    up = sum(1 for r in liquid if r["change_7d"] >= 1)
    down = sum(1 for r in liquid if r["change_7d"] <= -1)

    def slim(r):
        return {k: r[k] for k in ("market_hash_name", "base_name", "wear", "wear_short", "variant",
                                   "image", "price", "change_7d", "change_30d", "volume_30d",
                                   "rarity_color", "tracked_id")}

    changes = sorted(r["change_7d"] for r in liquid)
    median_change = changes[len(changes) // 2] if changes else None
    signals = {"cheap": 0, "neutral": 0, "expensive": 0, "unknown": 0}
    for r in rows:
        signals[r["signal"]["key"]] = signals.get(r["signal"]["key"], 0) + 1

    with get_connection() as conn:
        fetched_at = _meta_get(conn, "market_fetched_at")

    return {
        "total": len(rows),
        "skins": len({r["base_name"] for r in rows}),
        "liquid": len(liquid),
        "up": up,
        "down": down,
        "flat": len(liquid) - up - down,
        "median_change_7d": median_change,
        "signals": signals,
        "gainers": [slim(r) for r in sorted(listed, key=lambda r: r["change_7d"], reverse=True)[:limit]],
        "losers": [slim(r) for r in sorted(listed, key=lambda r: r["change_7d"])[:limit]],
        "most_traded": [slim(r) for r in sorted(traded, key=lambda r: r["volume_30d"], reverse=True)[:limit]],
        "price_range": {"min": list_min, "max": list_max},
        "fetched_at": fetched_at,
        "source": "skinport",
    }


WEEKLY_CARD_COUNT = 8


def weekly():
    """Haftanın Skinleri: verilerden seçilen öne çıkan skinler (kartlar)."""
    _load_index()
    today = datetime.now(timezone.utc).date()
    return copy.deepcopy(_memo("weekly", _weekly_build, today.isoformat()))


def _spark(r):
    """Kart üstündeki mini çizgi: 90 gün → 30 gün → 7 gün medyanı → şimdi.
    Skinport yalnızca dönem özetleri verdiği için noktalar dönem medyanlarıdır."""
    pts = [r.get("avg_90d"), r.get("avg_30d"), r.get("avg_7d"), r.get("price")]
    if sum(1 for p in pts if p) < 3:
        return None
    return [round(p, 2) if p else None for p in pts]


def _weekly_build(_day):
    rows = _state["rows"] or []
    today = datetime.now(timezone.utc).date()
    iso = today.isocalendar()
    week_start = today - timedelta(days=today.weekday())

    def card(key, r, value=None, extra=None):
        out = {k: r.get(k) for k in ("market_hash_name", "base_name", "wear", "wear_short", "variant",
                                      "image", "rarity", "rarity_color", "category", "price", "change_24h",
                                      "change_7d", "change_30d", "volume_24h", "volume_7d", "volume_30d",
                                      "liquidity", "listings", "volatility", "range_30d", "tracked_id")}
        out["signal"] = r["signal"]["key"]
        out["spark"] = _spark(r)
        fc = r.get("forecast") or {}
        out["forecast_30d"] = (fc.get("d30") or {}).get("change")
        out["forecast_conf"] = fc.get("confidence")
        out["key"] = key
        out["value"] = value
        if extra:
            out.update(extra)
        return out

    used = set()

    def best(pool, keyfn, reverse=True):
        for r in sorted(pool, key=keyfn, reverse=reverse):
            if r["base_name"] not in used:
                used.add(r["base_name"])
                return r
        return None

    normal = [r for r in rows if r["variant"] == "normal" and r.get("price")]
    active = [r for r in normal if r["volume_7d"] >= 8 and r["change_7d"] is not None
              and abs(r["change_7d"]) <= 300 and r["price"] >= 3]
    cards = []

    r = best(active, lambda r: r["change_7d"])
    if r and r["change_7d"] > 0:
        cards.append(card("star", r, r["change_7d"]))
    r = best(active, lambda r: r["change_7d"], reverse=False)
    if r and r["change_7d"] < 0:
        cards.append(card("drop", r, r["change_7d"]))
    r = best([x for x in normal if x["price"] >= 1], lambda r: r["volume_7d"])
    if r:
        cards.append(card("popular", r, r["volume_7d"]))
    r = best([x for x in normal if x["signal"]["key"] == "cheap" and x["liquidity"] == "high" and x["price"] >= 3],
             lambda r: (r["signal"]["score"], r["importance"]))
    if r:
        cards.append(card("deal", r, r["signal"]["score"]))
    for key, cat in (("knife", "Knives"), ("gloves", "Gloves")):
        pool = [x for x in active if x.get("category") == cat and x["volume_7d"] >= 3]
        if not pool:
            pool = [x for x in normal if x.get("category") == cat and x["change_7d"] is not None and x["volume_30d"] >= 10]
        r = best(pool, lambda r: (r["change_7d"] or 0) + r["importance"] * 2)
        if r:
            cards.append(card(key, r, r["change_7d"]))
    surge = [x for x in normal if x["volume_7d"] >= 15 and x["volume_30d"] >= 20 and x["price"] >= 1]
    r = best(surge, lambda r: r["volume_7d"] * 30 / 7 / max(1, r["volume_30d"]))
    if r:
        ratio = r["volume_7d"] * 30 / 7 / max(1, r["volume_30d"])
        if ratio >= 1.3:
            cards.append(card("hype", r, round(ratio, 2)))
    premium = [x for x in normal if x["volume_7d"] >= 1]
    r = best(premium, lambda r: r["price"])
    if r:
        cards.append(card("premium", r, r["price"]))

    # Bazı haftalar bir kategori boş kalabiliyor (ör. likit "fırsat" yok): ızgara hep
    # dolu görünsün diye sırayla yedek kartlar eklenir.
    fallbacks = (
        ("month", lambda: best([x for x in normal if x["change_30d"] is not None and x["volume_30d"] >= 40
                                 and x["price"] >= 2 and 0 < x["change_30d"] <= 300],
                                lambda r: r["change_30d"]), "change_30d"),
        ("budget", lambda: best([x for x in normal if 0.3 <= x["price"] <= 5 and x["volume_7d"] >= 25
                                  and x["change_7d"] is not None and 0 < x["change_7d"] <= 150],
                                 lambda r: r["change_7d"] * math.log10(10 + r["volume_7d"])), "change_7d"),
        ("steady", lambda: best([x for x in normal if x["price"] >= 10 and x["volume_30d"] >= 60
                                  and x.get("volatility")],
                                 lambda r: r["volatility"], reverse=False), "volatility"),
        ("deal", lambda: best([x for x in normal if x["signal"]["key"] == "cheap"
                                and x["liquidity"] in ("high", "medium") and x["price"] >= 2],
                               lambda r: (r["signal"]["score"], r["importance"])), None),
    )
    have = {c["key"] for c in cards}
    for key, pick, field in fallbacks:
        if len(cards) >= WEEKLY_CARD_COUNT:
            break
        if key in have:
            continue
        r = pick()
        if r:
            value = r["signal"]["score"] if key == "deal" else r.get(field)
            cards.append(card(key, r, value))
            have.add(key)

    # Haftanın piyasa nabzı (başlık altındaki özet şerit)
    weekly_pool = [x for x in normal if x["volume_7d"] >= 5 and x["change_7d"] is not None
                   and abs(x["change_7d"]) <= 300]
    changes = sorted(x["change_7d"] for x in weekly_pool)
    by_cat = {}
    for x in weekly_pool:
        if x.get("category"):
            by_cat.setdefault(x["category"], []).append(x["change_7d"])
    cat_meds = sorted(((sorted(v)[len(v) // 2], k, len(v)) for k, v in by_cat.items() if len(v) >= 15),
                      reverse=True)
    pulse = {
        "up": sum(1 for c in changes if c >= 1),
        "down": sum(1 for c in changes if c <= -1),
        "median_change_7d": changes[len(changes) // 2] if changes else None,
        "sales_7d": int(sum(x["volume_7d"] for x in normal)),
        "traded_7d": sum(1 for x in normal if x["volume_7d"] >= 1),
        "best_category": {"name": cat_meds[0][1], "change_7d": cat_meds[0][0]} if cat_meds else None,
        "worst_category": {"name": cat_meds[-1][1], "change_7d": cat_meds[-1][0]} if len(cat_meds) > 1 else None,
    }

    with get_connection() as conn:
        fetched_at = _meta_get(conn, "market_fetched_at")
    return {
        "year": iso[0],
        "week": iso[1],
        "week_start": week_start.isoformat(),
        "week_end": (week_start + timedelta(days=6)).isoformat(),
        "cards": cards[:WEEKLY_CARD_COUNT],
        "pulse": pulse,
        "important": [card("important", r, r["importance"]) for r in
                      sorted(normal, key=lambda r: r.get("importance") or 0, reverse=True)[:12]],
        "fetched_at": fetched_at,
    }


def status():
    # Her tabloya/özete eklenen küçük durum bilgisi: 10 sn önbellek (5 SQL sorgusu,
    # biri 16 bin satırlık COUNT). "loading" her zaman canlı.
    cached = _state.get("status_cache")
    if cached and time.time() - cached[0] < 10 and cached[2] == _state.get("loaded_at"):
        return {**cached[1], "loading": _lock.locked()}
    value = _status_build()
    _state["status_cache"] = (time.time(), value, _state.get("loaded_at"))
    return value


def _status_build():
    with get_connection() as conn:
        fetched_at = _meta_get(conn, "market_fetched_at")
        error = _meta_get(conn, "market_last_error")
        catalog_at = _meta_get(conn, "catalog_fetched_at")
        count = conn.execute("SELECT COUNT(*) FROM market_items").fetchone()[0]
        catalog_count = conn.execute("SELECT COUNT(*) FROM skin_catalog").fetchone()[0]
        snap_days = conn.execute("SELECT COUNT(DISTINCT date) FROM market_snap_daily").fetchone()[0]
    return {
        "count": count,
        "catalog_count": catalog_count,
        "fetched_at": fetched_at,
        "age_minutes": round(_age_minutes(fetched_at), 1) if fetched_at else None,
        "catalog_fetched_at": catalog_at,
        "snapshot_days": snap_days,
        "last_error": error or None,
        "brotli": brotli_available(),
        "steam_cookie": steam_history.has_cookie(),
        "refresh_minutes": MARKET_REFRESH_MINUTES,
        "loading": _lock.locked(),
        "source": "skinport",
    }


# --------------------------------------------------
# TEK SKİN DERİN ANALİZİ
# --------------------------------------------------


def _steam_history_series(market_hash_name: str, refresh: bool = False):
    """Steam pricehistory'yi (çerez varsa) 12 saat önbellekle getirir.
    wear_daily / wear_meta tablolarını kullanır (aşınma karşılaştırmasıyla ortak)."""

    match = _WEAR_RE.search(market_hash_name)
    if match:
        base_key, wear_key = market_hash_name[:match.start()].strip(), match.group(1)
    else:
        base_key, wear_key = market_hash_name, "-"

    with get_connection() as conn:
        meta = conn.execute(
            "SELECT * FROM wear_meta WHERE base_name = ? AND wear = ?", (base_key, wear_key)
        ).fetchone()

    fresh = False
    if meta is not None and meta["has_history"]:
        age = _age_minutes(meta["fetched_at"])
        fresh = age is not None and age < DEEP_HISTORY_CACHE_HOURS * 60

    status_text = "cached" if fresh else None
    cookie = steam_history.load_cookie()
    if (not fresh or refresh) and cookie:
        with _steam_lock:
            wait = STEAM_MIN_GAP_SECONDS - (time.time() - _state["last_steam_call"])
            if wait > 0:
                time.sleep(wait)
            _state["last_steam_call"] = time.time()
            now_text = datetime.now(timezone.utc).isoformat()
            try:
                data = steam_history.fetch_price_history(market_hash_name, cookie)
                if not steam_history.is_usd(data):
                    raise steam_history.SteamHistoryError("USD dışı para birimi")
                daily = steam_history.aggregate_daily(data.get("prices") or [])
                with get_connection() as conn:
                    conn.executemany("""
                        INSERT OR REPLACE INTO wear_daily (base_name, wear, date, price, volume)
                        VALUES (?, ?, ?, ?, ?)
                    """, [(base_key, wear_key, d["date"], d["price"], d["volume"]) for d in daily])
                    last = daily[-1] if daily else None
                    conn.execute("""
                        INSERT OR REPLACE INTO wear_meta
                        (base_name, wear, fetched_at, status, current_price, volume, has_history)
                        VALUES (?, ?, ?, ?, ?, ?, 1)
                    """, (base_key, wear_key, now_text, "ok" if daily else "no_market",
                          last["price"] if last else None, last["volume"] if last else None))
                status_text = "steam_live"
            except steam_history.SteamHistoryError as error:
                status_text = f"error: {error}"
            except requests.RequestException as error:
                status_text = f"error: {error}"
    elif not cookie and not fresh:
        status_text = "no_cookie"

    with get_connection() as conn:
        rows = conn.execute(
            "SELECT date, price, volume FROM wear_daily WHERE base_name = ? AND wear = ? ORDER BY date",
            (base_key, wear_key),
        ).fetchall()
    return [(r["date"], r["price"], r["volume"]) for r in rows], status_text


def deep_history(market_hash_name: str, snaps, refresh: bool = False, lang: str = "tr"):
    """Steam geçmişi (yoksa sitenin günlük kayıtları) + metrik/tahmin/sinyal.
    Skin penceresi ve kasa penceresi ortak kullanır."""

    daily_rows, history_status = _steam_history_series(market_hash_name, refresh=refresh)
    source = "steam"
    if len(daily_rows) < 5 and len(snaps) >= 5:
        daily_rows = [(s["date"], s["price"], s["volume"]) for s in snaps]
        source = "snapshots"
    series = analysis.build_series(daily_rows, [])
    history = {"status": history_status, "source": source, "points": len(series)}
    if series:
        step = max(1, len(series) // 400)
        sampled = series[::step]
        if sampled[-1] is not series[-1]:
            sampled.append(series[-1])
        history["series"] = [
            {"date": p["date"].isoformat(), "price": round(p["price"], 2), "volume": p["volume"]}
            for p in sampled
        ]
        try:
            metrics = analysis.compute_metrics(series, 365)
            metrics.pop("daily_prices", None)
            history["metrics"] = metrics
        except Exception as error:
            history["metrics_error"] = str(error)
        try:
            fc = analysis.forecast(series, 30, item_name=market_hash_name, lang=lang,
                                   data_source=source)
            fc.pop("_errors", None)
            history["forecast"] = fc
        except Exception as error:
            history["forecast_error"] = str(error)
        try:
            history["signal"] = analysis.signal(series, 30)
        except Exception as error:
            history["signal_error"] = str(error)
    return _jsonable(history)


def skin_detail(market_hash_name: str, with_history: bool = False, refresh: bool = False,
                lang: str = "tr"):
    _load_index()
    row = (_state["by_name"] or {}).get(market_hash_name)
    base, wear, variant = parse_market_name(market_hash_name)
    info = (_state.get("catalog") or {}).get(base, {})

    if row is None and not info:
        return None

    siblings = []
    for v in ((_state["bases"] or {}).get(base) or {}).get("variants", []):
        siblings.append({
            "market_hash_name": v["market_hash_name"], "wear": v["wear"],
            "wear_short": v["wear_short"], "variant": v["variant"], "price": v["price"],
            "change_7d": v["change_7d"], "volume_30d": v["volume_30d"],
        })
    siblings.sort(key=lambda s: (["normal", "stattrak", "souvenir"].index(s["variant"]),
                                 WEARS.index(s["wear"]) if s["wear"] in WEARS else 9))

    with get_connection() as conn:
        snaps = conn.execute(
            "SELECT date, price, volume FROM market_snap_daily WHERE market_hash_name = ? ORDER BY date",
            (market_hash_name,),
        ).fetchall()

    result = {
        "market_hash_name": market_hash_name,
        "base_name": base,
        "wear": wear,
        "variant": variant,
        "info": info,
        "market": row,
        "siblings": siblings,
        "snapshots": [{"date": s["date"], "price": s["price"], "volume": s["volume"]} for s in snaps],
        "history": None,
        "forecast_explain": quick_explanation(row, market_hash_name, lang) if row else None,
    }

    if with_history:
        result["history"] = deep_history(market_hash_name, snaps, refresh=refresh, lang=lang)

    return result


def quick_explanation(row: dict, market_hash_name: str, lang: str = "tr") -> dict | None:
    """Skinport özetinden yapılan hızlı 30 günlük tahminin açıklaması
    (Steam geçmişi olmayan skinler için; skin penceresinde gösterilir)."""

    fc = (row or {}).get("forecast")
    if not fc:
        return None
    en = lang == "en"
    L = (lambda tr, eng: eng if en else tr)
    pf = lambda v: f"{v:+.1f}%"
    d30 = fc["d30"]
    today = datetime.now(timezone.utc).date()
    category = market_events.item_category(market_hash_name)
    up = market_events.upcoming_effects(today, 30, category, {}, lang)

    trend_log = math.log(1 + d30.get("trend_change", d30["change"]) / 100)
    drivers = [{
        "key": "model",
        "name": L("Satış ortalamalarındaki trend", "Trend in sales averages"),
        "effect_percent": d30.get("trend_change", d30["change"]),
        "_log": trend_log,
        "note": L("Son 90 günün dönem ortalamalarına (24 saat, 1-7 gün, 7-30 gün, 30-90 gün) hacim ağırlıklı bir eğim oturtuldu; "
                  "trendin yarısının devam edeceği varsayıldı ve etki ±%35 ile sınırlandı.",
                  "A volume-weighted slope was fitted to the period averages of the last 90 days (24h, 1-7d, 7-30d, 30-90d); "
                  "half of the trend is assumed to continue, capped at ±35%."),
        "source": "model",
    }]
    for ev in up["events"]:
        if ev["type"] == "update":
            continue
        drivers.append({
            "key": "event", "name": ev["title"], "type": ev["type"],
            "effect_percent": ev["applied_percent"], "_log": math.log(1 + ev["applied_percent"] / 100),
            "note": (ev["reason"] + " " + L("Bu skin için uzun geçmiş yok; skin türü için genel eğilim kullanıldı.",
                                            "No long history for this skin; the general trend for this item type was used.")).strip(),
            "source": "prior",
        })
    total = sum(abs(d["_log"]) for d in drivers)
    for d in drivers:
        d["share_percent"] = round(abs(d["_log"]) / total * 100) if total > 1e-9 else (100 if d["key"] == "model" else 0)
        del d["_log"]

    vol30 = row.get("volume_30d") or 0
    periods = fc.get("periods") or 0
    parts = [
        {"key": "data", "name": L("Satış hacmi", "Sales volume"), "points": round(min(vol30 / 60, 1) * 35, 1), "max": 35,
         "note": L(f"Son 30 günde {vol30} satış (tam puan için 60+)", f"{vol30} sales in the last 30 days (60+ for full marks)")},
        {"key": "periods", "name": L("Dolu dönem sayısı", "Periods with sales"), "points": round(periods / 4 * 20, 1), "max": 20,
         "note": L(f"4 dönemden {periods} tanesinde satış var", f"{periods} of 4 periods have sales")},
    ]
    sig = fc.get("sigma") or 0.03
    parts.append({"key": "volatility", "name": L("Fiyat sakinliği", "Price stability"),
                  "points": round(25 * (1 - min(sig / 0.06, 1)), 1), "max": 25,
                  "note": L(f"30 günlük min-maks aralığından günlük oynaklık ≈ %{sig * 100:.1f}",
                            f"Daily volatility from the 30-day min-max range ≈ {sig * 100:.1f}%")})
    risky = sum(1 for ev in up["events"] if ev["type"] in ("major", "case", "update"))
    mild = sum(1 for ev in up["events"] if ev["type"] == "sale")
    parts.append({"key": "events", "name": L("Olay belirsizliği", "Event uncertainty"),
                  "points": max(0, 10 - 3 * risky - mild), "max": 10,
                  "note": L(f"Ufukta {risky + mild} olay var" if risky + mild else "Ufukta bilinen olay yok",
                            f"{risky + mild} event(s) within the horizon" if risky + mild else "No known events within the horizon")})
    # Steam geçmişi olmadan geri test yapılamaz: puan en fazla 70.
    score = int(round(max(5, min(70, sum(p["points"] for p in parts)))))
    key = "high" if score >= 65 else "medium" if score >= 40 else "low"
    label = {"high": L("Yüksek", "High"), "medium": L("Orta", "Medium"), "low": L("Düşük", "Low")}[key]

    def money(v):
        return f"${v:,.2f}" if v else "—"

    basis = [
        L(f"Veri: Skinport'un son 90 günlük satış özetleri: 24 saat ({row.get('volume_24h') or 0} satış), 7 gün ({row.get('volume_7d') or 0}), "
          f"30 gün ({vol30}), 90 gün ({row.get('volume_90d') or 0}). 30 günlük medyan {money(row.get('avg_30d'))}, 90 günlük {money(row.get('avg_90d'))}.",
          f"Data: Skinport sales summaries for the last 90 days: 24h ({row.get('volume_24h') or 0} sales), 7d ({row.get('volume_7d') or 0}), "
          f"30d ({vol30}), 90d ({row.get('volume_90d') or 0}). 30-day median {money(row.get('avg_30d'))}, 90-day {money(row.get('avg_90d'))}."),
        L(f"Model: dönem ortalamalarından hacim ağırlıklı log-doğrusal trend. Trend tek başına 30 günde {pf(d30.get('trend_change', d30['change']))} diyor.",
          f"Model: volume-weighted log-linear trend over the period averages. The trend alone says {pf(d30.get('trend_change', d30['change']))} over 30 days."),
    ]
    if up["events"]:
        names = ", ".join(f"{e['title']} ({e['type_label']})" for e in up["events"])
        basis.append(L(f"Olaylar: {names}. Toplam olay etkisi {pf(d30.get('event_change', 0))}.",
                       f"Events: {names}. Total event effect {pf(d30.get('event_change', 0))}."))
    else:
        basis.append(L("Olaylar: önümüzdeki 30 günde takvimde bilinen olay yok.", "Events: no known events in the next 30 days."))
    basis.append(L("Aralık: 30 günlük min-maks aralığından tahmin edilen oynaklıkla %90 aralık"
                   + (f"; olaylar yüzünden %{(up['sigma_mult'] - 1) * 100:.0f} genişletildi." if up["sigma_mult"] > 1.001 else "."),
                   "Range: 90% band from volatility estimated from the 30-day min-max range"
                   + (f"; widened by {(up['sigma_mult'] - 1) * 100:.0f}% because of the events." if up["sigma_mult"] > 1.001 else ".")))
    basis.append(L(f"Skin türü: {market_events.category_label(category, lang)}. Olay etkileri bu türe göre seçildi.",
                   f"Item type: {market_events.category_label(category, lang)}. Event effects were chosen for this type."))

    top = max(drivers, key=lambda d: d["share_percent"])
    summary = L(f"30 gün sonrası için beklenen değişim {pf(d30['change'])}. En büyük etken: {top['name']} (ağırlık %{top['share_percent']}). Güven: {label} ({score}/100).",
                f"Expected change over 30 days: {pf(d30['change'])}. Biggest factor: {top['name']} (weight {top['share_percent']}%). Confidence: {label} ({score}/100).")
    caveats = [L("Bu hızlı tahmin; skin için Steam geçmişi yüklenirse geri testli model ve skinin geçmiş olay tepkileri kullanılır.",
                 "This is a quick forecast; when Steam history is available, the backtested model and the skin's own event reactions are used."),
               L("Bu bir yatırım tavsiyesi değildir.", "This is not investment advice.")]
    return {
        "lang": "en" if en else "tr", "quick": True, "summary": summary,
        "expected_price": d30["price"], "expected_change_percent": d30["change"],
        "base_change_percent": d30.get("trend_change"), "event_change_percent": d30.get("event_change"),
        "confidence": {"score": score, "key": key, "label": label, "parts": parts},
        "drivers": drivers, "basis": basis,
        "category": {"key": category, "label": market_events.category_label(category, lang)},
        "events_upcoming": up["events"], "events_next": market_events.next_events(today, lang),
        "event_history": [], "band_widening_percent": round((up["sigma_mult"] - 1) * 100),
        "caveats": caveats,
    }


def _skinport_bucket_rows(market_hash_name: str, today: date | None = None):
    """Steam geçmişi yokken Skinport dönem ortalamalarından yaklaşık günlük noktalar üretir.
    [30-90 gün önce] [7-30 gün önce] [1-7 gün önce] [son 24 saat] ortalamaları,
    dönemlerin orta gününe yerleştirilir."""

    today = today or datetime.now(timezone.utc).date()
    with get_connection() as conn:
        raw = conn.execute(
            "SELECT * FROM market_items WHERE market_hash_name = ?", (market_hash_name,)
        ).fetchone()
    if raw is None:
        return []
    r = dict(raw)
    h24_vol = r.get("h24_vol") or 0
    b0 = r.get("h24_avg") if h24_vol else None
    b1, _ = _bucket(r.get("d7_avg"), r.get("d7_vol"), r.get("h24_avg"), h24_vol)
    b2, _ = _bucket(r.get("d30_avg"), r.get("d30_vol"), r.get("d7_avg"), r.get("d7_vol"))
    b3, _ = _bucket(r.get("d90_avg"), r.get("d90_vol"), r.get("d30_avg"), r.get("d30_vol"))
    rows = []
    for back, value in ((60, b3), (18, b2), (4, b1), (0, b0)):
        if value:
            rows.append(((today - timedelta(days=back)).isoformat(), round(value, 2), None))
    if not rows or rows[-1][0] != today.isoformat():
        current = (_state["by_name"] or {}).get(market_hash_name, {}).get("price")
        if current:
            rows.append((today.isoformat(), current, None))
    return rows


def skin_period_history(market_hash_name: str, days: int = 30):
    """Herhangi bir skin için Fiyat Geçmişi / Karşılaştır verisi.
    Sıra: Steam geçmişi (çerez varsa) > sitenin günlük Skinport kayıtları > Skinport dönem ortalamaları.
    Dönüş /items/{id}/analytics ile aynı biçimdedir."""

    _load_index()
    row = (_state["by_name"] or {}).get(market_hash_name)
    base, _wear, _variant = parse_market_name(market_hash_name)
    info = (_state.get("catalog") or {}).get(base, {})
    if row is None and not info:
        return None

    cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)

    def in_window(rows):
        return sum(1 for d, _p, _v in rows if str(d)[:10] >= cutoff.isoformat())

    steam_rows, steam_status = _steam_history_series(market_hash_name)
    with get_connection() as conn:
        snaps = [
            (s["date"], s["price"], s["volume"])
            for s in conn.execute(
                "SELECT date, price, volume FROM market_snap_daily WHERE market_hash_name = ? ORDER BY date",
                (market_hash_name,),
            )
        ]

    if in_window(steam_rows) >= 2:
        daily_rows, source = steam_rows, "steam"
    elif in_window(snaps) >= 5:
        daily_rows, source = snaps, "snapshots"
    else:
        daily_rows, source = _skinport_bucket_rows(market_hash_name), "skinport_avg"
        # Sitenin kendi günlük kayıtları varsa (son günler) ortalamalara eklenir.
        merged = {d: (d, p, v) for d, p, v in daily_rows}
        for d, p, v in snaps:
            merged[str(d)[:10]] = (str(d)[:10], p, v)
        daily_rows = [merged[k] for k in sorted(merged)]

    series = analysis.build_series(daily_rows, [])
    if not series:
        result = analysis.compute_metrics([], days)
    else:
        result = analysis.compute_metrics(series, days)

    notes = {
        "steam": "Steam piyasa geçmişi (günlük).",
        "snapshots": "Sitenin her gün kaydettiği Skinport fiyatları.",
        "skinport_avg": "Steam geçmişi yok; Skinport dönem ortalamaları gösteriliyor (yaklaşık: 90/30/7 gün ve 24 saat).",
    }
    result["data_quality"]["notes"] = [notes[source]]
    if result.get("data_points"):
        result["message"] = notes[source]
    for point in result.get("daily_prices") or []:
        point["source"] = source
    return {
        "market_hash_name": market_hash_name,
        "item_name": market_hash_name,
        "image": (row or {}).get("image") or info.get("image"),
        "tracked_id": (row or {}).get("tracked_id"),
        "source": source,
        "steam_status": steam_status,
        **_jsonable(result),
    }


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items() if not str(k).startswith("_")}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


# --------------------------------------------------
# ARKA PLAN GÖREVİ
# --------------------------------------------------


async def automatic_market_refresher():
    """Tüm skin verisini 30 dakikada bir tazeler (Skinport'a 2 istek)."""
    import asyncio

    await asyncio.sleep(20)
    while True:
        try:
            await asyncio.to_thread(refresh_market)
            await asyncio.to_thread(_load_index)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Tüm skin verisi yenilenemedi: {error}")
        await asyncio.sleep(30 * 60)
