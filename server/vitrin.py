"""Vitrin özellikleri: piyasa ısı haritası ve piyasa ruh hali göstergesi.

Hepsi market_all'ın Skinport özetinden (_state["rows"]) hesaplanır; yeni bir
dış istek yapmaz. Sonuçlar market_all._memo ile veri yenilenene kadar saklanır.

- heatmap(period): kategori -> skin kutuları (boyut = işlem hacmi $, renk = değişim)
- mood(): 0-100 "korku / coşku" puanı, bileşenleri ve 24s / 7g / 30g okumaları
- card_image(url): paylaşım kartı için Steam skin görseli (yalnızca Steam CDN)
"""

from __future__ import annotations

import copy
import math
import re
import threading
from collections import OrderedDict
from urllib.parse import urlparse

import requests

from . import market_all

PERIODS = {
    "24h": ("change_24h", "volume_24h"),
    "7d": ("change_7d", "volume_7d"),
    "30d": ("change_30d", "volume_30d"),
}
# Bir dönemde kutuya girmek için en az satış (24 saatte daha az satış olur).
MIN_SALES = {"24h": 3, "7d": market_all.MIN_WEEKLY_SALES, "30d": 10}
# Bu kadar (yüzde) altındaki değişim "yatay" sayılır; 7 gün eşiği market_all.breadth_7d ile aynı.
FLAT_BAND = {"24h": 0.5, "7d": 1, "30d": 1}
HEATMAP_TILES = 150
# Az satışlı sıçramalar haritayı boyamasın: değişim bu aralığa kırpılır.
CHANGE_CAP = 60.0


def _median(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def _pool(period: str):
    change_key, vol_key = PERIODS[period]
    min_sales = MIN_SALES[period]
    out = []
    for r in market_all._state.get("rows") or []:
        if r.get("variant") != "normal" or not r.get("price") or r.get("price") < 0.1:
            continue
        ch = r.get(change_key)
        vol = r.get(vol_key) or 0
        if ch is None or vol < min_sales or abs(ch) > 300:
            continue
        out.append((r, ch, vol))
    return out


# --------------------------------------------------
# ISI HARİTASI
# --------------------------------------------------

def heatmap(period: str = "7d", category: str | None = None):
    period = period if period in PERIODS else "7d"
    market_all._load_index()
    data = market_all._memo("vitrin_heatmap", _heatmap_build, period, category or "")
    return copy.deepcopy(data)


def _heatmap_build(period: str, category: str):
    pool = _pool(period)
    groups: dict[str, list] = {}
    for r, ch, vol in pool:
        cat = r.get("category") or "Other"
        if category and cat != category:
            continue
        groups.setdefault(cat, []).append((r, ch, vol, r["price"] * vol))

    total_value = sum(v for items in groups.values() for *_, v in items) or 1.0
    tiles_left = HEATMAP_TILES if not category else 120
    cats = []
    ordered = sorted(groups.items(), key=lambda kv: -sum(x[3] for x in kv[1]))
    for name, items in ordered:
        value = sum(x[3] for x in items)
        share = value / total_value
        # Kutular kategorinin hacim payıyla dağıtılır; küçük kategoriler de görünür kalsın.
        n = max(4, round(tiles_left * share)) if not category else tiles_left
        items.sort(key=lambda x: -x[3])
        top = items[:n]
        shown_value = sum(x[3] for x in top)
        weighted = sum(max(-CHANGE_CAP, min(CHANGE_CAP, x[1])) * x[3] for x in items) / value if value else None
        cats.append({
            "name": name,
            "value": round(value, 2),
            "share": round(share * 100, 2),
            "count": len(items),
            "up": sum(1 for x in items if x[1] >= FLAT_BAND[period]),
            "down": sum(1 for x in items if x[1] <= -FLAT_BAND[period]),
            "change": round(weighted, 2) if weighted is not None else None,
            "median_change": round(_median([x[1] for x in items]), 2) if items else None,
            "other_value": round(value - shown_value, 2),
            "other_count": len(items) - len(top),
            "items": [{
                "n": r["market_hash_name"],
                "b": r.get("base_name"),
                "w": r.get("wear_short"),
                "img": r.get("image"),
                "col": r.get("rarity_color"),
                "p": r.get("price"),
                "c": round(ch, 2),
                "s": int(vol),
                "v": round(v, 2),
                "id": r.get("tracked_id"),
            } for r, ch, vol, v in top],
        })
    all_changes = [ch for r, ch, vol in pool if not category or r.get("category") == category]
    return {
        "period": period,
        "category": category or None,
        "total_value": round(total_value, 2),
        "count": sum(c["count"] for c in cats),
        "up": sum(c["up"] for c in cats),
        "down": sum(c["down"] for c in cats),
        "median_change": round(_median(all_changes), 2) if all_changes else None,
        "categories": cats,
        "fetched_at": market_all.status().get("fetched_at"),
    }


# --------------------------------------------------
# PİYASA RUH HALİ (korku / coşku)
# --------------------------------------------------

LEVELS = [(20, "extreme_fear"), (40, "fear"), (60, "neutral"), (80, "greed"), (101, "extreme_greed")]


def _level(score):
    for limit, key in LEVELS:
        if score < limit:
            return key
    return "extreme_greed"


def _squash(x, scale):
    """Değeri 0-100'e sıkıştırır: 0 -> 50, +scale civarı -> ~88."""
    return 50 + 50 * math.tanh(x / scale)


def mood():
    market_all._load_index()
    return copy.deepcopy(market_all._memo("vitrin_mood", _mood_build))


def _reading(period: str):
    change_key, vol_key = PERIODS[period]
    pool = _pool(period)
    if len(pool) < 30:
        return None
    changes = [ch for _, ch, _ in pool]
    up = sum(1 for c in changes if c >= FLAT_BAND[period])
    down = sum(1 for c in changes if c <= -FLAT_BAND[period])
    breadth = 100 * up / (up + down) if up + down else 50.0
    med = _median(changes) or 0.0
    scale = {"24h": 2.5, "7d": 4.0, "30d": 8.0}[period]
    momentum = _squash(med, scale)

    # Hacim: bu dönemin günlük satış hızı, daha uzun dönemin günlük hızına göre.
    rows = [r for r, _, _ in pool]
    if period == "24h":
        now_rate = sum(r.get("volume_24h") or 0 for r in rows)
        base_rate = sum(r.get("volume_7d") or 0 for r in rows) / 7
    elif period == "7d":
        now_rate = sum(r.get("volume_7d") or 0 for r in rows) / 7
        base_rate = sum(r.get("volume_30d") or 0 for r in rows) / 30
    else:
        now_rate = sum(r.get("volume_30d") or 0 for r in rows) / 30
        base_rate = sum(r.get("volume_90d") or 0 for r in rows) / 90
    vol_ratio = now_rate / base_rate if base_rate else 1.0
    volume = _squash(vol_ratio - 1, 0.35)

    # Üst segment iştahı: bıçak + eldiven fiyatları ne yapıyor?
    high = [ch for r, ch, _ in pool if r.get("category") in ("Knives", "Gloves")]
    high_med = _median(high)
    high_end = _squash(high_med, scale) if high_med is not None and len(high) >= 10 else None

    # Değerleme: "pahalı" sinyali çok ise piyasa ısınmış demektir.
    cheap = sum(1 for r in rows if (r.get("signal") or {}).get("key") == "cheap")
    expensive = sum(1 for r in rows if (r.get("signal") or {}).get("key") == "expensive")
    valuation = 100 * expensive / (cheap + expensive) if cheap + expensive >= 20 else None

    parts = [
        {"key": "breadth", "score": round(breadth, 1), "weight": 0.3,
         "detail": {"up": up, "down": down, "total": len(pool)}},
        {"key": "momentum", "score": round(momentum, 1), "weight": 0.25,
         "detail": {"median_change": round(med, 2)}},
        {"key": "volume", "score": round(volume, 1), "weight": 0.2,
         "detail": {"ratio": round(vol_ratio, 2)}},
    ]
    if high_end is not None:
        parts.append({"key": "high_end", "score": round(high_end, 1), "weight": 0.15,
                      "detail": {"median_change": round(high_med, 2), "count": len(high)}})
    if valuation is not None and period == "7d":
        parts.append({"key": "valuation", "score": round(valuation, 1), "weight": 0.1,
                      "detail": {"cheap": cheap, "expensive": expensive}})
    total_w = sum(p["weight"] for p in parts)
    score = sum(p["score"] * p["weight"] for p in parts) / total_w
    return {"period": period, "score": round(score, 1), "level": _level(score),
            "components": parts, "count": len(pool)}


def _mood_build():
    readings = {p: _reading(p) for p in PERIODS}
    main = readings.get("7d") or readings.get("30d") or readings.get("24h")
    status = market_all.status()
    return {
        "score": main["score"] if main else None,
        "level": main["level"] if main else None,
        "components": main["components"] if main else [],
        "readings": {p: ({"score": r["score"], "level": r["level"]} if r else None)
                     for p, r in readings.items()},
        "count": main["count"] if main else 0,
        "fetched_at": status.get("fetched_at"),
    }


# --------------------------------------------------
# PAYLAŞIM KARTI GÖRSELİ (Steam CDN aracılığı)
# --------------------------------------------------

_IMG_CACHE: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
_IMG_LOCK = threading.Lock()
_IMG_MAX = 80
_IMG_MAX_BYTES = 2_000_000
_IMG_TOTAL_BYTES = 10_000_000       # hepsi birlikte
ALLOWED_IMAGE_HOSTS = ("steamstatic.com", "steamcommunity.com", "steamcdn-a.akamaihd.net")


def allowed_image_url(url: str) -> bool:
    # Ters bölü ve boşluk yok: urlparse ile requests "https://127.0.0.1\\.steamcommunity.com"
    # adresinin sunucusunu farklı okur (push.valid_endpoint ile aynı kural).
    if not re.fullmatch(r"[!-\[\]-~]+", url or ""):
        return False
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or u.port not in (None, 443) or u.username or u.password:
        return False
    if not any(host == h or host.endswith("." + h) for h in ALLOWED_IMAGE_HOSTS):
        return False
    return "/economy/image/" in u.path


def card_image(url: str):
    """Steam skin görselini getirir (canvas'a çizilebilsin diye aynı kaynaktan).
    Yalnızca Steam ekonomi görselleri; sonuç bellekte saklanır."""
    if not allowed_image_url(url):
        raise ValueError("bad_url")
    with _IMG_LOCK:
        hit = _IMG_CACHE.get(url)
        if hit:
            _IMG_CACHE.move_to_end(url)
            return hit
    res = requests.get(url, timeout=8, stream=True, allow_redirects=False)
    res.raise_for_status()
    ctype = (res.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
        raise ValueError("not_image")
    body = res.raw.read(_IMG_MAX_BYTES + 1, decode_content=True)
    if len(body) > _IMG_MAX_BYTES:
        raise ValueError("too_big")
    with _IMG_LOCK:
        _IMG_CACHE[url] = (body, ctype)
        while len(_IMG_CACHE) > _IMG_MAX or sum(len(b) for b, _ in _IMG_CACHE.values()) > _IMG_TOTAL_BYTES:
            _IMG_CACHE.popitem(last=False)
    return body, ctype
