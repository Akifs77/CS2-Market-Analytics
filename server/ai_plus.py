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
from .i18n import tx

usd = ai_engine.usd
pc = ai_engine.pc
cnt = ai_engine.cnt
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


KIND_TR = {"case": "kasa", "capsule": "kapsül", "souvenir": "hatıra paketi", "other": "konteyner"}
KIND_EN = {"case": "case", "capsule": "capsule", "souvenir": "souvenir package", "other": "container"}
SIGNAL_TR = {"cheap": "ucuz tarafta", "expensive": "pahalı tarafta", "neutral": "nötr"}
SIGNAL_EN = {"cheap": "on the cheap side", "expensive": "on the expensive side", "neutral": "neutral"}


def container_answer(row: dict, lang: str = "tr") -> dict:
    T = _T(lang)
    name = row["market_hash_name"]
    kind = row.get("kind") or "other"
    kind_w = KIND_EN.get(kind, "item") if lang == "en" else KIND_TR.get(kind, "eşya")
    parts = []
    price = row.get("price")
    age = row.get("age_years")
    age_txt = T(f", {age:g} yıllık", f", {age:g} years old") if age else ""
    # Verisi olmayan dönemi "30 günde --" diye yazma, atla
    known = [(row.get(k), w) for k, w in (("change_24h", T("24 saatte", "in 24h")), ("change_7d", T("7 günde", "in 7 days")),
                                          ("change_30d", T("30 günde", "in 30 days"))) if row.get(k) is not None]
    moves = (": " + ", ".join(T(f"{w} {pc(v, lang)}", f"{pc(v, lang)} {w}") for v, w in known)) if known else ""
    if price:
        parts.append(T(
            f"**{name}** ({kind_w}{age_txt}) Skinport'ta **{usd(price)}** civarında satılıyor{moves}.",
            f"**{name}** ({kind_w}{age_txt}) sells for about **{usd(price)}** on Skinport{moves}."))
    else:
        parts.append(T(f"**{name}** için son dönemde satış verisi yok.",
                       f"There is no recent sales data for **{name}**."))
    v7, v30 = row.get("volume_7d") or 0, row.get("volume_30d") or 0
    if v30:
        liq = {"high": T("kolay satılır", "easy to sell"), "medium": T("orta likidite", "medium liquidity"),
               "low": T("satması yavaş olabilir", "may be slow to sell")}.get(row.get("liquidity"), "")
        n = row.get("listings")   # boşsa Skinport ilan bilgisini vermemiştir: "0 ilan" denmez
        liq = f" ({liq})" if liq else ""
        parts.append(T(f"Haftada {v7:,}, ayda {v30:,} satış" + (f"; {n:,} ilan var" if n else "") + f"{liq}.",
                       f"{v7:,} sales a week, {v30:,} a month" + (f"; {n:,} listings" if n else "") + f"{liq}."))
    sig = (row.get("signal") or {}).get("key")
    fc = ((row.get("forecast") or {}).get("d30") or {})
    if sig or fc.get("change") is not None:
        conf = {"high": T("yüksek", "high"), "medium": T("orta", "medium"), "low": T("düşük", "low")}.get(
            (row.get("forecast") or {}).get("confidence"), "")
        line = T(f"Sinyal **{SIGNAL_TR.get(sig, 'nötr')}**", f"Signal: **{SIGNAL_EN.get(sig, 'neutral')}**")
        if fc.get("change") is not None:
            line += T(f"; satış trendi 30 gün için {pc(fc['change'], lang)} gösteriyor (→ {usd(fc.get('price'))}"
                      + (f", güven {conf}" if conf else "") + ").",
                      f"; the sales trend points to {pc(fc['change'], lang)} over 30 days (→ {usd(fc.get('price'))}"
                      + (f", {conf} confidence" if conf else "") + ").")
        else:
            line += "."
        parts.append(line)

    facts = [f"cont:{name[:30]}"]
    if kind == "case" and row.get("ev") is not None and price:
        from . import cases
        cost = price + cases.KEY_PRICE_USD
        loss = row["ev"] - cost
        parts.append(T(
            f"Açarsan: {usd(price)} kasa + {usd(cases.KEY_PRICE_USD)} anahtar = **{usd(cost)}**; beklenen değer "
            f"**{usd(row['ev'])}** (%{row['ev_ratio'] * 100:.0f}). Yani açılış başına ortalama "
            f"{'+' if loss >= 0 else ''}{usd(loss)}"
            + (f", maliyeti çıkarma ihtimali %{row['profit_chance']:.0f}." if row.get("profit_chance") is not None else "."),
            f"Opening it: {usd(price)} case + {usd(cases.KEY_PRICE_USD)} key = **{usd(cost)}**; expected value "
            f"**{usd(row['ev'])}** ({row['ev_ratio'] * 100:.0f}%). That's {'+' if loss >= 0 else ''}{usd(loss)} per "
            "opening on average"
            + (f", with a {row['profit_chance']:.0f}% chance to beat the cost." if row.get("profit_chance") is not None else ".")))
        facts.append("cont_ev")
    top = _top_drops(name)
    if top:
        lines = ", ".join(f"{n} (~{usd(v)})" for n, v in top)
        parts.append(T(f"İçinden çıkabilecek en değerli şeyler: {lines}.",
                       f"Most valuable possible drops: {lines}."))
        facts.append("cont_top")
    # Tutmak mı açmak mı / olay etkisi
    cat = "capsule" if kind == "capsule" else "case" if kind == "case" else "souvenir" if kind == "souvenir" else "other"
    nxt = _next_event_for(cat, lang)
    if kind == "case":
        parts.append(T("Kasa **tutmak** (fiyatı yükselsin diye) ile **açmak** (şans) farklı şeyler: açılışta ortalama "
                       "kayıp neredeyse her kasada var; tutmak için düşen kasalardan (artık drop olmayan) olanlar daha mantıklı.",
                       "**Holding** a case (for price growth) and **opening** it (luck) are different: almost every case "
                       "loses money on average when opened; for holding, discontinued cases make more sense."))
    if nxt:
        parts.append(nxt)
    alts = [a for a in row.get("_alternates") or [] if a.get("price")]
    if alts:
        parts.append(T("Adı buna uyan diğerleri: ", "Others matching that name: ")
                       + ", ".join(f"{a['market_hash_name']} ({usd(a['price'])})" for a in alts[:4])
                       + T(". Tam adını yazarsan ona bakarım.", ". Type the full name and I'll look at that one."))
    sugg = [T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"), T("En çok yükselen kasalar?", "Top gaining cases?"),
            T("En ucuz kapsüller?", "Cheapest capsules?")]
    return {"text": "\n\n".join(parts), "facts": facts, "suggestions": sugg}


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


def _next_event_for(category: str, lang: str):
    T = _T(lang)
    today = datetime.now(timezone.utc).date()
    for ev in market_events.next_events(today, lang, limit=6):
        prior = market_events.PRIORS.get(ev["type"], {}).get(category)
        if prior is None or abs(prior) < 0.5:
            continue
        reasons = market_events.PRIOR_REASONS.get(ev["type"], {})
        reason = reasons.get(category) or reasons.get("_") or ("", "")
        when = (T("şu an sürüyor", "happening now") if ev["ongoing"] else
                T(f"{ev['in_days']} gün sonra", f"in {ev['in_days']} days"))
        return T(f"Yaklaşan olay: **{ev['title']}** ({when}). Bu tür eşyalarda varsayılan etki {pc(prior, lang)}: {reason[0]}",
                 f"Upcoming: **{ev['title']}** ({when}). Default effect for this kind of item {pc(prior, lang)}: {reason[1]}")
    return None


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
    name_tr = {"case": "Kasa", "capsule": "Kapsül", "souvenir": "Hatıra paketi"}[kind]
    name_en = {"case": "Case", "capsule": "Capsule", "souvenir": "Souvenir package"}[kind]
    parts = [T(f"{name_tr} piyasası ({summ['count']} ürün, hacim ağırlıklı medyan): 7 günde **{pc(summ.get('index_7d'), lang)}**, "
               f"30 günde **{pc(summ.get('index_30d'), lang)}**. Trendi yukarı olan {summ['up']}, aşağı olan {summ['down']}, yatay {summ['flat']}.",
               f"{name_en} market ({summ['count']} items, volume-weighted median): **{pc(summ.get('index_7d'), lang)}** in 7 days, "
               f"**{pc(summ.get('index_30d'), lang)}** in 30 days. {summ['up']} trending up, {summ['down']} down, {summ['flat']} flat.")]
    fcs = [((r.get("forecast") or {}).get("d30") or {}).get("change") for r in pool if (r.get("volume_30d") or 0) >= 30]
    fcs = sorted(x for x in fcs if x is not None)
    if fcs:
        med = fcs[len(fcs) // 2]
        parts.append(T(f"Satış trendlerinden çıkan 30 günlük beklenti (likit {len(fcs)} üründe medyan): {pc(med, lang)}.",
                       f"30-day outlook from the sales trends (median over {len(fcs)} liquid items): {pc(med, lang)}."))
    g, l = summ.get("gainer"), summ.get("loser")
    if g and g.get("change_7d") is not None:
        parts.append(T(f"Haftanın en çok yükseleni {g['market_hash_name']} ({pc(g['change_7d'], lang)}, {usd(g['price'])})"
                       + (f", en çok düşeni {l['market_hash_name']} ({pc(l['change_7d'], lang)})." if l and l.get("change_7d") is not None else "."),
                       f"Top weekly gainer: {g['market_hash_name']} ({pc(g['change_7d'], lang)}, {usd(g['price'])})"
                       + (f"; biggest loser {l['market_hash_name']} ({pc(l['change_7d'], lang)})." if l and l.get("change_7d") is not None else ".")))
    if kind == "capsule":
        parts.append(T("Kapsüllerde bilinen döngü: Major kapsülleri satıştayken bol ve ucuzdur; Valve satışı kapatınca arz "
                       "durur ve fiyatlar genelde aylar içinde yükselir. Bu yüzden 'ne zaman' sorusunun cevabı çoğunlukla "
                       "'satış dönemi bittikten sonra'dır.",
                       "The known capsule cycle: Major capsules are plentiful and cheap while on sale; once Valve stops selling them "
                       "supply freezes and prices usually climb over the following months. So 'when' is mostly 'after the sale period'."))
    elif kind == "case":
        parts.append(T("Kasalarda: artık drop olmayan (rare drop havuzundan çıkan) kasalar arz azaldıkça değer kazanma eğilimindedir; "
                       "aktif drop havuzundaki kasalar ise bol olduğu için genelde ucuz kalır.",
                       "For cases: discontinued cases (out of the active drop pool) tend to gain as supply dries up; cases in the "
                       "active drop pool stay plentiful and usually cheap."))
    nxt = _next_event_for(kind if kind != "souvenir" else "souvenir", lang)
    if nxt:
        parts.append(nxt)
    return {"text": "\n\n".join(parts), "facts": [f"cont_market_{kind}"],
            "suggestions": [T("En çok yükselen kasalar?", "Top gaining cases?"), T("En ucuz kapsüller?", "Cheapest capsules?"),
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


EVENT_ADVICE = {
    "sale": ("İndirim boyunca oyuncular oyun almak için skin sattığından arz artar; alıcı için genelde iyi bir dönemdir, "
             "satıcı içinse indirim bitince satmak daha mantıklı olabilir. Etki küçük ve geçicidir; düşük hacimli skinlerde hiç görülmeyebilir.",
             "During the sale players sell skins to buy games, so supply rises; it's usually a decent window for buyers, "
             "while sellers may do better after it ends. The effect is small and temporary, and thin markets may not show it at all."),
    "major": ("Major boyunca hatıra paketleri ve turnuva çıkartmaları bollaşır: souvenir skin, çıkartma ve kapsüller baskı altında kalır, "
              "asıl yükseliş satış dönemi bittikten aylar sonra gelir. Silah skinlerinde ilgi artışıyla hafif talep görülür.",
              "During a Major souvenir packages and tournament stickers flood in: souvenirs, stickers and capsules stay under pressure, "
              "and the real rise comes months after the sale period ends. Weapon skins see slightly higher demand from the attention."),
    "case": ("Yeni kasa/operasyon ilgiyi ve bütçeleri yeni skinlere çeker; eski kasalar ve aynı segmentteki skinler birkaç hafta "
             "yumuşayabilir. Yeni kasanın kendisi ilk haftalarda pahalıdır, sonra hızla düşer.",
             "A new case/operation pulls attention and budgets to the new skins; older cases and skins in the same segment can soften "
             "for a few weeks. The new case itself is expensive at first and then drops fast."),
    "update": ("Güncellemelerin yönü önceden bilinemez (ör. 2025 trade-up güncellemesi bıçak/eldiveni sert düşürdü); bu yüzden "
               "model fiyatı kaydırmaz, belirsizlik aralığını genişletir. Büyük güncelleme söylentilerinde pozisyonu küçük tutmak daha güvenli.",
               "The direction of updates can't be known in advance (e.g. the 2025 trade-up update crashed knives/gloves), so the model "
               "doesn't shift the price, it widens the range. Keeping positions small around big-update rumours is safer."),
}
CATS_FOR_EVENT = ["weapon", "knife_glove", "souvenir", "sticker", "capsule", "case"]


def event_answer(kind: str, lang: str = "tr", ctx: dict | None = None) -> dict:
    T = _T(lang)
    today = datetime.now(timezone.utc).date()
    parts = []
    label = market_events.type_label(kind, lang)
    upcoming = [e for e in market_events.next_events(today, lang, limit=12) if e["type"] == kind]
    if upcoming:
        e = upcoming[0]
        end = f" – {e['end']}" if e.get("end") else ""
        when = (T("**şu an sürüyor**", "**happening now**") if e["ongoing"] else
                T(f"**{e['in_days']} gün sonra** başlıyor", f"starts **in {e['in_days']} days**"))
        approx = T(" (tarih yaklaşık)", " (approximate date)") if e.get("approx") else ""
        parts.append(T(f"Sıradaki {label.lower()}: **{e['title']}** ({e['date']}{end}{approx}), {when}.",
                       f"Next {label.lower()}: **{e['title']}** ({e['date']}{end}{approx}), {when}."))
    elif kind in ("case", "update"):
        parts.append(T(f"Takvimde açıklanmış bir {label.lower()} yok; bunlar genelde önceden duyurulmadan gelir.",
                       f"No {label.lower()} is announced on the calendar; these usually arrive without notice."))
    adv = EVENT_ADVICE.get(kind)
    if adv:
        parts.append(T(adv[0], adv[1]))
    if kind != "update":
        cats = []
        for cat in CATS_FOR_EVENT:
            pr = market_events.PRIORS.get(kind, {}).get(cat)
            if pr is None:
                continue
            cats.append(f"{market_events.category_label(cat, lang)} {pc(pr, lang)}")
        if cats:
            win = market_events.WINDOWS.get(kind, (0, 0))
            parts.append(T(f"Sitenin tahmin modelinin bu olay için varsaydığı etki (olaydan {win[0]} gün önce → {win[1]} gün sonra): "
                           + ", ".join(cats) + ".",
                           f"The effect the site's forecast model assumes for this event ({win[0]} days before → {win[1]} days after): "
                           + ", ".join(cats) + "."))
    try:
        hist = (_tracked_event_history() or {}).get(kind)
    except Exception as error:
        print(f"Olay geçmişi ölçülemedi: {error}")
        hist = None
    if hist and hist["per_item"]:
        meas = [(t, sum(v) / len(v), len(v)) for t, v in hist["events"].items() if len(v) >= 2]
        meas.sort(key=lambda x: x[0][0])
        allv = [v for vals in hist["events"].values() for v in vals]
        avg = sum(allv) / len(allv)
        up = sum(1 for v in allv if v > 0)
        ex = "; ".join(f"{(t[2] if lang == 'en' else t[1])}: {pc(m, lang)}" for t, m, _n in meas[-4:])
        parts.append(T(f"Gerçek veri: takip edilen {len(hist['per_item'])} skinin Steam geçmişinde {len(allv)} ölçümde "
                       f"(skinin normal eğilimi çıkarılmış) ortalama etki **{pc(avg, lang)}**; ölçümlerin {up}/{len(allv)} tanesinde yükseliş."
                       + (f" Son örnekler: {ex}." if ex else ""),
                       f"Real data: across {len(allv)} measurements in the Steam history of {len(hist['per_item'])} tracked skins "
                       f"(with each skin's normal trend removed) the average effect was **{pc(avg, lang)}**; {up}/{len(allv)} were up."
                       + (f" Recent examples: {ex}." if ex else "")))
        prior_w = market_events.PRIORS.get(kind, {}).get("weapon")
        if prior_w is not None and abs(avg) >= 0.5 and (avg > 0) != (prior_w > 0) and prior_w != 0:
            parts.append(T("Yani yaygın beklentinin aksine, takip edilen skinlerde bu olay dönemi ortalamada "
                           + ("düşüş değil hafif yükseliş" if avg > 0 else "yükseliş değil hafif düşüş") + " getirmiş. "
                           "Ölçüm az sayıda skine dayandığı için model ikisini harmanlıyor.",
                           "So, against the common expectation, this event period brought a "
                           + ("slight rise rather than a drop" if avg > 0 else "slight drop rather than a rise")
                           + " on average for the tracked skins. The sample is small, so the model blends both."))
    if ctx and ctx.get("type") == "item":
        cat = market_events.item_category(ctx.get("market_hash_name"))
        pr = market_events.PRIORS.get(kind, {}).get(cat)
        fc_events = (ctx.get("forecast_30d") or {}).get("events") or []
        mine = [e for e in fc_events if e.get("type") == kind and abs(e.get("applied_percent") or 0) >= 0.05]
        if mine:
            e = dict(mine[0])
            e["title"] = (e.get("title_en") or tx(e["title"], "en")) if lang == "en" else tx(e["title"], "tr")
            parts.append(T(f"**{ctx.get('display_name')}** için: model {e['title']} etkisini {pc(e.get('applied_percent'), lang)} "
                           f"olarak hesaba kattı ({'skinin kendi geçmişinden ölçüldü' if e.get('source') == 'measured' else 'genel varsayım + skinin geçmişi'}).",
                           f"For **{ctx.get('display_name')}**: the model applies {pc(e.get('applied_percent'), lang)} for {e['title']} "
                           f"({'measured from its own history' if e.get('source') == 'measured' else 'general assumption + its history'})."))
        elif pr is not None:
            parts.append(T(f"**{ctx.get('display_name')}** ({market_events.category_label(cat, lang).lower()}) için varsayılan etki {pc(pr, lang)}.",
                           f"For **{ctx.get('display_name')}** ({market_events.category_label(cat, lang).lower()}) the default effect is {pc(pr, lang)}."))
    parts.append(T("_Olay etkileri ortalama eğilimdir; tek bir skinde tersi de olabilir._",
                   "_Event effects are average tendencies; a single skin can do the opposite._"))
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
    names = DAY_EN if lang == "en" else DAY_TR
    ret, vol = st["ret"], st["vol"]
    vol_mean = sum(vol) / 7 or 1
    lines = [f"- {names[i]}: {pc(ret[i], lang, digits=2)}" + T(f" (hacim endeksi {vol[i] / vol_mean * 100:.0f})",
                                                             f" (volume index {vol[i] / vol_mean * 100:.0f})")
             for i in range(7)]
    lo, hi = min(range(7), key=lambda i: ret[i]), max(range(7), key=lambda i: ret[i])
    spread = ret[hi] - ret[lo]
    weekend = (ret[5] + ret[6]) / 2
    weekday = sum(ret[:5]) / 5
    parts = [T(f"Takip edilen {st['items']} skinin son 2 yıllık Steam günlük medyanlarına göre güne göre ortalama değişim:\n",
               f"Average daily change by weekday, from the last 2 years of Steam daily medians for {st['items']} tracked skins:\n")
             + "\n".join(lines)]
    if spread < 0.3:
        parts.append(T(f"Fark çok küçük (en iyi ile en kötü gün arası {pc(spread, lang, signed=False, digits=2)}); günün seçimi "
                       "fiyatı anlamlı değiştirmiyor. Asıl fark yaratan şey skinin kendi trendi ve olaylar (indirim, Major).",
                       f"The gap is tiny ({pc(spread, lang, signed=False, digits=2)} between the best and worst day); picking a day "
                       "doesn't change the price meaningfully. The skin's own trend and events (sales, Majors) matter far more."))
    else:
        parts.append(T(f"En zayıf gün **{names[lo]}** ({pc(ret[lo], lang, digits=2)}), en güçlüsü **{names[hi]}** "
                       f"({pc(ret[hi], lang, digits=2)}). Alacaksan zayıf güne, satacaksan güçlü güne denk getirmek küçük bir avantaj sağlayabilir.",
                       f"Weakest day: **{names[lo]}** ({pc(ret[lo], lang, digits=2)}), strongest: **{names[hi]}** "
                       f"({pc(ret[hi], lang, digits=2)}). Buying on the weak day and selling on the strong one can give a small edge."))
    parts.append(T("Hacim endeksi 100 = haftalık ortalama satış adedi.", "Volume index 100 = the weekly average number of sales."))
    parts.append(T(f"Hafta sonu ortalaması {pc(weekend, lang, digits=2)}, hafta içi {pc(weekday, lang, digits=2)}.",
                   f"Weekend average {pc(weekend, lang, digits=2)}, weekdays {pc(weekday, lang, digits=2)}."))
    parts.append(T("_Az sayıda skine dayanır; tek bir skinde gün etkisi gürültüde kaybolabilir._",
                   "_Based on a few skins; for a single skin the weekday effect can get lost in noise._"))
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
