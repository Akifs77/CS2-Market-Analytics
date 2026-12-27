"""CS2 kasaları (ve kapsüller, hatıra paketleri): fiyat analizi + kasa açma analizi.

* Fiyatlar: Skinport'un tüm eşyalar özetinden gelir. market_all.refresh_market
  aynı cevabı işlerken kasaları ayırıp store_market() ile case_items'a yazar
  (ekstra Skinport isteği yok). Günlük fiyat market_snap_daily'ye de yazılır.
* Katalog: ByMykel CSGO-API crates.json (ad, resim, tür, çıkış tarihi, içerik).
* Analiz: skinlerle aynı analyze_row (değişim, trend tahmini, sinyal, likidite).
* Kasa açma analizi (yalnız silah kasaları): içerikteki skinlerin güncel
  fiyatları + Valve'ın açıkladığı düşme oranları ile ortalama beklenen değer,
  kasa + anahtar maliyetine oranı ve maliyeti çıkarma ihtimali.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone, date

import requests

from . import market_all as ma
from .db import get_connection

CRATES_URL = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/crates.json"
CATALOG_REFRESH_DAYS = 7
KEY_PRICE_USD = 2.49      # Steam'de kasa anahtarı fiyatı (USD)

# ByMykel "type" -> sitedeki tür
KIND_BY_TYPE = {
    "Case": "case",
    "Sticker Capsule": "capsule",
    "Autograph Capsule": "capsule",
    "Patch Capsule": "capsule",
    "Souvenir": "souvenir",
    "Souvenir Highlight": "souvenir",
}
KINDS = ("case", "capsule", "souvenir", "other")

# Valve'ın açıkladığı silah kasası düşme oranları
TIER_ODDS = {
    "Mil-Spec Grade": 0.7992,
    "Restricted": 0.1598,
    "Classified": 0.0320,
    "Covert": 0.0064,
    "rare": 0.0026,   # bıçak / eldiven
}
TIER_ORDER = ["Mil-Spec Grade", "Restricted", "Classified", "Covert", "rare"]
STATTRAK_SHARE = 0.10

# Kasadan çıkan skinin aşınması düzgün dağılmaz: oyun önce 0-1 arasında bu paylarla bir
# sayı üretir, sonra skinin kendi min-maks aralığına yayar (aralık içinde düzgün).
# Kaynak: CSFloat, "Analysis of Float Value and Paint Seed Distribution in CS:GO".
ROLL_SHARES = [0.03, 0.24, 0.33, 0.24, 0.16]      # WEAR_RANGES ile aynı sırada
MIN_TIER_COVERAGE = 0.8   # bir nadirlikte skinlerin en az bu kadarının fiyatı yoksa toplam verilmez

WEAR_RANGES = [
    ("Factory New", 0.00, 0.07),
    ("Minimal Wear", 0.07, 0.15),
    ("Field-Tested", 0.15, 0.38),
    ("Well-Worn", 0.38, 0.45),
    ("Battle-Scarred", 0.45, 1.00),
]

_state = {"rows": None, "by_name": None, "stamp": None, "names": None, "catalog_tried_at": 0.0}


# --------------------------------------------------
# TABLOLAR + KATALOG
# --------------------------------------------------


def init_case_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS case_catalog (
                name TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                type TEXT,
                image TEXT,
                first_sale_date TEXT,
                contains TEXT,
                rare TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS case_items (
                market_hash_name TEXT PRIMARY KEY,
                min_price REAL,
                suggested_price REAL,
                quantity INTEGER,
                h24_avg REAL, h24_med REAL, h24_vol INTEGER,
                d7_avg REAL, d7_med REAL, d7_vol INTEGER,
                d30_avg REAL, d30_med REAL, d30_min REAL, d30_max REAL, d30_vol INTEGER,
                d90_avg REAL, d90_med REAL, d90_vol INTEGER,
                updated_at TEXT NOT NULL,
                listings_at TEXT
            )
        """)
        ma.add_listings_at(conn, "case_items")


def _slim(entries):
    out = []
    for e in entries or []:
        name = (e.get("name") or "").strip()
        if not name:
            continue
        rarity = e.get("rarity") or {}
        out.append({"name": name, "rarity": rarity.get("name"), "color": rarity.get("color"),
                    "image": ma.sized_image(e.get("image"), "128fx96f")})
    return out


def refresh_case_catalog(force: bool = False) -> int:
    """crates.json'u indirip case_catalog'a yazar (haftada bir)."""

    with get_connection() as conn:
        last = ma._meta_get(conn, "case_catalog_fetched_at")
        count = conn.execute("SELECT COUNT(*) FROM case_catalog").fetchone()[0]
    age = ma._age_minutes(last)
    if not force and count > 0 and age is not None and 0 <= age < CATALOG_REFRESH_DAYS * 24 * 60:
        return count

    response = requests.get(CRATES_URL, timeout=60, headers={"User-Agent": ma.HEADERS["User-Agent"]})
    response.raise_for_status()
    data = response.json()

    rows = {}
    for crate in data:
        name = (crate.get("market_hash_name") or crate.get("name") or "").strip()
        if not name or name in rows:
            continue
        kind = KIND_BY_TYPE.get(crate.get("type") or "", "other")
        rows[name] = (
            name, kind, crate.get("type"), crate.get("image"), crate.get("first_sale_date"),
            json.dumps(_slim(crate.get("contains")), ensure_ascii=False),
            json.dumps(_slim(crate.get("contains_rare")), ensure_ascii=False),
        )

    if not rows:
        return count
    with get_connection() as conn:
        conn.execute("DELETE FROM case_catalog")
        conn.executemany("INSERT INTO case_catalog VALUES (?, ?, ?, ?, ?, ?, ?)", list(rows.values()))
        ma._meta_set(conn, "case_catalog_fetched_at", datetime.now(timezone.utc).isoformat())
    _state["names"] = None
    return len(rows)


CATALOG_RETRY_SECONDS = 5 * 60
_catalog_lock = threading.Lock()


def ensure_catalog() -> None:
    """Kasa kataloğu boşsa arka planda indirir (isteği bekletmez).

    Uyanan sunucuda fiyatlar kalıcı kayıttan hemen gelir, katalog ise ancak bir sonraki piyasa
    yenilemesinde inerdi: 15 dakikaya kadar kasa açma değeri ve bıçak kontratı boş kalıyordu."""
    if case_names() or time.time() - _state["catalog_tried_at"] < CATALOG_RETRY_SECONDS:
        return
    with _catalog_lock:
        if time.time() - _state["catalog_tried_at"] < CATALOG_RETRY_SECONDS:
            return
        _state["catalog_tried_at"] = time.time()
    threading.Thread(target=_try_catalog, daemon=True).start()


def _try_catalog() -> None:
    try:
        refresh_case_catalog()
    except Exception as error:
        print(f"Kasa kataloğu yenilenemedi: {error}")


def case_names() -> set:
    if _state["names"] is None:
        with get_connection() as conn:
            _state["names"] = {r["name"] for r in conn.execute("SELECT name FROM case_catalog")}
    return _state["names"]


def is_container(market_hash_name: str, names: set) -> bool:
    """Skinport eşyası bir kasa/kapsül mü? Katalog yoksa ada bakılır."""
    if market_hash_name in names:
        return True
    if names:
        return False
    return market_hash_name.endswith(" Case") or market_hash_name.endswith(" Capsule")


CASE_ITEM_COLUMNS = ", ".join(c for c in ma.MARKET_ITEM_COLUMNS.split(", ") if c not in ("base_name", "wear", "variant"))


def store_market(entries, listing_by_name, now_text: str, today: str, listings_at: str | None = None):
    """refresh_market'in ayırdığı kasa satırlarını kaydeder."""

    rows, snaps = [], []
    for entry in entries or []:
        mhn = entry.get("market_hash_name") or ""
        h24 = entry.get("last_24_hours") or {}
        d7 = entry.get("last_7_days") or {}
        d30 = entry.get("last_30_days") or {}
        d90 = entry.get("last_90_days") or {}
        *asks, seen_at = ma.listing_values(listing_by_name.get(mhn), now_text, listings_at)
        rows.append((
            mhn,
            *asks,
            ma._num(h24.get("avg")), ma._num(h24.get("median")), ma._int(h24.get("volume")),
            ma._num(d7.get("avg")), ma._num(d7.get("median")), ma._int(d7.get("volume")),
            ma._num(d30.get("avg")), ma._num(d30.get("median")), ma._num(d30.get("min")),
            ma._num(d30.get("max")), ma._int(d30.get("volume")),
            ma._num(d90.get("avg")), ma._num(d90.get("median")), ma._int(d90.get("volume")),
            now_text, seen_at,
        ))
        price = ma._num(h24.get("median")) or ma._num(d7.get("median"))
        if price:
            snaps.append((mhn, today, price, ma._int(h24.get("volume"))))
    if not rows:
        return 0
    with get_connection() as conn:
        conn.execute("DELETE FROM case_items")
        conn.executemany(f"INSERT OR REPLACE INTO case_items ({CASE_ITEM_COLUMNS}) "
                         f"VALUES ({', '.join(['?'] * 20)})", rows)
        conn.executemany("""
            INSERT OR REPLACE INTO market_snap_daily (market_hash_name, date, price, volume)
            VALUES (?, ?, ?, ?)
        """, snaps)
        ma._meta_set(conn, "case_fetched_at", now_text)
    return len(rows)


# --------------------------------------------------
# KASA AÇMA ANALİZİ (beklenen değer)
# --------------------------------------------------


def _wear_weights(min_float, max_float):
    """Kasadan çıkan skinin her aşınmada gelme payı.
    Örnek: 0-1 aralıklı skin -> FN %3, MW %24, FT %33, WW %24, BS %16.
    0-0,08 aralıklı bıçakta FN sınırı ham 0,875'e denk gelir:
    FN = 1 - 0,16 × (1 - 0,875) / 0,55 = %96,4."""
    lo = float(min_float) if min_float is not None else 0.0
    hi = float(max_float) if max_float is not None else 1.0
    if hi <= lo:
        hi = lo + 1e-6
    weights = {}
    for wear, a, b in WEAR_RANGES:
        raw_a, raw_b = (a - lo) / (hi - lo), (b - lo) / (hi - lo)
        share = sum(p * max(0.0, min(raw_b, rb) - max(raw_a, ra)) / (rb - ra)
                    for p, (_, ra, rb) in zip(ROLL_SHARES, WEAR_RANGES))
        if share > 0:
            weights[wear] = share
    return weights


def _variant_options(base, info, variant):
    """[(pay, satır)]: bir sürümün fiyatı bilinen aşınmaları; paylar toplamı 1."""
    priced = {v["wear"]: v for v in base["variants"] if v["variant"] == variant and v.get("price")}
    if not priced:
        return []
    if None in priced:          # aşınmasız (ör. vanilla bıçak)
        return [(1.0, priced[None])]
    weights = _wear_weights(info.get("min_float"), info.get("max_float"))
    pairs = [(w, priced[wear]) for wear, w in weights.items() if wear in priced] or \
            [(1.0, v) for v in priced.values()]
    total = sum(w for w, _ in pairs)
    return [(w / total, v) for w, v in pairs]


def _variant_prices(base, info, variant):
    return [(w, v["price"]) for w, v in _variant_options(base, info, variant)]


def _best_name(base, variant="normal"):
    """Skin penceresinde açılacak varyant: en çok satılan normal (pakette hatıra) sürüm."""
    normals = [v for v in base["variants"] if v["variant"] == variant] or base["variants"]
    if not normals:
        return None
    return max(normals, key=lambda v: (v.get("volume_30d") or 0, v.get("price") or 0))["market_hash_name"]


def skin_value(base_name: str, souvenir: bool = False):
    """İçerikteki bir skinin kasadan çıkınca ortalama değeri (aşınma + %10 StatTrak).

    Hatıra paketinden yalnızca hatıra sürümü çıkar; fiyatı normal sürümden çok farklı olabilir
    (PP-Bizon | Anolis: normal 0,09$, hatıra 0,02$)."""
    bases = ma._state.get("bases") or {}
    catalog = ma._state.get("catalog") or {}
    base = bases.get(base_name)
    if not base or not base.get("variants"):
        return None
    info = catalog.get(base_name, {})
    normal_prices = _variant_prices(base, info, "souvenir" if souvenir else "normal")
    stattrak_prices = [] if souvenir else _variant_prices(base, info, "stattrak")
    if not normal_prices and not stattrak_prices:
        # Hatıra sürümü satılmıyorsa fiyat uydurulmaz; skinin kendisi yine açılabilir.
        return {"_prices": [], "value": None, "normal": None, "stattrak": None,
                "open_name": _best_name(base)} if souvenir else None
    normal = sum(w * p for w, p in normal_prices) if normal_prices else None
    stattrak = sum(w * p for w, p in stattrak_prices) if stattrak_prices else None
    share = STATTRAK_SHARE if normal_prices and stattrak_prices else 1.0 if stattrak_prices else 0.0
    prices = [((1 - share) * w, p) for w, p in normal_prices] + [(share * w, p) for w, p in stattrak_prices]
    value = sum(w * p for w, p in prices)
    return {"_prices": prices, "value": round(value, 2), "normal": round(normal, 2) if normal else None,
            "stattrak": round(stattrak, 2) if stattrak else None, "open_name": _best_name(base, "souvenir" if souvenir else "normal")}


def _public(val):
    return {k: v for k, v in (val or {"value": None}).items() if not k.startswith("_")}


def _chance_above(prices, cost):
    """Aşınma × StatTrak seçeneklerinden değeri maliyeti geçenlerin toplam payı."""
    return sum(w for w, p in prices if p > cost)


def opening_analysis(contains, rare, case_price):
    """Beklenen değer, maliyete oranı ve maliyeti çıkarma ihtimali."""

    ma._load_index()
    tiers = {t: [] for t in TIER_ORDER}
    totals = dict.fromkeys(TIER_ORDER, 0)
    items = []
    for entry in contains:
        tier = entry.get("rarity") if entry.get("rarity") in TIER_ODDS else None
        if tier is None:
            continue
        totals[tier] += 1
        val = skin_value(entry["name"])
        items.append({**entry, "tier": tier, **_public(val)})
        if val:
            tiers[tier].append(val)
    seen = set()
    rare_items = []
    for entry in rare:
        if entry["name"] in seen:
            continue
        seen.add(entry["name"])
        totals["rare"] += 1
        val = skin_value(entry["name"])
        rare_items.append({**entry, "tier": "rare", **_public(val)})
        if val:
            tiers["rare"].append(val)

    cost = (case_price or 0) + KEY_PRICE_USD
    breakdown = []
    ev = 0.0
    coverage = 0.0
    win = 0.0
    complete = True
    for tier in TIER_ORDER:
        values = [v["value"] for v in tiers[tier]]
        # Nadirlik içindeki fiyatsız skinler, fiyatı bilinenlerin ortalaması sayılır;
        # çoğu fiyatsızsa bu varsayım tutmaz ve toplam değer verilmez.
        priced_share = len(values) / totals[tier] if totals[tier] else 0.0
        if priced_share < MIN_TIER_COVERAGE:
            complete = False
        odds = TIER_ODDS[tier]
        avg = sum(values) / len(values) if values else None
        if values:
            ev += odds * avg
            coverage += odds * priced_share
            win += odds * sum(_chance_above(v["_prices"], cost) for v in tiers[tier]) / len(values)
        breakdown.append({
            "tier": tier, "odds": round(odds * 100, 2), "count": len(values),
            "total": totals[tier],
            "avg": round(avg, 2) if avg is not None else None,
            "min": round(min(values), 2) if values else None,
            "max": round(max(values), 2) if values else None,
            "contribution": round(odds * avg, 2) if avg is not None else None,
        })

    complete = complete and bool(case_price)
    result = {
        "key_price": KEY_PRICE_USD,
        "case_price": case_price,
        "cost": round(cost, 2),
        "expected_value": round(ev, 2) if complete else None,
        "partial_value": round(ev, 2),
        "coverage": round(coverage * 100, 2),
        "complete": complete,
        "ratio": round(ev / cost, 3) if complete and cost > 0 else None,
        "profit_chance": round(win * 100, 1) if complete else None,
        "breakdown": breakdown,
        "items": sorted(items, key=lambda i: (TIER_ORDER.index(i["tier"]), -(i.get("value") or 0))),
        "rare_items": sorted(rare_items, key=lambda i: -(i.get("value") or 0)),
    }
    return result


def drop_table(name: str):
    """Kasa açma simülatörünün zar tablosu: kasadan çıkabilecek her aşınma / StatTrak
    seçeneğinin ihtimali ve fiyatı. Beklenen değer opening_analysis ile aynıdır."""
    _load()
    info = (_state.get("catalog") or {}).get(name)
    case = (_state["by_name"] or {}).get(name)
    if not info or info.get("kind") != "case":
        return None
    contains = json.loads(info.get("contains") or "[]")
    rare = json.loads(info.get("rare") or "[]")
    opening = opening_analysis(contains, rare, (case or {}).get("price"))
    result = {"market_hash_name": name, "image": ma.sized_image(info.get("image")),
              "cost": opening["cost"], "case_price": opening["case_price"], "key_price": KEY_PRICE_USD,
              "expected_value": opening["expected_value"], "ready": opening["complete"], "tiers": []}
    if not opening["complete"]:
        return result

    bases = ma._state.get("bases") or {}
    catalog = ma._state.get("catalog") or {}
    averages = {b["tier"]: b["avg"] for b in opening["breakdown"]}
    for tier in TIER_ORDER:
        entries = opening["rare_items"] if tier == "rare" else [i for i in opening["items"] if i["tier"] == tier]
        items = []
        for entry in entries:
            base = bases.get(entry["name"]) or {"variants": []}
            meta = catalog.get(entry["name"], {})
            normal = _variant_options(base, meta, "normal")
            stattrak = _variant_options(base, meta, "stattrak")
            share = STATTRAK_SHARE if normal and stattrak else 1.0 if stattrak else 0.0
            options = [[round((1 - share) * w, 6), v["price"], v["wear_short"], v["market_hash_name"], 0]
                       for w, v in normal]
            options += [[round(share * w, 6), v["price"], v["wear_short"], v["market_hash_name"], 1]
                        for w, v in stattrak]
            # Fiyatı bilinmeyen skin, beklenen değerdeki gibi nadirliğinin ortalaması sayılır.
            items.append({"name": entry["name"], "image": entry.get("image"),
                          "options": options or [[1.0, averages[tier], "", None, 0]]})
        result["tiers"].append({"tier": tier, "odds": TIER_ODDS[tier], "items": items})
    return result


# --------------------------------------------------
# BELLEK DİZİNİ + LİSTE + DETAY
# --------------------------------------------------


def _age_years(first_sale):
    if not first_sale:
        return None
    try:
        # Katalog "2015/1/8" biçimini de kullanır.
        d = date(*(int(part) for part in str(first_sale)[:10].replace("/", "-").split("-")))
    except (TypeError, ValueError):
        return None
    return round((datetime.now(timezone.utc).date() - d).days / 365.25, 1)


_load_lock = threading.Lock()


def _load(force: bool = False):
    """Kasa listesi yenilenince tek istek kurar; diğerleri önceki listeyle devam eder."""
    ma._load_index()      # açma değeri skin fiyatlarına dayanır
    stamp = _stamp()
    if not force and _state["rows"] is not None and _state["stamp"] == stamp:
        return
    if not _load_lock.acquire(blocking=force or _state["rows"] is None):
        return
    try:
        stamp = _stamp()
        if force or _state["rows"] is None or _state["stamp"] != stamp:
            _build(stamp)
    finally:
        _load_lock.release()


def _stamp() -> str:
    with get_connection() as conn:
        stamp = "|".join(str(ma._meta_get(conn, k)) for k in ("case_fetched_at", "case_catalog_fetched_at"))
    # Bellekteki skin dizininin damgası: dizin yenilenmeden eski fiyatlar yeni sayılmasın.
    return f"{stamp}|{ma._state.get('loaded_at')}"


def _build(stamp: str):
    with get_connection() as conn:
        catalog = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM case_catalog")}
        items = [ma.with_listing_age(dict(r)) for r in conn.execute("SELECT * FROM case_items")]

    rows, by_name = [], {}
    for item in items:
        info = catalog.get(item["market_hash_name"], {})
        kind = info.get("kind") or ("case" if item["market_hash_name"].endswith(" Case") else "other")
        analysed = ma.analyze_row(item)
        row = {
            "market_hash_name": item["market_hash_name"],
            "kind": kind,
            "type": info.get("type"),
            "image": ma.sized_image(info.get("image")),
            "first_sale_date": info.get("first_sale_date"),
            "age_years": _age_years(info.get("first_sale_date")),
            "contents_count": len(json.loads(info.get("contains") or "[]")),
            **analysed,
        }
        if kind == "case" and row["price"]:
            try:
                op = opening_analysis(json.loads(info.get("contains") or "[]"),
                                      json.loads(info.get("rare") or "[]"), row["price"])
                row["ev"] = op["expected_value"]
                row["ev_ratio"] = op["ratio"]
                row["profit_chance"] = op["profit_chance"]
            except Exception as error:  # analiz olmadan da liste çalışsın
                print(f"Kasa açma analizi hatası ({item['market_hash_name']}): {error}")
        rows.append(row)
        by_name[row["market_hash_name"]] = row

    _state.update(rows=rows, by_name=by_name, catalog=catalog, stamp=stamp)


def ensure_data():
    ma.ensure_data()
    ensure_catalog()
    _load()


# None = bilinmiyor; iki yönde de sona gider (market_all.py ile aynı kural).
SORT_KEYS = {
    "importance": lambda r: r.get("importance") or 0,
    "price": lambda r: r.get("price") or None,
    "change_7d": lambda r: r.get("change_7d"),
    "change_30d": lambda r: r.get("change_30d"),
    "volume": lambda r: r.get("volume_30d") or 0,
    "forecast": lambda r: ((r.get("forecast") or {}).get("d30") or {}).get("change"),
    "signal": lambda r: (r.get("signal") or {}).get("score"),
    "ev_ratio": lambda r: r.get("ev_ratio"),
    "age": lambda r: r.get("age_years"),
    "name": lambda r: r["market_hash_name"].lower(),
}


def _weighted_median(pairs):
    pairs = sorted((v, w) for v, w in pairs if v is not None and w > 0)
    total = sum(w for _, w in pairs)
    if not total:
        return None
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= total / 2:
            return round(v, 2)
    return None


def summary(rows):
    """Kasa piyasası özeti: endeks (hacim ağırlıklı medyan değişim) + öne çıkanlar."""
    liquid = [r for r in rows if r.get("price") and (r.get("volume_7d") or 0) >= 10]

    def slim(r, value=None):
        if not r:
            return None
        return {"market_hash_name": r["market_hash_name"], "image": r.get("image"),
                "price": r.get("price"), "change_7d": r.get("change_7d"),
                "volume_30d": r.get("volume_30d"), "value": value}

    def best(pool, key, reverse=True):
        pool = [r for r in pool if key(r) is not None]
        if not pool:
            return None
        return max(pool, key=key) if reverse else min(pool, key=key)

    gainer = best([r for r in liquid if abs(r.get("change_7d") or 0) <= 300], lambda r: r.get("change_7d"))
    loser = best([r for r in liquid if abs(r.get("change_7d") or 0) <= 300], lambda r: r.get("change_7d"), reverse=False)
    traded = best(rows, lambda r: r.get("volume_30d") or None)
    cheap = best([r for r in liquid if (r.get("signal") or {}).get("key") == "cheap"],
                 lambda r: (r.get("signal") or {}).get("score"))
    ev_best = best([r for r in liquid if r.get("ev_ratio") is not None], lambda r: r.get("ev_ratio"))
    return {
        "count": len(rows),
        "index_7d": _weighted_median([(r.get("change_7d"), r.get("volume_7d") or 0) for r in rows]),
        "index_30d": _weighted_median([(r.get("change_30d"), r.get("volume_30d") or 0) for r in rows]),
        "up": sum(1 for r in rows if r.get("trend") == "up"),
        "down": sum(1 for r in rows if r.get("trend") == "down"),
        "flat": sum(1 for r in rows if r.get("trend") == "flat"),
        "volume_30d": sum(r.get("volume_30d") or 0 for r in rows),
        # İlan sayısı bilinmiyorsa toplam da bilinmiyor (0 $ değil).
        "market_value_listed": (round(sum((r.get("price") or 0) * (r.get("listings") or 0) for r in rows), 2)
                                if any(r.get("listings") is not None for r in rows) else None),
        "gainer": slim(gainer, gainer and gainer.get("change_7d")),
        "loser": slim(loser, loser and loser.get("change_7d")),
        "traded": slim(traded, traded and traded.get("volume_30d")),
        "cheap": slim(cheap, cheap and cheap["signal"]["score"]),
        "ev_best": slim(ev_best, ev_best and ev_best.get("ev_ratio")),
        "key_price": KEY_PRICE_USD,
    }


def list_cases(kind: str | None = "case", q: str = "", sort: str = "importance", order: str = "desc"):
    _load()
    rows = _state["rows"] or []
    counts = {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS}
    if kind:
        rows = [r for r in rows if r["kind"] == kind]
    pool_for_summary = rows
    if q:
        norm_q = ma.normalize(q).replace("kasa", "case").replace("kapsul", "capsule")
        tokens = norm_q.split()
        rows = [r for r in rows if all(t in ma.normalize(r["market_hash_name"]) for t in tokens)]
    keyfn = SORT_KEYS.get(sort, SORT_KEYS["importance"])
    known = sorted((r for r in rows if keyfn(r) is not None), key=keyfn, reverse=(order == "desc"))
    rows = known + [r for r in rows if keyfn(r) is None]
    return {
        "rows": rows,
        "total": len(rows),
        "kind_counts": counts,
        "summary": summary(pool_for_summary),
        "status": status(),
    }


def status():
    with get_connection() as conn:
        return {
            "count": conn.execute("SELECT COUNT(*) FROM case_items").fetchone()[0],
            "catalog_count": conn.execute("SELECT COUNT(*) FROM case_catalog").fetchone()[0],
            "fetched_at": ma._meta_get(conn, "case_fetched_at"),
            "market_fetched_at": ma._meta_get(conn, "market_fetched_at"),
            **ma._public_error(ma._state.get("last_error")),
            "loading": ma._lock.locked(),
            "key_price": KEY_PRICE_USD,
        }


def case_detail(name: str, with_history: bool = False, refresh: bool = False):
    _load()
    row = (_state["by_name"] or {}).get(name)
    info = (_state.get("catalog") or {}).get(name)
    if row is None and info is None:
        return None
    info = info or {}
    contains = json.loads(info.get("contains") or "[]")
    rare = json.loads(info.get("rare") or "[]")

    with get_connection() as conn:
        snaps = conn.execute(
            "SELECT date, price, volume FROM market_snap_daily WHERE market_hash_name = ? ORDER BY date",
            (name,),
        ).fetchall()

    kind = (row or {}).get("kind") or info.get("kind") or "other"
    opening = None
    if kind == "case" and contains:
        opening = opening_analysis(contains, rare, (row or {}).get("price"))
    elif contains:
        ma._load_index()
        items = []
        for entry in contains:
            val = _public(skin_value(entry["name"], souvenir=kind == "souvenir"))
            items.append({**entry, **val})
        opening = {"items": items, "rare_items": [], "expected_value": None}

    result = {
        "market_hash_name": name,
        "kind": kind,
        "type": info.get("type"),
        "image": (row or {}).get("image") or info.get("image"),
        "first_sale_date": info.get("first_sale_date"),
        "age_years": _age_years(info.get("first_sale_date")),
        "market": row,
        "opening": opening,
        "snapshots": [{"date": s["date"], "price": s["price"], "volume": s["volume"]} for s in snaps],
        "history": None,
    }
    if with_history:
        result["history"] = ma.deep_history(name, snaps, refresh=refresh)
    return result
