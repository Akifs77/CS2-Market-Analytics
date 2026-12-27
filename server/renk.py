"""Renge göre skin: seçilen renge ya da bir skine uyan skinler.

Renkler seed/renkler.json dosyasından gelir: her desenin oyun içi görselinden çıkarılmış en çok
beş rengi ve payları (tools/make_colors.py üretir; yeni skinler çıkınca yeniden çalıştırılır).
Uzaklık OKLab'de ölçülür, çünkü RGB farkı gözün gördüğü farka benzemez.
"""

from __future__ import annotations

import json
import math
import re

from . import market_all as ma
from .config import BASE_DIR

PALETTE_PATH = BASE_DIR / "seed" / "renkler.json"
HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
REACH = 0.17            # OKLab'de bundan uzak renk "aynı renk" sayılmaz
ENOUGH = 0.55           # skinin bu kadarı aranan renkteyse tam puan
MIN_SCORE = 0.34
GREY_CHROMA = 0.035     # altı gri / siyah / beyaz

CATEGORIES = ("Knives", "Gloves", "Rifles", "Pistols", "SMGs", "Heavy")

_state: dict = {"palettes": None}


def _linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def oklab(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    r, g, b = (_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _closeness(target, colour) -> float:
    """1 = aynı renk, 0 = ilgisiz. Renkli hedefte asıl belirleyici ton açısıdır: koyu kırmızı
    da "kırmızı"dır, ama pembe ve turuncu değildir. Gri tonlarda açıklık belirler."""
    c1, c2 = math.hypot(target[1], target[2]), math.hypot(colour[1], colour[2])
    light, chroma = target[0] - colour[0], c1 - c2
    hue2 = max(0.0, (target[1] - colour[1]) ** 2 + (target[2] - colour[2]) ** 2 - chroma ** 2)
    if c1 > GREY_CHROMA:
        # Hafif yeşile çalan gri "yeşil" sayılmaz: doygunluk hedefin yarısına inince puan düşer.
        vivid = min(1.0, max(0.0, (c2 - 0.025) / max(0.5 * c1 - 0.025, 0.01)))
        # Kahverengi gibi sönük hedefte açıklık daha önemlidir: altın sarısı kahverengi değildir.
        weight = 0.45 if c1 > 0.1 else 1.0
        d2 = (weight * light) ** 2 + (0.7 * chroma) ** 2 + 4 * hue2
    else:
        vivid = 1.0
        d2 = light ** 2 + chroma ** 2 + hue2
    return vivid * max(0.0, 1 - d2 / REACH ** 2)


def palettes() -> dict[str, list[tuple]]:
    """Desen adı -> [(hex, pay, oklab)]"""
    if _state["palettes"] is None:
        try:
            raw = json.loads(PALETTE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        _state["palettes"] = {name: [(h, share, oklab(h)) for h, share in colours] for name, colours in raw.items()}
    return _state["palettes"]


def score(base_name: str, targets: list[tuple]) -> float:
    """Skin aranan renklerin hepsini ne kadar taşıyor (0-1)."""
    palette = palettes().get(base_name)
    if not palette or not targets:
        return 0.0
    parts = [min(1.0, sum(share * _closeness(t, lab) for _, share, lab in palette) / (ENOUGH / len(targets) ** 0.5))
             for t in targets]
    value = (sum(parts) / len(parts) + min(parts)) / 2
    # Yalnızca siyah, gri ya da kahverengi aranıyorsa canlı renkli skin sayılmaz
    # (kırmızı Hot Rod'un gölgeleri onu "siyah" yapmasın).
    dullest = max(math.hypot(t[1], t[2]) for t in targets)
    if dullest < 0.1:
        limit = max(0.07, 1.5 * dullest)
        value *= max(0.0, 1 - 1.3 * sum(share for _, share, lab in palette if math.hypot(lab[1], lab[2]) > limit))
    return value


def targets_from(hexes: list[str]) -> list[tuple]:
    return [oklab(h) for h in hexes if HEX_RE.match(h or "")][:3]


def main_colours(base_name: str, limit: int = 2) -> list[str]:
    """Skini tanıtan renkler: canlı renkler, siyah-gri metal parçalardan önce gelir."""
    palette = palettes().get(base_name) or []
    vivid = [(h, s) for h, s, lab in palette if (lab[1] ** 2 + lab[2] ** 2) ** 0.5 > GREY_CHROMA and s >= 0.12]
    chosen = vivid or [(h, s) for h, s, _ in palette]
    out: list[str] = []
    for h, _ in sorted(chosen, key=lambda x: -x[1]):
        # Aynı tonun koyusu ikinci renk sayılmaz (Asiimov: turuncu, koyu turuncu değil).
        if all(_closeness(oklab(o), oklab(h)) < 0.35 for o in out):
            out.append(h)
    return out[:limit]


def _best_row(base: dict, variant: str, min_price, max_price):
    rows = [v for v in base["variants"] if v["variant"] == variant and v.get("price")
            and (min_price is None or v["price"] >= min_price) and (max_price is None or v["price"] <= max_price)]
    return max(rows, key=lambda v: (v.get("volume_30d") or 0, -v["price"])) if rows else None


def find(hexes: list[str], category: str | None = None, min_price: float | None = None,
         max_price: float | None = None, stattrak: bool = False, exclude: str | None = None,
         page: int = 1, page_size: int = 24) -> dict:
    ma._load_index()
    targets = targets_from(hexes)
    bases = ma._state.get("bases") or {}
    hits = []
    for name in palettes():
        base = bases.get(name)
        if not base or name == exclude:
            continue
        value = score(name, targets)
        if value < MIN_SCORE:
            continue
        gloves = name.startswith("★") and ("Gloves" in name or "Wraps" in name)
        row = _best_row(base, "stattrak" if stattrak and not gloves else "normal", min_price, max_price)
        if row is None or (category and row.get("category") != category):
            continue
        hits.append((value + 0.03 * (row.get("importance") or 0), value, row))
    hits.sort(key=lambda h: h[0], reverse=True)
    start = (page - 1) * page_size
    return {
        "total": len(hits), "page": page, "page_size": page_size,
        "rows": [{
            "market_hash_name": r["market_hash_name"], "base_name": r["base_name"], "category": r.get("category"),
            "wear_short": r.get("wear_short"), "price": r["price"], "change_7d": r.get("change_7d"),
            "volume_30d": r.get("volume_30d"), "image": r.get("image"), "rarity_color": r.get("rarity_color"),
            "match": round(value * 100), "colours": [[h, s] for h, s, _ in palettes()[r["base_name"]]],
        } for _, value, r in hits[start:start + page_size]],
    }


def like(name: str) -> dict | None:
    """Verilen skinin (pazar adı ya da desen adı) tanıtıcı renkleri."""
    base = name if name in palettes() else ma.parse_market_name(name)[0]
    colours = main_colours(base)
    if not colours:
        return None
    info = (ma._state.get("catalog") or {}).get(base) or {}
    return {"base_name": base, "colours": colours, "image": info.get("image")}
