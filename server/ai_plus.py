"""AI asistanın ek cevap türleri (kural motoru, API anahtarı gerektirmez).

Önceki motorun cevaplayamadığı ya da yanlış skine bağladığı soru tipleri:
  - Tek bir kasa / kapsül / hatıra paketi: "operation bravo case fiyatı",
    "kilowatt kasası açılır mı", "paris 2023 kapsülü" -> fiyat, trend, satış,
    açılış beklenen değeri (EV), çıkabilecek en değerli skinler.
  - Kasa listeleri: "en çok yükselen kasalar", "en ucuz kapsül".
  - Doppler / Gamma Doppler fazları: Skinport bu skinleri yalnızca faz bazında
    verdiği için eski motor "veri yok" diyordu -> faz faz fiyat tablosu.
  - Olay etkisi: "kış indirimi fiyatları etkiler mi", "major yaklaşırken ne
    alınır" -> takvimdeki bir sonraki olay, skin türüne göre beklenen etki ve
    takip edilen skinlerin geçmiş olaylardaki gerçek tepkisi.
  - Hafta günü: "hafta sonu fiyatlar düşer mi", "hangi gün almalı" -> Steam
    günlük geçmişinden haftanın günlerine göre ortalama değişim ve hacim.
  - "özetle / kısaca": daha önce söylenenleri tekrar saymadan toparlama.
Diller: Türkçe ve İngilizce.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

import market_events

from . import ai_engine, nlu
from .config import WEAR_ORDER, WEAR_SHORT
from .db import get_connection

usd = ai_engine.usd
pc = ai_engine.pc
cnt = ai_engine.cnt
day_name = ai_engine.day_name
fold = nlu.fold


def _T(lang):
    return lambda tr, en: en if lang == "en" else tr


# --------------------------------------------------
# KASA / KAPSÜL / PAKET
# --------------------------------------------------

CONTAINER_WORD_RE = re.compile(
    r"(kasa\w*|\bcase\w*|kapsul\w*|capsule\w*|terminal\w*|paket\w*|package\w*|\bkutu\w*)")
# Ad eşleşmesinde ayırt edici sayılmayan kelimeler
_GENERIC = {"case", "weapon", "cs", "go", "csgo", "capsule", "sticker", "package", "souvenir", "autograph",
            "operation", "the", "of", "and", "community", "collection", "kasa", "terminal", "holo", "foil"}
_TR_CONTAINER = {"kasa": "case", "kapsul": "capsule", "paket": "package", "kutu": "case"}
_LIST_INTENTS = {"gainers", "losers", "cheapest", "priciest", "traded", "trending"}


def _containers():
    """(satırlar, ada göre) — kasa modülü yüklenemezse boş."""
    try:
        from . import cases
        cases.ensure_data()
        return cases._state.get("rows") or [], cases._state.get("by_name") or {}
    except Exception as error:  # veri yoksa asistan yine çalışsın
        print(f"Kasa verisi okunamadı: {error}")
        return [], {}


_name_tokens_cache: dict = {}


def _name_tokens(name: str):
    hit = _name_tokens_cache.get(name)
    if hit is None:
        from . import market_all
        toks = market_all.normalize(name.replace("CS:GO", "csgo")).split()
        hit = (toks, [t for t in toks if t not in _GENERIC])
        if len(_name_tokens_cache) > 4000:
            _name_tokens_cache.clear()
        _name_tokens_cache[name] = hit
    return hit


def _msg_tokens(message: str):
    from . import market_all
    out = []
    for w in market_all.normalize(message.replace("CS:GO", "csgo").replace("cs:go", "csgo")).split():
        for tr, en in _TR_CONTAINER.items():
            if w.startswith(tr):
                w = en
                break
        out.append(w)
    return out


def _word_hits(word: str, tok: str) -> bool:
    if word == tok:
        return True
    if tok.isdigit() or word.isdigit():
        return False
    if len(tok) >= 4 and word.startswith(tok) and len(word) - len(tok) <= 5:   # Türkçe ek: kilowattın
        return True
    if len(word) >= 4 and tok.startswith(word):                               # kısaltma: dreams -> dreams
        return True
    if len(word) >= 5 and len(tok) >= 5:
        from . import market_all
        return market_all._fuzzy_hit(word, tok)
    return False


def find_container(message: str):
    """Mesajda adı geçen kasa/kapsül/paket satırı; yoksa None.
    Yanlış eşleşmeyi önlemek için mesajda kasa/kapsül/paket kelimesi olmalı.
    Aynı ada uyan başka konteynerler varsa satırın "_alternates" alanında gelir."""
    found = _find_containers(message)
    if not found:
        return None
    best = dict(found[0][1])
    top_key = found[0][0][:2]
    best["_alternates"] = [r for k, r in found[1:6] if k[:2] == top_key]
    return best


def _find_containers(message: str):
    folded = fold(message or "")
    if not CONTAINER_WORD_RE.search(folded):
        return []
    rows, _ = _containers()
    if not rows:
        return []
    words = _msg_tokens(folded)
    digits = {w for w in words if w.isdigit()}
    scored = []
    for r in rows:
        toks, distinct = _name_tokens(r["market_hash_name"])
        if not toks:
            continue
        matched_d = sum(1 for t in distinct if any(_word_hits(w, t) for w in words))
        matched_all = sum(1 for t in toks if any(_word_hits(w, t) for w in words))
        if distinct:
            need = len(distinct) if len(distinct) <= 2 else len(distinct) - 1
            if matched_d < need or matched_d == 0:
                continue
        elif matched_all < len(toks):
            continue
        name_digits = {t for t in toks if t.isdigit()}
        digit_penalty = len(digits - name_digits) + len(name_digits - digits)
        key = (matched_d, -digit_penalty, matched_all / len(toks), -(len(toks) - matched_all),
               (r.get("volume_30d") or 0))
        scored.append((key, r))
    scored.sort(key=lambda kr: kr[0], reverse=True)
    return scored


SIGNAL_TR = {"cheap": "ucuz tarafta", "expensive": "pahalı tarafta", "neutral": "nötr"}
SIGNAL_EN = {"cheap": "on the cheap side", "expensive": "on the expensive side", "neutral": "neutral"}


def container_answer(row: dict, lang: str = "tr") -> dict:
    """Tek kasa/kapsül: fiyat ve hareket, açmanın ortalama sonucu, en değerli parçalar."""
    T = _T(lang)
    name, kind, price = row["market_hash_name"], row.get("kind") or "other", row.get("price")
    facts, parts = [f"cont:{name[:30]}"], []
    if price:
        parts.append(T(f"**{name}** Skinport'ta **{usd(price)}**.", f"**{name}** is **{usd(price)}** on Skinport."))
    else:
        parts.append(T(f"**{name}** için son dönemde satış verisi yok.", f"There is no recent sales data for **{name}**."))
    # Verisi olmayan dönemi "30 günde --" diye yazma, atla
    bits = [f"{w} {pc(row[k], lang)}" for k, w in (("change_7d", T("7 günde", "7 days")), ("change_30d", T("30 günde", "30 days"))) if row.get(k) is not None]
    v30, listed = row.get("volume_30d") or 0, row.get("listings")   # ilan boşsa Skinport bilgi vermemiştir: "0 ilan" denmez
    sold = [x for x in (T(f"ayda {cnt(v30)} satış", f"{cnt(v30)} sales a month") if v30 else None, T(f"{cnt(listed)} ilan", f"{cnt(listed)} listings") if listed else None) if x]
    line = "; ".join(", ".join(x) for x in (bits, sold) if x)
    if line:
        parts.append(line[0].upper() + line[1:] + ".")
    if kind == "case" and row.get("ev") is not None and price:
        from . import cases
        cost = price + cases.KEY_PRICE_USD
        chance = row.get("profit_chance")
        parts.append(T(f"**Açarsan:** anahtarla birlikte {usd(cost)} ödersin, ortalama {usd(row['ev'])} geri gelir (%{row['ev_ratio'] * 100:.0f})"
                       + (f". Maliyeti çıkarma ihtimali %{chance:.0f}." if chance is not None else "."),
                       f"**Opening it** costs {usd(cost)} with the key and returns {usd(row['ev'])} on average ({row['ev_ratio'] * 100:.0f}%)"
                       + (f". The chance of beating the cost is {chance:.0f}%." if chance is not None else ".")))
        facts.append("cont_ev")
        age = int(row.get("age_years") or 0)
        old = age >= 4
        parts.append(T("**Tutarsan:** kasa " + (f"{age} yıllık; " if age else "bir yaşından küçük; ") + ("eski kasaların arzı yavaşladığı için tutmaya daha uygundur." if old else "yeni sayılır ve hâlâ bol bulunur, fiyatın artması uzun sürebilir."),
                       "**Holding it:** the case is " + (f"{age} years old; " if age > 1 else "about a year old or less; ") + ("supply of older cases slows, which suits holding better." if old else "that's fairly new and still plentiful, so a rise may take long.")) if row.get("age_years") else None)
    top = _top_drops(name)
    if top:
        parts.append(T("En değerli parçaları: ", "Most valuable drops: ") + ", ".join(f"{n} (~{usd(v)})" for n, v in top) + ".")
        facts.append("cont_top")
    alts = [a for a in row.get("_alternates") or [] if a.get("price")]
    if alts:
        parts.append(T("Adı buna uyan diğerleri: ", "Others matching that name: ")
                     + ", ".join(f"{a['market_hash_name']} ({usd(a['price'])})" for a in alts[:4]) + ".")
    sugg = [T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"), T("Hangi kasa yatırımlık?", "Which case is worth holding?"),
            T("En çok yükselen kasalar?", "Top gaining cases?")]
    return {"text": "\n\n".join(x for x in parts if x), "facts": facts, "suggestions": sugg}


def _top_drops(name: str, n: int = 3):
    try:
        from . import cases
        info = (cases._state.get("catalog") or {}).get(name) or {}
        contains = json.loads(info.get("contains") or "[]")
        rare = json.loads(info.get("rare") or "[]")
    except Exception:
        return []
    from . import cases
    vals = {}
    for entry in contains + rare:
        nm = entry.get("name")
        if not nm or nm in vals:
            continue
        try:
            v = cases.skin_value(nm, souvenir=info.get("kind") == "souvenir")
        except Exception:
            v = None
        if v and v.get("value"):
            vals[nm] = v["value"]
    if not vals:
        return []
    # Bıçak/eldiven gruplarını tek satırda topla: en değerli 3 farklı ad
    return sorted(vals.items(), key=lambda kv: -kv[1])[:n]


def container_list_answer(message: str, intents: set, lang: str = "tr") -> dict | None:
    """"En çok yükselen kasalar", "en ucuz kapsül" gibi kasa listeleri."""
    T = _T(lang)
    folded = fold(message)
    kind = ("capsule" if re.search(r"(kapsul|capsule)", folded) else
            "souvenir" if re.search(r"(souvenir|hatira|paket|package)", folded) else "case")
    mode = next((m for m in ("gainers", "losers", "cheapest", "priciest", "traded", "trending") if m in intents), None)
    if mode is None:
        return None
    rows, _ = _containers()
    pool = [r for r in rows if r.get("kind") == kind and r.get("price")]
    if not pool:
        return None
    liquid = [r for r in pool if (r.get("volume_7d") or 0) >= 10]
    if mode == "gainers":
        sel = sorted([r for r in liquid if r.get("change_7d") is not None and abs(r["change_7d"]) <= 150],
                     key=lambda r: -r["change_7d"])
        title = T("Bu hafta en çok yükselenler", "Top gainers this week")
    elif mode == "losers":
        sel = sorted([r for r in liquid if r.get("change_7d") is not None and abs(r["change_7d"]) <= 150],
                     key=lambda r: r["change_7d"])
        title = T("Bu hafta en çok düşenler", "Biggest losers this week")
    elif mode == "cheapest":
        sel = sorted([r for r in pool if (r.get("volume_30d") or 0) >= 20], key=lambda r: r["price"])
        title = T("En ucuzlar (ayda 20+ satış)", "Cheapest (20+ sales a month)")
    elif mode == "priciest":
        sel = sorted([r for r in pool if (r.get("volume_30d") or 0) >= 3], key=lambda r: -r["price"])
        title = T("En pahalılar", "Most expensive")
    else:
        sel = sorted(pool, key=lambda r: -((r.get("volume_24h") or 0) if mode == "trending" else (r.get("volume_30d") or 0)))
        title = T("En çok satılanlar", "Most traded")
    if not sel:
        return None
    kind_tr = {"case": "kasalar", "capsule": "kapsüller", "souvenir": "hatıra paketleri"}[kind]
    kind_en = {"case": "cases", "capsule": "capsules", "souvenir": "souvenir packages"}[kind]

    def line(r):
        extra = ""
        if r.get("ev_ratio") is not None:
            extra = T(f", açılış EV %{r['ev_ratio'] * 100:.0f}", f", opening EV {r['ev_ratio'] * 100:.0f}%")
        return (f"- {r['market_hash_name']}: {usd(r['price'])} (7g {pc(r.get('change_7d'), lang)}"
                if lang == "tr" else
                f"- {r['market_hash_name']}: {usd(r['price'])} (7d {pc(r.get('change_7d'), lang)}") + \
            T(f", ayda {cnt(r.get('volume_30d') or 0)} satış", f", {cnt(r.get('volume_30d') or 0)} sales/month") + extra + ")"
    text = T(f"{title} ({kind_tr}):\n", f"{title} ({kind_en}):\n") + "\n".join(line(r) for r in sel[:6])
    return {"text": text, "facts": [f"cont_list_{kind}_{mode}"],
            "suggestions": [T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"),
                            T("En ucuz kapsüller?", "Cheapest capsules?") if kind != "capsule" else T("En çok yükselen kasalar?", "Top gaining cases?")]}


OPEN_RE = re.compile(r"(\bac(mak|sam|ar|ilir|ilmaz|maya|iyorum|tim)?\b|\bacil|acmali|open|opening|\bev\b|beklenen deger)")
MARKET_Q_INTENTS = {"forecast", "timing", "summary", "signal", "invest", "trend", "history"}


def is_container_market_question(message: str, intents: set) -> bool:
    """"Kasalar düşer mi?", "kapsüller ne zaman yükselir?" (açma değil, fiyat sorusu)."""
    folded = fold(message or "")
    return bool(CONTAINER_WORD_RE.search(folded) and intents & MARKET_Q_INTENTS and not OPEN_RE.search(folded)
                and not re.search(r"(hangi kasa\w* cik|nereden cik|hangi kasada)", folded))


def container_market_answer(message: str, lang: str = "tr") -> dict | None:
    """"Kasalar yükselir mi": beklenti, son hareket ve bu türün arz döngüsü."""
    T = _T(lang)
    folded = fold(message)
    kind = ("capsule" if re.search(r"(kapsul|capsule)", folded) else
            "souvenir" if re.search(r"(souvenir|hatira|paket|package)", folded) else "case")
    rows, _ = _containers()
    pool = [r for r in rows if r.get("kind") == kind and r.get("price")]
    if not pool:
        return None
    from . import cases
    summ = cases.summary(pool)
    names = {"case": ("Kasalar", "Cases"), "capsule": ("Kapsüller", "Capsules"), "souvenir": ("Hatıra paketleri", "Souvenir packages")}[kind]
    parts = []
    fcs = sorted(x for x in (((r.get("forecast") or {}).get("d30") or {}).get("change") for r in pool if (r.get("volume_30d") or 0) >= 30) if x is not None)
    if fcs:
        med = fcs[len(fcs) // 2]
        way = T("yatay", "flat") if abs(med) < 1 else T("yukarı", "up") if med > 0 else T("aşağı", "down")
        parts.append(T(f"Satış trendi {names[0].lower()} için önümüzdeki 30 günde **{way}** gösteriyor (medyan tahmin {pc(med, lang)}). Bu bir tahmin, kesin değil.",
                       f"The sales trend points **{way}** for {names[1].lower()} over the next 30 days (median forecast {pc(med, lang)}). It's an estimate, not a certainty."))
    if summ.get("index_7d") is not None and summ.get("index_30d") is not None:
        line = T(f"{names[0]} 7 günde {pc(summ['index_7d'], lang)}, 30 günde {pc(summ['index_30d'], lang)}.", f"{names[1]} moved {pc(summ['index_7d'], lang)} in 7 days and {pc(summ['index_30d'], lang)} in 30.")
        g = summ.get("gainer")
        if g and g.get("change_7d") is not None:
            line += T(f" Haftanın en çok yükseleni {g['market_hash_name']} ({pc(g['change_7d'], lang)}, {usd(g['price'])}).", f" The week's top gainer is {g['market_hash_name']} ({pc(g['change_7d'], lang)}, {usd(g['price'])}).")
        parts.append(line)
    if kind == "capsule":
        parts.append(T("Major kapsülleri satıştayken bol ve ucuzdur. Valve satışı kapatınca arz durur; fiyat genelde sonraki aylarda yükselir.",
                       "Major capsules are plentiful and cheap while on sale. Once Valve closes sales the supply stops, and prices usually rise in the following months."))
    elif kind == "case":
        parts.append(T("Eski ve artık nadiren düşen kasaların arzı azaldığı için uzun vadede yükselme eğilimi var; bol düşen yeni kasalar ucuz kalır.",
                       "Older cases that rarely drop lose supply and tend to rise over the long run; new ones that drop often stay cheap."))
    if not parts:
        return None
    return {"text": "\n\n".join(parts), "facts": [f"cont_market_{kind}"],
            "suggestions": [T("Hangi kasa yatırımlık?", "Which case is worth holding?"), T("En çok yükselen kasalar?", "Top gaining cases?"),
                            T("Kasa açmak mantıklı mı?", "Is opening cases worth it?")]}


# --------------------------------------------------
# DOPPLER / GAMMA DOPPLER FAZLARI
# --------------------------------------------------

PHASE_WORDS = [
    (r"\bruby\b|\byakut\b", "ruby"), (r"\bsapphire\b|\bsafir\b", "sapphire"),
    (r"black ?pearl|\bkara inci\b|\bbp\b", "black pearl"), (r"\bemerald\b|\bzumrut\b", "emerald"),
    (r"(phase|faz|\bp) ?1\b", "phase 1"), (r"(phase|faz|\bp) ?2\b", "phase 2"),
    (r"(phase|faz|\bp) ?3\b", "phase 3"), (r"(phase|faz|\bp) ?4\b", "phase 4"),
]
PHASE_ORDER = ["ruby", "sapphire", "black pearl", "emerald", "phase 1", "phase 2", "phase 3", "phase 4"]


def asked_phase(message: str):
    text = fold(message or "")
    for pattern, phase in PHASE_WORDS:
        if re.search(pattern, text):
            return phase
    return None


def _versions():
    try:
        from . import pros
        return pros._load_versions()
    except Exception as error:
        print(f"Faz fiyatları okunamadı: {error}")
        return {}


def phase_answer(ctx: dict, message: str, lang: str = "tr") -> dict | None:
    """Skin bir Doppler türüyse ve faz verisi varsa faz faz fiyat tablosu."""
    prof = ctx.get("profile") or {}
    base = prof.get("base_name") or ctx.get("name")
    if not base or "doppler" not in base.lower():
        return None
    from . import market_all
    variant = prof.get("variant") or "normal"
    by_name = _versions()
    wanted_wear = prof.get("wear") or ctx.get("wear")
    options = []
    for wear in WEAR_ORDER:
        mhn = market_all.build_market_name(base, wear, variant)
        phases = by_name.get(mhn)
        if phases:
            options.append((wear, mhn, phases))
    if not options:
        return None
    if wanted_wear and any(o[0] == wanted_wear for o in options):
        wear, mhn, phases = next(o for o in options if o[0] == wanted_wear)
    else:
        wear, mhn, phases = max(options, key=lambda o: sum((r.get("volume_30d") or 0) for r in o[2].values()))
    T = _T(lang)
    order = {p: i for i, p in enumerate(PHASE_ORDER)}
    rows = sorted(phases.items(), key=lambda kv: order.get(kv[0], 99))
    want = asked_phase(message)
    lines = []
    for ph, r in rows:
        mark = " ←" if want and (ph == want) else ""
        lines.append(f"- {r['version']}: **{usd(r['price'])}** (7" + T("g ", "d ") + f"{pc(r.get('change_7d'), lang)}, "
                     + T(f"ayda {cnt(r.get('volume_30d') or 0)} satış", f"{cnt(r.get('volume_30d') or 0)} sales/month") + f"){mark}")
    prices = [r["price"] for _, r in rows if r.get("price")]
    cheap_ph = min(rows, key=lambda kv: kv[1]["price"])
    dear_ph = max(rows, key=lambda kv: kv[1]["price"])
    parts = [T(f"**{mhn}** fiyatı faza göre çok değişir (Skinport son satışlar):\n",
               f"**{mhn}** is priced by phase (Skinport recent sales):\n") + "\n".join(lines)]
    if len(prices) >= 2:
        parts.append(T(f"En ucuz faz {cheap_ph[1]['version']} ({usd(cheap_ph[1]['price'])}), en pahalısı "
                       f"{dear_ph[1]['version']} ({usd(dear_ph[1]['price'])}): x{dear_ph[1]['price'] / cheap_ph[1]['price']:.1f} fark.",
                       f"Cheapest phase is {cheap_ph[1]['version']} ({usd(cheap_ph[1]['price'])}), the priciest "
                       f"{dear_ph[1]['version']} ({usd(dear_ph[1]['price'])}): a {dear_ph[1]['price'] / cheap_ph[1]['price']:.1f}x gap."))
    if want and want in phases:
        r = phases[want]
        sig = (r.get("signal") or {}).get("key")
        rng = r.get("range_30d") or [None, None]
        bits_tr, bits_en = [], []
        if r.get("change_30d") is not None:
            bits_tr.append(f"30 günde {pc(r['change_30d'], lang)}")
            bits_en.append(f"{pc(r['change_30d'], lang)} over 30 days")
        if rng[0] and rng[1] and rng[1] > rng[0]:
            bits_tr.append(f"son 30 günün aralığı {usd(rng[0])} – {usd(rng[1])}")
            bits_en.append(f"30-day range {usd(rng[0])} – {usd(rng[1])}")
        if r.get("listings"):
            bits_tr.append(f"{cnt(r['listings'])} ilan")
            bits_en.append(f"{cnt(r['listings'])} listings")
        if (r.get("volume_30d") or 0) < 3:
            bits_tr.append("çok az satıldığı için fiyatı tek tük satışlara dayanıyor; pazarlık payı geniş")
            bits_en.append("it rarely sells, so the price rests on a handful of sales; expect wide haggling room")
        else:
            bits_tr.append(f"sinyal {SIGNAL_TR.get(sig, 'nötr')}")
            bits_en.append(f"signal {SIGNAL_EN.get(sig, 'neutral')}")
        parts.append(T(f"**{r['version']}** özelinde: " + ", ".join(bits_tr) + ".",
                       f"For **{r['version']}**: " + ", ".join(bits_en) + "."))
    elif want:
        parts.append(T(f"{want.title()} fazı bu skinde yok ya da son dönemde satılmamış.",
                       f"The {want.title()} phase doesn't exist for this skin or hasn't sold recently."))
    if ai_engine.parse_bought_price(message) and not want:
        parts.append(T("Kâr/zarar için hangi fazı aldığını da yaz (ör. \"Phase 2, 1200 dolara aldım\"); fazlar arasında fiyat çok değişiyor.",
                       "To work out profit or loss, tell me the phase too (e.g. \"Phase 2, bought at $1200\"); prices differ a lot by phase."))
    others = [o for o in options if o[0] != wear]
    if others:
        bits = []
        for w, _m, ph in others:
            ps = [r["price"] for r in ph.values() if r.get("price")]
            if ps:
                bits.append(f"{WEAR_SHORT.get(w, w)} {usd(min(ps))} – {usd(max(ps))}")
        if bits:
            parts.append(T("Diğer aşınmalar (fazlara göre aralık): ", "Other wears (range across phases): ") + ", ".join(bits) + ".")
    parts.append(T("Not: Steam ilan adında faz yazmaz; ilanın görselinden ya da inceleme bağlantısından faz kontrol edilmeli.",
                   "Note: Steam listing names don't show the phase; check it from the listing image or inspect link."))
    sugg = [T("Ruby kaç?", "How much is Ruby?"), T("Faz 2 mi Faz 4 mü?", "Phase 2 or Phase 4?"),
            T("Benzer bıçaklar?", "Similar knives?")]
    return {"text": "\n\n".join(parts), "facts": [f"phases:{(want or 'all')[:12]}"], "suggestions": sugg}


# --------------------------------------------------
# OLAY ETKİSİ (Steam indirimi, Major, yeni kasa, güncelleme)
# --------------------------------------------------

EVENT_KIND_RE = [
    ("sale", re.compile(r"(indirim|steam sale|\bsale\b|kis indirim|yaz indirim|black friday|sonbahar indirim|"
                        r"winter sale|summer sale|autumn sale)")),
    ("major", re.compile(r"(\bmajor|turnuva|tournament|\bpgl\b|\bblast\b|\biem\b|starladder|perfect world|firemajor)")),
    ("case", re.compile(r"(yeni kasa|yeni operasyon|operasyon gel|operation gel|new case|new operation|"
                        r"yeni skinler gel|yeni koleksiyon)")),
    ("update", re.compile(r"(guncelleme|\bupdate\b|\byama\b|\bpatch\b|valve degisiklik|trade.?up)")),
]
EFFECT_Q_RE = re.compile(
    r"(etki|ne olur|nasil|dus|yuksel|artar|art[ia]|ucuzla|pahalan|once|onces|sirasinda|sonra|bekle|alin|almali|"
    r"alayim|al\b|sat|ne zaman|when|affect|impact|effect|happen|drop|rise|before|during|after|ne yapmali|"
    r"firsat|mantikli|\?|olur mu|mu\b|mi\b|mı\b|ne alinir|strateji)")


_EVENT_NAME_RE = re.compile(
    r"(\b(steam|kis|yaz|sonbahar|winter|summer|autumn|spring)\s+)*\b(indirim\w*|sales?)\b|\bblack friday\b|"
    r"\b(major\w*|turnuva\w*|tournament|guncelleme\w*|updates?|operasyon\w*)\b")


def strip_event_words(message: str) -> str:
    """Olay adını sorudan çıkarır: "winter sale" AK-47 Wintergreen'e bağlanmasın."""
    return _EVENT_NAME_RE.sub(" ", fold(message or ""))


def is_tradeup_question(message: str) -> bool:
    """"Trade up ile kâr edilir mi" (güncelleme haberi değil, trade-up'ın kendisi)."""
    text = fold(message or "")
    return bool(re.search(r"trade.?up", text) and not re.search(r"(guncelleme|update|\byama\b|patch)", text))


def tradeup_answer(lang: str = "tr") -> dict:
    T = _T(lang)
    return {"text": T(
        "Trade-up'ta aynı nadirlikteki skinleri verip bir üst nadirlikten rastgele bir skin alırsın. Kâr **garanti değildir**: "
        "sonuç şansa bağlıdır ve satarken pazar kesintisi de vardır. Karar vermeden önce girdilerin toplam fiyatını olası "
        "sonuçların ortalama değeriyle karşılaştır; **Trade-up** sekmesindeki hesaplayıcı bunu senin seçtiğin skinlerle yapar.",
        "A trade-up swaps skins of one rarity for a random skin of the next rarity. Profit is **not guaranteed**: the result is "
        "luck and selling costs a market fee. Before deciding, compare the total price of your inputs with the average value of the "
        "possible outcomes; the calculator in the **Trade-up** tab does this with the skins you pick."),
        "facts": ["tradeup"],
        "suggestions": [T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"),
                        T("Hangi skinler ucuz görünüyor?", "Which skins look cheap?")]}


def is_inventory_question(message: str) -> bool:
    """"Envanterim ne kadar eder", "what's my inventory worth"."""
    text = fold(message or "")
    return bool(re.search(r"(\benvanterim\w*|\bbenim envanter\w*|\bmy inventory\b)", text))


def inventory_answer(lang: str = "tr") -> dict:
    T = _T(lang)
    return {"text": T(
        "Envanterini buradan göremiyorum. Toplam değerini ve kâr/zararını **Envanter** sekmesi hesaplar. "
        "Tek bir skin için bana alış fiyatını yazabilirsin, ör. \"AK Redline'ı 20 dolara aldım\".",
        "I can't see your inventory from here. The **Inventory** tab works out its total value and profit or loss. "
        "For a single skin, tell me what you paid, e.g. \"I bought AK Redline for $20\"."),
        "facts": ["inventory_tab"],
        "suggestions": [T("Bugün piyasa nasıl?", "How's the market today?"),
                        T("Hangi skinler ucuz görünüyor?", "Which skins look cheap?")]}


def event_kind(message: str):
    text = fold(message or "")
    if is_tradeup_question(message):
        return None
    for kind, rx in EVENT_KIND_RE:
        if rx.search(text):
            if not EFFECT_Q_RE.search(text) and len(text.split()) > 3:
                return None
            return kind
    return None


_measure_lock = threading.Lock()
_measure_cache = {"stamp": None, "value": None}


def _tracked_event_history():
    """Takip edilen skinlerin (uzun Steam geçmişi) geçmiş olaylara gerçek tepkisi.
    {tür: {"per_item": [(ad, avg, n)], "events": {başlık: [yüzde...]}}}"""
    with get_connection() as conn:
        stamp = tuple(conn.execute("SELECT COUNT(*), MAX(rowid) FROM price_daily").fetchone())
        if stamp == _measure_cache["stamp"]:
            return _measure_cache["value"]
        items = conn.execute("SELECT id, name, wear FROM items").fetchall()
        series = {}
        for it in items:
            rows = conn.execute("SELECT date, price FROM price_daily WHERE item_id = ? AND price > 0 ORDER BY date",
                                (it["id"],)).fetchall()
            series[(it["name"], it["wear"])] = [(date.fromisoformat(r["date"][:10]), r["price"]) for r in rows]
    out = {}
    for (name, _wear), pts in series.items():
        if len(pts) < 60:
            continue
        regular, last = [], None
        for d, p in pts:   # eksik günleri bir önceki fiyatla doldur
            if last is not None:
                gap = (d - last[0]).days
                if gap > 30:
                    regular, last = [], None   # uzun veri boşluğu: köprü kurma
                for k in range(1, gap if last is not None else 0):
                    regular.append((last[0] + timedelta(days=k), last[1]))
            regular.append((d, p))
            last = (d, p)
        hist = market_events.measure_history(regular)
        for kind, bucket in hist.items():
            slot = out.setdefault(kind, {"per_item": [], "events": {}})
            slot["per_item"].append((name, bucket["avg"], bucket["n"]))
            for it in bucket["items"]:
                slot["events"].setdefault((it["date"], it["tr"], it["en"]), []).append(it["percent"])
    with _measure_lock:
        _measure_cache.update(stamp=stamp, value=out)
    return out


# Tür: (olayda ne olur, kısa ve doğrudan)
EVENT_ADVICE = {
    "sale": ("Steam indiriminde oyuncular oyun almak için skin satar, arz artar. Alıcı için genelde iyi, satıcı için zayıf bir dönemdir; etki küçük ve geçicidir.",
             "During the sale players sell skins to buy games, so supply rises. It's usually good for buyers and weak for sellers; the effect is small and temporary."),
    "major": ("Major sırasında hatıra paketleri, çıkartmalar ve kapsüller bollaşıp ucuzlar; asıl yükselişleri satış bittikten aylar sonra gelir. Silah skinlerinde ilgi hafif artar.",
              "During a Major souvenir packages, stickers and capsules flood the market and get cheaper; their real rise comes months after sales close. Weapon skins get slightly more attention."),
    "case": ("Yeni kasa parayı yeni skinlere çeker; eski kasalar ve benzer fiyatlı skinler birkaç hafta gevşeyebilir. Yeni kasanın kendisi ilk günlerde pahalıdır, sonra hızla ucuzlar.",
             "A new case pulls money to the new skins, so older cases and similarly priced skins can soften for a few weeks. The new case itself starts expensive and drops fast."),
    "update": ("Güncellemenin yönü önceden bilinemez: Ekim 2025'teki trade-up güncellemesi bıçak ve eldivenleri sert düşürdü. Söylenti döneminde büyük alım yapmak risklidir.",
               "An update's direction can't be known in advance: the October 2025 trade-up update hit knives and gloves hard. Buying big on rumours is risky."),
}


def event_answer(kind: str, lang: str = "tr", ctx: dict | None = None) -> dict:
    """İndirim, Major, kasa ve güncelleme: ne zaman, ne olur, geçmişte ölçülen etki."""
    T = _T(lang)
    parts = []
    label = market_events.type_label(kind, lang).lower()
    e = next((x for x in market_events.next_events(datetime.now(timezone.utc).date(), lang, limit=12) if x["type"] == kind), None)
    if e:
        start, end = day_name(e["date"], lang), day_name(e["end"], lang) if e.get("end") else None
        year = "" if e["date"][:4] == str(datetime.now(timezone.utc).year) or e["date"][:4] in e["title"] else f" {e['date'][:4]}"
        approx = T(" (tarih yaklaşık)", " (approximate date)") if e.get("approx") else ""
        if e["ongoing"]:
            parts.append(T(f"**{e['title']}** şu an sürüyor" + (f", {end} tarihinde bitiyor" if end else "") + f"{approx}.",
                           f"The **{e['title']}** is on now" + (f" and ends on {end}" if end else "") + f"{approx}."))
        else:
            parts.append(T(f"Sıradaki: **{e['title']}**, {start}{year} tarihinde başlıyor ({e['in_days']} gün sonra){approx}.",
                           f"Next up: **{e['title']}**, starting {start}{year} (in {e['in_days']} days){approx}."))
    elif kind in ("case", "update"):
        parts.append(T(f"Takvimde açıklanmış bir {label} yok; genelde önceden duyurulmaz.", f"No {label} is announced; they usually arrive without notice."))
    if kind in EVENT_ADVICE:
        parts.append(T(*EVENT_ADVICE[kind]))
    try:
        hist = (_tracked_event_history() or {}).get(kind)
    except Exception as error:
        print(f"Olay geçmişi ölçülemedi: {error}")
        hist = None
    values = [v for vals in hist["events"].values() for v in vals] if hist and hist["per_item"] else []
    if len(values) >= 5:
        avg, up = sum(values) / len(values), sum(v > 0 for v in values)
        small = T("; bu, normal dalgalanmadan ayırt edilemeyecek kadar küçük", ", too small to tell from normal swings") if abs(avg) < 2 else ""
        parts.append(T(f"Geçmişte ölçülen: takip ettiğim {len(hist['per_item'])} skinde bu dönemlerin ortalama etkisi {pc(avg, lang)} ({len(values)} ölçümün {up} tanesi artış){small}.",
                       f"Measured so far: across the {len(hist['per_item'])} skins I track these periods averaged {pc(avg, lang)} ({up} of {len(values)} measurements were up){small}."))
    if ctx and ctx.get("type") == "item":
        cat = market_events.item_category(ctx.get("market_hash_name"))
        prior = market_events.PRIORS.get(kind, {}).get(cat)
        mine = next((x for x in (ctx.get("forecast_30d") or {}).get("events") or [] if x.get("type") == kind and abs(x.get("applied_percent") or 0) >= 0.05), None)
        effect = mine["applied_percent"] if mine else prior
        if effect is not None:
            parts.append(T(f"**{ctx.get('display_name')}** tahmini bu olay için {pc(effect, lang)} etki varsayıyor.", f"The **{ctx.get('display_name')}** forecast assumes a {pc(effect, lang)} effect from it."))
    sugg = {"sale": [T("İndirimde ne alınır?", "What to buy during the sale?"), T("Hafta sonu fiyatlar düşer mi?", "Do prices drop on weekends?")],
            "major": [T("En ucuz kapsüller?", "Cheapest capsules?"), T("Steam indirimi etkiler mi?", "Does the Steam sale matter?")],
            "case": [T("En çok yükselen kasalar?", "Top gaining cases?"), T("Kasa açmak mantıklı mı?", "Is opening cases worth it?")],
            "update": [T("Yatırımlık skin öner", "Suggest a skin to hold"), T("Major etkisi?", "Major effect?")]}.get(kind, [])
    return {"text": "\n\n".join(parts), "facts": [f"event_{kind}"], "suggestions": sugg}


# --------------------------------------------------
# HAFTANIN GÜNLERİ
# --------------------------------------------------

WEEKDAY_RE = re.compile(r"(hafta ?sonu|hafta ?ici|pazartesi|\bsali\b|carsamba|persembe|\bcuma\b|cumartesi|\bpazar(i|lari|a)?\b|"
                        r"hangi gun|hangi gunler|gunlerde|weekend|weekday|monday|tuesday|wednesday|thursday|friday|"
                        r"saturday|sunday|which day|day of the week)")
WEEKDAY_Q_RE = re.compile(r"(fiyat|dus|yuksel|ucuz|pahali|\bal|sat|art|price|cheap|buy|sell|best|drop|rise|hacim|volume|"
                          r"\?|mu\b|mi\b|olur)")
DAY_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
DAY_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

_weekday_cache = {"stamp": None, "value": None}


def is_weekday_question(message: str) -> bool:
    text = fold(message or "")
    return bool(WEEKDAY_RE.search(text) and WEEKDAY_Q_RE.search(text))


def _weekday_stats():
    with get_connection() as conn:
        stamp = tuple(conn.execute("SELECT COUNT(*), MAX(rowid) FROM price_daily").fetchone())
        if stamp == _weekday_cache["stamp"]:
            return _weekday_cache["value"]
        since = (datetime.now(timezone.utc).date() - timedelta(days=730)).isoformat()
        rows = conn.execute("SELECT item_id, date, price, volume FROM price_daily WHERE date >= ? AND price > 0 "
                            "ORDER BY item_id, date", (since,)).fetchall()
    per_item = {}
    prev = None
    for r in rows:
        d = date.fromisoformat(r["date"][:10])
        if prev and prev[0] == r["item_id"] and (d - prev[1]).days == 1 and prev[2] > 0:
            ret = math.log(r["price"] / prev[2]) * 100
            if abs(ret) < 25:   # uç günleri (veri hatası) at
                slot = per_item.setdefault(r["item_id"], [[[] for _ in range(7)], [[] for _ in range(7)]])
                slot[0][d.weekday()].append(ret)
                slot[1][d.weekday()].append(r["volume"] or 0)
        prev = (r["item_id"], d, r["price"])
    rets = [[] for _ in range(7)]
    vols = [[] for _ in range(7)]
    used = 0
    for slot in per_item.values():
        if min(len(x) for x in slot[0]) < 20:
            continue
        used += 1
        for wd in range(7):
            rets[wd].append(sum(slot[0][wd]) / len(slot[0][wd]))
            tot = sum(sum(x) for x in slot[1]) / 7 or 1
            vols[wd].append(sum(slot[1][wd]) / max(1, len(slot[1][wd])) / (tot / max(1, len(slot[1][wd]))))
    if not used:
        value = None
    else:
        value = {"items": used,
                 "ret": [sum(x) / len(x) for x in rets],
                 "vol": [sum(x) / len(x) for x in vols]}
    _weekday_cache.update(stamp=stamp, value=value)
    return value


def weekday_answer(lang: str = "tr") -> dict | None:
    T = _T(lang)
    st = _weekday_stats()
    if not st:
        return None
    names, ret = DAY_EN if lang == "en" else DAY_TR, st["ret"]
    lo, hi = min(range(7), key=lambda i: ret[i]), max(range(7), key=lambda i: ret[i])
    weekend, weekday, spread = (ret[5] + ret[6]) / 2, sum(ret[:5]) / 5, ret[hi] - ret[lo]
    num = lambda x: pc(x, lang, digits=2)
    lead = T(f"**Güne göre beklemeye değmez:** en zayıf gün {names[lo]} ({num(ret[lo])}), en güçlüsü {names[hi]} ({num(ret[hi])}); aradaki fark satış kesintisinin çok altında.",
             f"**Not worth timing by the day:** the weakest is {names[lo]} ({num(ret[lo])}) and the strongest {names[hi]} ({num(ret[hi])}), a gap far below the selling fee.") if spread < 3 else \
        T(f"En zayıf gün **{names[lo]}** ({num(ret[lo])}), en güçlüsü **{names[hi]}** ({num(ret[hi])}).", f"The weakest day is **{names[lo]}** ({num(ret[lo])}), the strongest **{names[hi]}** ({num(ret[hi])}).")
    parts = [lead, T(f"Günlük ortalama değişim hafta sonu {num(weekend)}, hafta içi {num(weekday)}. Takip ettiğim {st['items']} skinin son 2 yıllık Steam fiyatlarından hesaplandı.",
                     f"The average daily change is {num(weekend)} on weekends and {num(weekday)} on weekdays, from 2 years of Steam prices for the {st['items']} skins I track.")]
    return {"text": "\n\n".join(parts), "facts": ["weekday"],
            "suggestions": [T("Steam indirimi etkiler mi?", "Does the Steam sale matter?"),
                            T("Bugün piyasa nasıl?", "How's the market today?")]}


# --------------------------------------------------
# "ÖZETLE"
# --------------------------------------------------

SUMMARY_RE = re.compile(r"^\s*(ozetle\w*|ozet\w*|kisaca\w*|kisacasi|toparla\w*|tl ?;? ?dr|sum up|summari[sz]e|"
                        r"in short|bottom line|sonuc\w*|ozetler misin|ozet gec\w*|son karar\w*|net cevap)\b")


def is_summary_request(message: str) -> bool:
    text = fold(message or "")
    return bool(SUMMARY_RE.search(text)) and len(text.split()) <= 5
