"""CS2 AI kural motoru (ücretsiz, API anahtarı gerektirmez).

Eski motor her soruya aynı kalıp metni basıyordu. Bu motor:
  - Skin verisinden onlarca "bilgi" (fact) üretir: fiyat hikâyesi, yıllık
    aralıktaki yeri, zirveye uzaklık, aşınma fiyat farkları, float aralığı,
    StatTrak primi, Steam-Skinport farkı, arz/talep, benzer skinler,
    koleksiyon, olaylar, tahmin ve geri test ayrıntıları...
  - Sorunun niyetini (tahmin, risk, aşınma, kâr hesabı...) bulur ve yalnızca
    o niyete uyan bilgileri seçer.
  - Sohbette daha önce söylenen bilgileri (seen) hatırlar; aynı soru tekrar
    gelirse önce henüz söylenmemiş bilgileri verir.
  - Her bilgi için birden fazla cümle kalıbı vardır; giriş/kapanış cümleleri
    ve öneriler de değişir, böylece cevaplar birbirinin kopyası olmaz.
Diller: Türkçe ve İngilizce.
"""

import math
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from .i18n import tx
from . import nlu

STEAM_FEE = 1.15


# --------------------------------------------------
# YARDIMCILAR
# --------------------------------------------------

fold = nlu.fold   # küçük harf + Türkçe karakter sadeleştirme (ş->s, ı->i...)


def cnt(v):
    """Adet: 1234 -> 1,234 (Türkçe metinde tr_numbers 1.234 yapar). Bilinmiyorsa "?"."""
    return f"{v:,}" if isinstance(v, (int, float)) else "?"


_NUMBER_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?(?!\d|[.,]\d)")


def tr_numbers(text):
    """Türkçe metindeki sayıları Türkçe yazar: 1,458 -> 1.458, $1,234.50 -> $1.234,50, %6.4 -> %6,4.

    Motorun bütün cevapları tek yerden (assistant.rule_answer) buradan geçer. İki kez
    uygulanması sonucu değiştirmez; 22.12.2026 gibi tarihlere dokunmaz."""
    return _NUMBER_RE.sub(lambda m: m[1].replace(",", ".") + (m[2] or "").replace(".", ","), text) if text else text


def usd(v):
    if v is None:
        return "--"
    sign = "-" if v < 0 else ""
    if abs(v) >= 1000:
        return f"{sign}${abs(v):,.0f}"
    return f"{sign}${abs(v):,.2f}"


def pc(v, lang, signed=True, digits=1):
    """TR: +%9.9   EN: +9.9%"""
    if v is None:
        return "--"
    num = f"{abs(v):.{digits}f}"
    sign = ("+" if v > 0 else "-" if v < 0 else "") if signed else ("-" if v < 0 else "")
    return f"{sign}%{num}" if lang == "tr" else f"{sign}{num}%"


def short_name(name: str) -> str:
    """'AWP | Asiimov (Field-Tested)' -> 'Asiimov'"""
    if not name:
        return name
    part = name.split("|", 1)[1] if "|" in name else name
    return re.sub(r"\s*\(.*?\)\s*$", "", part).strip() or name


WEAR_SHORT = {"Factory New": "FN", "Minimal Wear": "MW", "Field-Tested": "FT",
              "Well-Worn": "WW", "Battle-Scarred": "BS"}


def ws(wear):
    return WEAR_SHORT.get(wear or "", wear or "")


def month_name(iso, lang):
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    tr = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
          "Eylül", "Ekim", "Kasım", "Aralık"]
    en = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{(tr if lang == 'tr' else en)[d.month - 1]} {d.year}"


def dshort(iso, lang):
    """'2026-12-05' -> TR '5 Ara', EN 'Dec 5'. (05.12 yazımı fiyatla karışıyordu.)"""
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    en = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    tr = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
    return f"{d.day} {tr[d.month - 1]}" if lang == "tr" else f"{en[d.month - 1]} {d.day}"


@dataclass
class Fact:
    key: str
    tags: set
    prio: float
    text: str
    bullet: bool = False      # metin zaten madde listesi içeriyorsa True
    order: int = 0


@dataclass
class Builder:
    lang: str
    rng: random.Random
    facts: list = field(default_factory=list)

    def say(self, options):
        """options: [(tr, en), ...] -> rastgele birinin seçili dildeki hali."""
        tr, en = self.rng.choice(options)
        return en if self.lang == "en" else tr

    def add(self, key, tags, prio, options, bullet=False, first=False):
        """first=True: sorunun doğrudan cevabı; metinde öteki bilgilerden önce yazılır."""
        if not options:
            return
        text = self.say(options) if isinstance(options, list) else options
        if text:
            order = len(self.facts) - (1000 if first else 0)
            self.facts.append(Fact(key, set(tags), prio, text, bullet, order))


# --------------------------------------------------
# NİYET (soru ne istiyor?)
# --------------------------------------------------

INTENT_PATTERNS = {
    "greet": r"^\s*(selamlar|selam|merhabalar|merhaba|mrb|sa|slm|selamun|hey|hi|hello|naber|nbr|napiyon|napiyorsun|"
             r"nasilsin|iyi aksamlar|iyi gunler|iyi geceler|gunaydin)\b",
    "thanks": r"\b(tesekkur\w*|tsk\w*|sagol\w*|sag ol|eyvallah|eyv|eyw|thanks|thank you|thx|ty)\b",
    "help": r"(ne yapabilirsin|neler yapabilirsin|neler sorabilirim|ne sorabilirim|yardim|help|what can you|nasil kullan|"
            r"neler biliyorsun|ne biliyorsun|sen kimsin|kimsin sen|what are you|who are you|ne ise yarar)",
    "price": r"(kac para|kaca|kac dolar|kac papel|kac lira|kac tl|kac usd|kac paralik|ne eder|\bederi\b|"
             r"fiyat|ne kadar|price|how much|cost|deger|worth|kac \$|\bkac\s*\??\s*$|piyasasi ne|kactan)",
    "forecast": r"(tahmin|forecast|gelecek|ileride|olacak|ne olur|yukselir|yukselecek|duser|dusecek|artar|artacak|azalir|"
                r"hedef|predict|future|will it|go up|go down|target|outlook|beklenti|projeksiyon|model|"
                r"patlar|patlayacak|ucar mi|ucacak|ucus|firlar|firlayacak|coker|cokecek|cakilir|cakilacak|dibe vur|"
                r"zam gel|iner mi|inecek|cikar mi|cikacak|yukari|asagi|artis|dusus|ralli|rally|\bmoon\b|crash|"
                r"gider mi|nereye gider|ne yapar|ne yapacak|\byonu\b)",
    "reliability": r"(guven(?!li\b)|dogru mu|dogruluk|isabet|hata|backtest|geri test|\bmae\b|mape|tutar mi|reliab|"
                   r"ne kadar dogru|dogru cik|tutuyor mu|tuttu mu|yanil|sapma|"
                   r"accura|trust|error|confiden)",
    "signal": r"(\b(al|alayim|alinir|almali|alsam|alir miyim|sat|satayim|satmali|satsam|tut|tutayim|buy|sell|hold)\b|"
              r"ucuz|pahali|sinyal|yatirim|mantikli|firsat|cheap|expensive|signal|invest|deal|undervalued|"
              r"overvalued|degerli mi|kazandirir|should i|almak|alinmaz|almaya deger|kelepir|kazik|sisik|sisirilmis|"
              r"kacirma|bozdur|elden cikar|nakite cevir|satmak|elimdekini|iyi mi|kotu mu|deger mi|mal mi|cop mu|"
              r"alim firsati|good buy|worth it|worth buying|alim yeri|almaya uygun)",
    "risk": r"(risk|volatil|oynak|dalgalan|drawdown|kayip|tehlike|danger|swing|guvenli|safe|batar|batirir|"
            r"zarar ettir|scam|sallanti)",
    "wear": r"(wear|asinma|factory|minimal|field|battle|well.worn|\b(fn|mw|ft|ww|bs)\b|condition|kondisyon|float)",
    "stattrak": r"(stattrak|\bst\b|souvenir|hatira)",
    "info": r"(kasa|koleksiyon|collection|\bcase\b|nadir|rarity|nereden cik|hangi kasa|float|cikis|covert|"
            r"classified|restricted|bilgi|\binfo\b|kimlik)",
    "events": r"(neden|niye|nicin|olay|major|guncelleme|turnuva|sebep|why|event|update|tournament|reason|cause|haber)",
    "liquidity": r"(likidite|hacim|satis adedi|kac tane satil|volume|liquid|how many sold|satilir mi|satmak kolay|"
                 r"ilan|arz|supply|listing|elde kalir|elimde kalir|kolay satilir|cabuk satilir|alici var|alicisi|"
                 r"satmasi zor|kac tane|kac adet|hacmi)",
    "history": r"(zirve|rekor|en yuksek|en dusuk|\bdip\b|dibi|tum zaman|all.time|\bath\b|gecen yil|last year|"
               r"tarihi|history|gecmis|eskiden|ilk cikt)",
    "profit": r"(aldim|almistim|bought|paid|maliyet|\bkar\b|kari|zarar|profit|loss|kazan|envanter|inventory|elimde)",
    "fee": r"(komisyon|kesinti|\bfee\b|nereden al|nereden sat|where to buy|platform|skinport|steam mi)",
    "similar": r"(benzer|alternatif|yerine|similar|alternative|instead|ona benzeyen)",
    "timing": r"(ne zaman|when|zamanlama|beklemeli|bekleyeyim|bekle|wait|simdi mi|simdi al|simdi sat|now or|"
              r"erken mi|gec mi|zamani mi|zamani geldi|dogru zaman|right time|vakit)",
    "more": r"(baska|daha fazla|detay|devam|ayrinti|\bmore\b|\belse\b|another|ek olarak|baska bir sey|anlat)",
    "gainers": r"(yukselen|kazandiran|gainer|en cok art|en cok cikan|rising|top gain|pump)",
    "losers": r"(dusen|kaybettiren|loser|en cok dus|falling|dump|cakilan)",
    "traded": r"(en cok satilan|populer|most traded|popular|hacimli|en likit|cok satan)",
    "recommend": r"(\bne (al|alay|alsam|almal|alabil|alin|onerir|tavsiye)|\bneler? al|hangi(si|sini|lerini|leri)? (skin\w* )?"
                 r"(al|alay|alsam|almal|alabil|alin)|\boner|tavsiye|recommend|suggest|what (should|can|could|to) i (buy|get)|"
                 r"what to buy|alinacak|almaya deger|alinmaya deger|iyi bir skin|guzel bir skin|pick for me)",
    "trending": r"(revac|revas|rebac|trend|gunun (skin|gozde|yildiz)|hype|gundem|cok konusulan|\bhot\b|"
                r"moda|furor|patlayan|patlama|ilgi goren|cok aranan|talep goren|kapis|in demand|buzz)",
    "daily": r"(gunluk|bugun|\bdun\b|dunku|dunden|son 24|24 saat|\b24 ?s\b|24h|24 hour|gun icinde|gunun ozeti|"
             r"gun sonu|bu sabah|bu aksam|bu gece|today|daily|yesterday|overnight|last 24|past 24|this morning|"
             r"tonight|day over day|intraday)",
    "deep": r"(detayli|kapsamli|ayrintili|derinlemesine|derin analiz|tam analiz|full analiz|her seyi|her sey|"
            r"hepsini anlat|komple|uzun uzun|incele|analiz et|analizini yap|rapor|detailed|in depth|in-depth|"
            r"comprehensive|full analysis|full report|everything|deep dive|thorough|break it down)",
    "invest": r"(en iyi yatirim|(guvenli|karli|saglam) (bir )?yatirim|safest|safe investment|yatirimlik|yatirim icin|yatirima|uzun vade|long.term|best investment|invest in|"
              r"good investment|deger kazan|para kazandir|kazandiracak|getiri|biriktir|hold for)",
    "cheapest": r"(en ucuz|cheapest|en uygun|ucuza|en dusuk fiyat|lowest price|budget friendly|ekonomik)",
    "priciest": r"(en pahali|most expensive|priciest|en degerli|most valuable|en yuksek fiyat|en luks)",
    "cases": r"(kasa\w* ac|ac\w* kasa|kasa acmak|kasa acil|kasa acsam|kasalar|kasalari|kasa al|kasa fiyat|kasa yatirim|"
             r"beklenen deger|expected value|case opening|open(ing)? cases|cases|which case to open|kasa mi|"
             r"hangi kasayi|en iyi kasa|kasa onerir|kasa tavsiye|kasa kazandirir)",
    "summary": r"(how(.?s| is| are) (the )?(cs2? )?(skin )?market|ozet|ozetle|durum|genel|summary|summarize|overview|nasil gidiyor|ne durumda|hakkinda|about|"
               r"ne dusun|what do you think|yorumla|yorumun|thoughts)",
}

# Tutarlar: "$50", "50 dolara", "1.5k usd" / "₺2000", "5 bin liraya", "500tl", "5000 try".
# Sayıdan önce harf gelmemeli ("mp9 dolar" 9 dolar değildir).
_NUM = r"(\d+(?:[.,]\d+)*)\s*(?:(k|bin)\b)?"
_USD = r"(?:\$|dolar|usd|dollars?|bucks)"
_TL = r"(?:₺|tl|(?:turk )?lira|try\b)"
BUDGET_RE = re.compile(rf"(?:\$\s*{_NUM}|(?<![\w.,]){_NUM}\s*{_USD})", re.I)
TL_BUDGET_RE = re.compile(rf"(?:₺\s*{_NUM}|(?<![\w.,]){_NUM}\s*{_TL})", re.I)
RANGE_RE = re.compile(
    rf"(?<![\w.,])[$₺]?\s*{_NUM}\s*(?:{_USD}|{_TL})?\s*(?:-|–|ile|to|and|ve)\s*[$₺]?\s*{_NUM}", re.I)
OTHER_CURRENCY_RE = re.compile(
    r"(?:[€£]\s*\d|\d\s*(?:k|bin)?\s*(?:€|£|euro?|eur\b|gbp|pounds?|sterlin|ruble|rub\b|yuan|cny|rmb))", re.I)
BOUGHT_WORD_RE = re.compile(r"\b(aldim|aldigim\w*|almistim|aldik|almistik|odedim|odedik|bought|paid)\b")
CERTAIN_RE = re.compile(
    r"(\bkesin(likle|mi|dir)?\b|\bgaranti\w*|\bguarante\w*|for sure|definitely|sure thing|\bcertain(ly)?\b|"
    r"100 ?%|% ?100|yuzde yuz|risksiz|risk.free|\byarin\b|tomorrow)")
# USD/TRY kuru veren fonksiyon (assistant ayarlar; ağa çıkmaz). TL bütçeyi dolara çevirmek için.
fx_rate_fn = None
BOUGHT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(?:\$|dolar|usd|dollars?)?\s*(?:'?(?:a|e|ya|ye|dan|den|tan|ten)\b)?\s*"
    r"(?:aldim|almistim|aldik|bought|paid|odedim)|"
    r"(?:bought|paid|aldim|almistim)\D{0,20}?\$?\s*(\d+(?:[.,]\d+)?)(?![\d.,])"
    r"(?!\s*(?:of|x|tane|adet|pieces|pcs|days?|weeks?|months?|years?|gun|hafta|ay|yil)\b)", re.I)
QUANTITY_RE = re.compile(r"(?<![\w.,])(\d{1,4})\s*(?:tane\w*|adet\w*|x|pcs|pieces|of (?:them|these|it))\b", re.I)
TL_RE = re.compile(r"(₺|(?<![a-z])(?:tl|lira)|\d\s*try\b)", re.I)

CATEGORY_WORDS = {
    "Knives": r"(bicak|knife|knives|karambit|kelebek|butterfly|bayonet|daggers)",
    "Gloves": r"(eldiven|glove|wraps|sargi)",
    "Rifles": r"(tufek|rifle)",
    "Pistols": r"(tabanca|pistol)",
    "SMGs": r"(smg|hafif makineli)",
}


FORCE_KEYWORDS = [
    (r"float", "wear_float"), (r"stattrak|\bst\b", "st_premium"), (r"souvenir|hatira", "sv_premium"),
    (r"kasa|\bcase\b|koleksiyon|collection", "identity"), (r"zirve|rekor|\bath\b|all.time", "ath"),
    (r"\brsi\b", "rsi"), (r"skinport|steam mi", "spread"), (r"ilan|listing", "sp_listing_gap"),
]


def forced_facts(message: str) -> set:
    text = nlu.prep(message)
    return {key for pattern, key in FORCE_KEYWORDS if re.search(pattern, text)}


_INTENT_RES = None


def _intent_res():
    global _INTENT_RES
    if _INTENT_RES is None:
        _INTENT_RES = [(name, re.compile(pattern)) for name, pattern in INTENT_PATTERNS.items()]
    return _INTENT_RES


def detect(message: str) -> set:
    text = nlu.prep(message)
    found = {name for name, rx in _intent_res() if rx.search(text)}
    if "how" in text and "reliable" in text:
        found.add("reliability")
    return found


def parse_number(text):
    text = str(text or "").strip()
    # İki ayırıcı birden: sondaki ondalıktır ("1.234,56" ve "1,234.56" -> 1234.56)
    if "." in text and "," in text:
        dec = max(text.rfind("."), text.rfind(","))
        text = re.sub(r"[.,]", "", text[:dec]) + "." + text[dec + 1:]
        if text.count(".") != 1:
            return None
    # Türkçe binlik ayırıcı: "1.500" / "12.000" -> 1500 / 12000
    if re.fullmatch(r"\d{1,3}(?:[.]\d{3})+", text):
        text = text.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", text):
        text = text.replace(",", "")
    try:
        return float(text.replace(",", "."))
    except (TypeError, ValueError):
        return None


def _mult(word):
    return 1000.0 if word and word.lower() in ("k", "bin") else 1.0


def _money(rx, text):
    """Metindeki ilk tutar (rx: BUDGET_RE ya da TL_BUDGET_RE). Yoksa None."""
    m = rx.search(text)
    if not m:
        return None
    value = parse_number(m.group(1) or m.group(3))
    return value * _mult(m.group(2) or m.group(4)) if value is not None else None


def asks_certainty(message: str) -> bool:
    """"Kesin yükselir mi", "garanti mi", "yarın ne olur": söz verilemeyecek sorular."""
    return bool(CERTAIN_RE.search(fold(message or "")))


def parse_bought_price(message: str):
    """Yazılan alış tutarı (yazıldığı para biriminde)."""
    text = fold(message)
    if not BOUGHT_WORD_RE.search(text):
        return None
    for rx in (BUDGET_RE, TL_BUDGET_RE):
        value = _money(rx, text)
        if value:
            return value
    m = BOUGHT_RE.search(text)
    return parse_number(m.group(1) or m.group(2)) if m else None


def parse_quantity(message: str) -> int:
    m = QUANTITY_RE.search(fold(message))
    return max(1, int(m.group(1))) if m else 1


def parse_budget_low(message: str):
    """"100-200 dolar arası" -> alt sınır (dolar). Aralık yoksa None."""
    m = RANGE_RE.search(fold(message))
    top = parse_budget(message)
    if not m or not top:
        return None
    low, high = parse_number(m.group(1)), parse_number(m.group(3))
    if not low or not high:
        return None
    mult_high = _mult(m.group(4))
    low *= _mult(m.group(2)) if m.group(2) else (mult_high if low < high else 1.0)
    high *= mult_high
    return low / high * top if low < high else None


def parse_budget(message: str):
    text = fold(message)
    if BOUGHT_WORD_RE.search(text):
        return None   # "15 dolara aldım" bütçe değil, alış fiyatı
    usd_value = _money(BUDGET_RE, text)
    if usd_value is not None:
        rng = RANGE_RE.search(text)   # "$100-$200": üst sınır bütçedir
        if rng:
            high = parse_number(rng.group(3))
            high = high * _mult(rng.group(4)) if high else None
            if high and high > usd_value:
                return high
        return usd_value
    tl = parse_tl_budget(message)
    if tl:
        rate = fx_rate_fn() if fx_rate_fn else None
        if rate:
            return round(tl / rate, 2)
    return None


def parse_tl_budget(message: str):
    """"5 bin tl", "2000 lira", "1.500₺" -> TL tutarı. Kâr sorusu ("... tl'ye aldım") değilse."""
    text = fold(message)
    if BOUGHT_WORD_RE.search(text):
        return None
    return _money(TL_BUDGET_RE, text) or None


# --------------------------------------------------
# TEK SKİN BİLGİLERİ
# --------------------------------------------------

SIGNAL_SP = {
    "cheap": ("ucuz tarafta", "on the cheap side"),
    "expensive": ("pahalı tarafta", "on the expensive side"),
    "neutral": ("nötr", "neutral"),
    "unknown": ("belirsiz (yeterli satış yok)", "unclear (not enough sales)"),
}
LIQ_SP = {
    "high": ("yüksek", "high"), "medium": ("orta", "medium"),
    "low": ("düşük", "low"), "none": ("yok denecek kadar az", "almost none"),
}
REL = {"high": ("yüksek", "high"), "medium": ("orta", "medium"), "low": ("düşük", "low")}


def _L(lang, pair):
    return pair[1] if lang == "en" else pair[0]


def item_facts(ctx: dict, message: str, lang: str, rng: random.Random) -> list:
    b = Builder(lang, rng)
    T = lambda tr, en: en if lang == "en" else tr
    prof = ctx.get("profile") or {}
    sp = prof.get("skinport") or {}
    ind = ctx.get("indicators") or {}
    y = ctx.get("last_365d") or {}
    m30 = ctx.get("last_30d") or {}
    fc30 = ctx.get("forecast_30d") or {}
    fc7 = ctx.get("forecast_7d") or {}
    sig = ctx.get("signal") or {}
    name = ctx.get("display_name") or ctx.get("name") or "?"
    nick = short_name(name)
    price = ctx.get("last_price") or sp.get("price")
    has_series = ctx.get("last_price") is not None
    fold_msg = fold(message)
    if sig.get("score") is None:
        sig = {}   # "Yetersiz veri": puansız sinyali karar gibi gösterme, Skinport sinyaline bak

    # Neredeyse hiç satılmayan skinde günlük seri düz bir çizgi ya da tek bir sıçramadır.
    # Bundan çıkan tahmin ("%90 ihtimalle $3,709 – $3,709"), zirve ve ortalama yanıltır.
    band = fc30.get("band_90") or [None, None]
    flat_series = bool(has_series and fc30.get("success") and fc30.get("predicted_price") and band[0] and band[1]
                       and (band[1] - band[0]) / fc30["predicted_price"] < 0.01)
    if flat_series:
        ind, y, fc30, fc7 = {}, {}, {}, {}
        b.add("thin_series", {"forecast", "reliability", "history", "risk", "signal"}, 10, [
            ("Bu skin Steam'de o kadar az satılıyor ki günlük fiyat serisi model tahmini, zirve ya da ortalama hesaplamaya yetmiyor; "
             "o yüzden bunları vermiyorum. Skinport satışlarına bakmak daha sağlıklı.",
             "This skin sells so rarely on Steam that its daily series can't support a model forecast, a peak or an average, "
             "so I'm leaving those out. Skinport sales are the better guide."),
        ])
    if asks_certainty(message):
        b.add("no_guarantee", {"forecast", "signal", "invest", "profit", "risk"}, 15, [
            ("**Kesin bir şey söyleyemem:** hiçbir skinin fiyatı garanti değildir ve yarın ne olacağını kimse bilemez. "
             "Aşağıdakiler geçmiş verilerden çıkan olasılıklar, söz değil.",
             "**I can't promise anything:** no skin's price is guaranteed and nobody knows what happens tomorrow. "
             "What follows are odds from past data, not a promise."),
        ], first=True)

    # 1) Şu anki fiyat ---------------------------------------------
    stale = ctx.get("days_since_last_price") or 0
    if has_series:
        live = (ctx.get("live_steam") or {}).get("lowest_listing")
        if live and (ctx.get("live_steam") or {}).get("outdated"):
            seen_on = dshort((ctx.get("live_steam") or {}).get("fetched_at"), lang)
            live_tr = f" Son görülen en ucuz Steam ilanı {usd(live)} ({seen_on})."
            live_en = f" The last cheapest Steam listing I saw was {usd(live)} ({seen_on})."
        else:
            live_tr = f" Steam'deki en ucuz ilan şu an {usd(live)}." if live else ""
            live_en = f" The cheapest Steam listing right now is {usd(live)}." if live else ""
        # Skinport ilan bilgisini vermediyse adet ve ilan fiyatı boştur: "0 ilan" deme, hiç yazma
        n_tr = f", {cnt(sp['listings'])} ilan var" if sp.get("listings") else ""
        n_en = f" with {cnt(sp['listings'])} listings" if sp.get("listings") else ""
        sp_tr = (f" Skinport'ta son satışların medyanı {usd(sp['price'])}{n_tr}."
                 if sp.get("price") else "")
        sp_en = (f" On Skinport recent sales sit around {usd(sp['price'])}{n_en}."
                 if sp.get("price") else "")
        if (ctx.get("live_steam") or {}).get("skinport_estimate"):
            # Steam'e ulaşılamadı: güncel fiyat Skinport satışlarından tahmin; "Steam'de" denmez.
            b.add("price_now", {"price", "summary", "daily"}, 9, [
                (f"**{name}** şu an **{usd(price)}** civarında (Steam'e ulaşılamadığı için Skinport satışlarından hesaplandı).{sp_tr}",
                 f"**{name}** is around **{usd(price)}** right now (estimated from Skinport sales because Steam couldn't be reached).{sp_en}"),
            ])
        else:
            b.add("price_now", {"price", "summary", "daily"}, 9, [
                (f"**{name}** Steam'de günlük medyan **{usd(price)}** seviyesinde ({ctx.get('last_price_date')}).{live_tr}{sp_tr}",
                 f"**{name}** trades around **{usd(price)}** (Steam daily median, {ctx.get('last_price_date')}).{live_en}{sp_en}"),
                (f"Son günlük satış fiyatına göre **{name}** = **{usd(price)}**.{live_tr}{sp_tr}",
                 f"By the last daily sale price, **{name}** = **{usd(price)}**.{live_en}{sp_en}"),
            ])
        if stale > 7:
            b.add("stale", {"price", "summary", "signal"}, 9, [
                (f"⚠️ Dikkat: sitedeki son Steam fiyat kaydı {stale} gün önceye ait; Steam fiyatı o günden beri değişmiş olabilir.",
                 f"⚠️ Heads up: the site's last Steam price record is {stale} days old; the Steam price may have moved since."),
            ])
    elif sp.get("price"):
        ask, n = sp.get("min_price"), sp.get("listings")
        in_tr = ", ".join(([f"en ucuz ilan {usd(ask)}"] if ask else []) + ([f"{cnt(n)} ilan"] if n else []))
        in_en = ", ".join(([f"cheapest listing {usd(ask)}"] if ask else []) + ([f"{cnt(n)} listings"] if n else []))
        now_tr = (f"; şu an {cnt(n)} satıcı var, en ucuzu {usd(ask)}" if ask and n else
                  f"; en ucuz ilan {usd(ask)}" if ask else f"; şu an {cnt(n)} ilan var" if n else "")
        now_en = (f"; {cnt(n)} sellers right now, cheapest at {usd(ask)}" if ask and n else
                  f"; cheapest listing {usd(ask)}" if ask else f"; {cnt(n)} listings right now" if n else "")
        b.add("price_now", {"price", "summary", "daily"}, 9, [
            (f"**{name}** Skinport'ta **{usd(sp['price'])}** civarında el değiştiriyor"
             + (f" ({in_tr})." if in_tr else "."),
             f"**{name}** changes hands around **{usd(sp['price'])}** on Skinport"
             + (f" ({in_en})." if in_en else ".")),
            (f"Güncel piyasa: **{name}** için son satışların ortası **{usd(sp['price'])}**{now_tr}.",
             f"Current market: recent sales of **{name}** center on **{usd(sp['price'])}**{now_en}."),
        ])
    elif sp.get("min_price") or sp.get("suggested_price"):
        b.add("price_now", {"price", "summary", "daily"}, 9, [
            (f"**{name}** son 90 günde Skinport'ta neredeyse hiç satılmamış; yalnızca ilan fiyatı var "
             f"({usd(sp.get('min_price') or sp.get('suggested_price'))}). Bu kadar az satışta fiyat güvenilir değil.",
             f"**{name}** has barely sold on Skinport in 90 days; there's only a listing price "
             f"({usd(sp.get('min_price') or sp.get('suggested_price'))}). With so few sales the price isn't reliable."),
        ])

    # 1b) Günlük hareket (bugün / dün / son 24 saat) -------------------
    dly = ctx.get("daily") or {}
    own = [r for r in ctx.get("own_daily") or [] if r.get("price")]
    vol_d = ind.get("daily_volatility_percent")

    def week_line(points, src_tr, src_en):
        if len(points) < 3:
            return
        pts = points[-8:]
        chain = " · ".join(f"{dshort(p['date'], lang)} {usd(p['price'])}" for p in pts)
        diffs = [b2["price"] - a2["price"] for a2, b2 in zip(pts, pts[1:])]
        up_n, dn_n = sum(1 for d in diffs if d > 0), sum(1 for d in diffs if d < 0)
        first, last = pts[0]["price"], pts[-1]["price"]
        tot = (last / first - 1) * 100 if first else None
        b.add("d_week", {"daily", "history"}, 9, [
            (f"Son kayıtlar ({src_tr}): {chain}. {len(diffs)} değişimin {up_n} tanesi artış, {dn_n} tanesi düşüş; toplamda {pc(tot, lang)}.",
             f"Recent records ({src_en}): {chain}. Up {up_n} of {len(diffs)} times, down {dn_n}; {pc(tot, lang)} in total."),
        ])

    def day_gap(d0, d1):
        try:
            return (date.fromisoformat(str(d1)[:10]) - date.fromisoformat(str(d0)[:10])).days
        except ValueError:
            return 1

    def move_vs_vol(ch, gap=1):
        # Kayıtlar arasında gün atlanmışsa bu bir günlük hareket değildir
        if ch is None or not vol_d or gap > 1:
            return
        ratio = abs(ch) / vol_d if vol_d else 0
        if ratio >= 2:
            b.add("d_unusual", {"daily", "risk"}, 9, [
                (f"Bu günlük hareket ({pc(ch, lang)}) olağan dışı: skin normalde günde ±{pc(vol_d, lang, signed=False)} oynuyor, yani normalin ~{ratio:.1f} katı. Böyle sert günlerden sonra kısmi geri dönüş sık görülür.",
                 f"This daily move ({pc(ch, lang)}) is unusual: the skin normally moves ±{pc(vol_d, lang, signed=False)} a day, so this is ~{ratio:.1f}x normal. Partial pullbacks after days like this are common."),
            ])
        elif ratio <= 0.5:
            b.add("d_unusual", {"daily"}, 6, [
                (f"Sakin bir gün: değişim ({pc(ch, lang)}) skinin olağan günlük oynaklığının (±{pc(vol_d, lang, signed=False)}) çok altında.",
                 f"A quiet day: the change ({pc(ch, lang)}) is well inside the skin's usual daily swing (±{pc(vol_d, lang, signed=False)})."),
            ])
        else:
            b.add("d_unusual", {"daily"}, 6, [
                (f"Bu hareket ({pc(ch, lang)}) skinin normal günlük oynaklığı (±{pc(vol_d, lang, signed=False)}) içinde; alarm gerektiren bir şey yok.",
                 f"This move ({pc(ch, lang)}) is within the skin's normal daily swing (±{pc(vol_d, lang, signed=False)}); nothing alarming."),
            ])

    if dly.get("change_1d_percent") is not None:
        ch1 = dly["change_1d_percent"]
        vtr = vin = ""
        if dly.get("volume_last_day") is not None:
            prev_v = dly.get("volume_prev_day")
            vtr = f" O gün Steam'de {cnt(dly['volume_last_day'])} adet satıldı" + (f" (önceki gün {prev_v})." if prev_v is not None else ".")
            vin = f" {cnt(dly['volume_last_day'])} sold on Steam that day" + (f" (previous day {prev_v})." if prev_v is not None else ".")
        word_tr = "yükseldi" if ch1 > 0.3 else "düştü" if ch1 < -0.3 else "neredeyse hiç değişmedi"
        word_en = "rose" if ch1 > 0.3 else "fell" if ch1 < -0.3 else "barely moved"
        gap = day_gap(dly["prev_date"], dly["date"])
        lead_tr = f"Günlük bazda {nick}" if gap <= 1 else f"Son iki fiyat kaydı arasında ({gap} gün) {nick}"
        lead_en = f"Day over day {nick}" if gap <= 1 else f"Between the last two price records ({gap} days apart) {nick}"
        if gap <= 1 or abs(ch1) <= 40:   # uzun boşlukta aşırı sıçrama: kaynak değişmiş, hareket sayma
            b.add("d_change", {"daily", "price"}, 10 if gap <= 1 else 5, [
            (f"{lead_tr} {word_tr}: {dshort(dly['prev_date'], lang)} {usd(dly['prev_price'])} → {dshort(dly['date'], lang)} **{usd(dly['price'])}** ({pc(ch1, lang)}).{vtr}",
             f"{lead_en} {word_en}: {dshort(dly['prev_date'], lang)} {usd(dly['prev_price'])} → {dshort(dly['date'], lang)} **{usd(dly['price'])}** ({pc(ch1, lang)}).{vin}"),
        ])
        if not flat_series:
            week_line(dly.get("last_7_days") or [], "Steam günlük medyan", "Steam daily median")
        move_vs_vol(ch1, gap)
    elif len(own) >= 2:
        p0, p1 = own[-2], own[-1]
        ch1 = (p1["price"] / p0["price"] - 1) * 100 if p0["price"] else None
        thin = ch1 is not None and abs(ch1) >= 8 and (p1.get("volume") or 0) < 5
        note_tr = (f" Bu sıçrama o gün yalnızca {p1.get('volume') or 0} satışla oluştu; gerçek bir fiyat değişimi saymamak lazım."
                   if thin else "")
        note_en = (f" That jump came from only {p1.get('volume') or 0} sales that day, so don't read it as a real price change."
                   if thin else "")
        b.add("d_change", {"daily", "price"}, 4 if thin else 10, [
            (f"Sitenin kendi günlük kayıtlarına göre (Skinport): {dshort(p0['date'], lang)} {usd(p0['price'])} → {dshort(p1['date'], lang)} **{usd(p1['price'])}** ({pc(ch1, lang)}).{note_tr}",
             f"By the site's own daily records (Skinport): {dshort(p0['date'], lang)} {usd(p0['price'])} → {dshort(p1['date'], lang)} **{usd(p1['price'])}** ({pc(ch1, lang)}).{note_en}"),
        ])
        week_line(own, "Skinport günlük kayıt", "Skinport daily record")
        move_vs_vol(ch1, day_gap(p0["date"], p1["date"]))

    if sp:
        v24, v7 = sp.get("volume_24h") or 0, sp.get("volume_7d") or 0
        avg_day = v7 / 7 if v7 else 0
        ch24 = sp.get("change_24h")
        if v24:
            pace_tr = pace_en = ""
            if avg_day >= 0.5:
                r = v24 / avg_day
                if r >= 1.5:
                    pace_tr, pace_en = f" Bu, haftalık günlük ortalamanın (~{avg_day:.1f}) {r:.1f} katı: bugün ilgi yüksek.", f" That's {r:.1f}x the weekly daily average (~{avg_day:.1f}): interest is high today."
                elif r <= 0.6:
                    pace_tr, pace_en = f" Haftalık günlük ortalamanın (~{avg_day:.1f}) altında: bugün sakin.", f" Below the weekly daily average (~{avg_day:.1f}): a quiet day."
                else:
                    pace_tr, pace_en = f" Haftalık günlük ortalamaya (~{avg_day:.1f}) yakın.", f" Close to the weekly daily average (~{avg_day:.1f})."
            ch_tr = f" Son 24 saatin ortalama satış fiyatı önceki günlere göre {pc(ch24, lang)}." if ch24 is not None else ""
            ch_en = f" The last 24h average sale price is {pc(ch24, lang)} versus the previous days." if ch24 is not None else ""
            b.add("d_sp24", {"daily", "liquidity"}, 10 if ch24 is not None else 8, [
                (f"Skinport'ta son 24 saatte **{v24} satış** oldu.{pace_tr}{ch_tr}",
                 f"**{v24} sales** on Skinport in the last 24 hours.{pace_en}{ch_en}"),
            ])
        elif v7 or sp.get("volume_30d"):
            b.add("d_sp24", {"daily", "liquidity"}, 8, [
                (f"Skinport'ta son 24 saatte satış yok (7 günde {v7}, 30 günde {cnt(sp.get('volume_30d') or 0)} satış). Bu kadar az işlemde günlük fiyat değişimi pek anlam taşımaz.",
                 f"No Skinport sales in the last 24 hours ({v7} in 7 days, {cnt(sp.get('volume_30d') or 0)} in 30). With so few trades a daily price change means little."),
            ])
    live = ctx.get("live_steam") or {}
    if (live.get("volume_24h") or live.get("median_sale_24h")) and not live.get("outdated"):
        b.add("d_steam24", {"daily", "liquidity", "price"}, 8, [
            (f"Steam'in kendi 24 saatlik özeti: {cnt(live.get('volume_24h') or '?')} satış, medyan {usd(live.get('median_sale_24h'))}, en ucuz ilan {usd(live.get('lowest_listing'))}.",
             f"Steam's own 24h summary: {cnt(live.get('volume_24h') or '?')} sales, median {usd(live.get('median_sale_24h'))}, cheapest listing {usd(live.get('lowest_listing'))}."),
        ])

    # 2) Fiyat hikâyesi (momentum) ----------------------------------
    c7 = ind.get("change_7d_percent") if has_series else None
    c30 = ind.get("change_30d_percent") if has_series else None
    # Kendi serisinde veri boşluğu varsa (değişim None) Skinport'un değişimi kullanılır.
    if c7 is None:
        c7 = sp.get("change_7d")
    if c30 is None:
        c30 = sp.get("change_30d")
    c365 = ind.get("change_365d_percent")
    if c7 is not None or c30 is not None:
        c7v, c30v = c7 or 0, c30 or 0
        a, m = pc(c7, lang), pc(c30, lang)
        if c7v >= 3 and c30v <= -5:
            opts = [(f"Son 7 günde {a} toparlandı ama 30 günlük tabloda hâlâ {m}; bu, düşüş sonrası bir tepki yükselişine benziyor.",
                     f"It bounced {a} over 7 days but is still {m} on the month; that looks like a relief rally after a drop."),
                    (f"Kısa vadede yön yukarı döndü ({a} / 7 gün), fakat ay bazında kayıp sürüyor ({m}).",
                     f"Short term it turned up ({a} / 7d), but the monthly loss is still there ({m}).")]
        elif c7v <= -3 and c30v >= 5:
            opts = [(f"30 günde {m} yükseldikten sonra son haftada {a} geri verdi; kâr satışı gibi duruyor.",
                     f"After rising {m} in 30 days it gave back {a} this week; looks like profit-taking."),
                    (f"Aylık yükseliş ({m}) son haftada soğudu ({a}).",
                     f"The monthly rally ({m}) cooled off this week ({a}).")]
        elif c7v >= 3 and c30v >= 3:
            opts = [(f"Hem haftalık ({a}) hem aylık ({m}) yükselişte; ivme şu an yukarı.",
                     f"Up both weekly ({a}) and monthly ({m}); momentum is currently upward."),
                    (f"Alıcılar ağır basıyor: 7 günde {a}, 30 günde {m}.",
                     f"Buyers are in control: {a} in 7 days, {m} in 30 days.")]
        elif c7v <= -3 and c30v <= -3:
            opts = [(f"Düşüş sürüyor: 7 günde {a}, 30 günde {m}.",
                     f"The slide continues: {a} in 7 days, {m} in 30 days."),
                    (f"Satıcılar baskın; haftalık {a}, aylık {m}.",
                     f"Sellers dominate; {a} weekly, {m} monthly.")]
        elif c7v >= 3:
            opts = [(f"Son 7 günde {a} yükseldi; 30 günlük değişim {m}.",
                     f"It rose {a} over the last 7 days; the 30-day change is {m}.")]
        elif c7v <= -3:
            opts = [(f"Son 7 günde {a} geriledi; 30 günlük değişim {m}.",
                     f"It fell {a} over the last 7 days; the 30-day change is {m}.")]
        elif c7 is None:
            opts = [(f"Son 7 günde satış verisi yok; 30 günlük değişim {m}.",
                     f"No sales data for the last 7 days; the 30-day change is {m}.")]
        else:
            opts = [(f"Son hafta nispeten sakin ({a}); 30 günlük değişim {m}.",
                     f"The last week was fairly calm ({a}); the 30-day change is {m}."),
                    (f"Fiyat kısa vadede yatay seyrediyor (7 gün {a}, 30 gün {m}).",
                     f"Price is moving sideways short term (7d {a}, 30d {m}).")]
        if c365 is not None:
            yr = pc(c365, lang)
            opts = [(t + f" Bir yıl öncesine göre {yr}.", e + f" Versus a year ago: {yr}.") for t, e in opts]
        prio = 5 + min(4, abs(c7v) / 4 + abs(c30v) / 8)
        b.add("momentum", {"price", "trend", "summary", "history", "events"}, prio, opts)

        # "Neden düştü/çıktı?": hareket piyasa geneliyle mi aynı, skine mi özgü?
        mkt = ctx.get("_market_median_7d")
        if c7 is not None and mkt is not None and "events" in detect(message):
            # Piyasa medyanı Skinport'tan gelir: skinin değişimi de aynı kaynaktan alınır
            c7v = sp["change_7d"] if sp.get("change_7d") is not None else c7v
            a = pc(c7v, lang)
            diff = c7v - mkt
            asked_drop = re.search(r"(\bdus|\bcak|ucuzla|\bdrop|\bfall|\bfell|\bdown\b|crash)", fold_msg)
            asked_rise = re.search(r"(\byuksel|\bart|\bcikt|pahalan|\bzam|\brise|\brose|\bgo(ne)? up|\bup\b)", fold_msg)
            if abs(c7v) < 1.5:
                why_tr = f"Aslında bu hafta belirgin bir hareket yok ({a}); piyasa geneli {pc(mkt, lang)}."
                why_en = f"There's no real move this week ({a}); the overall market is {pc(mkt, lang)}."
            elif c7v * mkt > 0 and abs(diff) <= max(2.0, abs(c7v) * 0.4):
                why_tr = (f"Bu haftaki {a} hareketin büyük kısmı **piyasa genelinden** geliyor: tüm likit skinlerin medyanı "
                          f"{pc(mkt, lang)}. Yani skine özgü bir haber yerine genel alım/satım havası etkili görünüyor.")
                why_en = (f"Most of this week's {a} move is **market-wide**: the median liquid skin did {pc(mkt, lang)}. "
                          f"So the general mood, not skin-specific news, looks like the driver.")
            else:
                if c7v > 0:
                    side_tr, side_en = (("piyasa düşerken yükseldi", "rose while the market fell") if mkt < 0 else
                                        ("piyasadan daha çok yükseldi", "rose more than the market") if diff > 0 else
                                        ("piyasadan daha az yükseldi", "rose less than the market"))
                else:
                    side_tr, side_en = (("piyasa yükselirken düştü", "fell while the market rose") if mkt > 0 else
                                        ("piyasadan daha sert düştü", "fell harder than the market") if diff < 0 else
                                        ("piyasadan daha az düştü", "fell less than the market"))
                why_tr = (f"Bu skin bu hafta {side_tr} ({a}, piyasa medyanı {pc(mkt, lang)}); fark skine özgü. "
                          f"Olası sebepler: arzın artması (ilan sayısı), ilgi kayması, yakındaki olaylar ya da az satışla oluşan sert fiyatlar.")
                why_en = (f"This skin {side_en} this week ({a} vs a market median of {pc(mkt, lang)}); the gap is skin-specific. "
                          f"Likely causes: more supply (listings), shifting interest, nearby events, or thin sales moving the price.")
            if asked_drop and c7v >= 1.5:
                why_tr = f"Son 7 günde düşüş yok, tersine {a}. " + why_tr
                why_en = f"It hasn't dropped in the last 7 days; it's {a}. " + why_en
            elif asked_rise and c7v <= -1.5:
                why_tr = f"Son 7 günde yükseliş yok, tersine {a}. " + why_tr
                why_en = f"It hasn't risen in the last 7 days; it's {a}. " + why_en
            b.add("why_move", {"events"}, 10, [(why_tr, why_en)], first=True)

    # 3) Yıllık aralıktaki yeri --------------------------------------
    lo, hi = y.get("lowest_price"), y.get("highest_price")
    if has_series and lo and hi and hi > lo and price:
        pos = round((price - lo) / (hi - lo) * 100)
        if pos <= 15:
            opts = [(f"1 yıllık aralığın ({usd(lo)} – {usd(hi)}) en dibine yakın (aralığın %{pos} noktasında). Tarihsel olarak ucuz bölge.",
                     f"It's near the very bottom of its 1-year range ({usd(lo)} – {usd(hi)}): the {pos}th percentile. Historically a cheap zone."),
                    (f"Son bir yılın en düşük seviyelerinde dolaşıyor (yıl dibi {usd(lo)}, zirvesi {usd(hi)}).",
                     f"It's hovering near its lowest levels of the past year (low {usd(lo)}, high {usd(hi)}).")]
            prio = 8
        elif pos >= 85:
            opts = [(f"1 yıllık aralığın tepesine yakın (%{pos}); yıl zirvesi {usd(hi)}. Bu seviyeden alım daha riskli.",
                     f"Near the top of its 1-year range ({pos}%); the yearly high is {usd(hi)}. Buying up here is riskier.")]
            prio = 8
        else:
            opts = [(f"Yıllık aralıkta ortalarda (%{pos}): yıl dibi {usd(lo)}, zirvesi {usd(hi)}.",
                     f"Mid-range for the year ({pos}%): low {usd(lo)}, high {usd(hi)}.")]
            prio = 4
        b.add("range_pos", {"signal", "history", "price", "summary", "timing"}, prio, opts)

    # 4) Zirve / dip -------------------------------------------------
    ath, atl = ind.get("all_time_high"), ind.get("all_time_low")
    if has_series and ath and price:
        off = min(0.0, (price / ath - 1) * 100)
        if off > -0.5:
            opts = [(f"Şu an kayıtlardaki en yüksek seviyesinde ({usd(ath)}); en dip {usd(atl)} ({month_name(ind.get('all_time_low_date'), lang)}).",
                     f"It's at its highest recorded level right now ({usd(ath)}); the low was {usd(atl)} ({month_name(ind.get('all_time_low_date'), lang)}).")]
        else:
            opts = [(f"Tüm zamanların zirvesi {usd(ath)} ({month_name(ind.get('all_time_high_date'), lang)}); şu an zirvenin {pc(abs(off), lang, signed=False)} altında. "
                 f"En dip {usd(atl)} ({month_name(ind.get('all_time_low_date'), lang)}).",
                 f"All-time high: {usd(ath)} ({month_name(ind.get('all_time_high_date'), lang)}); it's now {pc(abs(off), lang, signed=False)} below it. "
                 f"All-time low: {usd(atl)} ({month_name(ind.get('all_time_low_date'), lang)})."),
                (f"Rekor fiyatı {month_name(ind.get('all_time_high_date'), lang)} ayında gördü: {usd(ath)}. Bugünkü fiyat bunun {pc(abs(off), lang, signed=False)} gerisinde.",
                 f"It set its record in {month_name(ind.get('all_time_high_date'), lang)}: {usd(ath)}. Today's price is {pc(abs(off), lang, signed=False)} below that.")]
        b.add("ath", {"history", "risk"}, 7 if off > -10 else 5, opts)

    # 5) 90 günlük ortalamaya uzaklık --------------------------------
    sma90 = ind.get("sma_90")
    if has_series and sma90 and price:
        dev = (price / sma90 - 1) * 100
        if abs(dev) >= 5:
            word = T("altında", "below") if dev < 0 else T("üstünde", "above")
            b.add("sma90", {"signal", "trend", "timing"}, 4 + min(4, abs(dev) / 5), [
                (f"90 günlük ortalama {usd(sma90)}; fiyat bunun {pc(abs(dev), lang, signed=False)} {word}.",
                 f"The 90-day average is {usd(sma90)}; price is {pc(abs(dev), lang, signed=False)} {word} it."),
                (f"Son 3 ayın ortalamasına ({usd(sma90)}) göre {pc(abs(dev), lang, signed=False)} {word} işlem görüyor.",
                 f"It's trading {pc(abs(dev), lang, signed=False)} {word} its 3-month average ({usd(sma90)})."),
            ])

    # 6) RSI ---------------------------------------------------------
    rsi = ind.get("rsi_14")
    if rsi is not None:
        if rsi < 30:
            opts = [(f"RSI {rsi}: aşırı satım bölgesinde. Satıcılar yorulmuş olabilir; bu bölgeden tepki gelmesi sık görülür.",
                     f"RSI {rsi}: oversold. Sellers may be exhausted; bounces from here are common.")]
            prio = 8
        elif rsi > 70:
            opts = [(f"RSI {rsi}: aşırı alım bölgesinde; kısa vadede soluklanma (geri çekilme) ihtimali artar.",
                     f"RSI {rsi}: overbought; a short-term pullback becomes more likely.")]
            prio = 8
        else:
            opts = [(f"RSI {rsi}: ne aşırı alım ne aşırı satım, dengeli.",
                     f"RSI {rsi}: neither overbought nor oversold, balanced.")]
            prio = 2
        b.add("rsi", {"signal", "timing"}, prio, opts)

    # 7) Sinyal kararı -----------------------------------------------
    if sig.get("label"):
        pros, cons = [], []
        for f in sig.get("factors") or []:
            pts = f.get("points") or 0
            if not pts:
                continue
            if f["name"].endswith("günlük tahmin"):
                note = T(f"model 30 günde {pc(fc30.get('predicted_change_percent'), lang)} bekliyor",
                         f"the model expects {pc(fc30.get('predicted_change_percent'), lang)} in 30 days")
            else:
                note = tx(f.get("note") or f["name"], lang)
            (pros if pts > 0 else cons).append(note)
        label = tx(sig["label"], lang)
        pro_txt = ", ".join(pros[:3]).lower() if pros else T("belirgin bir artı yok", "no clear positives")
        con_txt = ", ".join(cons[:3]).lower() if cons else T("belirgin bir eksi yok", "no clear negatives")
        b.add("signal_verdict", {"signal", "summary", "timing"}, 8, [
            (f"Sitenin sinyali: **{label}** (puan {sig.get('score')} / ±{sig.get('max_score')}). Lehine: {pro_txt}. Aleyhine: {con_txt}.",
             f"The site's signal: **{label}** (score {sig.get('score')} / ±{sig.get('max_score')}). For: {pro_txt}. Against: {con_txt}."),
            (f"Artılar ({pro_txt}) ile eksiler ({con_txt}) toplanınca sonuç **{label}** çıkıyor (puan {sig.get('score')}).",
             f"Adding the pluses ({pro_txt}) and minuses ({con_txt}) gives **{label}** (score {sig.get('score')})."),
        ])
        if sig.get("caution"):
            b.add("signal_caution", {"signal"}, 7, [(f"⚠️ {tx(sig['caution'], 'tr')}", f"⚠️ {tx(sig['caution'], 'en')}")])
    elif sp.get("signal"):
        s = sp["signal"]
        notes = []
        for f in s.get("factors") or []:
            v = f.get("value")
            if f["key"] == "vs30" and v is not None and abs(v) >= 3:
                notes.append(T(f"30 günlük medyanın {pc(abs(v), lang, signed=False)} {'altında' if v < 0 else 'üstünde'}",
                               f"{pc(abs(v), lang, signed=False)} {'below' if v < 0 else 'above'} the 30-day median"))
            if f["key"] == "vs90" and v is not None and abs(v) >= 3:
                notes.append(T(f"90 günlük medyanın {pc(abs(v), lang, signed=False)} {'altında' if v < 0 else 'üstünde'}",
                               f"{pc(abs(v), lang, signed=False)} {'below' if v < 0 else 'above'} the 90-day median"))
            if f["key"] == "forecast" and v is not None:
                notes.append(T(f"trend 30 günde {pc(v, lang)} gösteriyor", f"the trend points to {pc(v, lang)} in 30 days"))
        why = "; ".join(notes) or T("fiyat ortalamalara yakın", "price is close to its averages")
        b.add("signal_verdict", {"signal", "summary", "timing"}, 8, [
            (f"Skinport verisine göre sinyal **{_L(lang, SIGNAL_SP.get(s['key'], SIGNAL_SP['unknown']))}** (puan {s.get('score')}): {why}.",
             f"Based on Skinport data the signal is **{_L(lang, SIGNAL_SP.get(s['key'], SIGNAL_SP['unknown']))}** (score {s.get('score')}): {why}."),
        ])

    # Skinport: ilan fiyatı ile son satışlar, 30 günlük aralık
    if sp.get("price") and sp.get("min_price"):
        gap = (sp["min_price"] / sp["price"] - 1) * 100
        if gap <= -3:
            opts = [(f"Şu an Skinport'ta son satış medyanının {pc(abs(gap), lang, signed=False)} altında bir ilan var ({usd(sp['min_price'])}); alıcı için iyi bir giriş noktası olabilir.",
                     f"There's a Skinport listing {pc(abs(gap), lang, signed=False)} below the recent sales median right now ({usd(sp['min_price'])}); possibly a good entry for buyers.")]
            prio = 8
        elif gap >= 5:
            opts = [(f"En ucuz ilan ({usd(sp['min_price'])}) son satışların {pc(gap, lang, signed=False)} üstünde; satıcılar fiyatı yüksek tutuyor, acele etmeden teklif beklemek mantıklı olabilir.",
                     f"The cheapest listing ({usd(sp['min_price'])}) is {pc(gap, lang, signed=False)} above recent sales; sellers are holding out, so patience may pay.")]
            prio = 6
        else:
            opts = [(f"En ucuz ilan ({usd(sp['min_price'])}) son satışlarla aynı seviyede; fiyat şu an adil görünüyor.",
                     f"The cheapest listing ({usd(sp['min_price'])}) is in line with recent sales; pricing looks fair right now.")]
            prio = 4
        b.add("sp_listing_gap", {"signal", "timing", "price"}, prio, opts)
    rng30 = sp.get("range_30d") or [None, None]
    if sp.get("price") and rng30[0] and rng30[1] and rng30[1] > rng30[0] and not sp.get("outlier_high_30d"):
        pos30 = round((sp["price"] - rng30[0]) / (rng30[1] - rng30[0]) * 100)
        if pos30 > 102:
            opts = [(f"Son 30 günde Skinport'ta {usd(rng30[0])} ile {usd(rng30[1])} arasında satıldı; şu anki fiyat ({usd(sp['price'])}) bu aralığın **üstünde**.",
                     f"Over 30 days it sold between {usd(rng30[0])} and {usd(rng30[1])} on Skinport; today's price ({usd(sp['price'])}) is **above** that range.")]
        elif pos30 < -2:
            opts = [(f"Son 30 günde Skinport'ta {usd(rng30[0])} ile {usd(rng30[1])} arasında satıldı; şu anki fiyat ({usd(sp['price'])}) bu aralığın **altında**.",
                     f"Over 30 days it sold between {usd(rng30[0])} and {usd(rng30[1])} on Skinport; today's price ({usd(sp['price'])}) is **below** that range.")]
        else:
            opts = [(f"Son 30 günde Skinport'ta {usd(rng30[0])} ile {usd(rng30[1])} arasında satıldı; şu anki fiyat bu aralığın %{max(0, min(100, pos30))} noktasında.",
                     f"Over 30 days it sold between {usd(rng30[0])} and {usd(rng30[1])} on Skinport; today's price sits at {max(0, min(100, pos30))}% of that range.")]
        b.add("sp_range30", {"signal", "price", "risk"}, 6 if pos30 <= 20 or pos30 >= 80 else 3, opts)

    # 8-13) Tahmin ve geri test --------------------------------------
    if fc30.get("success"):
        lo90, hi90 = fc30.get("band_90") or [None, None]
        ch = fc30.get("predicted_change_percent")
        direction = T("yükseliş", "a rise") if (ch or 0) > 1 else T("düşüş", "a drop") if (ch or 0) < -1 else T("yatay seyir", "a flat path")
        b.add("fc30", {"forecast", "summary", "timing"}, 8, [
            (f"30 günlük tahmin ({fc30.get('target_date')}): **{usd(fc30.get('predicted_price'))}** ({pc(ch, lang)}), yani {direction}. "
             f"Modelin %90 aralığı {usd(lo90)} – {usd(hi90)}; bu bir olasılık hesabı, garanti değil.",
             f"30-day forecast ({fc30.get('target_date')}): **{usd(fc30.get('predicted_price'))}** ({pc(ch, lang)}), i.e. {direction}. "
             f"The model's 90% range is {usd(lo90)} – {usd(hi90)}; that's an estimate, not a guarantee."),
            (f"Model bir ay sonrası için {direction} öngörüyor: {usd(fc30.get('predicted_price'))} ({pc(ch, lang)}). "
             f"Kötü senaryo {usd(lo90)}, iyi senaryo {usd(hi90)}.",
             f"The model sees {direction} a month out: {usd(fc30.get('predicted_price'))} ({pc(ch, lang)}). "
             f"Bad case {usd(lo90)}, good case {usd(hi90)}."),
        ])
        fc_events = [e for e in fc30.get("events") or [] if abs(e.get("applied_percent") or 0) >= 0.05]
        if fc_events:
            ev_tr = ", ".join(f"{tx(e['title'], 'tr')} ({pc(e['applied_percent'], 'tr')})" for e in fc_events)
            ev_en = ", ".join(f"{e.get('title_en') or tx(e['title'], 'en')} ({pc(e['applied_percent'], 'en')})" for e in fc_events)
            b.add("fc_events", {"forecast", "events", "summary"}, 7, [
                (f"Tahmine takvimdeki olaylar da katıldı: {ev_tr}. Trend tek başına {pc(fc30.get('base_change_percent'), lang)} diyordu, "
                 f"olaylarla birlikte {pc(ch, lang)} oldu.",
                 f"Calendar events are included in the forecast: {ev_en}. The trend alone said {pc(fc30.get('base_change_percent'), lang)}; "
                 f"with events it becomes {pc(ch, lang)}."),
            ])
        if fc30.get("confidence_score") is not None:
            b.add("fc_conf", {"reliability"}, 6, [
                (f"Tahmin güven puanı: **{fc30['confidence_score']}/100** (veri uzunluğu, geri test, yön doğruluğu, oynaklık ve olay belirsizliğinden).",
                 f"Forecast confidence score: **{fc30['confidence_score']}/100** (from history length, backtest, direction accuracy, volatility and event uncertainty)."),
            ])
        bt = fc30.get("backtest") or {}
        models = bt.get("models") or {}
        best = models.get(bt.get("best_model")) or {}
        naive = next((v for k, v in models.items() if "naive" in (k or "").lower()), None)
        model = tx(fc30.get("model"), lang)
        if best:
            b.add("fc_why", {"forecast", "reliability"}, 6, [
                (f"Tahmin **{model}** ile yapılıyor: tek model yerine birkaçının ortalaması. Son {bt.get('test_points')} günlük denemede "
                 f"ortalama {usd(best.get('mae'))} ({pc(best.get('mape_percent'), lang, signed=False)}) saptı.",
                 f"The forecast uses the **{model}**: an average of several models instead of one. Tested over the last {bt.get('test_points')} days, "
                 f"it missed by {usd(best.get('mae'))} on average ({pc(best.get('mape_percent'), lang, signed=False)})."),
            ])
        if best and naive and naive.get("mae"):
            gain = (1 - best["mae"] / naive["mae"]) * 100
            if bt.get("beats_naive"):
                opts = [(f"Model, 'fiyat aynı kalır' varsayımından {pc(gain, lang, signed=False)} daha az hata yapıyor; tahminde gerçek bilgi var.",
                         f"The model errs {pc(gain, lang, signed=False)} less than assuming 'the price stays the same'; the forecast carries real information.")]
                prio = 7
            else:
                opts = [(f"⚠️ Model, 'fiyat aynı kalır' varsayımını geçemedi (fark {pc(gain, lang)}). Bu skinde tahmini zayıf kabul et.",
                         f"⚠️ The model couldn't beat 'the price stays the same' (difference {pc(gain, lang)}). Treat the forecast as weak for this skin.")]
                prio = 9
            b.add("bt_naive", {"reliability", "forecast"}, prio, opts)
        dacc = best.get("directional_accuracy_percent")
        if dacc is not None:
            out_of_10 = round(dacc / 10)
            b.add("bt_dir", {"reliability", "forecast"}, 6, [
                (f"Geçmiş testte yönü (yükseliş mi düşüş mü) 10 denemenin yaklaşık {out_of_10} tanesinde doğru bildi ({pc(dacc, lang, signed=False)}).",
                 f"In past tests it got the direction (up or down) right about {out_of_10} times out of 10 ({pc(dacc, lang, signed=False)})."),
            ])
        if bt.get("test_window") and bt["test_window"][0]:
            b.add("bt_window", {"reliability"}, 3, [
                (f"Geri test penceresi: {bt['test_window'][0]} – {bt['test_window'][1]}, {bt.get('test_points')} deneme (walk-forward).",
                 f"Backtest window: {bt['test_window'][0]} – {bt['test_window'][1]}, {bt.get('test_points')} trials (walk-forward)."),
            ])
        rel = fc30.get("reliability")
        if rel:
            width = ((hi90 or 0) - (lo90 or 0)) / (fc30.get("predicted_price") or 1) * 100 if lo90 and hi90 else None
            wtxt = (T(f" Aralık genişliği fiyatın {pc(width, lang, signed=False)} kadarı.", f" The range is {pc(width, lang, signed=False)} of the price wide.")
                    if width else "")
            b.add("fc_rel", {"reliability"}, 5, [
                (f"Tahmin güvenilirliği: **{_L(lang, REL.get(rel, (rel, rel)))}**.{wtxt}",
                 f"Forecast reliability: **{_L(lang, REL.get(rel, (rel, rel)))}**.{wtxt}"),
            ])
    elif fc30:
        b.add("fc30", {"forecast"}, 6, [
            (f"Steam geçmişinden 30 günlük model tahmini üretilemedi ({tx(fc30.get('message'), 'tr') or 'yeterli veri yok'}).",
             f"Couldn't build a 30-day model forecast from Steam history ({tx(fc30.get('message'), 'en') or 'not enough data'})."),
        ])
    if fc7.get("success"):
        ch7 = fc7.get("predicted_change_percent")
        b.add("fc7", {"forecast"}, 6, [
            (f"1 hafta sonrası için beklenti {usd(fc7.get('predicted_price'))} ({pc(ch7, lang)}).",
             f"One week out the expectation is {usd(fc7.get('predicted_price'))} ({pc(ch7, lang)})."),
            (f"Kısa vade (7 gün): {usd(fc7.get('predicted_price'))}, değişim {pc(ch7, lang)}.",
             f"Short term (7 days): {usd(fc7.get('predicted_price'))}, change {pc(ch7, lang)}."),
        ])
    spf = sp.get("forecast")
    if spf:
        d30 = spf["d30"]
        conf = _L(lang, REL.get(spf.get("confidence"), ("?", "?")))
        b.add("sp_fc", {"forecast"} | ({"summary", "reliability"} if not fc30.get("success") else set()),
              8 if not fc30.get("success") else 4, [
            (f"Skinport satış trendine göre 30 gün sonra ~{usd(d30['price'])} ({pc(d30['change'], lang)}); olası aralık {usd(d30['low'])} – {usd(d30['high'])}, güven {conf}.",
             f"From the Skinport sales trend: ~{usd(d30['price'])} in 30 days ({pc(d30['change'], lang)}); likely range {usd(d30['low'])} – {usd(d30['high'])}, confidence {conf}."),
            (f"Satış özetlerinden çıkan trend (yarı ağırlıklı) bir ay için {pc(d30['change'], lang)} gösteriyor → {usd(d30['price'])}.",
             f"The trend from sales summaries (half-weighted) points to {pc(d30['change'], lang)} over a month → {usd(d30['price'])}."),
        ])

    # 14-20) Risk, likidite, maliyet ---------------------------------
    vol = ind.get("daily_volatility_percent")
    if vol is not None and price:
        swing = price * vol / 100
        level = T("düşük", "low") if vol < 2 else T("orta", "moderate") if vol < 4 else T("yüksek", "high")
        b.add("vol", {"risk", "summary"}, 7 if vol >= 4 else 5, [
            (f"Günlük oynaklık {pc(vol, lang, signed=False)} ({level}): {usd(price)} değerindeki bir skin tek günde ±{usd(swing)} gidip gelebilir.",
             f"Daily volatility is {pc(vol, lang, signed=False)} ({level}): a {usd(price)} skin can swing ±{usd(swing)} in a single day."),
            (f"Bu skin günde ortalama {pc(vol, lang, signed=False)} oynuyor; kabaca günlük ±{usd(swing)} demek.",
             f"This skin moves about {pc(vol, lang, signed=False)} a day; roughly ±{usd(swing)} daily."),
        ])
    elif sp.get("volatility") is not None:
        b.add("vol", {"risk"}, 5, [
            (f"Skinport'taki 30 günlük fiyat aralığına göre aylık oynaklık yaklaşık {pc(sp['volatility'], lang, signed=False)}.",
             f"Based on the 30-day Skinport price range, monthly volatility is about {pc(sp['volatility'], lang, signed=False)}."),
        ])
    dd = ind.get("max_drawdown_percent")
    if dd is not None:
        b.add("dd", {"risk", "history"}, 5 if dd > -30 else 7, [
            (f"Son dönemdeki en sert düşüş {pc(dd, lang)}; zirveden alan biri bir ara bu kadar ekside kaldı.",
             f"The sharpest recent drawdown was {pc(dd, lang)}; someone who bought at the peak was that far down at one point."),
        ])
    if price:
        need = price * STEAM_FEE
        b.add("fee", {"risk", "profit", "fee", "signal", "timing"}, 5, [
            (f"Steam satışta ~%15 keser: {usd(price)} fiyatından alıp Steam'de başa baş satmak için fiyatın ~{usd(need)} olması gerekir.",
             f"Steam takes ~15% on sales: buying at {usd(price)} and breaking even on Steam needs the price at ~{usd(need)}."),
            (f"Unutma, Steam'de satarsan eline fiyatın ~%87'si geçer; {usd(price)} tutarındaki satıştan ~{usd(price / STEAM_FEE)} kalır.",
             f"Remember, selling on Steam leaves you ~87% of the price; a {usd(price)} sale nets ~{usd(price / STEAM_FEE)}."),
        ])
    per_day = ind.get("avg_daily_volume_30d")
    if per_day is not None or sp.get("volume_30d"):
        parts_tr, parts_en = [], []
        if per_day is not None:
            parts_tr.append(f"Steam'de günde ~{per_day} satış")
            parts_en.append(f"~{per_day} sales a day on Steam")
        if sp.get("volume_30d"):
            parts_tr.append(f"Skinport'ta 30 günde {cnt(sp['volume_30d'])} satış")
            parts_en.append(f"{cnt(sp['volume_30d'])} sales in 30 days on Skinport")
        supply = ""
        supply_en = ""
        if sp.get("supply_days") and sp.get("listings"):
            supply = f" Skinport'taki {cnt(sp['listings'])} ilan, mevcut satış hızıyla ~{sp['supply_days']:.0f} günde erir."
            supply_en = f" The {cnt(sp['listings'])} Skinport listings would clear in ~{sp['supply_days']:.0f} days at the current pace."
        liq = ind.get("liquidity")
        liq_word = tx(liq, lang) if liq else _L(lang, LIQ_SP.get(sp.get("liquidity"), ("?", "?")))
        b.add("liq", {"liquidity", "risk"}, 6, [
            (f"Likidite {str(liq_word).lower()}: " + ", ".join(parts_tr) + "." + supply,
             f"Liquidity is {str(liq_word).lower()}: " + ", ".join(parts_en) + "." + supply_en),
        ])
    vt = ind.get("volume_trend_percent")
    if vt is not None and abs(vt) >= 10:
        b.add("vol_trend", {"liquidity"}, 4, [
            (f"İşlem hacmi son haftada 30 günlük ortalamaya göre {pc(vt, lang)}; ilgi {'artıyor' if vt > 0 else 'azalıyor'}.",
             f"Trading volume this week is {pc(vt, lang)} vs the 30-day average; interest is {'rising' if vt > 0 else 'fading'}."),
        ])
    if sp.get("outlier_high_30d"):
        b.add("outlier", {"price", "risk", "wear"}, 5, [
            (f"30 günde {usd(sp['outlier_high_30d'])} seviyesine kadar çıkan satışlar da olmuş; medyanın çok üstündeki bu satışlar büyük ihtimalle düşük float, nadir desen ya da değerli çıkartmalı (sticker) ürünler. Normal fiyat sanma.",
             f"There were sales up to {usd(sp['outlier_high_30d'])} in 30 days; sales that far above the median are most likely low-float, rare-pattern or sticker-crafted items. Don't mistake them for the normal price."),
        ])
    spread = sp.get("steam_vs_skinport_percent")
    if spread is not None and abs(spread) >= 5:
        if spread > 0:
            opts = [(f"Steam fiyatı Skinport'tan {pc(spread, lang, signed=False)} yüksek ({usd(sp.get('steam_price'))} vs {usd(sp.get('price'))}). Fark normal: Steam bakiyesi nakde çevrilemez, bu yüzden Steam'de fiyatlar şişer.",
                     f"Steam's price is {pc(spread, lang, signed=False)} above Skinport ({usd(sp.get('steam_price'))} vs {usd(sp.get('price'))}). That's normal: Steam balance can't be cashed out, so Steam prices run higher."),
                    (f"Aynı skin Skinport'ta {pc(spread, lang, signed=False)} daha ucuz. Nakit ile alacaksan Skinport, Steam bakiyen varsa Steam mantıklı olabilir.",
                     f"The same skin is {pc(spread, lang, signed=False)} cheaper on Skinport. With cash Skinport makes sense; with Steam balance, Steam can.")]
        else:
            opts = [(f"İlginç: Skinport fiyatı Steam'den {pc(abs(spread), lang, signed=False)} yüksek; genelde tersi olur.",
                     f"Interesting: the Skinport price is {pc(abs(spread), lang, signed=False)} above Steam; it's usually the other way round.")]
        b.add("spread", {"price", "fee", "signal"}, 7 if abs(spread) >= 10 else 4, opts)

    # 21-26) Aşınma ---------------------------------------------------
    wears = [w for w in prof.get("wears") or [] if w.get("price")]
    cur_wear = prof.get("wear") or ctx.get("wear")
    asked_wear = None
    for code, full in (("fn", "Factory New"), ("mw", "Minimal Wear"), ("ft", "Field-Tested"),
                       ("ww", "Well-Worn"), ("bs", "Battle-Scarred")):
        if re.search(rf"\b{code}\b", fold_msg) or full.lower() in fold_msg:
            asked_wear = full
    if wears:
        lines = []
        for w in wears:
            mark = " ←" if w["wear"] == cur_wear else ""
            ch = f", 7g {pc(w['change_7d'], lang)}" if lang == "tr" and w.get("change_7d") is not None else \
                 (f", 7d {pc(w['change_7d'], lang)}" if w.get("change_7d") is not None else "")
            lines.append(f"- {ws(w['wear'])}: {usd(w['price'])}{ch}{mark}")
        b.add("wear_table", {"wear"}, 8, [
            (f"{nick} aşınmalara göre (Skinport):\n" + "\n".join(lines),
             f"{nick} by wear (Skinport):\n" + "\n".join(lines)),
        ], bullet=True)
        if len(wears) >= 2:
            steps = []
            for worse, better in zip(wears[1:], wears[:-1]):
                if worse["price"] and better["price"]:
                    steps.append((better["price"] / worse["price"], better, worse))
            if steps:
                cheap_step = min(steps, key=lambda s: s[0])
                dear_step = max(steps, key=lambda s: s[0])
                bits_tr, bits_en = [], []
                if cheap_step[0] < 1:
                    bits_tr.append(f"İlginç bir durum: {ws(cheap_step[1]['wear'])}, daha aşınmış {ws(cheap_step[2]['wear'])} sürümünden ucuz "
                                   f"({usd(cheap_step[1]['price'])} vs {usd(cheap_step[2]['price'])}). Genelde görünüş tercihi ya da arz azlığından olur.")
                    bits_en.append(f"Odd one: {ws(cheap_step[1]['wear'])} is cheaper than the more worn {ws(cheap_step[2]['wear'])} "
                                   f"({usd(cheap_step[1]['price'])} vs {usd(cheap_step[2]['price'])}). Usually a look preference or low supply.")
                elif cheap_step[0] < 1.25:
                    bits_tr.append(f"{ws(cheap_step[2]['wear'])} → {ws(cheap_step[1]['wear'])} geçişi sadece {pc((cheap_step[0] - 1) * 100, lang, signed=False)} pahalı; fiyat/performans en iyi basamak bu.")
                    bits_en.append(f"Going {ws(cheap_step[2]['wear'])} → {ws(cheap_step[1]['wear'])} costs only {pc((cheap_step[0] - 1) * 100, lang, signed=False)} more; that's the best value step.")
                if dear_step[0] >= 1.5 and dear_step is not cheap_step:
                    bits_tr.append(f"En pahalı sıçrama {ws(dear_step[2]['wear'])} → {ws(dear_step[1]['wear'])} arasında: x{dear_step[0]:.1f}.")
                    bits_en.append(f"The steepest jump is {ws(dear_step[2]['wear'])} → {ws(dear_step[1]['wear'])}: {dear_step[0]:.1f}x.")
                if bits_tr:
                    b.add("wear_value", {"wear", "similar"}, 7, [(" ".join(bits_tr), " ".join(bits_en))])
            liquid = max(wears, key=lambda w: w.get("volume_30d") or 0)
            if liquid.get("volume_30d"):
                b.add("wear_liquid", {"wear", "liquidity"}, 4, [
                    (f"En çok el değiştiren aşınma {ws(liquid['wear'])} (30 günde {cnt(liquid['volume_30d'])} satış); satması en kolay olan bu.",
                     f"The most traded wear is {ws(liquid['wear'])} ({cnt(liquid['volume_30d'])} sales in 30 days); the easiest one to resell."),
                ])
        if asked_wear and asked_wear != cur_wear:
            hit = next((w for w in wears if w["wear"] == asked_wear), None)
            if hit:
                diff = (hit["price"] / price - 1) * 100 if price and sp.get("price") is None else \
                    ((hit["price"] / sp["price"] - 1) * 100 if sp.get("price") else None)
                dtxt = (T(f" (seçili {ws(cur_wear)} sürümüne göre {pc(diff, lang)})", f" ({pc(diff, lang)} vs the selected {ws(cur_wear)})")
                        if diff is not None and cur_wear else "")
                b.add("wear_specific", {"wear", "price"}, 11, [
                    (f"**{ws(asked_wear)}**: Skinport'ta {usd(hit['price'])}{dtxt}; 7 günde {pc(hit.get('change_7d'), lang)}, 30 günde {cnt(hit.get('volume_30d') or 0)} satış.",
                     f"**{ws(asked_wear)}**: {usd(hit['price'])} on Skinport{dtxt}; {pc(hit.get('change_7d'), lang)} over 7 days, {cnt(hit.get('volume_30d') or 0)} sales in 30 days."),
                ], first=True)
    fl = prof.get("float")
    if fl:
        miss = fl.get("missing_wears") or []
        shares = ", ".join(f"{ws(w['wear'])} %{w['share_percent']}" if lang == "tr" else f"{ws(w['wear'])} {w['share_percent']}%"
                           for w in fl["wears"])
        if miss and asked_wear in miss:
            # "FN'si kaç?" ama FN yok: önce bunu söyle, en yakın var olan aşınmayı göster
            have = [w["wear"] for w in fl["wears"]]
            order = ["Factory New", "Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred"]
            near = min(have, key=lambda w: abs(order.index(w) - order.index(asked_wear))) if have else None
            hit = next((w for w in (prof.get("wears") or []) if w["wear"] == near), None) if near else None
            near_tr = f" En yakın aşınma **{ws(near)}**" + (f": Skinport'ta {usd(hit['price'])}." if hit and hit.get("price") else ".") if near else ""
            near_en = f" The closest wear is **{ws(near)}**" + (f": {usd(hit['price'])} on Skinport." if hit and hit.get("price") else ".") if near else ""
            opts = [(f"Bu skinin **{ws(asked_wear)}** sürümü **yok**: float aralığı {fl['min']:.2f} – {fl['max']:.2f}, {ws(asked_wear)} sınırına inmiyor.{near_tr}",
                     f"This skin has **no {ws(asked_wear)}** version: its float range is {fl['min']:.2f} – {fl['max']:.2f}, which never reaches {ws(asked_wear)}.{near_en}")]
            prio = 16
        elif miss:
            miss_txt = ", ".join(ws(m) for m in miss)
            opts = [(f"Float aralığı {fl['min']:.2f} – {fl['max']:.2f}; bu yüzden {miss_txt} diye bir sürümü **hiç yok**. Aralığın dağılımı: {shares}.",
                     f"Its float range is {fl['min']:.2f} – {fl['max']:.2f}, so there's **no** {miss_txt} version at all. Range split: {shares}.")]
            prio = 7
        else:
            opts = [(f"Float aralığı {fl['min']:.2f} – {fl['max']:.2f}; tüm aşınmalar mevcut ({shares}).",
                     f"Float range {fl['min']:.2f} – {fl['max']:.2f}; every wear exists ({shares}).")]
            prio = 4
        b.add("wear_float", {"wear", "info"}, prio, opts, first=prio == 16)

    # 27) StatTrak / Souvenir ----------------------------------------
    vs = prof.get("variants_same_wear") or {}
    normal = (vs.get("normal") or {}).get("price")
    st_p = (vs.get("stattrak") or {}).get("price")
    sv_p = (vs.get("souvenir") or {}).get("price")
    if normal and st_p:
        prem = (st_p / normal - 1) * 100
        b.add("st_premium", {"stattrak", "wear", "similar"}, 8 if "stattrak" in detect(message) else 4, [
            (f"StatTrak™ sürümü {usd(st_p)}: normalin {pc(prem, lang, signed=False)} üstünde (x{st_p / normal:.2f}).",
             f"The StatTrak™ version is {usd(st_p)}: {pc(prem, lang, signed=False)} over normal ({st_p / normal:.2f}x)."),
            (f"StatTrak™ primi {pc(prem, lang, signed=False)}: aynı aşınmada normal {usd(normal)}, StatTrak™ {usd(st_p)}.",
             f"StatTrak™ premium is {pc(prem, lang, signed=False)}: same wear normal {usd(normal)}, StatTrak™ {usd(st_p)}."),
        ])
    if normal and sv_p:
        b.add("sv_premium", {"stattrak"}, 6, [
            (f"Souvenir (hatıra) sürümü {usd(sv_p)} (x{sv_p / normal:.2f}); Major paketlerinden çıktığı için arzı daha sınırlı.",
             f"The Souvenir version is {usd(sv_p)} ({sv_p / normal:.2f}x); it only drops from Major packages, so supply is more limited."),
        ])
    elif prof and not prof.get("has_stattrak") and prof.get("rarity") and "stattrak" in detect(message):
        b.add("st_premium", {"stattrak"}, 8, [
            ("Bu skinin StatTrak™ sürümü yok.", "This skin has no StatTrak™ version."),
        ])

    # 28-31) Kimlik, sıralama, koleksiyon, benzerler ------------------
    if prof.get("rarity"):
        where = prof.get("crate") or prof.get("collection")
        if prof.get("collection"):
            src_tr = f"{prof.get('collection')}" + (f" ({prof['crate']} içinden çıkar)" if prof.get("crate") else "")
            src_en = f"{prof.get('collection')}" + (f" (drops from the {prof['crate']})" if prof.get("crate") else "")
        else:
            src_tr = f"yok; {prof['crate']} içinden çıkar" if prof.get("crate") else "bilinmiyor"
            src_en = f"none; it drops from the {prof['crate']}" if prof.get("crate") else "unknown"
        b.add("identity", {"info"}, 7, [
            (f"{nick}: {prof.get('weapon')} için **{prof['rarity']}** nadirlikte bir skin; koleksiyon {src_tr}." if where else
             f"{nick}: {prof.get('weapon')} için **{prof['rarity']}** nadirlikte bir skin.",
             f"{nick}: a **{prof['rarity']}** {prof.get('weapon')} skin; collection {src_en}." if where else
             f"{nick}: a **{prof['rarity']}** {prof.get('weapon')} skin."),
        ])
    ranks = prof.get("ranks") or {}
    if ranks.get("weapon"):
        r = ranks["weapon"]
        top = 100 - (r.get("percentile") or 0)
        b.add("rank", {"info", "price", "similar"}, 5, [
            (f"{r['weapon']} skinleri ({ws(r.get('wear')) or '-'}) arasında {r['count']} skinin {r['position']}. en pahalısı; yani en pahalı %{max(1, top)} içinde.",
             f"Among {r['weapon']} skins ({ws(r.get('wear')) or '-'}) it's #{r['position']} most expensive of {r['count']}; the top {max(1, top)}%."),
        ])
    if ranks.get("rarity"):
        r = ranks["rarity"]
        b.add("rank_rarity", {"info", "similar"}, 3, [
            (f"Aynı nadirlikteki ({r['rarity']}) {r['category']} içinde {r['count']} skinden {r['position']}. sırada.",
             f"Within {r['rarity']} {r['category']} it ranks #{r['position']} of {r['count']} by price."),
        ])
    if prof.get("collection_top"):
        tops = ", ".join(f"{c['base_name']} ({usd(c['from_price'])}+)" for c in prof["collection_top"])
        b.add("collection_top", {"info"}, 4, [
            (f"Aynı koleksiyonun diğer değerli skinleri: {tops}.",
             f"Other valuable skins from the same collection: {tops}."),
        ])
    peers = prof.get("peers") or []
    if peers:
        lines = []
        for p in peers[:4]:
            s_word = _L(lang, SIGNAL_SP.get(p.get("signal"), SIGNAL_SP["unknown"]))
            lines.append(f"- {p['market_hash_name']}: {usd(p['price'])}, 7{'g' if lang == 'tr' else 'd'} {pc(p.get('change_7d'), lang)}, "
                         + (f"sinyal {s_word}" if lang == "tr" else f"signal {s_word}"))
        b.add("peers", {"similar"}, 7, [
            ("Benzer fiyatlı, aynı nadirlikte alternatifler:\n" + "\n".join(lines),
             "Similarly priced alternatives of the same rarity:\n" + "\n".join(lines)),
            ("Bu bütçede şunlara da bakılabilir:\n" + "\n".join(lines),
             "In this budget you could also look at:\n" + "\n".join(lines)),
        ], bullet=True)

    # 32-33) Olaylar -------------------------------------------------
    moves = ctx.get("notable_moves_last_year") or []
    if moves:
        biggest = max(moves, key=lambda m: abs(m["change_7d_percent"]))
        ev = [tx(e["title"], lang) for e in biggest.get("events_nearby") or []]
        ev_tr = f" O sırada: {', '.join(ev)} (zaman yakınlığı; kesin neden değil)." if ev else " Yakınında kayıtlı bir olay yok; muhtemelen piyasa içi bir hareket."
        ev_en = f" Around then: {', '.join(ev)} (timing only; not proof of cause)." if ev else " No recorded event nearby; likely an internal market move."
        b.add("big_move", {"events", "history", "risk"}, 7, [
            (f"Son bir yılın en sert haftası {biggest['week_ending']}: {pc(biggest['change_7d_percent'], lang)} ({usd(biggest['from_price'])} → {usd(biggest['to_price'])}).{ev_tr}",
             f"The wildest week of the past year ended {biggest['week_ending']}: {pc(biggest['change_7d_percent'], lang)} ({usd(biggest['from_price'])} → {usd(biggest['to_price'])}).{ev_en}"),
        ])
        others = [m for m in moves if m is not biggest]
        if others:
            lines = []
            for m in others:
                ev = ", ".join(tx(e["title"], lang) for e in m.get("events_nearby") or [])
                lines.append(f"- {m['week_ending']}: {pc(m['change_7d_percent'], lang)}" + (f" ({ev})" if ev else ""))
            b.add("moves_list", {"events", "history"}, 5, [
                ("Diğer sert haftalar:\n" + "\n".join(lines), "Other sharp weeks:\n" + "\n".join(lines)),
            ], bullet=True)
    ongoing = [e for e in ctx.get("recent_events") or [] if e.get("end") and e["end"] >= (ctx.get("today") or "")]
    upcoming = ctx.get("upcoming_events") or []
    if ongoing:
        e = ongoing[0]
        is_major = "major" in fold(e.get("type", "")) or "Major" in e.get("title", "")
        extra_tr = " Major dönemlerinde souvenir paketleri ve çıkartmalar piyasaya girer, ilgi artar; bazı skinlerde oynaklık yükselir." if is_major else ""
        extra_en = " During Majors souvenir packages and stickers hit the market and attention spikes; some skins get more volatile." if is_major else ""
        b.add("event_now", {"events", "summary", "timing"}, 6, [
            (f"Şu an süren olay: **{tx(e['title'], 'tr')}** ({e['date']} – {e.get('end')}).{extra_tr}",
             f"Ongoing right now: **{tx(e['title'], 'en')}** ({e['date']} – {e.get('end')}).{extra_en}"),
        ])
    elif upcoming:
        e = upcoming[0]
        b.add("event_next", {"events", "timing"}, 5, [
            (f"Yaklaşan olay: {tx(e['title'], 'tr')} ({e['date']}).", f"Upcoming: {tx(e['title'], 'en')} ({e['date']})."),
        ])

    # 34-35) Envanter ve kâr hesabı ----------------------------------
    inv = ctx.get("my_inventory")
    if inv:
        b.add("inventory", {"profit", "summary"}, 9, [
            (f"Envanterinde {inv['quantity']} adet var (ort. alış {usd(inv['avg_buy_price'])}); Steam kesintisinden sonra kâr/zarar **{usd(inv['profit_after_steam_fee'])}**.",
             f"You hold {inv['quantity']} (avg buy {usd(inv['avg_buy_price'])}); after the Steam fee your P/L is **{usd(inv['profit_after_steam_fee'])}**."),
        ])
    bought = parse_bought_price(message)
    in_tl = bool(bought and TL_RE.search(fold_msg) and not BUDGET_RE.search(fold_msg))
    rate = fx_rate_fn() if in_tl and fx_rate_fn else None
    paid_tl = bought if rate else None
    if rate:
        bought = bought / rate
    if bought and price and (rate or not in_tl):
        qty = parse_quantity(message)
        tl_tr = " (" + f"{paid_tl:,.0f}".replace(",", ".") + f" ₺, bugünkü kurla: 1 $ = {rate:.2f} ₺)" if rate else ""
        tl_en = f" ({paid_tl:,.0f} TRY at today's rate, $1 = {rate:.2f})" if rate else ""
        net_all = (price / STEAM_FEE - bought) * qty
        qty_tr = f" {qty} adet için toplam **{usd(net_all)}** (yazdığın fiyatı tanesi saydım)." if qty > 1 else ""
        qty_en = f" For {qty} units that's **{usd(net_all)}** in total (taking your price as per unit)." if qty > 1 else ""
        net_steam = price / STEAM_FEE
        pl = net_steam - bought
        pl_pct = (net_steam / bought - 1) * 100
        sp_line_tr = sp_line_en = ""
        if sp.get("price"):
            net_sp = sp["price"] * 0.92  # Skinport satıcı komisyonu ~%8
            sp_line_tr = f" Skinport'ta (~%8 komisyon) satarsan ~{usd(net_sp)} alırsın ({pc((net_sp / bought - 1) * 100, lang)})."
            sp_line_en = f" Selling on Skinport (~8% fee) nets ~{usd(net_sp)} ({pc((net_sp / bought - 1) * 100, lang)})."
        b.add("profit_calc", {"profit"}, 12, [
            (f"Alış fiyatın {usd(bought)}{tl_tr} ise: bugün Steam'de {usd(price)} fiyatından satınca eline ~{usd(net_steam)} geçer → **{usd(pl)}** ({pc(pl_pct, lang)}).{qty_tr}{sp_line_tr}"
             f" Başa baş için Steam fiyatının {usd(bought * STEAM_FEE)} olması gerekir.",
             f"If you paid {usd(bought)}{tl_en}: selling on Steam at {usd(price)} nets ~{usd(net_steam)} → **{usd(pl)}** ({pc(pl_pct, lang)}).{qty_en}{sp_line_en}"
             f" To break even the Steam price needs to reach {usd(bought * STEAM_FEE)}."),
        ], first=True)
    elif bought and in_tl:
        b.add("profit_calc", {"profit"}, 12, [
            ("Hesabı USD üzerinden yapıyorum; alış fiyatını dolar olarak yazarsan (ör. '80 dolara aldım') kâr/zararı Steam kesintisiyle hesaplarım.",
             "I calculate in USD; give the buy price in dollars (e.g. 'bought at $80') and I'll work out P/L after the Steam fee."),
        ])

    # 36) Veri kalitesi ----------------------------------------------
    dq = ctx.get("data_quality") or {}
    if dq.get("history_start"):
        b.add("data_quality", {"reliability", "history"}, 3, [
            (f"Analiz {dq['history_start']} tarihinden beri {cnt(dq.get('total_points'))} günlük fiyata dayanıyor.",
             f"The analysis uses {cnt(dq.get('total_points'))} daily prices going back to {dq['history_start']}."),
        ])
    elif not has_series and prof:
        b.add("data_quality", {"reliability", "forecast"}, 6, [
            ("Bu skin için uzun Steam geçmişi henüz çekilmedi; yorumlar Skinport'un 24s/7g/30g/90g satış özetlerine dayanıyor. "
             "Skin penceresinde 'derin analiz' açılınca model tahmini ve geri test de gelir.",
             "Long Steam history hasn't been fetched for this skin yet; comments rely on Skinport's 24h/7d/30d/90d sales summaries. "
             "Opening the deep analysis in the skin window adds the model forecast and backtest."),
        ])

    # 37) Kısaca / sonuç: tüm göstergelerin tek cümlelik özeti ----------
    pos_pts, neg_pts, bits_tr, bits_en = 0, 0, [], []
    sig_key = None
    if sig.get("label"):
        sc = sig.get("score") or 0
        sig_key = "cheap" if sc >= 2 else "expensive" if sc <= -2 else "neutral"
        bits_tr.append(f"sinyal {tx(sig['label'], 'tr').lower()}")
        bits_en.append(f"signal {tx(sig['label'], 'en').lower()}")
    elif sp.get("signal"):
        sig_key = sp["signal"].get("key")
        bits_tr.append(f"sinyal {SIGNAL_SP.get(sig_key, SIGNAL_SP['unknown'])[0]}")
        bits_en.append(f"signal {SIGNAL_SP.get(sig_key, SIGNAL_SP['unknown'])[1]}")
    if sig_key == "cheap":
        pos_pts += 1
    elif sig_key == "expensive":
        neg_pts += 1
    fch = fc30.get("predicted_change_percent") if fc30.get("success") else ((spf or {}).get("d30") or {}).get("change")
    if fch is not None:
        bits_tr.append(f"30 günlük beklenti {pc(fch, lang)}")
        bits_en.append(f"30-day outlook {pc(fch, lang)}")
        if fch >= 2:
            pos_pts += 1
        elif fch <= -2:
            neg_pts += 1
    if c7 is not None or c30 is not None:
        tr_word = ("yukarı" if (c30 or c7 or 0) >= 3 else "aşağı" if (c30 or c7 or 0) <= -3 else "yatay")
        en_word = ("up" if (c30 or c7 or 0) >= 3 else "down" if (c30 or c7 or 0) <= -3 else "sideways")
        bits_tr.append(f"trend {tr_word}")
        bits_en.append(f"trend {en_word}")
    risk_hi = (vol is not None and vol >= 4) or (sp.get("volatility") or 0) >= 25
    liq_key = ind.get("liquidity") or sp.get("liquidity")
    liq_low = str(liq_key or "").lower() in ("low", "none", "düşük", "dusuk", "yok")
    if risk_hi:
        bits_tr.append("oynaklık yüksek")
        bits_en.append("volatility high")
    if liq_low:
        bits_tr.append("likidite düşük")
        bits_en.append("liquidity low")
    if len(bits_tr) >= 2:
        if pos_pts >= 2 and not liq_low:
            end_tr = "Veriler alıcıdan yana; yine de kademeli almak ve Steam'in ~%15 kesintisini hesaba katmak mantıklı."
            end_en = "The data leans towards buyers; still, buying in steps and counting Steam's ~15% fee makes sense."
        elif neg_pts >= 2:
            end_tr = "Veriler temkinli olmayı söylüyor; acele alım yerine geri çekilmeyi beklemek daha güvenli görünüyor."
            end_en = "The data says be careful; waiting for a pullback looks safer than rushing in."
        elif pos_pts > neg_pts:
            end_tr = "Hafif olumlu bir tablo var ama güçlü bir sinyal değil; izlemeye almak iyi bir orta yol."
            end_en = "The picture is mildly positive but not a strong signal; adding it to your watchlist is a good middle ground."
        elif neg_pts > pos_pts:
            end_tr = "Hafif olumsuz bir tablo var; elinde varsa panik gerektirmez ama yeni alım için acele etme."
            end_en = "The picture is mildly negative; no need to panic if you hold it, but don't rush a new buy."
        else:
            end_tr = "Net bir yön yok; fiyat oturana kadar izlemek mantıklı."
            end_en = "There's no clear direction; watching until the price settles makes sense."
        if risk_hi and liq_low:
            end_tr += " Hem oynak hem az satılan bir skin; küçük miktarla sınırlı kalmak iyi olur."
            end_en += " It's both volatile and thinly traded; keeping the position small is wise."
        elif risk_hi:
            end_tr += " Fiyatı sert oynayabildiği için tek seferde büyük alım yerine küçük adımlar daha güvenli."
            end_en += " Since the price can swing hard, small steps are safer than one big buy."
        elif liq_low:
            end_tr += " Az satıldığı için çıkmak istediğinde alıcı bulmak zaman alabilir."
            end_en += " It trades thinly, so finding a buyer when you want out can take time."
        b.add("verdict", {"verdict", "summary", "deep", "signal"}, 7.5, [
            (f"**Kısaca:** {', '.join(bits_tr)}. {end_tr}", f"**In short:** {', '.join(bits_en)}. {end_en}"),
            (f"**Sonuç:** {', '.join(bits_tr)}. {end_tr}", f"**Bottom line:** {', '.join(bits_en)}. {end_en}"),
        ])

    return b.facts


# --------------------------------------------------
# PİYASA BİLGİLERİ (piyasa sayfası)
# --------------------------------------------------

def _row_line(r, lang, extra=""):
    ch = r.get("change_7d")
    return f"- {r['market_hash_name']}: {usd(r.get('price'))}" + (f" ({pc(ch, lang)})" if ch is not None else "") + extra


def market_facts(ctx: dict, message: str, lang: str, rng: random.Random, seen_counts: dict) -> list:
    b = Builder(lang, rng)
    T = lambda tr, en: en if lang == "en" else tr
    items = [i for i in ctx.get("items") or [] if not i.get("no_data")]
    allm = ctx.get("all_market") or {}
    rows = ctx.get("_rows") or []
    if asks_certainty(message):
        b.add("no_guarantee", {"forecast", "signal", "invest", "profit", "risk"}, 15, [
            ("**Kesin bir şey söyleyemem:** hiçbir skinin fiyatı garanti değildir ve yarın ne olacağını kimse bilemez. "
             "Aşağıdakiler geçmiş verilerden çıkan olasılıklar, söz değil.",
             "**I can't promise anything:** no skin's price is guaranteed and nobody knows what happens tomorrow. "
             "What follows are odds from past data, not a promise."),
        ], first=True)

    def page(key):
        return sum(n for k, n in seen_counts.items() if k.split(":")[0] == key)

    # Tüm piyasa genel görünüm
    if allm.get("liquid"):
        med = allm.get("median_change_7d")
        mood = (T("alıcılı", "bullish") if (allm["up"] > allm["down"] * 1.2) else
                T("satıcılı", "bearish") if (allm["down"] > allm["up"] * 1.2) else T("kararsız", "mixed"))
        # Yükselen + düşen + yatay aynı kümedendir (haftada 5+ satış). "liquid" başka bir küme: yanına yazılmaz.
        flat = allm.get("flat") or 0
        counted = allm["up"] + allm["down"] + flat
        b.add("m_breadth", {"summary", "gainers", "losers", "fallback"}, 9, [
            (f"Tüm piyasa ({allm.get('total'):,} ürün) bu hafta **{mood}**: haftada en az 5 kez satılan {counted:,} skinden {allm['up']:,} tanesi yükselişte, {allm['down']:,} tanesi düşüşte, {flat:,} tanesi yatay; medyan haftalık değişim {pc(med, lang)}.",
             f"The whole market ({allm.get('total'):,} items) is **{mood}** this week: of {counted:,} skins sold at least 5 times a week, {allm['up']:,} are up, {allm['down']:,} down and {flat:,} flat; median weekly change {pc(med, lang)}."),
            (f"Genel hava {mood}: yükselen {allm['up']:,}, düşen {allm['down']:,}, yatay {allm.get('flat', 0):,} (medyan {pc(med, lang)} / 7 gün).",
             f"Overall mood is {mood}: {allm['up']:,} rising, {allm['down']:,} falling, {allm.get('flat', 0):,} flat (median {pc(med, lang)} / 7d)."),
        ])
        sigs = allm.get("signals") or {}
        if sigs:
            b.add("m_signals", {"signal", "summary"}, 4, [
                (f"Sinyal dağılımı: {sigs.get('cheap', 0):,} ucuz, {sigs.get('expensive', 0):,} pahalı, {sigs.get('neutral', 0):,} nötr görünüyor.",
                 f"Signal split: {sigs.get('cheap', 0):,} look cheap, {sigs.get('expensive', 0):,} expensive, {sigs.get('neutral', 0):,} neutral."),
            ])

    # ---- Günlük (son 24 saat) rapor ----
    dly = allm.get("daily") or {}
    if dly.get("active_skins"):
        med24 = dly.get("median_change_24h")
        up, down = dly.get("up") or 0, dly.get("down") or 0
        dmood_tr = "alıcılı" if up > down * 1.2 else "satıcılı" if down > up * 1.2 else "dengeli"
        dmood_en = "bullish" if up > down * 1.2 else "bearish" if down > up * 1.2 else "balanced"
        b.add("m_daily_head", {"daily", "summary"}, 13, [
            (f"**Son 24 saat** (Skinport, 24 saatte 3+ satışı olan {dly['active_skins']:,} skin): gün **{dmood_tr}** geçiyor. "
             f"Yükselen {up:,}, düşen {down:,}, yatay {dly.get('flat', 0):,}; medyan 24 saatlik değişim {pc(med24, lang, digits=2)}.",
             f"**Last 24 hours** (Skinport, {dly['active_skins']:,} skins with 3+ sales in 24h): the day is **{dmood_en}**. "
             f"{up:,} up, {down:,} down, {dly.get('flat', 0):,} flat; median 24h change {pc(med24, lang, digits=2)}."),
            (f"**Bugünün özeti:** 24 saatte 3+ kez satılan {dly['active_skins']:,} skinden {up:,} tanesi yükselişte, {down:,} tanesi düşüşte "
             f"(medyan {pc(med24, lang, digits=2)}); genel hava {dmood_tr}.",
             f"**Today's summary:** of {dly['active_skins']:,} skins sold 3+ times in 24h, {up:,} are up and {down:,} down "
             f"(median {pc(med24, lang, digits=2)}); overall mood {dmood_en}."),
        ])
        # Hacim + hafta ile kıyas
        parts_tr, parts_en = [], []
        if dly.get("sales_24h") and dly.get("sales_per_day_7d"):
            r = dly["sales_24h"] / dly["sales_per_day_7d"]
            diff = (r - 1) * 100
            avg7 = f"{dly['sales_per_day_7d']:,}"
            pct_txt = pc(abs(diff), lang, signed=False)
            if diff > 5:
                tail_tr, tail_en = f"{pct_txt} üstünde, yani ilgi artmış", f"{pct_txt} above it, so interest is up"
            elif diff < -5:
                tail_tr, tail_en = f"{pct_txt} altında, piyasa sakin", f"{pct_txt} below it, a quiet market"
            else:
                tail_tr, tail_en = "civarında, normal bir gün", "about the same, a normal day"
            parts_tr.append(f"Son 24 saatte toplam {dly['sales_24h']:,} satış oldu (~{usd(dly.get('traded_value_24h'))} hacim); "
                            f"son 7 günün günlük ortalaması {avg7}, bugün bunun {tail_tr}.")
            parts_en.append(f"There were {dly['sales_24h']:,} sales in the last 24 hours (~{usd(dly.get('traded_value_24h'))} volume); "
                            f"the 7-day daily average is {avg7}, and today is {tail_en}.")
        med7 = allm.get("median_change_7d")
        if med24 is not None and med7 is not None:
            if med24 > 0.3 and med7 < 0:
                parts_tr.append(f"Haftalık tablo eksi ({pc(med7, lang)}) olsa da bugün toparlanma var.")
                parts_en.append(f"The week is negative ({pc(med7, lang)}) but today shows a bounce.")
            elif med24 < -0.3 and med7 > 0:
                parts_tr.append(f"Hafta artıda ({pc(med7, lang)}) ama bugün kâr satışı görülüyor.")
                parts_en.append(f"The week is positive ({pc(med7, lang)}) but today shows profit-taking.")
            else:
                parts_tr.append(f"Bugünkü yön haftalık eğilimle ({pc(med7, lang)}) uyumlu.")
                parts_en.append(f"Today's direction matches the weekly trend ({pc(med7, lang)}).")
        if parts_tr:
            b.add("m_daily_pace", {"daily"}, 11, [(" ".join(parts_tr), " ".join(parts_en))])
        dod = dly.get("day_over_day")
        if dod:
            top = dod["top"][0]
            bot = dod["bottom"][0]
            b.add("m_daily_dod", {"daily", "history"}, 9, [
                (f"Sitenin kendi günlük kayıtlarına göre {dshort(dod['prev_date'], lang)} → {dshort(dod['date'], lang)}: {dod['count']:,} skinden "
                 f"{dod['up']:,} yükseldi, {dod['down']:,} düştü (medyan {pc(dod['median_change'], lang, digits=2)}). "
                 f"En çok artan {top['market_hash_name']} ({pc(top['change'], lang)}), en çok düşen {bot['market_hash_name']} ({pc(bot['change'], lang)}).",
                 f"By the site's own daily records {dshort(dod['prev_date'], lang)} → {dshort(dod['date'], lang)}: of {dod['count']:,} skins "
                 f"{dod['up']:,} rose and {dod['down']:,} fell (median {pc(dod['median_change'], lang, digits=2)}). "
                 f"Top riser {top['market_hash_name']} ({pc(top['change'], lang)}), worst {bot['market_hash_name']} ({pc(bot['change'], lang)})."),
            ])

        def d_line(r, extra=""):
            ch = r.get("change_24h")
            return (f"- {r['market_hash_name']}: {usd(r.get('price'))}"
                    + (f" (24{'s' if lang == 'tr' else 'h'} {pc(ch, lang)})" if ch is not None else "")
                    + T(f", {cnt(r.get('volume_24h'))} satış", f", {cnt(r.get('volume_24h'))} sales") + extra)

        def d_list(key, tags, prio, title_opts, pool, size=5):
            if not pool:
                return
            p = page(key)
            start = p * size
            if start >= len(pool) or len(pool) - start < 3:
                start = 0
            chunk = pool[start:start + size]
            lines = "\n".join(d_line(r) for r in chunk)
            cont_tr = "" if start == 0 else " (devamı)"
            cont_en = "" if start == 0 else " (more)"
            b.add(f"{key}:{p}", tags, prio,
                  [(t + cont_tr + ":\n" + lines, e + cont_en + ":\n" + lines) for t, e in title_opts], bullet=True)

        d_list("m_d_gainers", {"daily", "d_gainers"}, 11,
               [("Son 24 saatte en çok yükselenler (5+ satış, 1$ üstü)", "Top gainers in the last 24 hours (5+ sales, over $1)"),
                ("Son 24 saatin kazandıranları", "The last 24 hours' winners")], dly.get("gainers") or [])
        d_list("m_d_losers", {"daily", "d_losers"}, 10,
               [("Bugün en çok düşenler", "Today's biggest losers"),
                ("Son 24 saatte değer kaybedenler", "Losing value in the last 24 hours")], dly.get("losers") or [])
        d_list("m_d_sold", {"daily", "d_traded"}, 10,
               [("Son 24 saatte en çok satılanlar", "Most sold in the last 24 hours")], dly.get("most_sold") or [])
        cs = dly.get("cases") or {}
        if cs.get("most_sold"):
            hot_c = cs["most_sold"][0]
            bits_tr = [f"en çok satılan {hot_c['market_hash_name']} ({cnt(hot_c.get('volume_24h'))} satış, {usd(hot_c.get('price'))})"]
            bits_en = [f"most sold {hot_c['market_hash_name']} ({cnt(hot_c.get('volume_24h'))} sales, {usd(hot_c.get('price'))})"]
            if cs.get("gainer") and (cs["gainer"].get("change_24h") or 0) > 0:
                bits_tr.append(f"en çok artan {cs['gainer']['market_hash_name']} ({pc(cs['gainer']['change_24h'], lang)})")
                bits_en.append(f"top riser {cs['gainer']['market_hash_name']} ({pc(cs['gainer']['change_24h'], lang)})")
            if cs.get("loser") and (cs["loser"].get("change_24h") or 0) < 0:
                bits_tr.append(f"en çok düşen {cs['loser']['market_hash_name']} ({pc(cs['loser']['change_24h'], lang)})")
                bits_en.append(f"biggest drop {cs['loser']['market_hash_name']} ({pc(cs['loser']['change_24h'], lang)})")
            b.add("m_daily_cases", {"daily", "cases"}, 8, [
                (f"Kasalarda bugün ({cs.get('sales_24h', 0):,} satış): " + "; ".join(bits_tr) + ".",
                 f"Cases today ({cs.get('sales_24h', 0):,} sales): " + "; ".join(bits_en) + "."),
            ])
    watch = [i for i in items if i.get("change_1d_percent") is not None]
    if watch:
        watch.sort(key=lambda i: -abs(i["change_1d_percent"]))
        lines = "\n".join(f"- {i['name']}" + (f" ({ws(i.get('wear'))})" if i.get("wear") else "")
                          + f": {usd(i.get('price'))} ({pc(i['change_1d_percent'], lang)} / " + T("gün", "day") + ")" for i in watch[:6])
        b.add("m_daily_watch", {"daily"}, 9, [
            ("Takip listende günlük değişim (Steam günlük medyan):\n" + lines,
             "Daily change on your watchlist (Steam daily median):\n" + lines),
        ], bullet=True)

    def ranked_block(key, tags, prio, title_opts, pool, extra_fn=None, size=5):
        if not pool:
            return
        start = page(key) * size
        if start >= len(pool) or len(pool) - start < 3:
            start = 0
        chunk = pool[start:start + size] or pool[:size]
        lines = "\n".join(_row_line(r, lang, extra_fn(r) if extra_fn else "") for r in chunk)
        opts = [(t + ("" if start == 0 else " (devamı)") + ":\n" + lines,
                 e + ("" if start == 0 else " (continued)") + ":\n" + lines) for t, e in title_opts]
        b.add(f"{key}:{page(key)}", tags, prio, opts, bullet=True)

    sane = lambda r: (r.get("price") or 0) >= 1 and abs(r.get("change_7d") or 0) <= 150
    gainers = [r for r in allm.get("gainers_long") or allm.get("gainers") or [] if sane(r)]
    losers = [r for r in allm.get("losers_long") or allm.get("losers") or [] if sane(r)]
    ranked_block("m_gainers", {"gainers", "summary"}, 7,
                 [("Bu hafta en çok yükselenler (30 günde 20+ satış)", "Top gainers this week (20+ sales in 30 days)"),
                  ("Haftanın kazandıranları", "This week's winners")], gainers)
    ranked_block("m_losers", {"losers"}, 7,
                 [("Bu hafta en çok düşenler", "Biggest losers this week"),
                  ("Haftanın kaybettirenleri", "This week's losers")], losers)
    ranked_block("m_traded", {"traded", "liquidity"}, 7,
                 [("En çok el değiştirenler (30 gün)", "Most traded (30 days)")],
                 allm.get("most_traded_long") or allm.get("most_traded") or [],
                 lambda r: T(f", {cnt(r.get('volume_30d'))} satış", f", {cnt(r.get('volume_30d'))} sales"))

    # Ucuz / pahalı adaylar (likit olanlar)
    cat = None
    fm = fold(message)
    for name, pattern in CATEGORY_WORDS.items():
        if re.search(pattern, fm):
            cat = name
    budget = parse_budget(message)
    liquid = [r for r in rows if r.get("liquidity") in ("high", "medium") and (r.get("price") or 0) >= 1]
    if cat:
        liquid = [r for r in liquid if r.get("category") == cat]
    cheap = sorted([r for r in liquid if r["signal"]["key"] == "cheap"],
                   key=lambda r: (-r["signal"]["score"], -r["volume_30d"]))
    dear = sorted([r for r in liquid if r["signal"]["key"] == "expensive"],
                  key=lambda r: (r["signal"]["score"], -r["volume_30d"]))
    cat_tr = {"Knives": "bıçaklar", "Gloves": "eldivenler", "Rifles": "tüfekler", "Pistols": "tabancalar", "SMGs": "SMG'ler"}
    scope_tr = f" ({cat_tr.get(cat, cat)})" if cat else ""
    scope_en = f" ({cat.lower()})" if cat else ""
    ranked_block("m_cheap" + (f"_{cat}" if cat else ""), {"signal"}, 8,
                 [(f"Tüm piyasada ucuz görünen likit skinler{scope_tr}", f"Liquid skins looking cheap across the market{scope_en}"),
                  (f"Ortalamalarının altında işlem gören, satışı bol skinler{scope_tr}", f"Well-traded skins trading below their averages{scope_en}")],
                 cheap, lambda r: T(f", puan {r['signal']['score']:+}", f", score {r['signal']['score']:+}"))
    if "signal" in detect(message) and re.search(r"(pahali|expensive|sat|sell|overvalued)", fm):
        ranked_block("m_dear" + (f"_{cat}" if cat else ""), {"signal"}, 8,
                     [(f"Pahalı görünen likit skinler{scope_tr}", f"Liquid skins looking expensive{scope_en}")],
                     dear, lambda r: T(f", puan {r['signal']['score']:+}", f", score {r['signal']['score']:+}"))

    low = parse_budget_low(message) if budget else None
    if budget:
        floor = low or 0.6 * budget
        pool = [r for r in liquid if floor <= r["price"] <= budget]
        if len(pool) < 5:
            # Bıçak/eldiven gibi az satılan kategorilerde orta likiditeyle sınırlı kalma
            extra = [r for r in rows if r.get("liquidity") == "low" and (r.get("volume_30d") or 0) >= 8
                     and floor <= (r.get("price") or 0) <= budget and (not cat or r.get("category") == cat)]
            pool += [r for r in extra if r not in pool]
        not_dear = [r for r in pool if r["signal"]["key"] != "expensive"]
        if len(not_dear) >= 3:
            pool = not_dear
        pool.sort(key=lambda r: (-(r["signal"]["score"]), -r["volume_30d"]))
        bkey = f"m_budget{('_' + cat) if cat else ''}_{int(budget)}"
        span = f"{usd(low)} – {usd(budget)}" if low else usd(budget)
        if pool:
            ranked_block(bkey, {"budget", "signal"}, 12,
                         [(f"{span} bütçeyle, satışı bol ve sinyali iyi olanlar{scope_tr}",
                           f"With a {span} budget, well-traded options with the best signal{scope_en}")],
                         pool, lambda r: T(f", sinyal {_L(lang, SIGNAL_SP[r['signal']['key']])}",
                                           f", signal {_L(lang, SIGNAL_SP[r['signal']['key']])}"))
        else:
            b.add(bkey, {"budget"}, 12, [
                (f"{usd(budget)} civarında yeterince likit skin bulamadım{scope_tr}.",
                 f"I couldn't find enough liquid skins around {usd(budget)}{scope_en}.")])
    elif cat:
        pool = sorted(liquid, key=lambda r: -r["volume_30d"])
        ranked_block(f"m_category_{cat}", {"summary", "traded", "category"}, 9,
                     [(f"En çok işlem gören {cat_tr.get(cat, cat)}", f"Most traded {cat.lower()}")],
                     pool, lambda r: T(f", sinyal {_L(lang, SIGNAL_SP[r['signal']['key']])}",
                                       f", signal {_L(lang, SIGNAL_SP[r['signal']['key']])}"))

    # ---- Serbest sorular: öneri, revaçta, yatırım, en ucuz/pahalı ----
    scope_pool = [r for r in rows if (r.get("price") or 0) > 0 and (not cat or r.get("category") == cat)]

    def one_per_base(seq, n, per_cat=None):
        out, bases, cats = [], set(), Counter()
        for r in seq:
            bn = r.get("base_name") or r["market_hash_name"]
            if bn in bases:
                continue
            if per_cat and cats[r.get("category")] >= per_cat:
                continue
            bases.add(bn)
            cats[r.get("category")] += 1
            out.append(r)
            if len(out) >= n:
                break
        return out

    def paged_list(key, tags, prio, title_opts, ordered, extra_fn=None, size=5, per_cat=None):
        if not ordered:
            return
        p = page(key)
        uniq = one_per_base(ordered, size * 4, per_cat)
        start = p * size
        if start >= len(uniq) or len(uniq) - start < 3:
            start = 0
        chunk = uniq[start:start + size]
        lines = "\n".join(_row_line(r, lang, extra_fn(r) if extra_fn else "") for r in chunk)
        cont_tr = "" if start == 0 else " (devamı)"
        cont_en = "" if start == 0 else " (more)"
        b.add(f"{key}:{p}", tags, prio,
              [(t + cont_tr + ":\n" + lines, e + cont_en + ":\n" + lines) for t, e in title_opts], bullet=True)

    # Günün revaçta olanları (son 24 saat satış)
    hot = [r for r in scope_pool if (r.get("volume_24h") or 0) >= 2 and r["price"] >= (0.5 if not cat else 0)]
    if hot:
        hot.sort(key=lambda r: (-(r.get("volume_24h") or 0), -(r.get("importance") or 0)))
        uniq = one_per_base(hot, 12)
        p = page("m_trend_top")
        top = uniq[min(p, len(uniq) - 1)]
        ch24 = top.get("change_24h")
        mv_tr = f", fiyat 24 saatte {pc(ch24, lang)}" if ch24 is not None else ""
        mv_en = f", price {pc(ch24, lang)} in 24h" if ch24 is not None else ""
        nth_tr = "" if p == 0 else f" (sıralamada {p + 1}.)"
        nth_en = "" if p == 0 else f" (#{p + 1} in the ranking)"
        b.add(f"m_trend_top:{p}", {"trending", "fallback"}, 12, [
            (f"Bugünün en revaçta skini{scope_tr}{nth_tr}: **{top['market_hash_name']}**: son 24 saatte {cnt(top.get('volume_24h'))} satış, ortası {usd(top['price'])}{mv_tr}. Haftada {cnt(top.get('volume_7d'))} kez el değiştirmiş.",
             f"Today's most in-demand skin{scope_en}{nth_en}: **{top['market_hash_name']}**: {cnt(top.get('volume_24h'))} sales in 24 hours, median {usd(top['price'])}{mv_en}. It changed hands {cnt(top.get('volume_7d'))} times this week."),
            (f"Günün gözdesi{scope_tr}{nth_tr} **{top['market_hash_name']}**: 24 saatte {cnt(top.get('volume_24h'))} kez satılmış ({usd(top['price'])}){mv_tr}.",
             f"Pick of the day{scope_en}{nth_en}: **{top['market_hash_name']}**, sold {cnt(top.get('volume_24h'))} times in 24 hours ({usd(top['price'])}){mv_en}."),
        ])
        paged_list("m_trend24", {"trending"}, 9,
                   [(f"Son 24 saatte en çok satılanlar{scope_tr}", f"Most sold in the last 24 hours{scope_en}"),
                    (f"Bugün en çok el değiştirenler{scope_tr}", f"Changing hands the most today{scope_en}")],
                   hot, lambda r: T(f", 24s {cnt(r.get('volume_24h'))} satış", f", {cnt(r.get('volume_24h'))} sales/24h"))
    # Satırlar tüm siteyle ortak: üzerlerine yazma, kopyasına ekle
    surge = [{**r, "_accel": r["volume_7d"] * 30 / 7 / max(1, r["volume_30d"])} for r in scope_pool
             if r.get("volume_7d", 0) >= 12 and r.get("volume_30d", 0) >= 20 and r["price"] >= 1]
    surge = sorted([r for r in surge if r["_accel"] >= 1.3], key=lambda r: -r["_accel"])
    paged_list("m_hype", {"trending"}, 8,
               [(f"İlgisi hızla artanlar (bu haftaki satış hızı aylık ortalamanın üstünde){scope_tr}",
                 f"Interest picking up fast (this week's sales pace above the monthly average){scope_en}")],
               surge, lambda r: T(f", satış hızı x{r['_accel']:.1f}", f", sales pace x{r['_accel']:.1f}"))
    jump = [r for r in scope_pool if (r.get("volume_24h") or 0) >= 4 and r.get("change_24h") is not None
            and 0 < r["change_24h"] <= 80 and r["price"] >= 1]
    jump.sort(key=lambda r: -r["change_24h"])
    paged_list("m_jump24", {"trending", "gainers"}, 7,
               [(f"Bugün fiyatı en çok artanlar (24 saatte 4+ satış){scope_tr}", f"Biggest price jumps today (4+ sales in 24h){scope_en}")],
               jump, lambda r: T(f", 24s {pc(r['change_24h'], lang)}", f", 24h {pc(r['change_24h'], lang)}"))

    # Ne alabilirim? -> dengeli öneriler (likit, sakin, sinyali kötü olmayan, önemli skinler)
    def reason(r):
        bits = []
        if r["signal"]["key"] == "cheap":
            bits.append(T("ortalamasının altında", "below its average"))
        if r.get("volume_30d", 0) >= 300:
            bits.append(T("çok satılıyor", "sells a lot"))
        if r.get("volatility") is not None and r["volatility"] <= 12:
            bits.append(T("fiyatı sakin", "steady price"))
        if r.get("change_30d") is not None and r["change_30d"] > 3:
            bits.append(T("30 günde yükselişte", "up over 30 days"))
        return (" (" + ", ".join(bits[:2]) + ")") if bits else ""
    liq_ok = ("high", "medium")
    liq_bonus = {"high": 0.8, "medium": 0.0}
    picks = [r for r in scope_pool if r.get("liquidity") in liq_ok and r["price"] >= 1
             and r["signal"]["score"] >= 0 and abs(r.get("change_7d") or 0) <= 25
             and (r.get("volatility") is None or r["volatility"] <= 35)]
    if len(picks) < 3:
        # Az veri: daha gevşek ölçüt (satışı olan, çok pahalı görünmeyen)
        picks = [r for r in scope_pool if r.get("liquidity") not in ("none", None) and r["price"] >= 1
                 and r["signal"]["score"] >= -1]
    jitter = {id(r): rng.random() * 0.8 for r in picks}
    picks.sort(key=lambda r: -((r.get("importance") or 0) + liq_bonus.get(r.get("liquidity"), 0)
                               + 0.6 * r["signal"]["score"] + jitter[id(r)]))
    paged_list("m_picks" + (f"_{cat}" if cat else ""), {"recommend", "fallback"}, 11,
               [(f"Satışı bol, fiyatı oturmuş ve şu an pahalı görünmeyen skinler{scope_tr}",
                 f"Well-traded skins with settled prices that don't look expensive right now{scope_en}"),
                (f"Verilere göre bakmaya değer adaylar{scope_tr}", f"Candidates worth a look by the data{scope_en}")],
               picks, reason, per_cat=None if cat else 2)
    if picks and not budget:
        prices = sorted(r["price"] for r in picks[:40])
        b.add("m_picks_tip", {"recommend"}, 6, [
            ("Bütçeni yazarsan (ör. '50 dolara ne alınır') listeyi ona göre daraltırım; 'bıçak' ya da 'eldiven' dersen o kategoriye bakarım.",
             "Tell me a budget (e.g. 'what can I get for $50') and I'll narrow the list; say 'knife' or 'gloves' for that category."),
            (f"Bu adayların fiyatları {usd(prices[0])} ile {usd(prices[-1])} arasında; bütçe söylersen ona göre seçerim.",
             f"These candidates range from {usd(prices[0])} to {usd(prices[-1])}; give me a budget and I'll pick within it."),
        ])

    # Uzun vade / yatırım: yükselen ama sakin, çok satılan skinler
    inv = [r for r in scope_pool if r.get("liquidity") in liq_ok and r["price"] >= 3
           and ((r.get("avg_30d") and r.get("avg_90d") and r["avg_30d"] > r["avg_90d"]) or (r.get("change_30d") or 0) > 0)
           and r.get("volatility") is not None and r["volatility"] <= 30 and abs(r.get("change_7d") or 0) <= 40]
    inv.sort(key=lambda r: -((r.get("importance") or 0) + liq_bonus.get(r.get("liquidity"), 0)
                             + min(r.get("change_30d") or 0, 40) / 15 - r["volatility"] / 12))
    paged_list("m_invest", {"invest"}, 11,
               [(f"Uzun vadeye uygun profilde olanlar: 90 günlük ortalamanın üstüne çıkmış, sakin ve çok satılan{scope_tr}",
                 f"Skins with a long-term profile: above their 90-day average, calm and heavily traded{scope_en}")],
               inv, lambda r: T(f", 30g {pc(r.get('change_30d') or 0, lang)}, oynaklık {pc(r['volatility'], lang, signed=False)}",
                                f", 30d {pc(r.get('change_30d') or 0, lang)}, volatility {pc(r['volatility'], lang, signed=False)}"))
    if inv:
        b.add("m_invest_note", {"invest"}, 7, [
            ("Uzun vadede genelde kasası artık düşmeyen (discontinued) koleksiyonlar ve Covert/bıçak gibi az bulunanlar değer korur; sitede kasa bilgisi için skin adını yazman yeterli.",
             "Long term, skins from cases that no longer drop and rare tiers like Covert or knives tend to hold value; type a skin name to see its case info."),
            ("Bu liste geçmiş fiyat davranışına dayanıyor; güncelleme ya da yeni kasa gibi olaylar tabloyu hızla değiştirebilir.",
             "This list is based on past price behaviour; updates or new cases can change the picture quickly."),
        ])

    # En ucuz / en pahalı (kategori ya da genel)
    cheap_floor = 0 if cat else 0.3
    cheapest = sorted([r for r in scope_pool if r.get("volume_30d", 0) >= (3 if cat else 30) and r["price"] >= cheap_floor],
                      key=lambda r: r["price"])
    paged_list("m_cheapest" + (f"_{cat}" if cat else ""), {"cheapest"}, 12,
               [(f"En ucuz{(' ' + cat_tr.get(cat, cat)) if cat else ' (ayda 30+ satışı olan) skinler'}",
                 f"Cheapest{(' ' + cat.lower()) if cat else ' skins (30+ sales a month)'}")],
               cheapest, lambda r: T(f", ayda {cnt(r.get('volume_30d'))} satış", f", {cnt(r.get('volume_30d'))} sales/mo"))
    priciest = sorted([r for r in scope_pool if r.get("volume_30d", 0) >= 1], key=lambda r: -r["price"])
    paged_list("m_priciest" + (f"_{cat}" if cat else ""), {"priciest"}, 12,
               [(f"En pahalı{(' ' + cat_tr.get(cat, cat)) if cat else ' skinler'} (son 30 günde satılmış)",
                 f"Most expensive{(' ' + cat.lower()) if cat else ' skins'} (sold in the last 30 days)")],
               priciest, lambda r: T(f", ayda {cnt(r.get('volume_30d'))} satış", f", {cnt(r.get('volume_30d'))} sales/mo"))

    # Takip edilen skinler
    if items:
        up = max(items, key=lambda i: i.get("change_30d_percent") if i.get("change_30d_percent") is not None else -999)
        down = min(items, key=lambda i: i.get("change_30d_percent") if i.get("change_30d_percent") is not None else 999)
        b.add("t_overview", {"summary"}, 7, [
            (f"Takip listende ({len(items)} skin) 30 günün yıldızı {up['name']} ({pc(up.get('change_30d_percent'), lang)}), en zayıfı {down['name']} ({pc(down.get('change_30d_percent'), lang)}).",
             f"On your watchlist ({len(items)} skins) the 30-day star is {up['name']} ({pc(up.get('change_30d_percent'), lang)}), the weakest {down['name']} ({pc(down.get('change_30d_percent'), lang)})."),
        ])
        ranked = sorted(items, key=lambda i: i.get("signal_score") or 0, reverse=True)
        lines = "\n".join(f"- {i['name']} ({ws(i.get('wear'))}) {usd(i['price'])}: {tx(i.get('signal'), lang)} ({i.get('signal_score')})" for i in ranked)
        b.add("t_signal", {"signal"}, 8, [
            ("Takip listendeki sinyal sıralaması (ucuzdan pahalıya):\n" + lines,
             "Signal ranking of your watchlist (cheapest to most expensive):\n" + lines),
        ], bullet=True)
        vol_items = [i for i in items if i.get("daily_volatility_percent") is not None]
        if vol_items:
            vr = sorted(vol_items, key=lambda i: -i["daily_volatility_percent"])
            lines = "\n".join(f"- {i['name']}: {pc(i['daily_volatility_percent'], lang, signed=False)} / " + T("gün", "day")
                              + T(f", en sert düşüş {pc(i.get('max_drawdown_percent'), lang)}", f", max drawdown {pc(i.get('max_drawdown_percent'), lang)}")
                              for i in vr)
            b.add("t_risk", {"risk"}, 8, [
                ("Takip listende risk sıralaması (en oynaktan sakine):\n" + lines,
                 "Risk ranking on your watchlist (most to least volatile):\n" + lines),
            ], bullet=True)
            calm = vr[-1]
            b.add("t_calm", {"risk"}, 5, [
                (f"En sakini {calm['name']}: günde {pc(calm['daily_volatility_percent'], lang, signed=False)} oynuyor.",
                 f"The calmest is {calm['name']}: it moves {pc(calm['daily_volatility_percent'], lang, signed=False)} a day."),
            ])
        fc_items = [i for i in items if i.get("forecast_30d_change_percent") is not None]
        if fc_items:
            fr = sorted(fc_items, key=lambda i: -(i["forecast_30d_change_percent"]))
            lines = "\n".join(
                f"- {i['name']}: {pc(i['forecast_30d_change_percent'], lang)} ({tx(i.get('forecast_model'), lang)}"
                + ("" if i.get("forecast_beats_naive") else T(", sabit fiyatı geçemedi", ", didn't beat constant price")) + ")"
                for i in fr)
            b.add("t_forecast", {"forecast", "reliability"}, 8, [
                ("Takip listendeki 30 günlük tahminler:\n" + lines, "30-day forecasts on your watchlist:\n" + lines),
            ], bullet=True)
            weak = [i["name"] for i in fc_items if not i.get("forecast_beats_naive")]
            if weak:
                b.add("t_weak", {"forecast", "reliability"}, 6, [
                    (f"Şunlarda model 'fiyat aynı kalır' varsayımını geçemedi, tahminlerine az güven: {', '.join(weak)}.",
                     f"For these the model couldn't beat 'price stays the same', so trust their forecasts less: {', '.join(weak)}."),
                ])

    if rows and ("forecast" in detect(message)):
        proj = [r for r in rows if r.get("forecast") and r["forecast"]["confidence"] == "high" and r.get("liquidity") == "high"
                and (r.get("price") or 0) >= 1]
        proj.sort(key=lambda r: -r["forecast"]["d30"]["change"])
        ranked_block("m_projected", {"forecast"}, 6,
                     [("Satış trendine göre önümüzdeki 30 günde en güçlü görünen likit skinler",
                       "Liquid skins with the strongest 30-day trend projection")],
                     proj, lambda r: T(f" → 30g {pc(r['forecast']['d30']['change'], lang)}", f" → 30d {pc(r['forecast']['d30']['change'], lang)}"))

    if rows and "risk" in detect(message):
        vol_rows = [r for r in rows if r.get("volatility") and r.get("liquidity") == "high" and (r.get("price") or 0) >= 1]
        vol_rows.sort(key=lambda r: -r["volatility"])
        ranked_block("m_volatile", {"risk"}, 6,
                     [("Tüm piyasada en oynak likit skinler (30 gün)", "Most volatile liquid skins market-wide (30 days)")],
                     vol_rows, lambda r: T(f", oynaklık {pc(r['volatility'], lang, signed=False)}", f", volatility {pc(r['volatility'], lang, signed=False)}"))

    ongoing = [e for e in ctx.get("recent_events") or [] if e.get("end") and e["end"] >= (ctx.get("today") or "")]
    if ongoing:
        e = ongoing[0]
        kind = fold(f"{e.get('type')} {e.get('title')}")
        if "major" in kind:
            note_tr, note_en = ("; Major dönemlerinde souvenir ve çıkartma piyasası hareketlenir",
                                "; souvenir and sticker markets get busy during Majors")
        elif "indirim" in kind or "sale" in kind:
            note_tr, note_en = ("; indirimde oyun almak için skin satanlar artar, etkisi genelde küçük ve geçicidir",
                                "; more people sell skins to buy games during a sale, and the effect is usually small and short")
        else:
            note_tr = note_en = ""
        b.add("m_event", {"events", "summary", "daily"}, 5, [
            (f"Şu an {tx(e['title'], 'tr')} sürüyor (bitiş {e.get('end')}){note_tr}.",
             f"{tx(e['title'], 'en')} is running now (until {e.get('end')}){note_en}."),
        ])
    elif ctx.get("upcoming_events"):
        e = ctx["upcoming_events"][0]
        b.add("m_event", {"events"}, 5, [(f"Yaklaşan olay: {tx(e['title'], 'tr')} ({e['date']}).",
                                          f"Upcoming: {tx(e['title'], 'en')} ({e['date']}).")])

    return b.facts


def weapon_facts(weapon: str, rows: list, lang: str, rng: random.Random, budget=None) -> list:
    b = Builder(lang, rng)
    pool = [r for r in rows if r.get("weapon") == weapon and r["variant"] == "normal" and r.get("price")]
    if not pool:
        return []
    if budget:
        # "20 dolarlık AWP": bütçenin %50-100'ü arası, satışı olan, pahalı görünmeyenler önce
        cand = [r for r in pool if 0.5 * budget <= r["price"] <= budget and (r.get("volume_30d") or 0) >= 5]
        cand.sort(key=lambda r: (r["signal"]["key"] == "expensive", -(r["signal"]["score"]),
                                 -(r.get("volume_30d") or 0)))
        if cand:
            lines = "\n".join(_row_line(r, lang, (", " + ("sinyal " if lang == "tr" else "signal ") +
                                                  _L(lang, SIGNAL_SP[r["signal"]["key"]]))) for r in cand[:6])
            b.add(f"w_budget_{int(budget)}", {"budget"}, 14, [
                (f"{usd(budget)} bütçeyle alınabilecek {weapon} skinleri ({len(cand)} aday, satışı olan ve pahalı görünmeyenler önce):\n" + lines,
                 f"{weapon} skins within a {usd(budget)} budget ({len(cand)} candidates, well traded and not expensive first):\n" + lines)],
                bullet=True)
        else:
            near = sorted(pool, key=lambda r: abs(r["price"] - budget))[:3]
            lines = "\n".join(_row_line(r, lang) for r in near)
            b.add(f"w_budget_{int(budget)}", {"budget"}, 14, [
                (f"{usd(budget)} civarında satışı olan {weapon} skini bulamadım; en yakın fiyatlılar:\n" + lines,
                 f"I couldn't find a traded {weapon} skin around {usd(budget)}; the closest ones:\n" + lines)],
                bullet=True)
    traded = sorted(pool, key=lambda r: -r["volume_30d"])[:6]
    lines = "\n".join(_row_line(r, lang, (", " + ("sinyal " if lang == "tr" else "signal ") +
                                          _L(lang, SIGNAL_SP[r["signal"]["key"]]))) for r in traded)
    b.add("w_traded", {"summary", "traded", "signal", "price"}, 9, [
        (f"{weapon} için en çok işlem gören skinler:\n" + lines, f"Most traded {weapon} skins:\n" + lines)], bullet=True)
    cheap = sorted([r for r in pool if r["signal"]["key"] == "cheap" and r.get("liquidity") in ("high", "medium")],
                   key=lambda r: -r["signal"]["score"])[:4]
    if cheap:
        lines = "\n".join(_row_line(r, lang) for r in cheap)
        b.add("w_cheap", {"signal", "summary"}, 8, [
            (f"{weapon} skinlerinden ucuz görünenler:\n" + lines, f"{weapon} skins that look cheap:\n" + lines)], bullet=True)
    by_price = sorted([r for r in pool if r["volume_30d"] >= 1], key=lambda r: r["price"])
    if by_price:
        lines = "\n".join(_row_line(r, lang) for r in by_price[:5])
        b.add("w_cheapest", {"cheapest"}, 10, [
            (f"En ucuz {weapon} skinleri (son 30 günde satılmış):\n" + lines, f"Cheapest {weapon} skins (sold in the last 30 days):\n" + lines)], bullet=True)
        lines = "\n".join(_row_line(r, lang) for r in by_price[::-1][:5])
        b.add("w_priciest", {"priciest"}, 10, [
            (f"En pahalı {weapon} skinleri:\n" + lines, f"Most expensive {weapon} skins:\n" + lines)], bullet=True)
    hot = sorted([r for r in pool if (r.get("volume_24h") or 0) >= 1], key=lambda r: -(r.get("volume_24h") or 0))[:5]
    if hot:
        lines = "\n".join(_row_line(r, lang, (f", 24s {cnt(r.get('volume_24h'))} satış" if lang == "tr" else f", {cnt(r.get('volume_24h'))} sales/24h")) for r in hot)
        b.add("w_hot", {"trending"}, 10, [
            (f"Bugün en çok satılan {weapon} skinleri:\n" + lines, f"Most sold {weapon} skins today:\n" + lines)], bullet=True)
    good = sorted([r for r in pool if r.get("liquidity") == "high" and r["signal"]["score"] >= 0],
                  key=lambda r: -((r.get("importance") or 0) + 0.6 * r["signal"]["score"]))[:5]
    if good:
        lines = "\n".join(_row_line(r, lang) for r in good)
        b.add("w_picks", {"recommend", "invest"}, 10, [
            (f"{weapon} için bakmaya değer, satışı bol ve pahalı görünmeyenler:\n" + lines,
             f"{weapon} skins worth a look: well traded and not looking expensive:\n" + lines)], bullet=True)
    prices = sorted(r["price"] for r in pool)
    b.add("w_range", {"price", "summary"}, 6, [
        (f"Piyasada {len({r['base_name'] for r in pool})} farklı {weapon} skini var; fiyatlar {usd(prices[0])} ile {usd(prices[-1])} arasında, medyan {usd(prices[len(prices) // 2])}.",
         f"There are {len({r['base_name'] for r in pool})} distinct {weapon} skins; prices run from {usd(prices[0])} to {usd(prices[-1])}, median {usd(prices[len(prices) // 2])}."),
    ])
    return b.facts


# --------------------------------------------------
# CEVAP OLUŞTURMA
# --------------------------------------------------

OPENERS = {
    "recommend": [("Sana birkaç aday çıkardım:", "Here are a few candidates for you:"), ("Verilere bakınca şunlar öne çıkıyor:", "Looking at the data, these stand out:"), ("", "")],
    "trending": [("Bugün piyasada öne çıkanlar:", "Here's what's hot in the market today:"), ("Günün nabzı:", "Today's pulse:"), ("", "")],
    "invest": [("Uzun vade için verilere bakalım:", "Let's look at the data with the long term in mind:"), ("", "")],
    "cheapest": [("Ucuzdan başlayalım:", "Starting from the cheap end:"), ("", "")],
    "priciest": [("Üst segmente bakalım:", "Let's look at the top end:"), ("", "")],
    "fallback": [("Bunu tam anlayamadım, ama piyasada şu an öne çıkanlar şunlar:", "I didn't quite get that, but here's what stands out in the market right now:"),
                 ("Bu soruyu tam karşılayan bir verim yok; yine de işine yarayabilecekler:", "I don't have data for exactly that, but this might help:")],
    "forecast": [("Tahmin tarafına bakalım.", "Let's look at the forecast."), ("Kısaca ileriye dönük tablo:", "Here's the forward-looking picture:"), ("", "")],
    "reliability": [("Tahmine ne kadar güvenebileceğine bakalım.", "Let's see how much to trust the forecast."), ("Dürüst cevap:", "Honest answer:"), ("", "")],
    "signal": [("Rakamlar şunu söylüyor:", "Here's what the numbers say:"), ("Kesin al/sat demem ama veri şöyle:", "I won't say buy or sell outright, but the data says:"), ("", "")],
    "risk": [("Risk tarafı:", "On the risk side:"), ("Dikkat etmen gerekenler:", "Things to watch out for:"), ("", "")],
    "wear": [("Aşınma tarafında durum şöyle:", "Here's how the wears compare:"), ("", "")],
    "events": [("Fiyatı oynatan şeylere bakınca:", "Looking at what moved the price:"), ("", "")],
    "info": [("Skin kimliği:", "The skin's background:"), ("", "")],
    "summary": [("", ""), ("Kısaca:", "In short:"), ("Genel tablo:", "The big picture:")],
    "profit": [("Hesaplayalım:", "Let's do the math:"), ("", "")],
    "stattrak": [("", ""), ("Varyant farkı:", "The variant gap:")],
    "similar": [("", ""), ("Alternatiflere bakalım:", "Let's look at alternatives:")],
    "liquidity": [("", ""), ("Alım-satım kolaylığı:", "How easy it is to trade:")],
    "history": [("Geçmişe bakınca:", "Looking back:"), ("", "")],
    "fee": [("", ""), ("Platform farkı:", "The platform gap:")],
    "budget": [("", ""), ("Bütçene göre baktım:", "I checked against your budget:")],
    "gainers": [("", "")], "losers": [("", "")], "traded": [("", "")],
    "daily": [("Bugünün tablosu:", "Here's today's picture:"), ("Son 24 saate bakalım:", "Let's look at the last 24 hours:"), ("", "")],
    "d_gainers": [("", "")], "d_losers": [("", "")], "d_traded": [("", "")],
    "more": [("Bir de şunlar var:", "A few more things:"), ("Henüz söylemediklerim:", "Things I haven't mentioned yet:"), ("Ek olarak:", "On top of that:")],
    "repeat": [("Bu konuda elimdeki veriyi az önce paylaştım; kısa bir hatırlatma ve henüz söylemediğim birkaç şey:",
                "I've already shared what I have on this; a quick recap plus a few things I haven't mentioned:"),
               ("Bunu konuşmuştuk. Özetini geçip yeni bir şey ekleyeyim:", "We covered this. Recap first, then something new:")],
}

TOPIC_TAGS = ["daily", "forecast", "reliability", "signal", "risk", "wear", "stattrak", "events", "liquidity", "info", "similar", "history", "fee"]

SUGGEST_ITEM = {
    "daily": ("Bugün fiyatı ne yaptı?", "What did the price do today?"),
    "deep": ("Detaylı analiz yap", "Give me a full analysis"),
    "forecast": ("Önümüzdeki ay ne olur?", "What happens next month?"),
    "reliability": ("Tahmin ne kadar güvenilir?", "How reliable is the forecast?"),
    "signal": ("Şu an almak mantıklı mı?", "Is it a good time to buy?"),
    "risk": ("Riskleri neler?", "What are the risks?"),
    "wear": ("Hangi aşınma daha mantıklı?", "Which wear is the best value?"),
    "stattrak": ("StatTrak farkı ne kadar?", "How big is the StatTrak premium?"),
    "events": ("Fiyat neden bu kadar oynadı?", "Why did the price swing so much?"),
    "liquidity": ("Satması kolay mı?", "Is it easy to sell?"),
    "info": ("Hangi kasadan çıkıyor?", "Which case does it come from?"),
    "similar": ("Benzer alternatifler neler?", "What are similar alternatives?"),
    "history": ("Zirvesi ne kadardı?", "What was its peak?"),
    "fee": ("Steam mi Skinport mu?", "Steam or Skinport?"),
    "profit": ("80 dolara aldım, durumum ne?", "I bought at $80, how am I doing?"),
}
SUGGEST_MARKET = {
    "summary": ("Piyasayı özetle", "Summarize the market"),
    "daily": ("Bugün piyasada ne oldu?", "What happened in the market today?"),
    "deep": ("Piyasayı detaylı analiz et", "Give me a detailed market analysis"),
    "gainers": ("Bu hafta en çok yükselenler", "Top gainers this week"),
    "losers": ("En çok düşenler hangileri?", "Which ones dropped the most?"),
    "signal": ("Hangi skinler ucuz görünüyor?", "Which skins look cheap?"),
    "risk": ("En riskli skin hangisi?", "Which skin is the riskiest?"),
    "forecast": ("30 günlük tahminleri karşılaştır", "Compare the 30-day forecasts"),
    "budget": ("100 dolara ne alınır?", "What can I get for $100?"),
    "recommend": ("Ne alabilirim?", "What could I buy?"),
    "trending": ("Günün revaçta skini hangisi?", "What's trending today?"),
    "invest": ("Uzun vadede hangileri mantıklı?", "Which look good long term?"),
    "cheapest": ("En ucuz bıçak hangisi?", "What's the cheapest knife?"),
    "traded": ("En çok satılan skinler", "Most traded skins"),
    "knives": ("Ucuz görünen bıçaklar", "Knives that look cheap"),
    "skin": ("AWP Asiimov hakkında ne düşünüyorsun?", "What do you think about the AWP Asiimov?"),
}
CLOSERS = [
    ("İstersen {x} konusuna da bakabilirim.", "I can also look at {x} if you like."),
    ("Merak edersen sor: {x}.", "Feel free to ask: {x}."),
    ("Sıradaki soru için öneri: {x}", "Next question idea: {x}"),
]
TOPIC_NAMES = {
    "daily": ("bugünkü fiyat hareketi", "today's price move"), "deep": ("detaylı analiz", "a full analysis"),
    "forecast": ("tahmin", "the forecast"), "reliability": ("tahminin güvenilirliği", "forecast reliability"),
    "signal": ("al/sat sinyali", "the buy/sell signal"), "risk": ("riskler", "the risks"),
    "wear": ("aşınma fiyat farkları", "wear price gaps"), "stattrak": ("StatTrak primi", "the StatTrak premium"),
    "events": ("fiyatı oynatan olaylar", "events that moved the price"), "liquidity": ("likidite", "liquidity"),
    "info": ("kasa ve koleksiyon bilgisi", "case and collection info"), "similar": ("benzer alternatifler", "similar alternatives"),
    "history": ("zirve ve dip geçmişi", "its price history"), "fee": ("Steam ve Skinport farkı", "the Steam vs Skinport gap"),
}

DISCLAIMER = {
    "tr": "_Geçmiş verilere dayalı istatistik; yatırım tavsiyesi değildir._",
    "en": "_Statistics from past data; not investment advice._",
}


PRIMARY_ORDER = ["budget", "d_gainers", "d_losers", "d_traded", "cheapest", "priciest", "trending", "daily", "recommend", "invest", "category", "profit", "stattrak", "wear", "gainers", "losers", "traded",
                 "reliability", "forecast", "similar", "info", "events", "liquidity", "history", "fee", "risk",
                 "timing", "signal", "price", "summary", "fallback"]


def primary_intent(intents):
    return next((i for i in PRIMARY_ORDER if i in intents), None)


def _choose(facts, intents, seen_counts, rng, max_n, forced=(), max_lists=2):
    """Niyete uyan, henüz söylenmemiş, önemli bilgileri seçer.
    Önce asıl niyet (en spesifik olan) doldurulur, yer kalırsa diğer niyetler."""
    if intents:
        pool = [f for f in facts if f.tags & intents]
    else:
        pool = [f for f in facts if "summary" in f.tags]
    if not pool:
        return [], False
    primary = primary_intent(intents) if intents else None

    def score(f):
        used = seen_counts.get(f.key, 0)
        overlap = len(f.tags & intents) if intents else 1
        bonus = 4 if primary and primary in f.tags else 0
        return f.prio + bonus + overlap * 0.6 - used * 7 + rng.random() * 1.6

    ranked = sorted(pool, key=score, reverse=True)
    fresh = [f for f in ranked if not seen_counts.get(f.key)]
    prim_fresh = [f for f in fresh if primary and primary in f.tags]
    repeat = False
    if primary and primary not in ("summary",) and len(intents) > 1:
        # Asıl konu önce; sorudaki diğer konulara da yer bırak (daha kapsamlı cevap)
        specific = intents - {"price", "summary", "more"}
        cap = max_n - 2 if (specific - {primary}) and max_n >= 4 else max_n
        chosen = prim_fresh[:cap]
        room = max_n - len(chosen)
        if len(chosen) < 2:
            room = max(room, min(2, max_n) - len(chosen))
        others = specific - {primary}
        extra = [f for f in fresh if f not in chosen and (f.tags & others)]
        extra += [f for f in fresh if f not in chosen and f not in extra and (f.tags & specific)]
        chosen += extra[:room]
    else:
        chosen = fresh[:max_n]
    forced = set(forced) | {f.key for f in facts if f.key == "no_guarantee"}
    if forced & {f.key for f in facts}:
        chosen = [f for f in facts if f.key in forced] + [f for f in chosen if f.key not in forced]
        chosen = chosen[:max(max_n, len(forced))]
    if not chosen:
        # Bu konuda her şey söylendi: kısa bir hatırlatma + başka konulardan yeni bilgiler
        repeat = True
        prim = [f for f in ranked if primary and primary in f.tags] or ranked
        others = sorted([f for f in facts if not seen_counts.get(f.key) and f not in prim],
                        key=lambda f: f.prio + rng.random(), reverse=True)
        chosen = prim[:1] + others[:2]
    # Liste içeren bilgilerden en fazla max_lists tane
    out, lists = [], 0
    for f in chosen:
        if f.bullet:
            if lists >= max_lists:
                continue
            lists += 1
        out.append(f)
    out.sort(key=lambda f: f.order)
    return out, repeat


def _join(chosen, rng, lang):
    texts = [f.text for f in chosen]
    if not texts:
        return ""
    has_list = any(f.bullet for f in chosen)
    style = rng.random()
    if not has_list and len(texts) >= 3 and style < 0.45:
        return "\n".join(f"- {t}" for t in texts)
    return "\n\n".join(texts)


def compose(facts, intents, seen_counts, lang, rng, *, max_n=4, suggest_map=None, page_kind="item",
            allow_closer=True, forced=(), max_lists=2):
    """Bilgilerden cevap metni + kullanılan anahtarlar + öneriler üretir."""
    chosen, repeat = _choose(facts, intents, seen_counts, rng, max_n, forced, max_lists)
    if not chosen:
        return None, [], []

    primary = primary_intent(intents) or ("more" if "more" in intents else "summary")
    if primary not in OPENERS:
        primary = "summary"
    opener_key = "repeat" if repeat and primary != "more" else primary
    opener = rng.choice(OPENERS.get(opener_key, OPENERS["summary"]))
    opener = opener[1] if lang == "en" else opener[0]

    body = _join(chosen, rng, lang)
    text = (opener + "\n" + body) if opener else body

    used_tags = set()
    for k, n in seen_counts.items():
        for f in facts:
            if f.key == k:
                used_tags |= f.tags
    for f in chosen:
        used_tags |= f.tags

    # Kapanış: henüz konuşulmamış bir konu öner
    suggest_map = suggest_map or SUGGEST_ITEM
    available_tags = set().union(*(f.tags for f in facts)) if facts else set()
    untouched = [t for t in suggest_map if t not in used_tags and t not in intents
                 and (t in available_tags or page_kind == "market")]
    rng.shuffle(untouched)
    if allow_closer and untouched and page_kind == "item" and rng.random() < 0.7:
        topic = untouched[0]
        name = TOPIC_NAMES.get(topic)
        if name:
            c = rng.choice(CLOSERS)
            x = name[1] if lang == "en" else name[0]
            text += "\n\n" + (c[1] if lang == "en" else c[0]).replace("{x}", x)
    if len(untouched) < 3:
        rest = [t for t in suggest_map if t not in intents and t not in untouched]
        rng.shuffle(rest)
        untouched += rest[:3 - len(untouched)]
    suggestions = [(suggest_map[t][1] if lang == "en" else suggest_map[t][0]) for t in untouched[:3]]
    return text, [f.key for f in chosen], suggestions


# Detaylı analiz: her başlık için en önemli bilgi(ler), başlıklı rapor
ITEM_SECTIONS = [
    (("", ""), ["verdict"], set(), 1),
    (("Fiyat ve bugün", "Price and today"), ["price_now", "stale", "d_change", "d_sp24", "d_steam24"], set(), 3),
    (("Trend ve geçmiş", "Trend and history"), ["momentum", "range_pos", "ath", "sma90", "d_week"], {"trend", "history"}, 3),
    (("Tahmin", "Forecast"), ["fc30", "fc7", "sp_fc"], {"forecast"}, 2),
    (("Tahmine güven", "How reliable"), ["bt_naive", "fc_why", "bt_dir", "fc_rel", "data_quality"], {"reliability"}, 2),
    (("Sinyal ve zamanlama", "Signal and timing"), ["signal_verdict", "signal_caution", "sp_listing_gap", "rsi", "sp_range30"], {"signal", "timing"}, 2),
    (("Risk ve likidite", "Risk and liquidity"), ["vol", "dd", "liq", "d_unusual", "outlier", "vol_trend"], {"risk", "liquidity"}, 3),
    (("Aşınma ve varyantlar", "Wears and variants"), ["wear_specific", "wear_table", "wear_value", "wear_float", "st_premium", "sv_premium"], {"wear", "stattrak"}, 2),
    (("Kimlik ve sıralama", "Background and ranking"), ["identity", "rank", "collection_top"], {"info"}, 2),
    (("Maliyet ve platform", "Fees and platforms"), ["spread", "fee", "profit_calc", "inventory"], {"fee", "profit"}, 2),
    (("Olaylar", "Events"), ["big_move", "event_now", "event_next"], {"events"}, 1),
    (("Alternatifler", "Alternatives"), ["peers"], {"similar"}, 1),
]
MARKET_SECTIONS = [
    (("Bugün (son 24 saat)", "Today (last 24 hours)"), ["m_daily_head", "m_daily_pace", "m_daily_dod"], set(), 3),
    (("Bugünün hareketlileri", "Today's movers"), ["m_d_gainers", "m_d_losers"], set(), 1),
    (("Bu hafta", "This week"), ["m_breadth", "m_signals"], set(), 2),
    (("Haftanın yükselenleri", "Weekly gainers"), ["m_gainers"], set(), 1),
    (("Haftanın düşenleri", "Weekly losers"), ["m_losers"], set(), 1),
    (("Revaçta", "Trending"), ["m_trend_top"], set(), 1),
    (("Kasalar", "Cases"), ["m_daily_cases"], set(), 1),
    (("Takip listen", "Your watchlist"), ["t_overview", "m_daily_watch"], set(), 2),
    (("Olaylar", "Events"), ["m_event"], set(), 1),
]


def deep_compose(facts, sections, seen_counts, lang, rng, *, max_lists=3, suggest_map=None):
    """Başlıklı, kapsamlı rapor. Daha önce söylenenler yine yazılır ama yeni bilgiler önce gelir."""
    by_key = {}
    for f in facts:
        by_key.setdefault(f.key.split(":")[0], []).append(f)
    used, parts, keys, lists = set(), [], [], 0
    for (title_tr, title_en), pref, tags, n in sections:
        cands = []
        for k in pref:
            cands += by_key.get(k, [])
        cands += sorted([f for f in facts if f.tags & tags and f not in cands],
                        key=lambda f: -(f.prio - seen_counts.get(f.key, 0) * 2))
        picked = []
        for f in cands:
            if id(f) in used or len(picked) >= n:
                continue
            if f.bullet:
                if lists >= max_lists:
                    continue
                lists += 1
            used.add(id(f))
            picked.append(f)
        if picked:
            body = "\n".join(f.text if not (len(picked) > 1 and not f.bullet) else f"- {f.text}" for f in picked)
            title = title_en if lang == "en" else title_tr
            parts.append(f"**{title}**\n{body}" if title else body)
            keys += [f.key for f in picked]
    if not parts:
        return None, [], []
    opener = rng.choice([("İşte detaylı analiz:", "Here's the full analysis:"),
                         ("Her açıdan bakalım:", "Let's look at it from every angle:"),
                         ("Kapsamlı tablo:", "The full picture:")])
    text = (opener[1] if lang == "en" else opener[0]) + "\n\n" + "\n\n".join(parts)
    suggest_map = suggest_map or SUGGEST_ITEM
    rest = [t for t in suggest_map if t not in ("deep", "summary")]
    rng.shuffle(rest)
    sugg = [(suggest_map[t][1] if lang == "en" else suggest_map[t][0]) for t in rest[:3]]
    return text, keys, sugg


def small_talk(kind, lang, rng, subject=None):
    subj_tr = f" Şu an konumuz **{subject}**." if subject else ""
    subj_en = f" We're currently on **{subject}**." if subject else ""
    options = {
        "greet": [(f"Selam! Fiyat, tahmin, risk, aşınma ya da kâr hesabı… ne merak ediyorsan sor.{subj_tr}",
                   f"Hi! Price, forecast, risk, wear or a P/L check… ask whatever you're curious about.{subj_en}"),
                  (f"Merhaba! Bir skin adı yazman yeterli, verilerine bakıp yorumlarım.{subj_tr}",
                   f"Hello! Just type a skin name and I'll go through its data.{subj_en}")],
        "thanks": [("Rica ederim! Başka bir skine ya da aşınmaya da bakabilirim.", "You're welcome! I can look at another skin or wear too."),
                   ("Ne demek, iyi tradeler!", "Anytime, happy trading!")],
        "help": [("Şunları yapabilirim:\n- Bir skinin fiyatını, trendini ve 1 yıllık aralıktaki yerini yorumlamak\n- 7/30 günlük tahmini ve ne kadar güvenilir olduğunu açıklamak\n"
                  "- Aşınmalar, StatTrak ve Souvenir arasındaki fiyat farkını göstermek\n- Riskleri, likiditeyi, Steam ile Skinport farkını anlatmak\n"
                  "- '80 dolara aldım' dersen kâr/zararını hesaplamak\n- Piyasada en çok yükselen/düşen, ucuz görünen ya da bütçene uygun skinleri listelemek\n"
                  "- 'Ne alabilirim?', 'günün revaçta skini', 'en ucuz bıçak', 'uzun vadede ne mantıklı' gibi sorulara cevap vermek\n"
                  "- 'Bugün piyasada ne oldu?', 'dün ne düştü?', 'bugün bu skin ne yaptı?' gibi günlük soruları son 24 saatin verisiyle cevaplamak\n"
                  "- 'Detaylı analiz et' dersen fiyat, trend, tahmin, risk, aşınma ve olayları başlık başlık anlatmak\n"
                  "Piyasa sayfasında da bir skin adı yazarsan (ör. 'AK Redline') o skin hakkında konuşurum.",
                  "Here's what I can do:\n- Read a skin's price, trend and where it sits in its 1-year range\n- Explain the 7/30-day forecast and how reliable it is\n"
                  "- Show price gaps between wears, StatTrak and Souvenir\n- Cover risks, liquidity and the Steam vs Skinport gap\n"
                  "- Work out your P/L if you say 'I bought at $80'\n- List top gainers/losers, cheap-looking skins or picks for your budget\n"
                  "- Answer things like 'what could I buy?', 'what's trending today', 'cheapest knife', 'what's good long term'\n"
                  "- Answer daily questions ('what happened in the market today?', 'what dropped yesterday?', 'what did this skin do today?') with the last 24 hours of data\n"
                  "- Say 'detailed analysis' and I'll cover price, trend, forecast, risk, wears and events section by section\n"
                  "On the market page, type a skin name (e.g. 'AK Redline') and I'll talk about that skin.")],
    }
    tr, en = rng.choice(options[kind])
    return en if lang == "en" else tr


def compare_text(a: dict, b: dict, lang: str) -> str:
    """İki skin bağlamını yan yana koyar."""
    T = lambda tr, en: en if lang == "en" else tr
    # Steam fiyatı Skinport'tan %20-30 yüksektir: birini Steam, ötekini Skinport fiyatıyla
    # kıyaslamak yanlış sonuç verir. İkisi de Skinport'ta varsa ikisi de oradan alınır.
    same_source = all(((c.get("profile") or {}).get("skinport") or {}).get("price") for c in (a, b))
    both_steam = a.get("last_price") is not None and b.get("last_price") is not None

    def pick(ctx):
        prof = ctx.get("profile") or {}
        sp = prof.get("skinport") or {}
        if same_source:
            ctx = {"display_name": ctx.get("display_name") or ctx.get("name")}
        ind = ctx.get("indicators") or {}
        fc = ctx.get("forecast_30d") or {}
        sig = ctx.get("signal") or {}
        if sig.get("score") is None:
            sig = {}
        price = ctx.get("last_price") or sp.get("price")
        return {
            "name": ctx.get("display_name") or ctx.get("name"),
            "price": price,
            "c7": ind.get("change_7d_percent") if ctx.get("last_price") is not None else sp.get("change_7d"),
            "c30": ind.get("change_30d_percent") if ctx.get("last_price") is not None else sp.get("change_30d"),
            "liq": sp.get("volume_30d"),
            "vol": ind.get("daily_volatility_percent"),
            "fc": fc.get("predicted_change_percent") if fc.get("success") else ((sp.get("forecast") or {}).get("d30") or {}).get("change"),
            "sig": tx(sig.get("label"), lang) if sig.get("label") else _L(lang, SIGNAL_SP.get((sp.get("signal") or {}).get("key"), SIGNAL_SP["unknown"])),
        }

    x, y = pick(a), pick(b)
    rows = [
        (T("Fiyat", "Price") + (" (Skinport)" if same_source else " (Steam)" if both_steam else ""),
         usd(x["price"]), usd(y["price"])),
        (T("7 gün", "7 days"), pc(x["c7"], lang), pc(y["c7"], lang)),
        (T("30 gün", "30 days"), pc(x["c30"], lang), pc(y["c30"], lang)),
        (T("30 günlük tahmin", "30-day forecast"), pc(x["fc"], lang), pc(y["fc"], lang)),
        (T("Skinport satış (30g)", "Skinport sales (30d)"), str(x["liq"] if x["liq"] is not None else "--"), str(y["liq"] if y["liq"] is not None else "--")),
        (T("Sinyal", "Signal"), x["sig"] or "--", y["sig"] or "--"),
    ]
    lines = [f"**{x['name']}** vs **{y['name']}**"]
    lines += [f"- {label}: {va} | {vb}" for label, va, vb in rows]
    notes = []
    if not same_source and not both_steam:
        notes.append(T("Dikkat: iki fiyat farklı pazarlardan (Steam ve Skinport) geliyor, birebir kıyaslanmaz.",
                       "Note: the two prices come from different markets (Steam and Skinport), so they aren't directly comparable."))
    if x["c30"] is not None and y["c30"] is not None and x["c30"] != y["c30"]:
        better = x if x["c30"] > y["c30"] else y
        if better["c30"] < 0:
            notes.append(T(f"Son 30 günde ikisi de düştü; daha az düşen {better['name']}.",
                           f"Both fell over 30 days; {better['name']} fell less."))
        else:
            notes.append(T(f"Son 30 günde daha güçlü olan {better['name']}.", f"{better['name']} has been stronger over 30 days."))
    if x["liq"] and y["liq"]:
        liq = x if x["liq"] > y["liq"] else y
        notes.append(T(f"Satması daha kolay olan {liq['name']} (daha çok satış).", f"{liq['name']} is easier to resell (more sales)."))
    if x["fc"] is not None and y["fc"] is not None and x["fc"] != y["fc"]:
        f = x if x["fc"] > y["fc"] else y
        notes.append(T(f"30 günlük trend ikisinde de aşağı; {f['name']} için beklenen düşüş daha küçük.",
                       f"The 30-day trend points down for both; the expected drop is smaller for {f['name']}.") if f["fc"] < 0 else T(f"Trend/tahmin tarafında öndeki {f['name']}.", f"{f['name']} leads on trend/forecast."))
    if notes:
        lines.append("\n" + " ".join(notes))
    return "\n".join(lines)
