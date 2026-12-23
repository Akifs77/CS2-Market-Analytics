"""Sohbetten fiyat alarmı: "awp asiimov ft 90 doların altına düşünce haber ver".

Bu modül alarm KURMAZ. Soruyu skin, yön ve hedef fiyata çevirir ve cevaba `action` alanıyla bir öneri
ekler; alarmı ancak ziyaretçi ai.js'teki onay kartına basınca tarayıcı kurar (POST /alerts). Skin, aşınma
ya da fiyat eksikse tahmin etmez, geri sorar. Sohbetin durumu sunucuda tutulmaz: yarım kalan öneri,
istemcinin gönderdiği geçmişteki sorular yeniden okunarak bulunur.

Alarm listesi de sunucuya sorulmaz (ziyaretçinin alarmları kendi tarayıcısındadır): cevap yalnızca
{"type": "list_alerts"} der, listeyi ai.js yazar.
"""

import re
from dataclasses import dataclass, field, replace

from . import ai_anla, ai_cevap, ai_engine
from .ai_anla import Money, Subject
from .config import WEAR_ORDER, WEAR_SHORT

usd = ai_engine.usd

# Adında alarm sözcüğü geçen skinler: bitişik yazılınca niyet sanılmaz, skin dizininde yine bulunur
_NAME_RE = re.compile(r"\b(irradiated|fallout|dirt|rising) (alert|warning|drop|sun|skull)\b|(?<=negev )\b(drop) (me)\b")

STRONG_RE = re.compile(r"(\balar[mi]\w*|\balerts?\b|\bnotify\b|\bnotif\w*|\bping me\b|\bbildirim\w*)")
WEAK_RE = re.compile(r"(\bhaber (ver|et|yolla|sal)\w*|\bhaberdar\b|\bhaberim olsun|\bbildir(?!im)\w*|\buyar(?!i\b|la)\w*|\bmesaj (at|yaz|yolla|gonder)\w*|\bsoyle\w*|\bdurt\b|"
                     r"\bhatirlat\w*|\blet me know\b|\btell me\b|\bwarn me\b|\bremind me\b|\bmessage me\b|\btext me\b|\bemail me\b|\bhit me up\b)")
# Koşul bildiren fiyat hareketi: "düşerse", "altına inince", "drops", "when it hits"
_MOVE_RE = re.compile(r"(\b(dus|in|cik|art|yuksel|gec|ulas|gel|ol|ucuzla|pahalan|as|var|gerile|firla|zamlan)\w*?(erse|arsa|irse|ursa|sa|se|ince|inca|unca|unce|nca|nce|diginde|tiginda|tiginde|dugunda|dugunde|tugunde)\b|"
                      r"\b(when|if|once|as soon as|whenever)\b(?!.*\b(will|would|should|can|is it|it's|worth)\b).*\b(drops?|falls?|goes|gets?|hits?|reach\w*|ris\w+|climb\w*|below|under|above|over|is|dips?|crash\w*|jumps?|cheaper|exceeds?|loses?|gains?)\b)")
DOWN_RE = re.compile(r"(\balt(i|ina|inda|indaysa|ini)\b|\bdus\w*|\bin(er|erse|ince|diginde|se|sin)\w*|\bucuzla\w*|\bgerile\w*|\bbelow\b|\bunder\b|\bdrop\w*|\bfall\w*|\bless than\b|\bdown\b|\bdips?\b|\bcheaper\b|\bloses?\b|\bcrash\w*)")
UP_RE = re.compile(r"(\bust(u|une|unde|undeyse|unu)\b|\buzeri\w*|\bgec(er|erse|ince|tiginde|se|sin)\b|\bcik(ar|arsa|inca|tiginda|sa|sin)\b|\bart(ar|arsa|inca|tiginda|sa)\b|\byuksel\w*|\bas(ar|arsa|inca|tiginda)\b|"
                   r"\bpahalan\w*|\bzamlan\w*|\bfirla\w*|\babove\b|\bover\b|\bmore than\b|\bris(e|es|ing)\b|\bup\b|\bexceed\w*|\bclimb\w*|\bjump\w*|\bgains?\b|\bpast\b)")
LIST_RE = re.compile(r"(\balarmlarim\w*|\balarmim\b|\balarm listem\w*|\bmy (price )?(alerts?|alarms?)\b|\b(aktif|kurdugum|kurulu|kayitli|mevcut) alarm\w*|\bhangi alarm\w*|\bkac (tane )?alarm\w*|"
                     r"\b(active|existing|current) (price )?(alerts|alarms)\b|\balarmlari (goster|listele|ac)\w*|\b(what|which|list|show) (price )?(alerts|alarms)\b|\balerts? (do|have) i\b)")
MANAGE_RE = re.compile(r"\balar[mt]\w*.*\b(sil|kaldir|iptal|durdur|kapat|degistir|duzenle)\w*|\b(delete|remove|cancel|pause|stop|edit|change)\b.*\b(alerts?|alarms?)\b")
HELP_RE = re.compile(r"(\bnasil\b|\bnedir\b|ne ise yar|ne demek|\bucret\w*|\bcalisiyor\b|\bcalisir\b|\bhow (do|does|can|to|often)\b|\bwhat (is|are)\b|\bfree\b|\bcan (i|you|it) (set|get|create|send)\b|\bvar mi\b|\bkurabilir mi\w*|\bgeliyor mu\b|\bgelir mi\b|\bdo you\b)")
CANCEL_RE = re.compile(r"^(?:yok |hayir |no |tamam )*(vazgec\w*|iptal\w*|bos ?ver\w*|kurma|gerek yok|istemiyorum|hayir|cancel|never ?mind|forget it|don'?t|stop|no)\b")
YES_RE = re.compile(r"^(evet|tamam|olur|kur|onayla\w*|onayliyorum|yes|yep|ok|okay|sure|do it|confirm|go ahead|set it|create it)\b")
ANY_PHASE_RE = re.compile(r"(fark ?etmez|farketmez|onemli degil|any phase|doesn'?t matter|ortalama|average)")

_PCT_RE = re.compile(r"(?:%|\byuzde\b)\s*([\d.,]*\d)|([\d.,]*\d)\s*(?:%|\bpercent\b|\byuzde\b)")
_UNIT = r"(?:\$|dolar|usd|dollars?|bucks|tl|₺|lira)"
_DELTA_RE = re.compile(rf"\bby \$?\s*[\d.,]*\d|[\d.,]*\d\s*{_UNIT} (?:daha )?(?:dus|ucuzla|in(?:er|ince|se)|art|yuksel|zamlan|pahalan|cik)|"
                       r"\b(?:drops?|falls?|rises?|gains?|climbs?|loses?|jumps?|(?:goes|go) (?:up|down)) \$?\s*[\d.,]*\d")
# Skin aranırken metinden çıkan sözcükler (alarm dili)
_STRIP_RE = re.compile("|".join(x.pattern for x in (STRONG_RE, WEAK_RE, _PCT_RE, DOWN_RE, UP_RE)) +
                       r"|\b(dolar\w*|lira\w*|tl\w{0,3}|usd|dollars?|bucks|kur\w*|olustur\w*|ayarla\w*|ekle\w*|set|create|make|add|put|when|if|once|whenever|price|fiyat\w*|gelin\w*|gelirse|gelsin|ulas\w*|ol(ursa|unca|sun|dugunda)|hits?|reach\w*|goes|gets?|itself|hemen|bana|beni|benim|me|"
                       r"an?|the|for|on|to|at|by|it|its|is|this|that|one|please|lutfen|icin|bunun|buna|bunu|bu|onun|ona|onu|sunun|skin\w*|yeni|new|bir|bi|misin|kanka|abi|hocam|reis|direkt|sadece|bile|tekrar|also|same|ayni\w*|de|da|deger\w*|seviye\w*)\b")
_FILLER = set("""olsun olsa olur tamam evet hayir yok peki ya ve and ok okay yes no what about how make it icin for kur set kac dolar dolara dolari dolarin dolardan usd dollar dollars bucks tl
tlye tlyi lira liraya lirayi liranin surum surumu surumunu version versiyon versiyonu olani olan one the a an do sonra ise yap yapalim diyelim say sey let's lets go with instead yerine aslinda actually normal
silah silahi asinma asinmasi wear fark etmez farketmez phase faz any fine onayla onayliyorum confirm sure yep ahead hadi haydi please lutfen kanka abi hocam reis bu o su k bin ve""".split())


@dataclass
class Draft:
    """Alarm önerisinin sohbette toplanan parçaları."""
    subject: Subject | None = None
    weapons: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    pair: list = field(default_factory=list)      # aynı cümlede iki skin
    wear: str | None = None
    variant: str | None = None
    phase: str | None = None
    money: Money | None = None
    pct: float | None = None
    delta: bool = False                           # "5 dolar düşerse": hedef değil, fark
    cond: str | None = None                       # below | above
    both: bool = False                            # iki yön ya da iki fiyat birden yazıldı

    @property
    def target(self):
        return self.pct is not None or bool(self.money and self.money.amount)


def _text(message):
    t = ai_anla.prep_numbers(ai_anla.clean(message))
    return _NAME_RE.sub(lambda m: m.group().replace(" ", ""), t)


def intent(message: str) -> str | None:
    """create | list | manage | help | None"""
    t = _text(str(message or "")[:1000])
    strong = STRONG_RE.search(t)
    if not strong:
        return "create" if WEAK_RE.search(t) and _MOVE_RE.search(t) and re.search(r"(\d|alt|ust|dus|duser|drop|fall|rise|below|under|above)", t) \
            and not re.search(r"(kac (duser|cikar|olur)|ne olur|\bwill\b|sence|tahmin|forecast|\bneden\b|\bwhy\b|(sat|al)(arsam|irsam|sam)\b)", t) else None
    if MANAGE_RE.search(t):
        return "manage"
    if LIST_RE.search(t):
        return "list"
    if HELP_RE.search(t) and not re.search(r"\d", re.sub(r"\b(ak|m4a|p|mp|tec|mac|cs)-? ?\d+", "", t)):
        seg = ai_anla.parse_segment(re.sub(r"\s+", " ", _STRIP_RE.sub(" ", t)))
        if seg.subject is None:
            return "help"
    return "create"


def _number(text):
    m = re.search(r"(?<![\w.,])(\d+(?:[.,]\d+)*)\s*(k|bin)?\b", text)
    value = ai_engine.parse_number(m.group(1)) if m else None
    return value * (1000 if m.group(2) else 1) if value else None


def read(message, rate) -> tuple[Draft, list]:
    """(mesajdaki parçalar, açıklanamayan sözcükler)"""
    t = _text(message)
    d = Draft()
    pcts = _PCT_RE.findall(t)
    if pcts:
        d.pct = ai_engine.parse_number(pcts[0][0] or pcts[0][1])
    down, up = bool(DOWN_RE.search(t)), bool(UP_RE.search(t))
    if down and up:       # "altına çıkarsa" değil, "üstüne çıkınca": yer bildiren sözcük belirler
        lo, hi = re.search(r"(\balt(i|in\w*)\b|\bbelow\b|\bunder\b)", t), re.search(r"(\bust(u|un\w*)\b|\babove\b|\bover\b|\buzeri\w*)", t)
        d.cond, d.both = ("below", False) if lo and not hi else ("above", False) if hi and not lo else (None, True)
    else:
        d.cond = "below" if down else "above" if up else None
    body = re.sub(r"\s+", " ", _STRIP_RE.sub(" ", t)).strip()
    seg = ai_anla.parse_segment(body)
    d.subject, d.weapons, d.unknown = seg.subject, seg.weapons, seg.unknown
    d.wear, d.variant, d.phase = seg.wear, seg.variant, seg.phase
    if d.subject and re.search(r"(,|\bve\b|\band\b|\bile\b|\+|&)", body):
        subs = [s for s in (ai_anla.parse_segment(x.strip()).subject for x in re.split(r"(?:,|\bve\b|\band\b|\bile\b|\+|&)", body) if x.strip()) if s and s.score >= 7]
        if len({s.base for s in subs}) > 1:
            d.pair = subs
    if d.pct is None:
        rest = ai_anla.parse_phase(ai_cevap._money_text(t, seg))[1]
        d.money, left = ai_anla.parse_money(rest, rate)
        if d.money is None or not d.money.amount:
            value = _number(rest)
            d.money = Money(None, value, value, None) if value else None
        elif d.money.low is not None and d.money.high is not None and d.money.low != d.money.high:
            d.both = True
        d.delta = bool(d.money and _DELTA_RE.search(t))
    left = [w for w in re.findall(r"[a-z']+", ai_cevap._keywords(seg.rest)) if w not in _FILLER and len(w) > 1]
    return d, left


def _merge(old: Draft, new: Draft) -> Draft:
    """Devam cevabı ("ft", "85 olsun", "üstüne çıkarsa") önceki önerinin yalnızca yazılan parçasını değiştirir."""
    out = replace(old, both=new.both, pair=new.pair)
    if new.subject or new.weapons:
        subject, guns = new.subject, new.weapons
        if subject and not guns and old.subject is None:      # "awp için alarm kur" + "asiimov ft": silah önceden yazıldı
            skin, bases = subject.base.split("|", 1)[-1].strip(), ai_cevap._st().get("bases") or {}
            base = next((b for x in old.weapons for g in x for b in (f"{g} | {skin}", f"★ {g} | {skin}") if b in bases), None)
            if base:
                subject, guns = replace(subject, base=base, others=()), old.weapons
        out = replace(out, subject=subject, weapons=guns, unknown=new.unknown, wear=None, variant=None, phase=None)
    for key in ("wear", "variant", "phase", "cond"):
        if getattr(new, key):
            setattr(out, key, getattr(new, key))
    if new.target:
        out.pct, out.money, out.delta = new.pct, new.money, new.delta
    return out


def _walk(messages, rate):
    """Soruları sırayla okur: [(tür, taslak)]; tür None ise o soru alarmla ilgili değildir."""
    out, draft = [], None
    for text in messages:
        kind = intent(text)
        if kind == "create":
            draft = read(text, rate)[0]
        elif kind:
            draft = None
        elif draft is not None:
            t = _text(text)
            new, left = read(text, rate)
            if CANCEL_RE.search(t) and not (new.target or new.subject or new.wear):
                kind, draft = "cancel", None
            elif ANY_PHASE_RE.search(t) and not left[3:]:
                kind, draft = "create", replace(_merge(draft, new), phase="any")
            elif YES_RE.search(t) and not left and not (new.target or new.subject or new.wear or new.cond):
                kind = "confirm"
            elif not left and not new.unknown and "?" not in t and (new.target or new.wear or new.variant or new.phase or new.cond or new.weapons or
                                                                  new.subject and (draft.subject is None or not draft.target or re.search(r"\b(icin|for|same|ayni\w*)\b", t))):
                kind, draft = "create", _merge(draft, new)
            else:
                draft = None
        out.append((kind, draft))
    return out


def turns(history, rate) -> dict:
    """Geçmişteki alarm konuşmaları: {geçmiş sırası: skin ya da None}. ai_cevap.replay bunları liste/kur sorusu sanmasın diye."""
    asked = [(i, str(h["content"])[:400]) for i, h in enumerate(history) if h.get("role") == "user"]
    if not any(STRONG_RE.search(ai_anla.fold(q)) or WEAK_RE.search(ai_anla.fold(q)) for _, q in asked):
        return {}
    return {i: d.subject if d else None for (i, _), (kind, d) in zip(asked, _walk([q for _, q in asked], rate)) if kind}


def respond(message, lang="tr", focus=None, history=None, rate=None) -> dict | None:
    """Alarm cevabı ya da None (mesaj alarmla ilgili değil)."""
    past = [str(h["content"])[:400] for h in history or [] if isinstance(h, dict) and h.get("role") == "user" and h.get("content")][-10:]
    hot = [ai_anla.fold(x) for x in (*past, message)]
    if not any(STRONG_RE.search(x) or WEAK_RE.search(x) for x in hot) or not ai_anla.skin_data():
        return None
    kind, draft = _walk([*past, message], rate)[-1]
    if kind is None:
        return None
    w = ai_cevap.Writer(lang, rate)
    if kind in ("list", "manage", "help", "cancel"):
        return globals()["_" + kind](w)
    return _propose(w, draft, focus, confirm=kind == "confirm")


# --------------------------------------------------
# CEVAPLAR
# --------------------------------------------------

def _out(w, lines, facts, sugg=(), view=None, action=None):
    res = w.out(lines, facts, sugg, view)
    if action:
        res["action"] = action
    return res


def _list(w):
    return _out(w, [w.T("Kurduğun alarmlar aşağıda. Bu listeyi ben görmüyorum; doğrudan senin kayıtlarından gösteriliyor.",
                        "Your alerts are below. I can't see this list; it's shown straight from your own records.")], ["alerts_list"],
                [w.T("Alarm nasıl çalışır?", "How do alerts work?"), w.T("Bugün piyasa nasıl?", "How's the market today?")], action={"type": "list_alerts"})


def _manage(w):
    return _out(w, [w.T("Alarmları sohbetten silemem ya da değiştiremem; **Alarmlar** bölümünden yapabilirsin. Kurduğun alarmlar:",
                        "I can't delete or change alerts from the chat; you can do that under **Alerts**. Your alerts:")], ["alerts_list"],
                [w.T("Alarm nasıl çalışır?", "How do alerts work?")], action={"type": "list_alerts"})


def _help(w):
    T = w.T
    return _out(w, [T("Alarm, bir skin yazdığın fiyata gelince seni uyarır ve ücretsizdir. Bana şöyle yazabilirsin:", "An alert tells you when a skin reaches your price, and it's free. You can write it like this:") + "\n" +
                    T("- \"AK Redline FT 25 doların altına düşünce haber ver\"\n- \"AWP Asiimov FT %10 artarsa haber ver\"", "- \"tell me when AK Redline FT drops below $25\"\n- \"alert me if AWP Asiimov FT rises 10%\""),
                    T("Hazırladığım alarm, sen onay düğmesine basınca kurulur. Site açıkken fiyatlar düzenli denetlenir; telefon bildirimlerini açtıysan site kapalıyken de haber gelir. Alarmlarını **Alarmlar** bölümünde görür ve silersin.",
                      "I prepare the alert and it's created once you press the confirm button. Prices are checked while the site is open; with push notifications on, you're told even when it's closed. You can see and delete your alerts under **Alerts**.")],
                ["alerts_help"], [T("AK Redline FT %10 düşerse haber ver", "Alert me if AK Redline FT drops 10%"), T("Alarmlarım neler?", "Show my alerts")])


def _cancel(w):
    return _out(w, [w.T("Tamam, alarm kurmadım.", "Okay, I didn't create an alert.")], ["alert_cancel"], [w.T("Bugün piyasa nasıl?", "How's the market today?"), w.T("Alarmlarım neler?", "Show my alerts")])


def _current(v):
    """Alarmı denetleyen kodun baktığı fiyat (server/alert_store.py): (fiyat, kaynak, eski Steam ilanı, çalacak kadar yeni mi)"""
    from .alert_store import price_info
    tid = v.row.get("tracked_id")
    price, fresh = price_info(("item_id", tid) if tid else ("market_hash_name", v.name))
    steam = ai_cevap._steam(v.row) if tid else None
    return price, "Steam" if steam else "Skinport", steam if steam and steam.get("outdated") else None, fresh


def _ask_skin(w, d):
    T = w.T
    bases = ai_cevap._st().get("bases") or {}
    guns = tuple(dict.fromkeys(g for x in d.weapons for g in x)) if d else ()
    rows = sorted((b for b in bases.values() if "|" in b["base_name"] and (not guns or b["variants"] and b["variants"][0].get("weapon") in guns)), key=lambda b: -b["importance"])
    top = [b["base_name"].replace("★ ", "") for b in rows[:3]] if guns else []
    if d and d.unknown:
        word = " ".join(d.unknown[:3])
        lead = T(f"\"{word}\" adında bir skin bulamadım. Alarmı **hangi skin** için kurayım?", f"I couldn't find a skin called \"{word}\". **Which skin** should the alert be for?")
    elif guns:
        lead = T(f"**Hangi {' / '.join(guns[:3])} skini** için alarm kurayım?", f"**Which {' / '.join(guns[:3])} skin** should the alert be for?")
    else:
        lead = T("**Hangi skin** için alarm kurayım?", "**Which skin** should the alert be for?")
    return _out(w, [lead, T("Silah, skin ve aşınmayı yaz, ör. \"AK Redline FT\".", "Give the weapon, skin and wear, e.g. \"AK Redline FT\".")], ["alert_ask:skin"], top or [T("AK Redline FT", "AK Redline FT"), T("AWP Asiimov FT", "AWP Asiimov FT")])


def _subject(d, focus):
    if d.subject:
        sub = d.subject
    elif focus and not d.weapons and not d.unknown:
        base, wear, variant = ai_cevap.market_all.parse_market_name(focus)
        sub = Subject(base=base, wear=wear, variant=variant, score=10)
    else:
        return None
    return replace(sub, wear=d.wear or sub.wear, variant=d.variant or sub.variant, phase=None)


def _propose(w, d, focus, confirm=False):
    T = w.T
    if d.pair:
        names = [s.base.replace("★ ", "") for s in d.pair[:3]]
        return _out(w, [T(f"Alarmları tek tek hazırlayabiliyorum. **Hangi skinle** başlayalım: {', '.join(names)}?", f"I can prepare one alert at a time. **Which skin** first: {', '.join(names)}?")], ["alert_ask:skin"], names)
    sub = _subject(d, focus)
    v = ai_cevap.view(sub) if sub else None
    if v is None:
        return _ask_skin(w, d)
    if v.missing or not v.row:
        have = [WEAR_SHORT[r["wear"]] for r in v.pool if r.get("wear")]
        return _out(w, [w.missing(v), T("Bu yüzden alarmı hazırlayamadım.", "So I couldn't prepare the alert.")], ["alert_ask:wear"], have[:3], v)
    if d.phase and d.phase != "any" and v.phases:
        return _out(w, [T(f"Alarm fazları ayırt edemiyor: **{v.name}** için fazların ortalama fiyatına ({usd(v.row['price'])}) bakar, {d.phase.title()} fiyatına değil.",
                          f"Alerts can't tell phases apart: for **{v.name}** they watch the average across phases ({usd(v.row['price'])}), not the {d.phase.title()} price."),
                        T("Yine de bu ortalama için kurmamı ister misin?", "Do you still want one on that average?")], ["alert_ask:phase"], [T("Fark etmez, ortalama olsun", "Any phase, use the average"), T("Vazgeç", "Cancel")], v)
    if v.picked and not sub.wear and v.wear:
        lines = "\n".join(f"- {WEAR_SHORT[r['wear']]}: **{usd(r['price'])}**" for r in v.pool if r.get("wear"))
        other = T(f"Silah yazmadın; {v.base} aldım, başkasıysa adını yaz.", f"You didn't name a weapon, so I took {v.base}; name another if you meant that.") if sub.others else None
        order = sorted((r for r in v.pool if r.get("wear")), key=lambda r: -r["volume_30d"])[:3]
        chips = sorted((WEAR_SHORT[r["wear"]] for r in order), key=[WEAR_SHORT[x] for x in WEAR_ORDER].index)
        return _out(w, [T(f"**{v.base}** için **hangi aşınmaya** alarm kurayım? Skinport fiyatları:", f"**Which wear** of **{v.base}** should the alert watch? Skinport prices:") + "\n" + lines, other], ["alert_ask:wear"], chips,
                    None if d.subject is None else v)

    now, source, seen, fresh = _current(v)
    now_txt = T(f"Şu an {usd(now)} ({source})", f"It's {usd(now)} now ({source})") if now else T("Güncel fiyatı şu an elimde yok", "I don't have its current price")
    if now and seen:
        age = ai_cevap._age(seen.get("fetched_at"), T)
        now_txt = T(f"Son bilinen Steam fiyatı {usd(now)}" + (f" ({age} görüldü)" if age else ""), f"The last known Steam price is {usd(now)}" + (f" (seen {age})" if age else ""))
    m = d.money
    pct_chips = [T("%5 düşerse", "If it drops 5%"), T("%10 düşerse", "If it drops 10%"), T("%10 artarsa", "If it rises 10%")]
    if d.cond == "above":
        pct_chips = [T("%5 artarsa", "If it rises 5%"), T("%10 artarsa", "If it rises 10%"), T("%20 artarsa", "If it rises 20%")]

    def ask_price(lead):
        return _out(w, [lead, now_txt + "."], ["alert_ask:price"], pct_chips if now else [], v)
    if m and m.currency == "other":
        return ask_price(T("Bu para birimini çeviremiyorum; hedef **fiyatı** dolar ya da TL olarak yazar mısın?", "I can't convert that currency; could you give the target **price** in dollars or lira?"))
    if m and m.no_rate:
        return ask_price(T("Dolar/TL kuru şu an elimde yok; hedef **fiyatı** dolar olarak yazar mısın?", "I don't have the USD/TRY rate right now; could you give the target **price** in dollars?"))
    if d.both:
        return ask_price(T("Bir alarm tek yöne ve tek fiyata bakar. **Hangi fiyatın** altına düşünce ya da üstüne çıkınca haber vereyim?", "One alert watches one direction and one price. **Which price** should it be, and below or above?"))
    if not d.target:
        return ask_price(T(f"**{v.name}** **hangi fiyata** gelince haber vereyim? \"80 doların altı\" ya da \"%10 düşerse\" yazabilirsin.", f"**At what price** should I alert you for **{v.name}**? You can write \"below $80\" or \"if it drops 10%\"."))

    relative = d.pct is not None or d.delta
    if relative and not d.cond:
        return ask_price(T("Fiyat **düşünce mi artınca mı** haber vereyim?", "Should I alert you when the price **drops or rises**?"))
    if relative and not now:
        return ask_price(T("Hedefi hesaplayacak güncel fiyat yok; **fiyatı** dolar olarak yazar mısın?", "There's no current price to work from; could you give the target **price** in dollars?"))
    if relative:
        step = now * d.pct / 100 if d.pct is not None else (m.high or m.low)
        target = now + step if d.cond == "above" else now - step
    else:
        target = m.high or m.low
    target = round(target, 2)
    if target < 0.01 or target > 1_000_000:
        return ask_price(T("Bu hedefle alarm kurulamaz. **Hangi fiyata** gelince haber vereyim?", "That target can't be used. **At what price** should I alert you?"))
    cond = d.cond or ("below" if not now or target < now else "above")
    met = bool(now and (now <= target if cond == "below" else now >= target))
    where = T(f"**{usd(target)}** ya da altına düşünce" if cond == "below" else f"**{usd(target)}** ya da üstüne çıkınca", f"drops to **{usd(target)}** or lower" if cond == "below" else f"reaches **{usd(target)}** or more")
    lead = T(f"Alarm hazır, **henüz kurulmadı**: **{v.name}** {where} haber verilecek.", f"The alert is ready but **not created yet**: you'll be told when **{v.name}** {where}.")
    gap = "" if not now or met else T(f"; hedef %{abs(target / now - 1) * 100:.0f} {'aşağıda' if cond == 'below' else 'yukarıda'}", f"; the target is {abs(target / now - 1) * 100:.0f}% {'lower' if cond == 'below' else 'higher'}")
    notes = [now_txt + gap + "."]
    if m and m.currency == "TRY" and w.rate:
        notes.append(T(f"{m.amount:,.0f} ₺ yazdın; alarm dolar üzerinden kurulur (1 $ = {w.rate:.2f} ₺), kur değişince TL karşılığı da değişir.", f"You wrote {m.amount:,.0f} ₺; the alert is kept in dollars ($1 = {w.rate:.2f} ₺), so its lira value moves with the rate."))
    if met and not fresh:
        notes.append(T("**Bilinen fiyat zaten bu hedefte**, ama eski olduğu için alarm fiyat yenilenince denetlenir.", "**The last known price already meets this target**, but it's old, so the alert waits for a fresh price."))
    elif met:
        notes.append(T("**Fiyat zaten bu hedefte**, alarm kurulur kurulmaz çalar. Beklemek istiyorsan başka bir fiyat yaz.", "**The price already meets this target**, so it would go off right away. Give another price if you want to wait."))
    if v.phases:
        notes.append(T("Alarm fazların ortalama fiyatına bakar, tek bir faza değil.", "The alert watches the average across phases, not a single phase."))
    if sub.wrong_gun or sub.others and not d.weapons:
        notes.append(w.notes(replace(sub, wear=sub.wear or v.wear), v))
    if confirm:
        notes.append(T("Alarmı ben kuramam: aşağıdaki **Alarmı kur** düğmesine basman gerekiyor.", "I can't create it myself: please press **Create alert** below."))
    action = {"type": "create_alert", "item_id": v.row.get("tracked_id") or None, "market_hash_name": v.name, "item_name": v.name, "condition": cond,
              "target_price": target, "current_price": round(now, 2) if now else None, "price_source": source, "already_met": met}
    return _out(w, [lead, " ".join(x for x in notes if x)], ["alert_ready"], pct_chips if met or not relative else [T("Alarmlarım neler?", "Show my alerts"), T("Riskli mi?", "Is it risky?"), T("30 günlük tahmini ne?", "What's the 30-day forecast?")], v, action)
