"""Steam envanteri için derin analiz (E-sporcular > Steam envanterini analiz et).

pros._value_inventory fiyatlanmış eşya listesini buraya verir; burada:
- Steam açıklamasından eşya ayrıntıları (aşınma, StatTrak/Souvenir, nadirlik,
  silah, koleksiyon, çıkartma/charm, isim etiketi, takas kilidi, float/desen),
- portföy özeti (dağılımlar, yoğunlaşma, risk, geçmiş değer tahmini, tahmin),
- kazanan/kaybedenler ve "tut / satmayı düşün / izle" önerileri,
- günlük değer kaydı (aynı profil her analiz edildiğinde bir nokta)
üretilir. Hepsi bellekteki fiyat satırlarından hesaplanır, Steam'e ek
istek atılmaz (ücretsiz sunucuda hızlı kalsın).
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from .config import STEAM_SELLER_FEE_DIVISOR
from .db import get_connection

STEAM_FEE_DIV = STEAM_SELLER_FEE_DIVISOR        # Steam: alıcı fiyatının ~%13'ü kesilir (fiyat / 1.15 ele geçer)
SKINPORT_FEE = 0.08         # Skinport satıcı kesintisi (site hesaplayıcısıyla aynı varsayılan)
MIN_MOVER_VALUE = 0.5       # kazanan/kaybeden listesine girmek için en az toplam değer ($)

WEAR_SHORT = {"Factory New": "FN", "Minimal Wear": "MW", "Field-Tested": "FT",
              "Well-Worn": "WW", "Battle-Scarred": "BS"}
# Float aralıkları (oyundaki resmi sınırlar)
WEAR_RANGES = [("Factory New", 0.0, 0.07), ("Minimal Wear", 0.07, 0.15), ("Field-Tested", 0.15, 0.38),
               ("Well-Worn", 0.38, 0.45), ("Battle-Scarred", 0.45, 1.0)]

_TAG_RE = re.compile(r"<[^>]+>")
_LOCK_RE = re.compile(r"(?:Tradable|Marketable)(?:/Marketable)? After\s+(.+?)(?:\s*\(|\s+GMT|$)", re.I)


def _tag(desc: dict, category: str) -> dict:
    for t in desc.get("tags") or []:
        if t.get("category") == category:
            return t
    return {}


def _plain(html: str) -> str:
    return _TAG_RE.sub(" ", html or "").replace("&nbsp;", " ").strip()


def _named_list(desc: dict, prefix: str) -> list[str]:
    """Açıklamadaki 'Sticker: A, B' / 'Charm: X' satırlarını ad listesine çevirir."""
    out = []
    for d in desc.get("descriptions") or []:
        text = _plain(d.get("value") or "")
        idx = text.find(prefix + ":")
        if idx < 0:
            continue
        names = text[idx + len(prefix) + 1:].strip()
        # Çıkartma adlarında virgül olabilir ama nadir; Steam de virgülle ayırıyor.
        out.extend(n.strip() for n in names.split(",") if n.strip())
    return out


def _name_tag(desc: dict) -> str | None:
    for w in desc.get("fraudwarnings") or []:
        m = re.search(r"Name Tag:\s*''(.*)''", w or "")
        if m:
            return m.group(1)
    return None


def _trade_lock(desc: dict) -> str | None:
    """'Tradable/Marketable After Dec 20, 2026 (7:00:00) GMT' -> ISO tarih (yoksa None)."""
    for d in (desc.get("owner_descriptions") or []) + (desc.get("descriptions") or []):
        text = _plain(d.get("value") or "")
        m = _LOCK_RE.search(text)
        if not m:
            continue
        raw = m.group(1).strip().rstrip(",")
        for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b, %Y"):
            try:
                return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc).date().isoformat()
            except ValueError:
                continue
        return raw
    return None


def describe(desc: dict) -> dict:
    """Steam açıklamasından aşınma, kalite, nadirlik, silah, koleksiyon, eklentiler."""
    exterior = _tag(desc, "Exterior").get("localized_tag_name")
    quality = _tag(desc, "Quality").get("localized_tag_name") or ""
    name = desc.get("market_hash_name") or desc.get("name") or ""
    variant = "normal"
    if "StatTrak" in quality or "StatTrak" in name:
        variant = "stattrak"
    elif "Souvenir" in quality or name.startswith("Souvenir "):
        variant = "souvenir"
    rarity = _tag(desc, "Rarity")
    return {
        "wear": exterior if exterior in WEAR_SHORT else None,
        "wear_short": WEAR_SHORT.get(exterior or ""),
        "variant": variant,
        "rarity": rarity.get("localized_tag_name"),
        "weapon": _tag(desc, "Weapon").get("localized_tag_name"),
        "collection": _tag(desc, "ItemSet").get("localized_tag_name"),
        "stickers": _named_list(desc, "Sticker") + _named_list(desc, "Patch"),
        "charms": _named_list(desc, "Charm"),
        "name_tag": _name_tag(desc),
        "trade_lock": _trade_lock(desc),
    }


def asset_props(data: dict) -> dict:
    """Steam'in (varsa) asset_properties alanından assetid -> {float, pattern}.

    Steam bu alanı bazı yanıtlarda veriyor; yoksa boş döner ve float gösterilmez."""
    out = {}
    for entry in data.get("asset_properties") or []:
        aid = str(entry.get("assetid") or "")
        if not aid:
            continue
        info = {}
        for p in entry.get("asset_properties") or []:
            pname = str(p.get("name") or "").lower()
            pid = p.get("propertyid")
            value = p.get("float_value", p.get("int_value", p.get("string_value")))
            if value is None:
                continue
            if "wear" in pname or pid == 2:
                try:
                    f = float(value)
                    if 0 <= f <= 1:
                        info["float"] = round(f, 6)
                except (TypeError, ValueError):
                    pass
            elif "pattern" in pname or "seed" in pname or pid == 1:
                try:
                    info["pattern"] = int(float(value))
                except (TypeError, ValueError):
                    pass
        if info:
            out[aid] = info
    return out


def float_rank(value: float | None, wear: str | None) -> float | None:
    """Float'ın kendi aşınma aralığındaki yeri: 0 = en iyi uç, 100 = en kötü uç."""
    if value is None:
        return None
    for name, lo, hi in WEAR_RANGES:
        if (wear and name == wear) or (not wear and lo <= value < hi):
            if hi > lo:
                return round(min(max((value - lo) / (hi - lo), 0), 1) * 100, 1)
    return None


# --------------------------------------------------
# EŞYA BAZLI
# --------------------------------------------------

def _wavg(pairs):
    pairs = [(w, v) for w, v in pairs if v is not None and w]
    total = sum(w for w, _ in pairs)
    return round(sum(w * v for w, v in pairs) / total, 2) if total else None


def item_advice(i: dict) -> dict:
    """Tek eşya için kısa öneri: hold / sell / watch / none (+ gerekçe anahtarları)."""
    reasons = []
    signal = i.get("signal")
    f30 = i.get("forecast_30d")
    ch30 = i.get("change_30d")
    liq = i.get("liquidity")
    vol = i.get("volatility")
    sell = hold = 0
    if signal == "expensive":
        sell += 2; reasons.append("sig_expensive")
    elif signal == "cheap":
        hold += 2; reasons.append("sig_cheap")
    if f30 is not None:
        if f30 <= -3:
            sell += 1; reasons.append("fc_down")
        elif f30 >= 3:
            hold += 1; reasons.append("fc_up")
    if ch30 is not None and ch30 >= 20:
        sell += 1; reasons.append("ran_up")
    elif ch30 is not None and ch30 <= -20:
        hold += 1; reasons.append("fell_hard")
    watch = False
    if liq in ("low", "none") and (i.get("total") or 0) >= 20:
        watch = True; reasons.append("illiquid")
    if vol is not None and vol >= 25:
        watch = True; reasons.append("volatile")
    if sell >= 2 and sell > hold:
        action = "sell"
    elif hold >= 2 and hold > sell:
        action = "hold"
    elif watch or sell or hold:
        action = "watch"
    else:
        action = "none"
    return {"action": action, "reasons": reasons}


def enrich_item(g: dict, row: dict | None, desc_info: dict, floats: list, patterns: list) -> None:
    """Gruplanmış eşyaya fiyat satırından ve Steam açıklamasından ayrıntı ekler (yerinde)."""
    row = row or {}
    fc = row.get("forecast") or {}
    vol30 = row.get("volume_30d") or 0
    count = g.get("count") or 1
    g.update({k: v for k, v in desc_info.items() if v not in (None, [], "")})
    g.setdefault("variant", desc_info.get("variant") or "normal")
    g["weapon"] = g.get("weapon") or row.get("weapon")
    g["rarity"] = g.get("rarity") or row.get("rarity")
    if not g.get("image") and row.get("image"):
        g["image"] = row["image"]          # Steam görseli yoksa katalog görseli
    g.update({
        "change_24h": row.get("change_24h"),
        "change_30d": row.get("change_30d"),
        "liquidity": row.get("liquidity") if row else None,
        "volatility": row.get("volatility"),
        "volume_30d": vol30,
        "listings": row.get("listings"),
        "listings_at": row.get("listings_at"),
        "avg_30d": row.get("avg_30d"),
        "avg_90d": row.get("avg_90d"),
        "range_30d": row.get("range_30d"),
        "forecast_7d": (fc.get("d7") or {}).get("change"),
        "forecast_30d": (fc.get("d30") or {}).get("change"),
        "forecast_30d_price": (fc.get("d30") or {}).get("price"),
        "forecast_conf": fc.get("confidence"),
        "forecast_data_depth": fc.get("data_depth"),
        # Kaç günde satılır: elindeki adet / günlük satış (kaba)
        "sell_days": round(count / (vol30 / 30), 1) if vol30 else None,
    })
    fl = sorted(f for f in floats if f is not None)
    if fl:
        g["floats"] = fl[:20]
        g["float"] = fl[0]
        g["float_rank"] = float_rank(fl[0], g.get("wear"))
    pt = sorted({p for p in patterns if p is not None})
    if pt:
        g["patterns"] = pt[:20]
    g["advice"] = item_advice(g)


# --------------------------------------------------
# PORTFÖY
# --------------------------------------------------

def _share_list(priced, key, total, limit=None, label=None):
    groups = {}
    for i in priced:
        k = (label(i) if label else i.get(key)) or "other"
        gr = groups.setdefault(k, {"key": k, "value": 0.0, "count": 0})
        gr["value"] += i["total"]
        gr["count"] += i["count"]
    out = sorted(({**g, "value": round(g["value"], 2),
                   "share": round(g["value"] / total * 100, 1) if total else 0}
                  for g in groups.values()), key=lambda g: -g["value"])
    if limit and len(out) > limit:
        rest = out[limit:]
        out = out[:limit] + [{"key": "rest", "value": round(sum(r["value"] for r in rest), 2),
                              "count": sum(r["count"] for r in rest),
                              "share": round(sum(r["share"] for r in rest), 1), "n": len(rest)}]
    return out


def _sane(ch):
    """Bozuk veriden gelen uç değişimler (ör. +%23.000) toplamı ve listeleri bozmasın."""
    return ch if ch is not None and -80 <= ch <= 300 else None


def _slot(i):
    return i.get("group") if i.get("group") in ("knife", "gloves") else "weapon" if i.get("weapon") else i.get("group")


def portfolio(items: list) -> dict:
    priced = [i for i in items if i.get("total")]
    total = sum(i["total"] for i in priced)
    if not total:
        return {"empty": True}

    def past(i, ch):
        ch = _sane(ch)
        return i["total"] / (1 + ch / 100) if ch is not None else i["total"]

    v24 = sum(past(i, i.get("change_24h")) for i in priced)
    v7 = sum(past(i, i.get("change_7d")) for i in priced)
    v30 = sum(past(i, i.get("change_30d")) for i in priced)
    v90 = sum((i.get("avg_90d") or i["price"]) * i["count"] for i in priced)
    f7 = sum(i["total"] * (1 + (i.get("forecast_7d") or 0) / 100) for i in priced)
    f30 = sum(i["total"] * (1 + (i.get("forecast_30d") or 0) / 100) for i in priced)

    shares = sorted((i["total"] / total for i in priced), reverse=True)
    hhi = sum(s * s for s in shares)
    eff_n = 1 / hhi if hhi else 0
    # 0-100: kaç eşyaya yayıldığının ölçüsü (etkin eşya sayısı 20+ -> 100)
    diversification = round(min(100.0, math.log(1 + eff_n) / math.log(21) * 100), 0)

    vol_w = _wavg((i["total"], i.get("volatility")) for i in priced)
    illiquid = sum(i["total"] for i in priced if i.get("liquidity") in ("low", "none"))
    illiquid_share = illiquid / total * 100
    top1 = shares[0] * 100
    risk_pts = 0
    risk_pts += 2 if top1 >= 60 else 1 if top1 >= 35 else 0
    risk_pts += 2 if (vol_w or 0) >= 25 else 1 if (vol_w or 0) >= 12 else 0
    risk_pts += 2 if illiquid_share >= 40 else 1 if illiquid_share >= 15 else 0
    risk = "high" if risk_pts >= 4 else "medium" if risk_pts >= 2 else "low"

    sig = {"cheap": 0.0, "neutral": 0.0, "expensive": 0.0, "unknown": 0.0}
    for i in priced:
        sig[i.get("signal") if i.get("signal") in sig else "unknown"] += i["total"]
    advice_value = {}
    for i in priced:
        a = (i.get("advice") or {}).get("action", "none")
        advice_value[a] = advice_value.get(a, 0) + i["total"]

    movers = [i for i in priced if i["total"] >= MIN_MOVER_VALUE]

    def mover(i, key):
        ch = i.get(key)
        impact = i["total"] - past(i, ch)
        return {"market_hash_name": i["market_hash_name"], "image": i.get("image"),
                "rarity_color": i.get("rarity_color"), "count": i["count"], "total": i["total"],
                "change": ch, "impact": round(impact, 2), "in_market": i.get("in_market")}

    def top_moves(key, reverse):
        pool = [i for i in movers if _sane(i.get(key)) is not None]
        pool.sort(key=lambda i: (i["total"] - past(i, i.get(key))), reverse=reverse)
        out = [mover(i, key) for i in pool[:5]]
        return [m for m in out if (m["impact"] > 0) == reverse and m["impact"] != 0]

    locked = [i for i in priced if i.get("trade_lock")]
    stickers = sum(len(i.get("stickers") or []) * i["count"] for i in items)
    st_items = [i for i in priced if i.get("variant") == "stattrak"]
    floats = [i for i in items if i.get("float") is not None]

    def pick(action, key):
        pool = [i for i in priced if (i.get("advice") or {}).get("action") == action]
        pool.sort(key=key)
        return [{"market_hash_name": i["market_hash_name"], "image": i.get("image"),
                 "rarity_color": i.get("rarity_color"), "total": i["total"], "count": i["count"],
                 "reasons": i["advice"]["reasons"], "forecast_30d": i.get("forecast_30d"),
                 "change_30d": i.get("change_30d"), "in_market": i.get("in_market")} for i in pool[:6]]

    return {
        "empty": False,
        "value": {
            "now": round(total, 2),
            "h24": round(v24, 2), "d7": round(v7, 2), "d30": round(v30, 2), "d90": round(v90, 2),
            "change_24h": round((total / v24 - 1) * 100, 2) if v24 else None,
            "change_7d": round((total / v7 - 1) * 100, 2) if v7 else None,
            "change_30d": round((total / v30 - 1) * 100, 2) if v30 else None,
            "change_90d": round((total / v90 - 1) * 100, 2) if v90 else None,
            "net_steam": round(total / STEAM_FEE_DIV, 2),
            "net_skinport": round(total * (1 - SKINPORT_FEE), 2),
            "forecast_7d": round(f7, 2), "forecast_30d": round(f30, 2),
            "forecast_7d_change": round((f7 / total - 1) * 100, 2),
            "forecast_30d_change": round((f30 / total - 1) * 100, 2),
        },
        "concentration": {
            "top1": round(top1, 1),
            "top5": round(sum(shares[:5]) * 100, 1),
            "top10": round(sum(shares[:10]) * 100, 1),
            "effective_items": round(eff_n, 1),
            "diversification": diversification,
        },
        "risk": {
            "level": risk, "volatility": vol_w,
            "illiquid_share": round(illiquid_share, 1),
            "illiquid_value": round(illiquid, 2),
        },
        "signals": {k: round(v, 2) for k, v in sig.items()},
        "advice_value": {k: round(v, 2) for k, v in advice_value.items()},
        "by_slot": _share_list(priced, None, total, label=_slot),
        "by_weapon": _share_list(priced, "weapon", total, limit=8,
                                 label=lambda i: i.get("weapon") or None),
        "by_rarity": _share_list(priced, "rarity", total, limit=8),
        "by_variant": _share_list(priced, "variant", total),
        "by_wear": _share_list(priced, "wear_short", total, label=lambda i: i.get("wear_short") or "none"),
        "by_liquidity": _share_list(priced, "liquidity", total, label=lambda i: i.get("liquidity") or "none"),
        "by_collection": _share_list(priced, "collection", total, limit=6,
                                     label=lambda i: i.get("collection") or None),
        "gainers_7d": top_moves("change_7d", True),
        "losers_7d": top_moves("change_7d", False),
        "gainers_30d": top_moves("change_30d", True),
        "losers_30d": top_moves("change_30d", False),
        "sell_ideas": pick("sell", lambda i: -i["total"]),
        "hold_ideas": pick("hold", lambda i: -i["total"]),
        "watch_ideas": pick("watch", lambda i: -i["total"]),
        "extras": {
            "locked_count": sum(i["count"] for i in locked),
            "locked_value": round(sum(i["total"] for i in locked), 2),
            "next_unlock": min((i["trade_lock"] for i in locked if re.match(r"\d{4}-", str(i["trade_lock"]))),
                               default=None),
            "stickers": stickers,
            "stattrak_count": sum(i["count"] for i in st_items),
            "stattrak_value": round(sum(i["total"] for i in st_items), 2),
            "float_known": len(floats),
            "best_float": min(({"market_hash_name": i["market_hash_name"], "float": i["float"],
                                "rank": i.get("float_rank")} for i in floats if i.get("float_rank") is not None),
                              key=lambda x: x["rank"], default=None),
        },
    }


# --------------------------------------------------
# DEĞER GEÇMİŞİ (her analizde günlük bir nokta)
# --------------------------------------------------

def init_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS inventory_value_history (
                steam_id TEXT NOT NULL,
                day TEXT NOT NULL,
                value REAL NOT NULL,
                item_count INTEGER,
                PRIMARY KEY (steam_id, day)
            )
        """)


def record_value(sid: str, value: float, item_count: int) -> None:
    if not value:
        return
    day = datetime.now(timezone.utc).date().isoformat()
    try:
        with get_connection() as conn:
            conn.execute("INSERT OR REPLACE INTO inventory_value_history (steam_id, day, value, item_count) "
                         "VALUES (?, ?, ?, ?)", (sid, day, round(value, 2), item_count))
    except Exception as error:  # geçmiş kaydı analizi bozmasın
        print(f"Envanter geçmişi yazılamadı: {error}")


def value_history(sid: str, limit: int = 120) -> list:
    try:
        with get_connection() as conn:
            rows = conn.execute("SELECT day, value, item_count FROM inventory_value_history WHERE steam_id = ? "
                                "ORDER BY day DESC LIMIT ?", (sid, limit)).fetchall()
    except Exception:
        return []
    return [dict(r) for r in reversed(rows)]
