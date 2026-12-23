"""Trade-up kontrat hesaplayıcı.

CS2 kuralları (Ekim 2025 güncellemesinden beri):
- Normal kontrat: aynı nadirlikte 10 skin -> bir üst nadirlikte 1 skin
  (Consumer -> Industrial -> Mil-Spec -> Restricted -> Classified -> Covert).
  Her girdi kendi koleksiyonuna 1/10 pay verir; o pay koleksiyonun bir üst
  nadirlikteki skinleri arasında eşit bölünür.
- Bıçak/eldiven kontratı: 5 Gizli (Covert) skin -> girdinin geldiği kasanın
  "altın" (★) havuzundan 1 eşya. Her girdi kasasına 1/5 pay verir.
- StatTrak ve normal karıştırılamaz; StatTrak girdi StatTrak çıktı verir
  (StatTrak eldiven olmadığı için StatTrak bıçak kontratında eldivenler çıkmaz).
  Hatıra (Souvenir) skinler kullanılamaz.
- Çıktı aşınması: her girdinin aşınması kendi aralığına göre 0-1'e
  normalleştirilir ((f - min) / (max - min)), ortalaması alınır ve çıkan
  skinin aralığına yayılır: min_o + ort * (max_o - min_o).

Valve resmi oran yayımlamaz; bu hesap topluluğun kabul ettiği kurallara dayanır.
Fiyatlar Skinport satış verisinden (market_all) gelir.
"""

from __future__ import annotations

import json
import threading
import time

from . import market_all as ma
from .config import STEAM_SELLER_FEE_DIVISOR
from .db import get_connection

RARITIES = ["Consumer Grade", "Industrial Grade", "Mil-Spec Grade", "Restricted", "Classified", "Covert"]
NEXT = {RARITIES[i]: RARITIES[i + 1] for i in range(len(RARITIES) - 1)}
WEAR_LIMITS = [(0.07, "Factory New"), (0.15, "Minimal Wear"), (0.38, "Field-Tested"),
               (0.45, "Well-Worn"), (1.01, "Battle-Scarred")]
SKIP_COLLECTIONS = {None, "", "Limited Edition Item"}
# Steam kesintisi alıcının ödediğinden fiyat / 1,15 bırakır: %15 değil %13,04 (sitenin geri kalanıyla aynı).
FEES = {"steam": 1 - 1 / STEAM_SELLER_FEE_DIVISOR, "skinport": 0.08, "none": 0.0}
MODES = {"normal": 10, "knife": 5}

_lock = threading.Lock()
_state = {"stamp": None, "skins": None, "pools": None, "rare": None, "checked_at": 0.0}
RECHECK_SECONDS = 60   # katalog tarihine en fazla dakikada bir bakılır (hesaplar hızlı kalsın)


class TradeupError(ValueError):
    """Kullanıcıya gösterilecek, anlaşılır hata (TR / EN)."""

    def __init__(self, tr: str, en: str):
        super().__init__(tr)
        self.tr = tr
        self.en = en


def wear_for(value: float | None) -> str | None:
    if value is None:
        return None
    for limit, name in WEAR_LIMITS:
        if value < limit:
            return name
    return "Battle-Scarred"


# --------------------------------------------------
# Katalog dizini
# --------------------------------------------------

def _load():
    with _lock:
        if _state["skins"] is not None and time.time() - _state["checked_at"] < RECHECK_SECONDS:
            return _state
    with get_connection() as conn:
        a = conn.execute("SELECT value FROM market_meta WHERE key='catalog_fetched_at'").fetchone()
        b = conn.execute("SELECT value FROM market_meta WHERE key='case_catalog_fetched_at'").fetchone()
        stamp = (a[0] if a else None, b[0] if b else None)
        with _lock:
            if _state["skins"] is not None and _state["stamp"] == stamp:
                _state["checked_at"] = time.time()
                return _state
        skins = {row["base_name"]: dict(row) for row in conn.execute(
            "SELECT base_name, weapon, category, rarity, rarity_color, image, stattrak, souvenir, "
            "min_float, max_float, collection, crate FROM skin_catalog")}
        try:
            crates = [dict(row) for row in conn.execute("SELECT name, rare FROM case_catalog WHERE kind='case'")]
        except Exception:
            crates = []

    if not crates:
        from . import cases      # bıçak kontratının havuzu kasa kataloğundan gelir
        cases.ensure_catalog()

    pools: dict = {}
    for skin in skins.values():
        coll = skin.get("collection")
        if coll in SKIP_COLLECTIONS or skin.get("rarity") not in RARITIES:
            continue
        pools.setdefault((coll, skin["rarity"]), []).append(skin["base_name"])
    for names in pools.values():
        names.sort()

    rare: dict = {}
    for crate in crates:
        try:
            items = [i.get("name") for i in json.loads(crate.get("rare") or "[]") if i.get("name")]
        except ValueError:
            items = []
        if items:
            # Katalog Doppler'i her faz için ayrı yazar; hepsi tek desen sayılır. Satış adetleri
            # bunu doğruluyor: Doppler, aynı kasanın Tiger Tooth'u kadar satılıyor, 7 katı değil.
            rare[crate["name"]] = list(dict.fromkeys(items))

    for skin in skins.values():
        skin["image"] = ma.sized_image(skin.get("image"))

    with _lock:
        _state.update(stamp=stamp, skins=skins, pools=pools, rare=rare, checked_at=time.time())
    return _state


def _row(base_name: str, wear: str | None, variant: str):
    by_name = ma._state.get("by_name") or {}
    return by_name.get(ma.build_market_name(base_name, wear, variant))


def _price(base_name: str, wear: str | None, variant: str):
    row = _row(base_name, wear, variant)
    if row is None:
        return None, ma.build_market_name(base_name, wear, variant)
    return row.get("price"), row["market_hash_name"]


def input_info(base_name: str, mode: str = "normal") -> dict | None:
    """Bir skinin kontratta kullanılıp kullanılamayacağı ve neden."""
    state = _load()
    skin = state["skins"].get(base_name)
    if not skin:
        return None
    out = {
        "base_name": base_name,
        "rarity": skin.get("rarity"),
        "rarity_color": skin.get("rarity_color"),
        "collection": skin.get("collection"),
        "crate": skin.get("crate"),
        "min_float": skin.get("min_float"),
        "max_float": skin.get("max_float"),
        "stattrak": bool(skin.get("stattrak")),
        "image": skin.get("image"),
        "ok": False,
        "reason": None,
    }
    if mode == "knife":
        if skin.get("rarity") != "Covert" or (skin.get("category") in ("Knives", "Gloves")):
            out["reason"] = "Bıçak kontratına sadece Gizli (Covert) silah skinleri girer."
        elif not state["rare"].get(skin.get("crate") or ""):
            out["reason"] = "Bu skin bir kasadan çıkmıyor; bıçak/eldiven havuzu yok."
        else:
            out["ok"] = True
            out["pool_size"] = len(set(state["rare"][skin["crate"]]))
        return out
    nxt = NEXT.get(skin.get("rarity"))
    if skin.get("collection") in SKIP_COLLECTIONS:
        out["reason"] = "Bu skin bir koleksiyona ait değil, kontrata girmez."
    elif nxt is None:
        out["reason"] = "En üst nadirlik; normal kontrata girmez (Gizli için bıçak kontratını seç)."
    elif not state["pools"].get((skin["collection"], nxt)):
        out["reason"] = "Koleksiyonunda bir üst nadirlikte skin yok."
    else:
        out["ok"] = True
        out["next_rarity"] = nxt
        out["pool_size"] = len(state["pools"][(skin["collection"], nxt)])
    return out


def search_inputs(query: str, mode: str = "normal", rarity: str | None = None,
                  stattrak: bool = False, limit: int = 8) -> list[dict]:
    """Kontrata eklenebilecek skinleri arar; uygun olmayanlar nedeniyle döner."""
    found = ma.search(query, limit=max(limit * 3, 20), variant="stattrak" if stattrak else "normal")
    out = []
    for r in found.get("results", []):
        info = input_info(r["base_name"], mode)
        if not info:
            continue
        if rarity and info["rarity"] != rarity:
            info["ok"] = False
            info["reason"] = info["reason"] or "Kontrattaki diğer skinlerle aynı nadirlikte değil."
        if stattrak and not info["stattrak"]:
            info["ok"] = False
            info["reason"] = info["reason"] or "Bu skinin StatTrak sürümü yok."
        info["wears"] = r.get("wears") or []
        info["price"] = r.get("price")
        out.append(info)
        if len(out) >= limit:
            break
    out.sort(key=lambda x: not x["ok"])
    return out


# --------------------------------------------------
# Hesap
# --------------------------------------------------

def _norm(value, lo, hi):
    if lo is None or hi is None or hi <= lo:
        return 0.0
    return min(1.0, max(0.0, (value - lo) / (hi - lo)))


def calculate(inputs: list[dict], mode: str = "normal", stattrak: bool = False, fee: str = "steam") -> dict:
    if mode not in MODES:
        raise TradeupError("Geçersiz kontrat türü.", "Invalid contract type.")
    need = MODES[mode]
    if len(inputs) != need:
        raise TradeupError(f"Bu kontrat için tam {need} skin gerekir (şu an {len(inputs)}).",
                           f"This contract needs exactly {need} skins (now {len(inputs)}).")
    fee_rate = FEES.get(fee, FEES["steam"])
    variant = "stattrak" if stattrak else "normal"
    state = _load()
    ma._load_index()

    rows = []
    rarity = None
    cost_total = 0.0
    cost_known = True
    norm_sum = 0.0
    weights: dict = {}
    for i, item in enumerate(inputs):
        name = str(item.get("name") or "").strip()
        info = input_info(name, mode)
        if not info:
            raise TradeupError(f"{i + 1}. skin bulunamadı: {name}", f"Skin #{i + 1} not found: {name}")
        if not info["ok"]:
            raise TradeupError(f"{name}: {info['reason']}", f"{name}: cannot be used in this contract.")
        if rarity is None:
            rarity = info["rarity"]
        elif info["rarity"] != rarity:
            raise TradeupError("Kontrattaki tüm skinler aynı nadirlikte olmalı.",
                               "All skins in a contract must have the same rarity.")
        if stattrak and not info["stattrak"]:
            raise TradeupError(f"{name}: StatTrak sürümü yok.", f"{name}: has no StatTrak version.")
        lo, hi = info["min_float"], info["max_float"]
        try:
            fl = float(item.get("float"))
        except (TypeError, ValueError):
            fl = None
        if fl is None:
            fl = (lo + hi) / 2 if lo is not None and hi is not None else 0.5
        if lo is not None and hi is not None and not (lo - 1e-9 <= fl <= hi + 1e-9):
            raise TradeupError(f"{name}: aşınma {lo:.2f} ile {hi:.2f} arasında olmalı.",
                               f"{name}: float must be between {lo:.2f} and {hi:.2f}.")
        wear = wear_for(fl) if lo is not None else None
        market_price, mhn = _price(name, wear, variant)
        try:
            cost = float(item["price"]) if item.get("price") not in (None, "") else market_price
        except (TypeError, ValueError):
            cost = market_price
        if cost is None or cost < 0:
            cost_known = False
            cost = 0.0
        cost_total += cost
        norm_sum += _norm(fl, lo, hi)
        group = info["crate"] if mode == "knife" else info["collection"]
        weights[group] = weights.get(group, 0) + 1
        rows.append({"name": name, "float": round(fl, 6), "wear": wear, "price": round(cost, 2),
                     "market_price": market_price, "market_hash_name": mhn, "group": group})

    avg_norm = norm_sum / need
    outcomes: dict = {}
    for group, count in weights.items():
        if mode == "knife":
            pool = [n for n in state["rare"].get(group, []) if not (stattrak and "Gloves" in n or stattrak and "Wraps" in n)]
        else:
            pool = state["pools"].get((group, NEXT[rarity]), [])
        if not pool:
            raise TradeupError(f"{group}: çıkabilecek skin yok.", f"{group}: no possible outcome.")
        share = count / need / len(pool)
        for base in pool:
            outcomes[base] = outcomes.get(base, 0.0) + share

    results = []
    ev_gross = 0.0
    ev_known_prob = 0.0
    for base, prob in outcomes.items():
        skin = state["skins"].get(base, {})
        lo, hi = skin.get("min_float"), skin.get("max_float")
        if lo is not None and hi is not None:
            out_float = lo + avg_norm * (hi - lo)
            wear = wear_for(out_float)
        else:
            out_float, wear = None, None
        row = _row(base, wear, variant)
        price = row.get("price") if row else None
        mhn = row["market_hash_name"] if row else None
        net = round(price * (1 - fee_rate), 2) if price is not None else None
        if price is not None:
            ev_gross += prob * price
            ev_known_prob += prob
        results.append({
            "name": base,
            "market_hash_name": mhn or ma.build_market_name(base, wear, variant),
            "probability": round(prob, 6),
            "float": round(out_float, 6) if out_float is not None else None,
            "wear": wear,
            "price": price,
            "price_basis": (row or {}).get("price_basis"),
            "volume_30d": (row or {}).get("volume_30d") or 0,
            "net": net,
            "profit": round(net - cost_total, 2) if net is not None and cost_known else None,
            "rarity": skin.get("rarity"),
            "rarity_color": skin.get("rarity_color"),
            "image": skin.get("image"),
            "group": skin.get("collection") or skin.get("crate"),
        })
    results.sort(key=lambda r: (-r["probability"], -(r["price"] or 0)))

    ev_net = ev_gross * (1 - fee_rate)
    priced = [r for r in results if r["net"] is not None]
    profit_prob = sum(r["probability"] for r in priced if cost_known and r["net"] > cost_total)
    # Fiyatı bilinmeyen sonuç 0 $ demek değildir: eksikse kâr, getiri ve ihtimal verilmez.
    complete = cost_known and ev_known_prob >= 0.999
    summary = {
        "mode": mode,
        "stattrak": stattrak,
        "fee": fee,
        "fee_rate": fee_rate,
        "input_rarity": rarity,
        "output_rarity": "★" if mode == "knife" else NEXT[rarity],
        "cost": round(cost_total, 2) if cost_known else None,
        "avg_normalized_float": round(avg_norm, 6),
        "ev_gross": round(ev_gross, 2),
        "ev_net": round(ev_net, 2),
        "complete": complete,
        "expected_profit": round(ev_net - cost_total, 2) if complete else None,
        # Eksik fiyat azsa (en çok %10) kaba tahmin: fiyatsız sonuçlar diğerlerinin ortalaması sayılır.
        "expected_profit_estimate": (round(ev_net / ev_known_prob - cost_total, 2)
                                     if cost_known and ev_known_prob >= 0.9 else None),
        "roi_percent": round((ev_net / cost_total - 1) * 100, 1) if complete and cost_total > 0 else None,
        "profit_probability": round(profit_prob, 4) if complete else None,
        "profit_probability_min": round(profit_prob, 4) if cost_known else None,
        "priced_probability": round(ev_known_prob, 4),
        "best": max(priced, key=lambda r: r["net"])["name"] if priced else None,
        "worst": min(priced, key=lambda r: r["net"])["name"] if priced else None,
        "outcome_count": len(results),
    }
    return {"summary": summary, "inputs": rows, "outcomes": results}


__all__ = ["calculate", "search_inputs", "input_info", "TradeupError", "wear_for", "RARITIES"]


# --------------------------------------------------
# Kârlı kontrat fikirleri
# --------------------------------------------------

WEAR_RANGES = {"Factory New": (0.0, 0.07), "Minimal Wear": (0.07, 0.15), "Field-Tested": (0.15, 0.38),
               "Well-Worn": (0.38, 0.45), "Battle-Scarred": (0.45, 1.0)}
_ideas_cache: dict = {}
# Liste boşsa nedeni: kod -> (TR, EN)
IDEA_REASONS = {
    "listings_missing": ("Skinport ilan verisi şu an yok; girdilerin gerçekten satışta olup olmadığı bilinmediği "
                         "için kontrat önerilmiyor. Birkaç dakika sonra tekrar dene.",
                         "Skinport listing data is unavailable right now, so we can't tell whether the inputs are "
                         "actually for sale. Try again in a few minutes."),
    "no_match": ("Bu seçimlerle, girdileri satışta bulunan ve fiyatı satışlara dayanan kontrat yok.",
                 "No contract matches these filters with inputs for sale and prices backed by real sales."),
}
IDEA_MIN_COST = 3.0            # bütçe seçilmediyse kontratın alt sınırı ($); 1 $'lık kontratta yüzde anlamsız
IDEA_MIN_OUTCOME_SALES = 10    # çıktının fiyatı ayda en az bu kadar satışa dayanmalı
IDEA_MAX_PRICE_GAP = 1.25      # son fiyat, 30 günlük medyandan ve ilandan en çok bu kat ayrılabilir
IDEA_WEAK_SHARE = 0.10         # zayıf fiyatlı çıktıların ihtimal ve değer payı en fazla bu kadar
IDEA_FLOAT_SLIP = 0.10         # girdiler tipik aşınmadan bu kadar (aralığın %'si) kötü gelirse...
IDEA_MIN_KEPT_VALUE = 0.75     # ...beklenen değerin en az bu kadarı kalmalı


def _typical_float(lo, hi, wear):
    """O aşınmada piyasada bulunan tipik aşınma: aralıkların kesişiminin ortası."""
    a, b = WEAR_RANGES[wear]
    lo2, hi2 = max(a, lo), min(b, hi)
    if hi2 <= lo2:
        return None
    return round((lo2 + hi2) / 2, 4)


def _buyable(row, need: int) -> bool:
    """Bu fiyattan kontrata yetecek kadar girdi gerçekten alınabilir mi?"""
    price, ask, median = row["price"], row.get("min_price"), row.get("avg_30d")
    if row.get("price_basis") == "listing" or (row.get("volume_7d") or 0) < need or (row.get("listings") or 0) < need:
        return False
    if not ask or ask > price * IDEA_MAX_PRICE_GAP:
        return False
    return not median or median <= price * IDEA_MAX_PRICE_GAP


def _solid_outcome(row, min_sales: int) -> bool:
    """Çıktının fiyatı gerçek satışlara mı dayanıyor? Tek bir pahalı satış ya da ilan sayılmaz."""
    if not row or row.get("price_basis") == "listing" or (row.get("volume_30d") or 0) < min_sales:
        return False
    median = row.get("avg_30d")
    return bool(median) and row["price"] <= median * IDEA_MAX_PRICE_GAP


def ideas(mode: str = "normal", stattrak: bool = False, fee: str = "steam",
          max_cost: float | None = None, min_volume: int = 20, limit: int = 20,
          min_input_price: float = 0.10, min_outcome_volume: int = IDEA_MIN_OUTCOME_SALES) -> dict:
    """Her koleksiyon (ya da kasa) + nadirlik + aşınma için en ucuz girdiyle
    10 (5) aynı skinden kurulan kontratı hesaplar; getiri oranına göre sıralar.

    Varsayım: girdiler o aşınmanın tipik aşınmasında alınır. Gerçek sonuç,
    aldığın skinlerin gerçek aşınmasına göre değişir; hesaplayıcıda kontrol edilir.
    Yalnızca gerçekten kurulabilecek kontratlar: girdisi o fiyattan yeterince bulunan,
    çıktı fiyatı satışlara dayanan, aşınma biraz kayınca değeri çökmeyen.
    """
    state = _load()
    ma._load_index()
    variant = "stattrak" if stattrak else "normal"
    key = (mode, stattrak, fee, max_cost, min_volume, limit, min_input_price, min_outcome_volume, state["stamp"], ma._state.get("loaded_at"))
    if key in _ideas_cache:
        return _ideas_cache[key]
    by_name = ma._state.get("by_name") or {}
    need = MODES[mode]

    # Grup (koleksiyon/kasa) -> uygun girdi skinleri
    groups: dict = {}
    for skin in state["skins"].values():
        if mode == "knife":
            if skin.get("rarity") != "Covert" or skin.get("category") in ("Knives", "Gloves"):
                continue
            group = skin.get("crate")
            if not state["rare"].get(group or ""):
                continue
            rarity = "Covert"
        else:
            rarity = skin.get("rarity")
            group = skin.get("collection")
            if group in SKIP_COLLECTIONS or rarity not in NEXT or not state["pools"].get((group, NEXT[rarity])):
                continue
        if stattrak and not skin.get("stattrak"):
            continue
        if skin.get("min_float") is None or skin.get("max_float") is None:
            continue
        groups.setdefault((group, rarity), []).append(skin)

    found = []
    for (group, rarity), skins in groups.items():
        for wear in WEAR_RANGES:
            best = None
            for skin in skins:
                fl = _typical_float(skin["min_float"], skin["max_float"], wear)
                if fl is None:
                    continue
                row = by_name.get(ma.build_market_name(skin["base_name"], wear, variant))
                if (not row or not row.get("price") or row["price"] < min_input_price
                        or (row.get("volume_30d") or 0) < min_volume or not _buyable(row, need)):
                    continue
                if best is None or row["price"] < best[1]:
                    best = (skin, row["price"], fl)
            if best is None:
                continue
            skin, price, fl = best
            if price * need > max_cost if max_cost is not None else price * need < IDEA_MIN_COST:
                continue
            try:
                calc = calculate([{"name": skin["base_name"], "float": fl}] * need, mode=mode,
                                 stattrak=stattrak, fee=fee)
            except TradeupError:
                continue
            s = calc["summary"]
            if s["priced_probability"] < 0.999 or not s["cost"]:
                continue
            # Fiyatı zayıf çıktılar ihtimalin ya da beklenen değerin %10'undan fazlasını taşıyorsa atla.
            weak = [o for o in calc["outcomes"]
                    if not _solid_outcome(by_name.get(o["market_hash_name"]), min_outcome_volume)]
            if (sum(o["probability"] for o in weak) > IDEA_WEAK_SHARE
                    or sum(o["probability"] * o["price"] for o in weak) > IDEA_WEAK_SHARE * s["ev_gross"]):
                continue
            # Çıktı aşınma sınırının tam kıyısındaysa getiri, on girdinin de şanslı gelmesine bağlıdır.
            low, high = (max(WEAR_RANGES[wear][0], skin["min_float"]), min(WEAR_RANGES[wear][1], skin["max_float"]))
            slipped = calculate([{"name": skin["base_name"], "float": fl + IDEA_FLOAT_SLIP * (high - low),
                                  "price": price}] * need, mode=mode, stattrak=stattrak, fee=fee)["summary"]
            if slipped["priced_probability"] < 0.999 or slipped["ev_gross"] < IDEA_MIN_KEPT_VALUE * s["ev_gross"]:
                continue
            top = calc["outcomes"][0] if calc["outcomes"] else None
            found.append({
                "group": group,
                "input": skin["base_name"],
                "input_rarity": rarity,
                "input_wear": wear,
                "input_float": fl,
                "input_price": price,
                "image": skin.get("image"),
                "rarity_color": skin.get("rarity_color"),
                "min_float": skin.get("min_float"),
                "max_float": skin.get("max_float"),
                "collection": skin.get("collection"),
                "crate": skin.get("crate"),
                "stattrak_ok": bool(skin.get("stattrak")),
                "cost": s["cost"],
                "ev_net": s["ev_net"],
                "expected_profit": s["expected_profit"],
                "roi_percent": s["roi_percent"],
                "profit_probability": s["profit_probability"],
                "outcomes": s["outcome_count"],
                "best": s["best"],
                "top_outcome": top["name"] if top else None,
            })
    found.sort(key=lambda r: (r["roi_percent"] if r["roi_percent"] is not None else -1e9), reverse=True)
    result = {"mode": mode, "stattrak": stattrak, "fee": fee, "count": len(found), "ideas": found[:limit],
              "reason": None, "reason_text": None}
    if not found:
        known = any(r.get("listings") is not None for r in by_name.values())
        result["reason"] = "no_match" if known else "listings_missing"
        result["reason_text"] = dict(zip(("tr", "en"), IDEA_REASONS[result["reason"]]))
    if len(_ideas_cache) > 32:
        _ideas_cache.clear()
    _ideas_cache[key] = result
    return result


# --------------------------------------------------
# Koleksiyonlar (kontrat kurarken hangi skinin nereye çıktığını görmek için)
# --------------------------------------------------

WEAR_ORDER = ["Factory New", "Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred"]


def _wear_prices(base: str, variant: str, lo, hi) -> list[dict]:
    out = []
    for wear in WEAR_ORDER:
        a, b = WEAR_RANGES[wear]
        if lo is not None and hi is not None and (hi <= a or lo >= b):
            continue   # bu aşınmada hiç yok
        row = _row(base, wear, variant)
        out.append({"wear": wear, "price": row.get("price") if row else None,
                    "volume_30d": (row or {}).get("volume_30d") or 0})
    return out


def collections() -> list[dict]:
    state = _load()
    ma._load_index()
    groups: dict = {}
    for skin in state["skins"].values():
        coll = skin.get("collection")
        if coll in SKIP_COLLECTIONS or skin.get("rarity") not in RARITIES:
            continue
        groups.setdefault(coll, []).append(skin)
    out = []
    for name, skins in groups.items():
        rarities = {}
        top = max(skins, key=lambda s: RARITIES.index(s["rarity"]))
        cheapest_total = 0.0
        for s in skins:
            rarities[s["rarity"]] = rarities.get(s["rarity"], 0) + 1
            prices = [w["price"] for w in _wear_prices(s["base_name"], "normal", s.get("min_float"), s.get("max_float")) if w["price"]]
            if prices:
                cheapest_total += min(prices)
        out.append({
            "name": name,
            "count": len(skins),
            "rarities": rarities,
            "top_rarity": top["rarity"],
            "top_skin": top["base_name"],
            "image": top.get("image"),
            "crate": top.get("crate"),
            "set_cost": round(cheapest_total, 2),
            "stattrak": any(s.get("stattrak") for s in skins),
        })
    out.sort(key=lambda c: c["name"].lower())
    return out


def collection_detail(name: str, stattrak: bool = False) -> dict | None:
    state = _load()
    ma._load_index()
    variant = "stattrak" if stattrak else "normal"
    skins = [s for s in state["skins"].values() if s.get("collection") == name and s.get("rarity") in RARITIES]
    if not skins:
        return None
    tiers = []
    for rarity in reversed(RARITIES):
        members = [s for s in skins if s["rarity"] == rarity]
        if not members:
            continue
        rows = []
        for s in sorted(members, key=lambda s: s["base_name"]):
            wears = _wear_prices(s["base_name"], variant, s.get("min_float"), s.get("max_float"))
            priced = [w["price"] for w in wears if w["price"]]
            rows.append({
                "base_name": s["base_name"],
                "rarity_color": s.get("rarity_color"),
                "image": s.get("image"),
                "min_float": s.get("min_float"),
                "max_float": s.get("max_float"),
                "stattrak": bool(s.get("stattrak")),
                "crate": s.get("crate"),
                "wears": wears,
                "min_price": min(priced) if priced else None,
                "can_trade_up": rarity in NEXT and bool(state["pools"].get((name, NEXT[rarity]))),
            })
        tiers.append({"rarity": rarity, "color": members[0].get("rarity_color"),
                      "odds_each": round(1 / len(members), 4), "skins": rows})
    return {"name": name, "stattrak": stattrak, "tiers": tiers,
            "crate": next((s.get("crate") for s in skins if s.get("crate")), None)}
