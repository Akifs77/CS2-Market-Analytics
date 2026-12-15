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
import statistics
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

WEAR_RANGES = [
    ("Factory New", 0.00, 0.07),
    ("Minimal Wear", 0.07, 0.15),
    ("Field-Tested", 0.15, 0.38),
    ("Well-Worn", 0.38, 0.45),
    ("Battle-Scarred", 0.45, 1.00),
]

_state = {"rows": None, "by_name": None, "stamp": None, "names": None}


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
                updated_at TEXT NOT NULL
            )
        """)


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
    _state["stamp"] = None
    _state["names"] = None
    return len(rows)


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


def store_market(entries, listing_by_name, now_text: str, today: str):
    """refresh_market'in ayırdığı kasa satırlarını kaydeder."""

    rows, snaps = [], []
    for entry in entries or []:
        mhn = entry.get("market_hash_name") or ""
        h24 = entry.get("last_24_hours") or {}
        d7 = entry.get("last_7_days") or {}
        d30 = entry.get("last_30_days") or {}
        d90 = entry.get("last_90_days") or {}
        listing = listing_by_name.get(mhn) or {}
        rows.append((
            mhn,
            ma._num(listing.get("min_price")), ma._num(listing.get("suggested_price")),
            ma._int(listing.get("quantity")),
            ma._num(h24.get("avg")), ma._num(h24.get("median")), ma._int(h24.get("volume")),
            ma._num(d7.get("avg")), ma._num(d7.get("median")), ma._int(d7.get("volume")),
            ma._num(d30.get("avg")), ma._num(d30.get("median")), ma._num(d30.get("min")),
            ma._num(d30.get("max")), ma._int(d30.get("volume")),
            ma._num(d90.get("avg")), ma._num(d90.get("median")), ma._int(d90.get("volume")),
            now_text,
        ))
        price = ma._num(h24.get("median")) or ma._num(d7.get("median"))
        if price:
            snaps.append((mhn, today, price, ma._int(h24.get("volume"))))
    if not rows:
        return 0
    with get_connection() as conn:
        conn.execute("DELETE FROM case_items")
        conn.executemany(f"INSERT OR REPLACE INTO case_items VALUES ({', '.join(['?'] * 19)})", rows)
        conn.executemany("""
            INSERT OR REPLACE INTO market_snap_daily (market_hash_name, date, price, volume)
            VALUES (?, ?, ?, ?)
        """, snaps)
        ma._meta_set(conn, "case_fetched_at", now_text)
    _state["stamp"] = None
    return len(rows)


# --------------------------------------------------
# KASA AÇMA ANALİZİ (beklenen değer)
# --------------------------------------------------


def _wear_weights(min_float, max_float):
    lo = float(min_float) if min_float is not None else 0.0
    hi = float(max_float) if max_float is not None else 1.0
    if hi <= lo:
        hi = lo + 1e-6
    weights = {}
    for wear, a, b in WEAR_RANGES:
        overlap = max(0.0, min(hi, b) - max(lo, a))
        if overlap > 0:
            weights[wear] = overlap / (hi - lo)
    return weights


def _variant_value(base, info, variant):
    prices = {v["wear"]: v["price"] for v in base["variants"] if v["variant"] == variant and v.get("price")}
    if not prices:
        return None
    if None in prices:          # aşınmasız (ör. vanilla bıçak)
        return prices[None]
    weights = _wear_weights(info.get("min_float"), info.get("max_float"))
    total = weight = 0.0
    for wear, w in weights.items():
        if wear in prices:
            total += w * prices[wear]
            weight += w
    if weight > 0:
        return total / weight
    return statistics.median(prices.values())


def _best_name(base):
    """Skin penceresinde açılacak varyant: en çok satılan normal sürüm."""
    normals = [v for v in base["variants"] if v["variant"] == "normal"] or base["variants"]
    if not normals:
        return None
    return max(normals, key=lambda v: (v.get("volume_30d") or 0, v.get("price") or 0))["market_hash_name"]


def skin_value(base_name: str):
    """İçerikteki bir skinin kasadan çıkınca ortalama değeri (aşınma + %10 StatTrak)."""
    bases = ma._state.get("bases") or {}
    catalog = ma._state.get("catalog") or {}
    base = bases.get(base_name)
    if not base or not base.get("variants"):
        return None
    info = catalog.get(base_name, {})
    normal = _variant_value(base, info, "normal")
    stattrak = _variant_value(base, info, "stattrak")
    if normal is None and stattrak is None:
        return None
    if normal is None:
        value = stattrak
    elif stattrak is None:
        value = normal
    else:
        value = (1 - STATTRAK_SHARE) * normal + STATTRAK_SHARE * stattrak
    return {"value": round(value, 2), "normal": round(normal, 2) if normal else None,
            "stattrak": round(stattrak, 2) if stattrak else None, "open_name": _best_name(base)}


def opening_analysis(contains, rare, case_price):
    """Beklenen değer, maliyete oranı ve maliyeti çıkarma ihtimali."""

    ma._load_index()
    tiers = {t: [] for t in TIER_ORDER}
    items = []
    for entry in contains:
        tier = entry.get("rarity") if entry.get("rarity") in TIER_ODDS else None
        if tier is None:
            continue
        val = skin_value(entry["name"])
        items.append({**entry, "tier": tier, **(val or {"value": None})})
        if val:
            tiers[tier].append(val["value"])
    seen = set()
    rare_items = []
    for entry in rare:
        if entry["name"] in seen:
            continue
        seen.add(entry["name"])
        val = skin_value(entry["name"])
        rare_items.append({**entry, "tier": "rare", **(val or {"value": None})})
        if val:
            tiers["rare"].append(val["value"])

    cost = (case_price or 0) + KEY_PRICE_USD
    breakdown = []
    ev = 0.0
    coverage = 0.0
    win = 0.0
    for tier in TIER_ORDER:
        values = tiers[tier]
        odds = TIER_ODDS[tier]
        avg = sum(values) / len(values) if values else None
        if values:
            ev += odds * avg
            coverage += odds
            win += odds * sum(1 for v in values if v > cost) / len(values)
        breakdown.append({
            "tier": tier, "odds": round(odds * 100, 2), "count": len(values),
            "avg": round(avg, 2) if avg is not None else None,
            "min": round(min(values), 2) if values else None,
            "max": round(max(values), 2) if values else None,
            "contribution": round(odds * avg, 2) if avg is not None else None,
        })

    complete = coverage > 0.999
    result = {
        "key_price": KEY_PRICE_USD,
        "case_price": case_price,
        "cost": round(cost, 2),
        "expected_value": round(ev, 2) if complete else None,
        "partial_value": round(ev, 2),
        "coverage": round(coverage * 100, 2),
        "ratio": round(ev / cost, 3) if complete and cost > 0 else None,
        "profit_chance": round(win * 100, 1) if complete else None,
        "breakdown": breakdown,
        "items": sorted(items, key=lambda i: (TIER_ORDER.index(i["tier"]), -(i.get("value") or 0))),
        "rare_items": sorted(rare_items, key=lambda i: -(i.get("value") or 0)),
    }
    return result


# --------------------------------------------------
# BELLEK DİZİNİ + LİSTE + DETAY
# --------------------------------------------------


def _age_years(first_sale):
    if not first_sale:
        return None
    try:
        d = date.fromisoformat(str(first_sale)[:10])
    except ValueError:
        return None
    return round((datetime.now(timezone.utc).date() - d).days / 365.25, 1)


def _load(force: bool = False):
    with get_connection() as conn:
        stamp = "|".join(str(ma._meta_get(conn, k)) for k in
                         ("case_fetched_at", "case_catalog_fetched_at", "market_fetched_at"))
    if not force and _state["rows"] is not None and _state["stamp"] == stamp:
        return
    with get_connection() as conn:
        catalog = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM case_catalog")}
        items = [dict(r) for r in conn.execute("SELECT * FROM case_items")]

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

    _state["rows"] = rows
    _state["by_name"] = by_name
    _state["catalog"] = catalog
    _state["stamp"] = stamp


def ensure_data():
    ma.ensure_data()
    _load()


SORT_KEYS = {
    "importance": lambda r: r.get("importance") or 0,
    "price": lambda r: r.get("price") or 0,
    "change_7d": lambda r: r.get("change_7d") if r.get("change_7d") is not None else -9e9,
    "change_30d": lambda r: r.get("change_30d") if r.get("change_30d") is not None else -9e9,
    "volume": lambda r: r.get("volume_30d") or 0,
    "forecast": lambda r: ((r.get("forecast") or {}).get("d30") or {}).get("change", -9e9),
    "signal": lambda r: (r.get("signal") or {}).get("score", -9e9),
    "ev_ratio": lambda r: r.get("ev_ratio") if r.get("ev_ratio") is not None else -9e9,
    "age": lambda r: r.get("age_years") or 0,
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
        "market_value_listed": round(sum((r.get("price") or 0) * (r.get("listings") or 0) for r in rows), 2),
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
    rows = sorted(rows, key=keyfn, reverse=(order == "desc"))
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
            "last_error": ma._state.get("last_error"),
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
            val = skin_value(entry["name"]) or {}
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
