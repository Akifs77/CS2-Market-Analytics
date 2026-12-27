"""Takas hesabı: verilen ve alınan skinlerin güncel değeri, fark ve dikkat edilecekler.

Fiyatlar tüm skinler dizininden (market_all) gelir; hiçbir şey kaydedilmez.
Kullanıcı listeyi serbestçe yapıştırabilir: tam pazar adı, Steam pazar bağlantısı ya da
"2x ak redline ft" gibi kısa yazım. Kısa yazım akıllı aramadan (yazım hatası toleranslı) geçer.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

from . import market_all as ma

MAX_ITEMS = 30          # taraf başına satır
MAX_LINES = 40          # yapıştırılan listede satır
MAX_QTY = 100
FAIR_SHARE = 0.03       # fark, büyük tarafın bu payından küçükse takas denk sayılır
TOO_GOOD = 0.35         # bu kadar lehine bir teklif çoğunlukla dolandırıcılıktır
THIN_SALES = 5          # 30 günde bundan az satılan skinin fiyatı belirsizdir

_QTY_BEFORE = re.compile(r"^(\d{1,3})\s*(?:[x×*]|adet|tane)\s+", re.I)
_QTY_AFTER = re.compile(r"\s+(?:[x×*]\s*(\d{1,3})|(\d{1,3})\s*(?:[x×*]|adet|tane))$", re.I)
_PRICE_TAIL = re.compile(
    r"\s*[-–:=]?\s*(?:[$₺€]\s*\d[\d.,]*|\d[\d.,]*\s*(?:[$₺€]|usd|tl|eur|try)(?![a-z]))\s*$", re.I)
_BULLET = re.compile(r"^(?:[-•*·>]+|\d{1,2}[.)])\s+")
_STEAM_LINK = re.compile(r"steamcommunity\.com/market/listings/730/([^\s?#/]+)", re.I)
# Ondalık virgül ("12,50 TL") satırı bölmesin.
_SEPARATOR = re.compile(r"(?<!\d),|,(?!\d)|;|\s\+\s")


def _row(name: str):
    return (ma._state.get("by_name") or {}).get(name)


def _wears(row: dict) -> list[dict]:
    """Aynı skinin aynı türdeki (normal / StatTrak / hatıra) aşınmaları."""
    base = (ma._state.get("bases") or {}).get(row["base_name"]) or {}
    same = [v for v in base.get("variants", []) if v["variant"] == row["variant"] and v.get("wear")]
    same.sort(key=lambda v: ma.WEARS.index(v["wear"]) if v["wear"] in ma.WEARS else 9)
    return [{"name": v["market_hash_name"], "short": v["wear_short"], "price": v["price"]} for v in same]


def _brief(row: dict, qty: int = 1, phase: str | None = None, own_price: float | None = None) -> dict:
    phases = row.get("phases") or []
    chosen = next((p for p in phases if p["version"] == phase), None)
    market = chosen["price"] if chosen else row.get("price")
    d30 = (row.get("forecast") or {}).get("d30") or {}
    return {
        "name": row["market_hash_name"], "base_name": row["base_name"], "qty": qty,
        "wear": row.get("wear"), "wear_short": row.get("wear_short"), "variant": row.get("variant"),
        "image": row.get("image"), "rarity_color": row.get("rarity_color"),
        "market_price": market, "price": own_price if own_price is not None else market,
        "own_price": own_price is not None,
        "change_7d": row.get("change_7d"), "change_30d": row.get("change_30d"),
        "forecast_30d": d30.get("change"),
        "volume_30d": row.get("volume_30d") or 0,
        "wears": _wears(row),
        "phase": chosen["version"] if chosen else None,
        "phases": [{"version": p["version"], "price": p["price"]} for p in phases],
    }


# --------------------------------------------------
# Yapıştırılan liste
# --------------------------------------------------

def _split(text: str) -> list[str]:
    out = []
    for line in str(text or "").splitlines():
        parts = [line] if _STEAM_LINK.search(line) or _exact(line.strip()) else _SEPARATOR.split(line)
        out.extend(p.strip() for p in parts if p and p.strip())
    return out


def _exact(text: str):
    text = text.replace("StatTrak ", "StatTrak™ ")
    return _row(text) or _row("★ " + text)


def read_line(line: str) -> tuple[str, int]:
    """Satırı (aranacak metin, adet) olarak okur; madde işareti ve sondaki fiyat atılır."""
    link = _STEAM_LINK.search(line)
    if link:
        return unquote(link.group(1)).strip(), 1
    text = _PRICE_TAIL.sub("", _BULLET.sub("", line.strip())).strip()
    qty = 1
    for rx in (_QTY_BEFORE, _QTY_AFTER):
        m = rx.search(text)
        if m:
            qty = int(next(g for g in m.groups() if g))
            text = (text[:m.start()] + text[m.end():]).strip()
            break
    return text, min(max(qty, 1), MAX_QTY)


def parse(text: str) -> dict:
    ma._load_index()
    lines = _split(text)
    items: dict[str, dict] = {}
    unmatched = []
    for line in lines[:MAX_LINES]:
        query, qty = read_line(line)
        row = _exact(query)
        if row is None and len(query) >= 3:
            found = ma.search(query, limit=1)["results"]
            row = _row(found[0]["market_hash_name"]) if found and found[0]["market_hash_name"] else None
        if row is None:
            unmatched.append(line[:120])
        elif row["market_hash_name"] in items:
            known = items[row["market_hash_name"]]
            known["qty"] = min(known["qty"] + qty, MAX_QTY)
        elif len(items) < MAX_ITEMS:
            items[row["market_hash_name"]] = _brief(row, qty)
        else:
            unmatched.append(line[:120])
    return {"items": list(items.values()), "unmatched": unmatched, "skipped": max(0, len(lines) - MAX_LINES)}


# --------------------------------------------------
# Hesap
# --------------------------------------------------

def _past(item: dict, key: str) -> float | None:
    """Skinin değişimden önceki yaklaşık değeri; bilinmiyorsa None."""
    change = item.get(key)
    if item["price"] is None or change is None or change <= -99:
        return None
    return item["price"] / (1 + change / 100)


def _side(entries: list[dict]) -> dict:
    items, missing = [], []
    for e in entries[:MAX_ITEMS]:
        row = _row(e["name"])
        if row is None:
            missing.append(e["name"])
            continue
        items.append(_brief(row, e.get("qty") or 1, e.get("phase"), e.get("price")))

    def total(value):
        values = [value(i) for i in items]
        return None if any(v is None for v in values) else round(sum(v * i["qty"] for v, i in zip(values, items)), 2)

    return {
        "items": items, "missing": missing,
        "total": round(sum((i["price"] or 0) * i["qty"] for i in items), 2),
        "count": sum(i["qty"] for i in items),
        "unpriced": [i["name"] for i in items if i["price"] is None],
        "total_7d_ago": total(lambda i: _past(i, "change_7d")),
        "total_30d_ago": total(lambda i: _past(i, "change_30d")),
        "forecast_30d": total(lambda i: None if i["price"] is None or i["forecast_30d"] is None
                              else i["price"] * (1 + i["forecast_30d"] / 100)),
    }


def _warnings(give: dict, get: dict, ratio: float) -> list[dict]:
    out = []
    for side, data in (("give", give), ("get", get)):
        thin = [i["name"] for i in data["items"] if not i["own_price"] and i["price"] is not None
                and i["volume_30d"] < THIN_SALES]
        if thin:
            out.append({"key": "thin", "side": side, "names": thin})
        unknown_phase = [i["name"] for i in data["items"] if i["phases"] and not i["phase"] and not i["own_price"]]
        if unknown_phase:
            out.append({"key": "phase", "side": side, "names": unknown_phase})
    if ratio >= TOO_GOOD:
        out.insert(0, {"key": "too_good", "side": "get", "names": []})
    return out


def _fillers(gap: float, used: set[str], limit: int = 4) -> list[dict]:
    """Aradaki farkı kapatacak, sık satılan skinler (fiyatı farkı aşmaz)."""
    if gap < 0.25:
        return []
    fits = [r for r in ma._state.get("rows") or []
            if r["variant"] == "normal" and r.get("price") and 0.85 * gap <= r["price"] <= gap * 1.01
            and (r.get("volume_30d") or 0) >= 20 and r["market_hash_name"] not in used]
    fits.sort(key=lambda r: r.get("importance") or 0, reverse=True)
    out, bases = [], set()
    for r in fits:
        if r["base_name"] not in bases:
            bases.add(r["base_name"])
            out.append({"name": r["market_hash_name"], "base_name": r["base_name"], "wear_short": r["wear_short"],
                        "price": r["price"], "image": r.get("image"), "rarity_color": r.get("rarity_color")})
        if len(out) >= limit:
            break
    return out


def check(give: list[dict], get: list[dict]) -> dict:
    ma._load_index()
    a, b = _side(give), _side(get)
    diff = round(b["total"] - a["total"], 2)
    bigger = max(a["total"], b["total"])
    ratio = diff / bigger if bigger else 0.0
    ready = bool(a["items"] and b["items"]) and not (a["unpriced"] or b["unpriced"])
    if not ready:
        verdict = None
    elif abs(ratio) <= FAIR_SHARE:
        verdict = "fair"
    else:
        verdict = "good" if diff > 0 else "bad"

    def then(key):
        return None if a[key] is None or b[key] is None else round(b[key] - a[key], 2)

    return {
        "give": a, "get": b, "diff": diff,
        "diff_percent": round(diff / a["total"] * 100, 1) if a["total"] else None,
        "verdict": verdict,
        "diff_7d_ago": then("total_7d_ago") if ready else None,
        "diff_30d_ago": then("total_30d_ago") if ready else None,
        "diff_forecast": then("forecast_30d") if ready else None,
        "warnings": _warnings(a, b, ratio) if ready else [],
        # Eksik taraf: değeri düşük olan. Oraya eklenince takas denkleşir.
        "fill_side": None if verdict in (None, "fair") else ("get" if diff < 0 else "give"),
        "fillers": _fillers(abs(diff), {i["name"] for i in a["items"] + b["items"]})
        if verdict in ("good", "bad") else [],
    }
