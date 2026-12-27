"""Bütçeye göre loadout (bıçak, eldiven, tüfekler, tabancalar) önerisi.

Her yuva (slot) bütçenin bir payını alır (bıçak en büyük pay). Önce her
yuvaya kendi payına sığan en "önemli" skin seçilir (önem = satış hacmi +
fiyat, market_all.analyze_row), sonra artan bütçeyle en çok kazandıran
yükseltmeler yapılır. Fiyatlar Skinport satışlarından gelir.
"""

from __future__ import annotations

import math

from . import market_all as ma, renk

SLOTS = {
    "knife":  {"label": "Bıçak",        "label_en": "Knife",        "weight": 40},
    "gloves": {"label": "Eldiven",      "label_en": "Gloves",       "weight": 22},
    "ak":     {"label": "AK-47",        "label_en": "AK-47",        "weight": 10, "weapons": {"AK-47"}},
    "m4":     {"label": "M4A4 / M4A1-S", "label_en": "M4A4 / M4A1-S", "weight": 10, "weapons": {"M4A4", "M4A1-S"}},
    "awp":    {"label": "AWP",          "label_en": "AWP",          "weight": 10, "weapons": {"AWP"}},
    "deagle": {"label": "Desert Eagle", "label_en": "Desert Eagle", "weight": 4, "weapons": {"Desert Eagle"}},
    "glock":  {"label": "Glock-18",     "label_en": "Glock-18",     "weight": 4, "weapons": {"Glock-18"}},
    "usp":    {"label": "USP-S",        "label_en": "USP-S",        "weight": 4, "weapons": {"USP-S"}},
}
SIDE_SLOTS = {
    "t": ["ak", "awp", "deagle", "glock"],
    "ct": ["m4", "awp", "deagle", "usp"],
    "both": ["ak", "m4", "awp", "deagle", "glock", "usp"],
}
WEAR_FILTERS = {
    "any": None,
    "clean": {"Factory New", "Minimal Wear"},
    "fn": {"Factory New"},
    "ft": {"Field-Tested", "Minimal Wear", "Factory New"},
}
MAX_CANDIDATES = 600
MIN_VOLUME = 3


def _slot_of(row: dict) -> str | None:
    cat = row.get("category")
    if cat == "Knives":
        return "knife"
    if cat == "Gloves":
        return "gloves"
    weapon = row.get("weapon")
    for key, spec in SLOTS.items():
        if weapon in spec.get("weapons", ()):
            return key
    return None


def _candidates(wear_filter: str, stattrak: bool, targets: list | None = None) -> dict[str, list[dict]]:
    ma._load_index()
    allowed = WEAR_FILTERS.get(wear_filter)
    out: dict[str, list[dict]] = {k: [] for k in SLOTS}
    for row in ma._state.get("rows") or []:
        price = row.get("price")
        if not price or (row.get("volume_30d") or 0) < MIN_VOLUME:
            continue
        variant = row.get("variant")
        if variant == "souvenir":
            continue
        slot = _slot_of(row)
        if slot is None:
            continue
        # StatTrak isteği silahlar + bıçak için; eldivenin StatTrak'ı yok.
        want = "stattrak" if stattrak and slot != "gloves" else "normal"
        if variant != want:
            continue
        if allowed and row.get("wear") and row["wear"] not in allowed:
            continue
        out[slot].append(row)
    if targets:
        match = {r["base_name"]: renk.score(r["base_name"], targets) for rows in out.values() for r in rows}
        for slot, rows in out.items():
            fits = [dict(r, colour=match[r["base_name"]]) for r in rows if match[r["base_name"]] >= renk.MIN_SCORE]
            # Bu renkte hiç seçenek yoksa yuva boş kalmasın: renge en yakın 6 seçenek.
            out[slot] = fits or [dict(r, colour=match[r["base_name"]]) for r in
                                 sorted(rows, key=lambda r: match[r["base_name"]], reverse=True)[:6]]
    for slot, rows in out.items():
        rows.sort(key=lambda r: r.get("importance") or 0, reverse=True)
        del rows[MAX_CANDIDATES:]
        rows.sort(key=lambda r: r["price"])
    return out


def _score(row: dict) -> float:
    # importance = log(hacim) + log(fiyat). Fiyata biraz daha ağırlık: bütçe büyüdükçe
    # gerçekten daha iyi (daha değerli) skinlere çıkılsın, para boşta kalmasın.
    # Renk seçildiyse renge daha çok uyan skin öne geçer.
    return (row.get("importance") or 0) + 1.4 * math.log10(1 + row["price"]) + 3 * row.get("colour", 0)


def _brief(row: dict, slot: str) -> dict:
    return {
        "slot": slot,
        "market_hash_name": row["market_hash_name"],
        "base_name": row.get("base_name"),
        "wear": row.get("wear"),
        "wear_short": row.get("wear_short"),
        "variant": row.get("variant"),
        "price": row["price"],
        "change_7d": row.get("change_7d"),
        "volume_30d": row.get("volume_30d"),
        "image": row.get("image"),
        "rarity": row.get("rarity"),
        "rarity_color": row.get("rarity_color"),
        "score": round(_score(row), 3),
        "match": round(row["colour"] * 100) if "colour" in row else None,
    }


def build(budget: float, side: str = "both", knife: bool = True, gloves: bool = True,
          wear: str = "any", stattrak: bool = False, exclude: set[str] | None = None,
          colours: list[str] | None = None) -> dict:
    if side not in SIDE_SLOTS:
        side = "both"
    slots = (["knife"] if knife else []) + (["gloves"] if gloves else []) + SIDE_SLOTS[side]
    cands = _candidates(wear, stattrak, renk.targets_from(colours or []))
    exclude = exclude or set()
    for slot in slots:
        cands[slot] = [r for r in cands[slot] if r["market_hash_name"] not in exclude]
    missing = [s for s in slots if not cands[s]]
    slots = [s for s in slots if cands[s]]
    if not slots:
        return {"ok": False, "reason": "no_data", "picks": [], "total": 0, "budget": budget}

    minimum = sum(cands[s][0]["price"] for s in slots)
    if minimum > budget:
        return {"ok": False, "reason": "budget_low", "minimum": round(minimum, 2), "budget": budget,
                "picks": [], "total": 0, "slots": slots}

    weight_sum = sum(SLOTS[s]["weight"] for s in slots)
    picks: dict[str, dict] = {}
    for slot in slots:
        cap = budget * SLOTS[slot]["weight"] / weight_sum
        fitting = [r for r in cands[slot] if r["price"] <= cap]
        picks[slot] = max(fitting, key=_score) if fitting else cands[slot][0]

    def total():
        return sum(p["price"] for p in picks.values())

    # Bütçe aşıldıysa (pay sığmadığı için en ucuz alındıysa) en pahalı yuvalardan düşür.
    guard = 0
    while total() > budget and guard < 200:
        guard += 1
        over = total() - budget
        best = None
        for slot in slots:
            cur = picks[slot]
            cheaper = [r for r in cands[slot] if r["price"] < cur["price"]]
            if not cheaper:
                continue
            fit = [r for r in cheaper if cur["price"] - r["price"] >= over] or cheaper[:1]
            cand = max(fit, key=_score)
            loss = (_score(cur) - _score(cand)) * SLOTS[slot]["weight"]
            if best is None or loss < best[0]:
                best = (loss, slot, cand)
        if best is None:
            break
        picks[best[1]] = best[2]

    # Kalan bütçeyle yükselt: yuva ağırlığıyla çarpılmış puan artışı en büyük olan.
    for _ in range(60):
        left = budget - total()
        best = None
        for slot in slots:
            cur = picks[slot]
            limit = cur["price"] + left
            better = [r for r in cands[slot] if cur["price"] < r["price"] <= limit and _score(r) > _score(cur)]
            if not better:
                continue
            cand = max(better, key=_score)
            gain = (_score(cand) - _score(cur)) * SLOTS[slot]["weight"]
            if best is None or gain > best[0]:
                best = (gain, slot, cand)
        if best is None or best[0] <= 1e-9:
            break
        picks[best[1]] = best[2]

    result = []
    for slot in slots:
        cur = picks[slot]
        pool = cands[slot]
        idx = next((i for i, r in enumerate(pool) if r is cur), 0)
        nearby = pool[max(0, idx - 40): idx + 41]
        cheaper = sorted([r for r in nearby if r["price"] < cur["price"]], key=_score, reverse=True)[:3]
        pricier = sorted([r for r in nearby if r["price"] > cur["price"]], key=_score, reverse=True)[:3]
        entry = _brief(cur, slot)
        entry["label"] = SLOTS[slot]["label"]
        entry["label_en"] = SLOTS[slot]["label_en"]
        entry["alternatives"] = [_brief(r, slot) for r in sorted(cheaper + pricier, key=lambda r: r["price"])]
        result.append(entry)

    spent = total()
    return {
        "ok": True,
        "budget": budget,
        "total": round(spent, 2),
        "left": round(budget - spent, 2),
        "side": side,
        "wear": wear,
        "stattrak": stattrak,
        "picks": result,
        "missing": missing,
    }


__all__ = ["build", "SLOTS", "SIDE_SLOTS", "WEAR_FILTERS"]
