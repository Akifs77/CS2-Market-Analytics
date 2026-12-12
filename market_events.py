"""
CS2 piyasa olayları ve tahmine etkileri.

- EVENTS: geçmiş ve yaklaşan olaylar (Major, kasa/operasyon, güncelleme,
  Steam indirimi, tek seferlik piyasa olayları). events.js aynı listeyi
  grafiklerde gösterir; tests/test_events.py iki listenin uyumunu denetler.
- Bir olayın skine etkisi iki kaynaktan gelir:
    1) Ölçülen: skinin kendi fiyat geçmişinde aynı türdeki geçmiş olayların
       çevresindeki "olağan dışı" getiri (olay penceresindeki getiri eksi
       skinin normal günlük eğilimi).
    2) Varsayılan: skin türüne göre genel eğilim (ör. Major sırasında
       hatıra/souvenir arzı artar; Steam indiriminde oyuncular skin satıp
       oyun alır). Bunlar küçük, temkinli varsayımlardır.
  İki kaynak, ölçüm sayısına göre harmanlanır: ne kadar çok geçmiş olay
  ölçülmüşse ölçülen değerin ağırlığı o kadar artar.
- Sadece standart kütüphane kullanır.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

# --------------------------------------------------
# OLAY TAKVİMİ
# --------------------------------------------------
# type: major | case | update | sale | market
# approx=True: günü tam bilinmiyor (birkaç gün kayabilir).
# "market" türü tek seferlik olaylardır; ortalama tepki hesabına girmez.

EVENTS = [
    {"date": "2013-08-14", "type": "update", "tr": "Arms Deal: ilk silah kasaları ve skinler", "en": "Arms Deal: the first weapon cases and skins"},
    {"date": "2014-07-01", "type": "case", "tr": "Operation Breakout", "en": "Operation Breakout"},
    {"date": "2016-11-28", "type": "case", "tr": "Glove Case: eldivenler oyuna geldi", "en": "Glove Case: gloves added to the game"},
    {"date": "2018-12-06", "type": "update", "tr": "Danger Zone ve oyunun ücretsiz olması", "en": "Danger Zone and free-to-play"},
    {"date": "2019-06-25", "end": "2019-07-09", "type": "sale", "approx": True, "tr": "Steam Yaz İndirimi 2019", "en": "Steam Summer Sale 2019"},
    {"date": "2019-10-28", "type": "market", "tr": "Valve kasa anahtarı takasını kısıtladı", "en": "Valve restricted case key trading"},
    {"date": "2019-11-18", "type": "case", "tr": "Operation Shattered Web", "en": "Operation Shattered Web"},
    {"date": "2019-12-19", "end": "2020-01-02", "type": "sale", "approx": True, "tr": "Steam Kış İndirimi 2019", "en": "Steam Winter Sale 2019"},
    {"date": "2020-06-25", "end": "2020-07-09", "type": "sale", "approx": True, "tr": "Steam Yaz İndirimi 2020", "en": "Steam Summer Sale 2020"},
    {"date": "2020-12-03", "type": "case", "tr": "Operation Broken Fang", "en": "Operation Broken Fang"},
    {"date": "2020-12-22", "end": "2021-01-05", "type": "sale", "approx": True, "tr": "Steam Kış İndirimi 2020", "en": "Steam Winter Sale 2020"},
    {"date": "2021-06-24", "end": "2021-07-08", "type": "sale", "approx": True, "tr": "Steam Yaz İndirimi 2021", "en": "Steam Summer Sale 2021"},
    {"date": "2021-09-21", "type": "case", "tr": "Operation Riptide", "en": "Operation Riptide"},
    {"date": "2021-10-26", "end": "2021-11-07", "type": "major", "tr": "PGL Major Stockholm 2021", "en": "PGL Major Stockholm 2021"},
    {"date": "2021-12-22", "end": "2022-01-05", "type": "sale", "approx": True, "tr": "Steam Kış İndirimi 2021", "en": "Steam Winter Sale 2021"},
    {"date": "2022-01-20", "type": "case", "tr": "Dreams & Nightmares Case", "en": "Dreams & Nightmares Case"},
    {"date": "2022-05-09", "end": "2022-05-22", "type": "major", "tr": "PGL Major Antwerp 2022", "en": "PGL Major Antwerp 2022"},
    {"date": "2022-06-23", "end": "2022-07-07", "type": "sale", "approx": True, "tr": "Steam Yaz İndirimi 2022", "en": "Steam Summer Sale 2022"},
    {"date": "2022-07-01", "type": "case", "tr": "Recoil Case", "en": "Recoil Case"},
    {"date": "2022-10-31", "end": "2022-11-13", "type": "major", "tr": "IEM Rio Major 2022", "en": "IEM Rio Major 2022"},
    {"date": "2022-12-22", "end": "2023-01-05", "type": "sale", "approx": True, "tr": "Steam Kış İndirimi 2022", "en": "Steam Winter Sale 2022"},
    {"date": "2023-02-09", "type": "case", "tr": "Revolution Case", "en": "Revolution Case"},
    {"date": "2023-03-22", "type": "update", "tr": "CS2 duyuruldu (sınırlı test)", "en": "CS2 announced (limited test)"},
    {"date": "2023-05-08", "end": "2023-05-21", "type": "major", "tr": "BLAST.tv Paris Major 2023", "en": "BLAST.tv Paris Major 2023"},
    {"date": "2023-06-29", "end": "2023-07-13", "type": "sale", "tr": "Steam Yaz İndirimi 2023", "en": "Steam Summer Sale 2023"},
    {"date": "2023-09-27", "type": "update", "tr": "Counter-Strike 2 çıktı", "en": "Counter-Strike 2 released"},
    {"date": "2023-12-21", "end": "2024-01-04", "type": "sale", "tr": "Steam Kış İndirimi 2023", "en": "Steam Winter Sale 2023"},
    {"date": "2024-02-06", "type": "case", "tr": "Kilowatt Case", "en": "Kilowatt Case"},
    {"date": "2024-03-17", "end": "2024-03-31", "type": "major", "tr": "PGL Major Copenhagen 2024", "en": "PGL Major Copenhagen 2024"},
    {"date": "2024-06-27", "end": "2024-07-11", "type": "sale", "tr": "Steam Yaz İndirimi 2024", "en": "Steam Summer Sale 2024"},
    {"date": "2024-10-02", "type": "update", "tr": "The Armory güncellemesi", "en": "The Armory update"},
    {"date": "2024-11-30", "end": "2024-12-15", "type": "major", "tr": "Perfect World Shanghai Major 2024", "en": "Perfect World Shanghai Major 2024"},
    {"date": "2024-12-19", "end": "2025-01-02", "type": "sale", "tr": "Steam Kış İndirimi 2024", "en": "Steam Winter Sale 2024"},
    {"date": "2025-03-31", "type": "case", "tr": "Fever Case", "en": "Fever Case"},
    {"date": "2025-06-03", "end": "2025-06-22", "type": "major", "tr": "BLAST.tv Austin Major 2025", "en": "BLAST.tv Austin Major 2025"},
    {"date": "2025-06-26", "end": "2025-07-10", "type": "sale", "tr": "Steam Yaz İndirimi 2025", "en": "Steam Summer Sale 2025"},
    {"date": "2025-09-15", "type": "case", "approx": True, "tr": "Sealed Genesis Terminal", "en": "Sealed Genesis Terminal"},
    {"date": "2025-10-22", "type": "market", "tr": "Trade-up güncellemesi: bıçak/eldiven fiyatları çöktü", "en": "Trade-up update: knife/glove prices crashed"},
    {"date": "2025-11-24", "end": "2025-12-14", "type": "major", "tr": "StarLadder Budapest Major 2025", "en": "StarLadder Budapest Major 2025"},
    {"date": "2025-12-18", "end": "2026-01-05", "type": "sale", "approx": True, "tr": "Steam Kış İndirimi 2025", "en": "Steam Winter Sale 2025"},
    {"date": "2026-03-15", "type": "case", "approx": True, "tr": "Dead Hand Terminal", "en": "Dead Hand Terminal"},
    {"date": "2026-06-02", "end": "2026-06-21", "type": "major", "tr": "IEM Cologne Major 2026", "en": "IEM Cologne Major 2026"},
    {"date": "2026-06-25", "end": "2026-07-09", "type": "sale", "approx": True, "tr": "Steam Yaz İndirimi 2026", "en": "Steam Summer Sale 2026"},
    {"date": "2026-11-25", "end": "2026-12-13", "type": "major", "tr": "PGL Major Singapore 2026", "en": "PGL Major Singapore 2026"},
    # ---- yaklaşan (Aralık 2026 itibarıyla açıklanmış tarihler) ----
    {"date": "2026-12-17", "end": "2027-01-04", "type": "sale", "tr": "Steam Kış İndirimi 2026", "en": "Steam Winter Sale 2026"},
    {"date": "2027-05-31", "end": "2027-06-20", "type": "major", "tr": "FiReMAJOR Buenos Aires 2027", "en": "FiReMAJOR Buenos Aires 2027"},
    {"date": "2027-06-24", "end": "2027-07-08", "type": "sale", "tr": "Steam Yaz İndirimi 2027", "en": "Steam Summer Sale 2027"},
    {"date": "2027-11-22", "end": "2027-12-12", "type": "major", "tr": "Perfect World Shanghai Major 2027", "en": "Perfect World Shanghai Major 2027"},
]

TYPE_LABELS = {
    "major": ("Major turnuvası", "Major tournament"),
    "case": ("Yeni kasa / operasyon", "New case / operation"),
    "update": ("Oyun güncellemesi", "Game update"),
    "sale": ("Steam indirimi", "Steam sale"),
    "market": ("Piyasa olayı", "Market event"),
}

# Etki penceresi (gün): olay başlangıcından önce / bitişinden sonra.
WINDOWS = {
    "major": (7, 7),
    "case": (3, 14),
    "update": (2, 14),
    "sale": (3, 3),
    "market": (2, 14),
}

# --------------------------------------------------
# SKİN TÜRÜ
# --------------------------------------------------

CATEGORY_LABELS = {
    "weapon": ("Silah skini", "Weapon skin"),
    "knife_glove": ("Bıçak / eldiven", "Knife / gloves"),
    "souvenir": ("Hatıra (souvenir)", "Souvenir"),
    "sticker": ("Çıkartma", "Sticker"),
    "capsule": ("Çıkartma kapsülü", "Sticker capsule"),
    "case": ("Kasa / anahtar", "Case / key"),
    "other": ("Diğer eşya", "Other item"),
}


def item_category(name: str | None) -> str:
    n = (name or "").strip()
    low = n.lower()
    if not n:
        return "weapon"
    if n.startswith("★"):
        return "knife_glove"
    if low.startswith("souvenir"):
        return "souvenir"
    if low.startswith("sticker |"):
        return "sticker"
    if "|" not in n and ("capsule" in low or "legends" in low or "challengers" in low or "contenders" in low):
        return "capsule"
    if "|" not in n and ("case" in low or "terminal" in low or "package" in low):
        return "case"
    if low.startswith(("patch |", "music kit", "graffiti", "sealed graffiti", "pin")):
        return "other"
    return "weapon"


# --------------------------------------------------
# VARSAYILAN ETKİLER (pencere boyunca net %, temkinli)
# --------------------------------------------------
# Kaynak: toplulukta sık dile getirilen eğilimler. Ölçüm değil; skinin kendi
# geçmişi ölçülebildikçe ağırlığı azalır.

PRIORS = {
    "major": {"weapon": 1.0, "knife_glove": 0.5, "souvenir": -4.0, "sticker": -2.0,
              "capsule": -3.0, "case": 0.5, "other": 0.0},
    "case": {"weapon": -0.5, "knife_glove": -1.0, "souvenir": 0.0, "sticker": 0.0,
             "capsule": 0.0, "case": -2.0, "other": 0.0},
    "update": {"weapon": 0.0, "knife_glove": 0.0, "souvenir": 0.0, "sticker": 0.0,
               "capsule": 0.0, "case": 0.0, "other": 0.0},
    "sale": {"weapon": -2.0, "knife_glove": -2.5, "souvenir": -1.5, "sticker": -1.5,
             "capsule": -1.5, "case": -2.0, "other": -1.0},
}

PRIOR_REASONS = {
    "major": {
        "souvenir": ("Major boyunca izleyicilere hatıra paketi düşer; arz artınca hatıra skinler genelde geriler.",
                     "Souvenir packages drop to viewers during a Major; extra supply usually pushes souvenir skins down."),
        "sticker": ("Major çıkartmaları satıştayken piyasa çıkartmayla dolar; fiyatlar baskı altında kalır.",
                    "While Major stickers are on sale the market is flooded, which keeps prices under pressure."),
        "capsule": ("Kapsüller Major boyunca bol ve ucuz satılır; asıl yükseliş satış bittikten aylar sonra gelir.",
                    "Capsules are plentiful and cheap during the Major; the real rise comes months after sales end."),
        "_": ("Major dönemi oyuna ilgiyi ve işlem hacmini artırır; silah skinlerinde hafif talep artışı görülür.",
              "A Major boosts interest and trading volume; weapon skins tend to see slightly higher demand."),
    },
    "case": {
        "case": ("Yeni kasa çıkınca ilgi ona kayar; eski kasalar genelde birkaç hafta geriler.",
                 "When a new case launches attention moves to it; older cases usually dip for a few weeks."),
        "knife_glove": ("Yeni kasa yeni bıçak/eldiven arzı ve rekabeti getirir.",
                        "A new case brings new knife/glove supply and competition."),
        "_": ("Yeni skinler oyuncuların bütçesini kendine çeker; eski skinlerde hafif zayıflık olur.",
              "New skins pull players' budgets; older skins can soften slightly."),
    },
    "update": {
        "_": ("Güncellemelerin yönü önceden bilinemez; bu yüzden fiyatı kaydırmıyor, belirsizlik aralığını genişletiyor.",
              "The direction of an update can't be known in advance, so it doesn't shift the price; it widens the range."),
    },
    "sale": {
        "_": ("Steam indiriminde oyuncular skin satıp oyun alır; arz artar, fiyatlar genelde geçici olarak düşer.",
              "During Steam sales players sell skins to buy games; supply rises and prices usually dip temporarily."),
    },
}

# Olay türüne göre belirsizlik çarpanı (tahmin aralığı).
UNCERTAINTY = {"major": 1.10, "case": 1.15, "update": 1.25, "sale": 1.05, "market": 1.0}

PRIOR_STRENGTH = 3.0      # varsayım = 3 ölçüm değerinde
EMPIRICAL_CAP = 12.0      # tek bir ölçüm en fazla ±%12 sayılır
UPCOMING_LIMIT_DAYS = 400


def _d(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _pick(lang, tr, en):
    return en if lang == "en" else tr


def event_title(event, lang="tr"):
    return event["en"] if lang == "en" else event["tr"]


def type_label(kind, lang="tr"):
    tr, en = TYPE_LABELS.get(kind, (kind, kind))
    return _pick(lang, tr, en)


def category_label(cat, lang="tr"):
    tr, en = CATEGORY_LABELS.get(cat, (cat, cat))
    return _pick(lang, tr, en)


def event_window(event):
    before, after = WINDOWS.get(event["type"], (3, 7))
    start = _d(event["date"])
    end = _d(event.get("end") or event["date"])
    return start - timedelta(days=before), end + timedelta(days=after)


def public_events(lang="tr"):
    """/events için: tüm olaylar, seçili dilde başlıkla."""
    return [{
        "date": e["date"], "end": e.get("end"), "type": e["type"],
        "type_label": type_label(e["type"], lang),
        "title": event_title(e, lang), "approx": bool(e.get("approx")),
    } for e in EVENTS]


# --------------------------------------------------
# GEÇMİŞ TEPKİLERİ ÖLÇME
# --------------------------------------------------

def measure_history(regular: list[tuple[date, float]]) -> dict:
    """Skinin kendi geçmişinde her olay türüne tepkisini ölçer.

    regular: eksik günleri doldurulmuş (tarih, fiyat) listesi.
    Dönüş: {tür: {"n", "avg", "items": [{title_tr, title_en, date, percent}]}}
    """

    if len(regular) < 30:
        return {}

    index = {d: i for i, (d, _) in enumerate(regular)}
    logs = [math.log(p) for _, p in regular]
    rets = [b - a for a, b in zip(logs, logs[1:])]
    if not rets:
        return {}
    # Skinin "normal" günlük eğilimi: medyan, uç günlerden etkilenmesin.
    srt = sorted(rets)
    mu = srt[len(srt) // 2]

    result = {}
    for event in EVENTS:
        kind = event["type"]
        if kind == "market":
            continue
        ws, we = event_window(event)
        if ws not in index or we not in index:
            continue
        i, j = index[ws], index[we]
        # Pencerede hiç fiyat değişimi yoksa (satış yok, doldurulmuş) ölçüm sayılmaz.
        if len({round(p, 6) for _, p in regular[i:j + 1]}) < 3:
            continue
        abnormal = (logs[j] - logs[i]) - mu * (j - i)
        pct = (math.exp(abnormal) - 1) * 100
        pct = max(min(pct, EMPIRICAL_CAP), -EMPIRICAL_CAP)
        bucket = result.setdefault(kind, {"n": 0, "sum": 0.0, "items": []})
        bucket["n"] += 1
        bucket["sum"] += pct
        bucket["items"].append({
            "tr": event["tr"], "en": event["en"], "date": event["date"],
            "percent": round(pct, 2),
        })

    for bucket in result.values():
        bucket["avg"] = bucket["sum"] / bucket["n"]
        del bucket["sum"]
    return result


def blended_effect(kind: str, category: str, history: dict) -> dict:
    """Bir olay türünün bu skin için beklenen net etkisi (%)."""

    prior = PRIORS.get(kind, {}).get(category, 0.0)
    measured = history.get(kind)
    n = measured["n"] if measured else 0
    if kind == "update":
        # Güncellemelerin yönü tahmin edilemez: fiyatı kaydırma.
        return {"percent": 0.0, "prior": 0.0, "measured": measured["avg"] if measured else None,
                "n": n, "source": "uncertainty"}
    if n:
        value = (measured["avg"] * n + prior * PRIOR_STRENGTH) / (n + PRIOR_STRENGTH)
        source = "measured" if n >= PRIOR_STRENGTH else "blend"
    else:
        value = prior
        source = "prior"
    return {"percent": value, "prior": prior, "measured": measured["avg"] if measured else None,
            "n": n, "source": source}


def _fraction(event, day: date) -> float:
    ws, we = event_window(event)
    span = (we - ws).days or 1
    return max(0.0, min(1.0, (day - ws).days / span))


def upcoming_effects(last_date: date, horizon: int, category: str, history: dict,
                     lang: str = "tr") -> dict:
    """Tahmin ufkuna giren olayların günlük log-çarpanları ve açıklamaları."""

    last_date = _d(last_date)
    factors = [0.0] * horizon
    sigma_mult = 1.0
    items = []
    for event in EVENTS:
        ws, we = event_window(event)
        if we <= last_date or ws > last_date + timedelta(days=horizon):
            continue
        kind = event["type"]
        if kind == "market":
            continue
        eff = blended_effect(kind, category, history)
        log_total = math.log(1 + eff["percent"] / 100)
        base_frac = _fraction(event, last_date)
        for h in range(1, horizon + 1):
            frac = _fraction(event, last_date + timedelta(days=h)) - base_frac
            factors[h - 1] += log_total * frac
        applied = (math.exp(log_total * (_fraction(event, last_date + timedelta(days=horizon)) - base_frac)) - 1) * 100
        sigma_mult *= UNCERTAINTY.get(kind, 1.0)

        start = _d(event["date"])
        end = _d(event.get("end") or event["date"])
        ongoing = start <= last_date <= end
        reasons = PRIOR_REASONS.get(kind, {})
        reason = reasons.get(category) or reasons.get("_") or ("", "")
        items.append({
            "date": event["date"],
            "end": event.get("end"),
            "type": kind,
            "type_label": type_label(kind, lang),
            "title": event_title(event, lang),
            "approx": bool(event.get("approx")),
            "ongoing": ongoing,
            "in_days": (start - last_date).days,
            "effect_percent": round(eff["percent"], 2),
            "applied_percent": round(applied, 2),
            "source": eff["source"],
            "n": eff["n"],
            "measured_percent": None if eff["measured"] is None else round(eff["measured"], 2),
            "prior_percent": round(eff["prior"], 2),
            "reason": _pick(lang, reason[0], reason[1]),
        })

    return {"log_factors": factors, "sigma_mult": sigma_mult, "events": items}


def next_events(today: date, lang: str = "tr", limit: int = 4) -> list[dict]:
    """Ufuk dışında da olsa yakındaki olaylar (bilgi amaçlı)."""
    today = _d(today)
    out = []
    for event in EVENTS:
        end = _d(event.get("end") or event["date"])
        start = _d(event["date"])
        if end < today or (start - today).days > UPCOMING_LIMIT_DAYS:
            continue
        out.append({
            "date": event["date"], "end": event.get("end"), "type": event["type"],
            "type_label": type_label(event["type"], lang), "title": event_title(event, lang),
            "in_days": (start - today).days, "ongoing": start <= today <= end,
            "approx": bool(event.get("approx")),
        })
    return out[:limit]


def history_summary(history: dict, lang: str = "tr") -> list[dict]:
    rows = []
    for kind in ("major", "case", "update", "sale"):
        bucket = history.get(kind)
        if not bucket:
            continue
        rows.append({
            "type": kind,
            "type_label": type_label(kind, lang),
            "n": bucket["n"],
            "avg_percent": round(bucket["avg"], 2),
            "examples": [
                {"title": _pick(lang, it["tr"], it["en"]), "date": it["date"], "percent": it["percent"]}
                for it in bucket["items"][-4:]
            ],
        })
    return rows
