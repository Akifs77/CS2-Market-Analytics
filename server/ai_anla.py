"""Soruyu anlama: serbest yazılmış bir mesajı "ne soruluyor, hangi skin, hangi sınırlar" bilgisine çevirir.

Kural motorunun ilk adımıdır; cevabı server/ai_cevap.py yazar. Üç iş yapar:

  1. Skin bulma (find_subjects): yazım hatası, Türkçe ek, takma ad ve okunuşa göre yazım
     ("ak redlayn", "avp asimov", "kelebek feyd") aynı dizinle çözülür. Soruda silah adı
     geçiyorsa yalnızca o silahın skinleri arasında aranır.
  2. Sınırlar (parse_money, parse_wear, parse_variant, parse_count...): kullanıcının yazdığı
     tutar, adet, aşınma ve kategori ayrı alanlara yazılır; cevap bunları mutlaka uygular.
  3. Geriye kalan sözcükler (Ask.rest): skin adı, tutar ve aşınma çıkarılmış metin. Niyet
     yalnızca buradan okunur, böylece "Case Hardened" kasa sorusu sanılmaz.
"""

import re
import time
import unicodedata
from dataclasses import dataclass, field, replace

from . import market_all, nlu
from .config import WEAR_ORDER

fold = nlu.fold

# --------------------------------------------------
# SÖZCÜKLER
# --------------------------------------------------

WEAPONS = {   # yazılış (birleşik) -> silah adları; "!" = genel İngilizce sözcük, yalnızca tam yazılınca
    "ak": "AK-47", "ak47": "AK-47", "kalas": "AK-47", "kales": "AK-47", "kalasnikof": "AK-47", "kalash": "AK-47",
    "m4": "M4A4,M4A1-S", "m4a4": "M4A4", "m4a1": "M4A1-S", "m4a1s": "M4A1-S",
    "awp": "AWP", "avp": "AWP", "awm": "AWP", "awping": "AWP", "avpi": "AWP",
    "deserteagle": "Desert Eagle", "deagle": "Desert Eagle", "deag": "Desert Eagle", "digil": "Desert Eagle",
    "digl": "Desert Eagle", "dezertigil": "Desert Eagle", "dezertigl": "Desert Eagle",
    "usp": "USP-S", "usps": "USP-S", "glock": "Glock-18", "glok": "Glock-18", "glock18": "Glock-18",
    "p250": "P250", "p2000": "P2000", "p90": "P90", "tec9": "Tec-9", "tek9": "Tec-9", "fiveseven": "Five-SeveN",
    "five7": "Five-SeveN", "57": "Five-SeveN", "cz": "CZ75-Auto", "cz75": "CZ75-Auto", "cz75auto": "CZ75-Auto",
    "dualberettas": "Dual Berettas", "dualies": "Dual Berettas", "berettas": "Dual Berettas", "beretta": "Dual Berettas",
    "r8": "R8 Revolver", "revolver": "R8 Revolver", "r8revolver": "R8 Revolver",
    "mac10": "MAC-10", "mac": "MAC-10", "mp9": "MP9", "mp7": "MP7", "mp5": "MP5-SD", "mp5sd": "MP5-SD",
    "ump": "UMP-45", "ump45": "UMP-45", "bizon": "PP-Bizon", "ppbizon": "PP-Bizon",
    "galil": "Galil AR", "galilar": "Galil AR", "famas": "FAMAS", "aug": "AUG", "sg": "SG 553", "sg553": "SG 553",
    "krieg": "SG 553", "ssg": "SSG 08", "ssg08": "SSG 08", "scout": "SSG 08", "scar": "SCAR-20", "scar20": "SCAR-20",
    "g3sg1": "G3SG1", "nova": "Nova", "xm": "XM1014", "xm1014": "XM1014", "mag7": "MAG-7", "sawedoff": "Sawed-Off",
    "negev": "Negev", "m249": "M249", "zeus": "Zeus x27", "taser": "Zeus x27",
    "karambit": "Karambit", "kerambit": "Karambit", "butterfly": "Butterfly Knife", "butterflyknife": "Butterfly Knife",
    "kelebek": "Butterfly Knife", "kelebekbicak": "Butterfly Knife", "bfk": "Butterfly Knife", "baterflay": "Butterfly Knife",
    "m9": "M9 Bayonet", "m9bayonet": "M9 Bayonet", "m9bayo": "M9 Bayonet", "bayonet": "Bayonet", "bayo": "Bayonet",
    "flipknife": "Flip Knife", "flip": "Flip Knife!", "gutknife": "Gut Knife", "gut": "Gut Knife!",
    "huntsman": "Huntsman Knife", "falchion": "Falchion Knife", "bowie": "Bowie Knife", "shadowdaggers": "Shadow Daggers",
    "daggers": "Shadow Daggers", "shadow": "Shadow Daggers!", "navaja": "Navaja Knife", "stiletto": "Stiletto Knife",
    "talon": "Talon Knife", "ursus": "Ursus Knife", "nomad": "Nomad Knife", "skeleton": "Skeleton Knife",
    "survivalknife": "Survival Knife", "paracord": "Paracord Knife", "classicknife": "Classic Knife", "kukri": "Kukri Knife",
    "drivergloves": "Driver Gloves", "sportgloves": "Sport Gloves", "sport": "Sport Gloves!", "driver": "Driver Gloves!",
    "specialistgloves": "Specialist Gloves", "specialist": "Specialist Gloves!", "motogloves": "Moto Gloves",
    "moto": "Moto Gloves!", "handwraps": "Hand Wraps", "wraps": "Hand Wraps", "bloodhoundgloves": "Bloodhound Gloves",
    "bloodhound": "Bloodhound Gloves", "brokenfang": "Broken Fang Gloves!", "brokenfanggloves": "Broken Fang Gloves",
    "hydragloves": "Hydra Gloves", "spor": "Sport Gloves!", "sporeldiven": "Sport Gloves", "surucueldiven": "Driver Gloves",
    "motoreldiven": "Moto Gloves",
}
_WEAK = {k for k, v in WEAPONS.items() if v.endswith("!")}
_WEAPON_OF = {k: tuple(v.rstrip("!").split(",")) for k, v in WEAPONS.items()}

CATEGORY_RE = [
    ("Knives", r"\b(bicak\w*|bicag\w*|knife|knifes|knives|bcak\w*)\b"),
    ("Gloves", r"\b(eldiven\w*|gloves?|eldven\w*)\b"),
    ("Rifles", r"\b(tufe[kg]\w*|rifles?)\b"),
    ("Pistols", r"\b(tabanca\w*|pistols?)\b"),
    ("SMGs", r"\b(smgs?|smg\w{0,4}|hafif makineli\w*)\b"),
]
_CATEGORY_RE = [(k, re.compile(p)) for k, p in CATEGORY_RE]
CLASS_RE = [(re.compile(r"\b(sniper\w*|keskin nisanci\w*|durbunlu\w*)\b"), ("AWP", "SSG 08", "SCAR-20", "G3SG1")),
            (re.compile(r"\b(pompali\w*|shotguns?)\b"), ("Nova", "XM1014", "MAG-7", "Sawed-Off"))]

WEAR_RE = [
    ("Factory New", r"factory ?new|fac(tory)? ?new|fabrikadan (yeni )?cik\w*|fabrikadan yeni|fabrika (cikis|yeni)\w*|sifir ayar\w*"),
    ("Minimal Wear", r"minimal\w*( ?(wear|asin\w*))?|minimum wear|az (asin|yipran|kullanil)\w*"),
    ("Field-Tested", r"fi(el|le)d[ -]?test\w*|gorevde (kullanil|test)\w*|sahada test\w*"),
    ("Well-Worn", r"well[ -]?worn|cok (asin|yipran)\w*|\beskimis\w*"),
    ("Battle-Scarred", r"battle[ -]?scar\w*|savas(ta)? (gor|yipran|yaral|izi)\w*"),
]
_WEAR_RE = [(w, re.compile(r"\b(" + p + r")\b")) for w, p in WEAR_RE]
_SHORT_WEAR = {"fn": "Factory New", "mw": "Minimal Wear", "ft": "Field-Tested", "ww": "Well-Worn", "bs": "Battle-Scarred"}
_SHORT_WEAR_RE = re.compile(r"\b(fn|mw|ft|ww|bs)(?:'?(?:si|sini|sinin|sine|sinde|yi|ye|de|da|den|dan|nin|in|lik|ler|lar|leri|i|e|u|ya|yu|s|"
                            r"mi|li|den|te|ten|olan))?\b")
FLOATS = {"Factory New": (0.00, 0.07), "Minimal Wear": (0.07, 0.15), "Field-Tested": (0.15, 0.38),
          "Well-Worn": (0.38, 0.45), "Battle-Scarred": (0.45, 1.00)}

_NORMAL_RE = re.compile(r"\b((stat ?t?rac?k\w*|st'?(si|li)?) (olmayan|olmasin|degil|haric)|(st|stattrak)'?(siz|suz)|"
                        r"(non|without|not|no)[ -]?(stat ?t?rac?k|st)|normal (olan\w*|surum\w*|hal\w*|versiyon\w*|version|one)|"
                        r"normali|normalinin|normalini|stattraksiz\w*)\b")
_ST_RE = re.compile(r"\b(s?tat+ ?tra[ck]+\w*|statrak\w*|startrek\w*|stattarck\w*|statrack?\w*|satttrak|st(?:'?(?:si|sini|sinin|li|lisi|ler|i|yi|nin|sine|de))?)\b")
_SV_RE = re.compile(r"\b(souveni?r\w*|suvenir\w*|sovenir\w*|souvenier\w*|hatira\w*)\b")

PHASE_RE = [
    ("ruby", r"rub(y|i)\w{0,4}|yakut\w*"), ("sapphire", r"sap+h?ire\w{0,3}|safir\w*|safayr\w*"),
    ("black pearl", r"black ?pearl\w*|(kara|siyah) inci\w*|blek pirl"), ("emerald", r"emerald\w{0,4}|zumrut\w*"),
    ("phase 1", r"(phase|faz|pahse|p) ?1|1\.? ?faz\w*"), ("phase 2", r"(phase|faz|pahse|p) ?2|2\.? ?faz\w*"),
    ("phase 3", r"(phase|faz|pahse|p) ?3|3\.? ?faz\w*"), ("phase 4", r"(phase|faz|pahse|p) ?4|4\.? ?faz\w*"),
]
_PHASE_RE = [(k, re.compile(r"\b(?:" + p + r")(?:'?(?:si|in|un|e|u|i|un|nin|yi|ye|de|te|ten))?\b")) for k, p in PHASE_RE]

# Tek başına (silah yazılmadan) skin adı sayılmayacak günlük İngilizce sözcükler
AMBIGUOUS = set("""agent assault balance boom brother buddy control converter copper creep currents curse dart exposure focus
foundation fragments fragment framework garden handgun heat heist hunter hybrid imprint jungle justice knight leather magnitude
mechanism module momentum night nostalgia pilot plague predator prey propaganda prototype pulse ranger reactor reboot rebel riot
sacrifice seasons signal silver skulls slide solitude splash storm surveillance terrain transport traveler turf twist virus visions
wings traction tornado toxic uncharted directive dispatch downtown exchanger convoy commuter contractor charter caution shred slate
grip palm pine stained guardian monarch tread brass oceanic vice goo night dizzy drought duality torque control module caged turtle
panther picnic jaguar storm grinder charred heirloom antique marina atlas demolition outbreak origami tango vogue koi hive eco
inheritance connexion""".split())

# Skin adı aranırken atlanan sözcükler: nlu.COMMON + soru dili + İngilizce temel sözcükler
_EXTRA_STOP = set("""
fiyat price how much is are was the of and or vs versus with for from what whats which who when where why does do did can could
should would will it its it's this that these those there here in on at to by up down my me you your i a an be been get gets got
have has had need want looking give show tell list find any some all most least more less than under over above below between
around best top cheapest expensive cheap good bad better worse worth cost costs risk risky safe volume sold sales selling sells
sell buy bought paid profit loss rising falling drop dropped rise gain gainers losers week month year day today yesterday tomorrow
hot case case's cases market skin skins weapon knife knives glove gloves rifle pistol smg dollars dollar bucks usd eur tl lira
percent fee fees commission steam skinport site data fresh update updated forecast predict prediction trend trending history
rarity float wear pattern sticker stickers trade hold lock difference compare about explain mean means
kac kaca kactan kacadir kacti para fiyati fiyatlari fiyatini fiyatina eder etti ederi degeri deger nedir ne nasil neden niye hangi
hangisi hangisini hangisinin olsa olsun olursa olur alinir alayim satayim al sat tut mi mu mudur midir icin gibi kadar daha en cok az
bu su o bunun onun sunun peki ya bir iki uc dort bes alti yedi sekiz dokuz on yuz bin adet tane satiliyor satilir satildi gunde ayda
haftada son bugun dun yarin hafta ay yil gun yukselen dusen artan ucuz pahali ucuzu pahalisi arasi arasinda ustu altinda altindaki
arasindaki fark farki karsilastir kiyasla tahmin tahmini risk riski riskli oynak hacim hacmi likidite ilan ilani kasa kasadan koleksiyon
koleksiyonu nadirlik nadirligi nadir asinma asinmasi asinmalar pazar piyasa piyasasi skin skini skinleri skinler silah silahi bicak
eldiven tabanca tufek tavsiye oner onerir oneri benzer benzeri alternatif var yok varmi istiyorum lazim bakiyorum butce butcem komisyon
kesinti elime gecer kalir satarsam sattim aldim almistim karda zararda zarar kar kazanc kazandirir kesin garanti guvenli guncel veri
kere defa simdi su an suan hala nerede nereden ederse yapar yaptin soyle soylesene goster listele sirala bana sana beni seni kanka abi
hocam reis lutfen acaba sence bence yani iste simdilik haber gore gelir geliyor degisti degisir degisim artti dustu yukseldi cikti
cikar cikiyor gider ne kadarlik surer suruyor aralik araligi model surum surumu versiyon olani olanin olan olanlar diger digeri
digerinin ikinci ikincisi ikincisinin ilk ilki ucuncu ucuncusu baska baskasi yerine sadece yalniz ama fakat hem veya yoksa ile
bi cidden gercekten satis satisi satislari alis zam duser dusermi yukselir yukselirmi patlar coker mantikli iyi kotu guzel super hot
hacker ses renk renkli kirmizi mavi yesil mor sari pembe siyah beyaz ucuzlayan ucuzlamis pahalanan dusmus artmis yatirim yatirimlik
populer revacta moda trend liste ozet ozetle durum durumu konus selam merhaba tesekkur sagol evet hayir tamam ok okay yes no hi hello hey
thanks please i'm im id let lets see think know going happen next last recent currently right now still
""".split())


def _stop(word: str) -> bool:
    return word in nlu.COMMON or word in _EXTRA_STOP or word in nlu._KW_SET or word in ORDINARY


# --------------------------------------------------
# OKUNUŞ ANAHTARI: "redlayn" ve "redline" aynı anahtarı verir
# --------------------------------------------------

_PHON = [("ck", "k"), ("qu", "kv"), ("ph", "f"), ("gh", ""), ("sch", "s"), ("sh", "s"), ("ch", "k"), ("th", "t"), ("wr", "r"),
         ("kn", "n"), ("x", "ks"), ("q", "k"), ("w", "v"), ("z", "s"), ("dg", "g"), ("j", "g")]


def phonetic(text: str) -> str:
    """Sesli harfleri atıp ünsüzleri okunuşa yaklaştırır (Türk okunuşu ve İngilizce yazım aynı yere düşsün)."""
    t = re.sub(r"[^a-z0-9]", "", fold(text))
    t = re.sub(r"c(?=[eiy])", "s", t)
    for a, b in _PHON:
        t = t.replace(a, b)
    t = t.replace("c", "k")
    t = re.sub(r"[aeiouyh]", "", t)
    return re.sub(r"(.)\1+", r"\1", t)


# --------------------------------------------------
# SKİN DİZİNİ
# --------------------------------------------------

def _index():
    """Skin adı parçaları -> silah silah skinler. Katalog değişince yeniden kurulur (~10 ms)."""
    st = market_all._state
    hit = st.get("_anla")
    if hit is not None and hit["bases"] is st.get("bases"):
        return hit
    parts, by_token, by_phon, tok_phon, fuzzy, tok_fuzzy, weapons = {}, {}, {}, {}, {}, {}, {}
    catalog = st.get("catalog") or {}
    for name, base in (st.get("bases") or {}).items():
        gun = (catalog.get(name) or {}).get("weapon") or name.split("|")[0].replace("★", "").strip()
        info = weapons.setdefault(gun, {"category": (catalog.get(name) or {}).get("category"), "bases": []})
        info["bases"].append(name)
        if "|" not in name:
            continue
        tokens = tuple(market_all.normalize(name.split("|", 1)[1]).split())
        joined = "".join(tokens)
        part = parts.get(joined)
        if part is None:
            part = parts[joined] = {"joined": joined, "tokens": tokens, "bases": {}, "phon": phonetic(joined), "imp": 0}
            by_phon.setdefault(part["phon"], []).append(part)
            fuzzy.setdefault(joined[:1], []).append(part)
            for t in set(tokens):
                by_token.setdefault(t, []).append(part)
        part["bases"][gun] = name
        part["imp"] = max(part["imp"], base.get("importance") or 0)
    for t in by_token:
        tok_phon.setdefault(phonetic(t), []).append(t)
        tok_fuzzy.setdefault(t[:1], []).append(t)
    hit = {"bases": st.get("bases"), "parts": parts, "by_token": by_token, "by_phon": by_phon, "tok_phon": tok_phon,
           "fuzzy": fuzzy, "tok_fuzzy": tok_fuzzy, "weapons": weapons, "cache": {}}
    st["_anla"] = hit
    return hit


_SUFFIX_RE = re.compile(r"(?:larinin|lerinin|larini|lerini|larin|lerin|lari|leri|lar|ler|ndan|nden|dan|den|tan|ten|nin|nun|"
                        r"yla|yle|daki|deki|un|in|yi|yu|ya|ye|da|de|ta|te|si|su|li|lu|lik|luk|ni|nu|i|u|a|e|s)$")


def _stems(word: str):
    """Kelime + Türkçe eki atılmış hâlleri: "asiimovun" -> asiimovun, asiimov."""
    out = [word]
    for _ in range(2):
        m = _SUFFIX_RE.search(out[-1])
        if not m or len(out[-1]) - len(m.group()) < 3:
            break
        out.append(out[-1][:m.start()])
    return out


def _limit(n: int) -> int:
    return 0 if n < 5 else 1 if n < 8 else 2 if n < 14 else 3


def _match_whole(joined: str, last: str, idx, allowed) -> list:
    """Birleşik yazım skin adının tamamına uyuyor mu? [(puan, parça)]"""
    key = (joined, last, allowed)
    hit = idx["cache"].get(key)
    if hit is not None:
        return hit
    ok = lambda p: allowed is None or any(g in p["bases"] for g in allowed)
    out = []
    forms = [joined[: len(joined) - len(last)] + s for s in _stems(last)]
    for i, form in enumerate(forms):
        p = idx["parts"].get(form)
        if p and ok(p):
            out.append((10 - i * 0.2, p))
            break
    if not out:
        for i, form in enumerate(forms):
            lim = _limit(len(form))
            if lim:
                for p in idx["fuzzy"].get(form[0], ()):
                    if abs(len(p["joined"]) - len(form)) <= lim and ok(p):
                        d = nlu.edit_distance(form, p["joined"], lim)
                        if d <= lim:
                            out.append((8.6 - d * 0.6 - i * 0.2, p))
            ph = phonetic(form)
            lead = form[0] in "aeiou"      # "sikildi" ile "ice coaled": biri sesli harfle başlıyor, aynı ad değil
            if len(ph) >= (3 if allowed else 4) or (allowed and len(ph) == 2 and len(form) <= 5):
                for p in idx["by_phon"].get(ph, ()):
                    # Silah yazılmadıysa okunuş benzerliği tek başına yetmez ("kimsin" bir skin değildir)
                    if not allowed and len(ph) < 6 and (p["joined"][0] != form[0] or nlu.edit_distance(form, p["joined"], 3) > 3):
                        continue
                    if ok(p) and (p["joined"][0] in "aeiou") == lead and abs(len(p["joined"]) - len(form)) <= 3 + len(form) // 6:
                        out.append((8.0 - i * 0.2 - abs(len(p["joined"]) - len(form)) * 0.05, p))
                if len(ph) >= 6 and allowed and not out:
                    for p in {id(b["phon"]): b for g in allowed for b in _gun_parts(idx, g)}.values():
                        if abs(len(p["phon"]) - len(ph)) <= 1 and p["phon"][:1] == ph[:1] \
                                and nlu.edit_distance(ph, p["phon"], 1) <= 1:
                            out.append((6.5 - i * 0.2, p))
    if len(idx["cache"]) > 20000:
        idx["cache"].clear()
    idx["cache"][key] = out
    return out


def _gun_parts(idx, gun):
    key = ("gun", gun)
    if key not in idx["cache"]:
        idx["cache"][key] = [p for p in idx["parts"].values() if gun in p["bases"]]
    return idx["cache"][key]


def _match_token(word: str, idx) -> dict:
    """Kelime, çok kelimeli bir skin adının hangi kelimesine uyuyor? {katalog kelimesi: güven}"""
    key = ("tok", word)
    hit = idx["cache"].get(key)
    if hit is not None:
        return hit
    out = {}
    for i, form in enumerate(_stems(word)):
        if form in idx["by_token"]:
            out[form] = max(out.get(form, 0), 1 - i * 0.05)
    if not out and len(word) >= 4:
        for i, form in enumerate(_stems(word)):
            lim = 1 if len(form) < 8 else 2
            if len(form) >= 4:
                for t in idx["tok_fuzzy"].get(form[0], ()):
                    if len(t) >= 4 and abs(len(t) - len(form)) <= lim and nlu.edit_distance(form, t, lim) <= lim:
                        out[t] = max(out.get(t, 0), 0.8 - i * 0.05)
                    elif len(form) >= 4 and t.startswith(form):
                        out[t] = max(out.get(t, 0), 0.75)
            ph = phonetic(form)
            if len(ph) >= 2:
                for t in idx["tok_phon"].get(ph, ()):
                    if abs(len(t) - len(form)) <= 3:
                        out[t] = max(out.get(t, 0), 0.7 if len(ph) > 2 else 0.55)
    idx["cache"][key] = out
    return out


# --------------------------------------------------
# KONU (skin) BULMA
# --------------------------------------------------

@dataclass
class Subject:
    base: str | None = None
    wear: str | None = None
    variant: str | None = None
    phase: str | None = None
    weapon: str | None = None
    score: float = 0.0
    wrong_gun: tuple = ()        # "awp wild lotus": yazılan silahta bu skin yok
    others: tuple = ()           # aynı adlı skin başka silahlarda da var ve silah yazılmadı


@dataclass
class Segment:
    text: str
    tokens: list
    weapons: list = field(default_factory=list)
    category: str | None = None
    subject: Subject | None = None
    wear: str | None = None
    variant: str | None = None
    phase: str | None = None
    unknown: list = field(default_factory=list)
    rest: str = ""


_TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")
_SKIN_ALIAS = {"dlore": "dragonlore", "tt": "tigertooth", "ch": "casehardened", "mf": "marblefade", "gd": "gammadoppler",
               "kc": "killconfirmed", "hb": "hyperbeast", "fs": "fireserpent"}


def clean(message: str) -> str:
    text = unicodedata.normalize("NFKC", str(message or "")).replace("’", "'").replace("`", "'").replace("´", "'")
    text = re.sub(r"\b[Mm]aç(?!a)\w*", "futbol", text)      # "maç" sadeleşince MAC-10 sanılmasın
    return re.sub(r"\s+", " ", nlu.skin_phrases(text)).strip()


def parse_wear(f: str):
    """(aşınma, metin - aşınma)"""
    for wear, rx in _WEAR_RE:
        m = rx.search(f)
        if m:
            return wear, f[:m.start()] + " " + f[m.end():]
    m = _SHORT_WEAR_RE.search(f)
    if m:
        return _SHORT_WEAR[m.group(1)], f[:m.start()] + " " + f[m.end():]
    m = re.search(r"\b0[.,]\d{1,6}\b", f)
    if m and ("float" in f or "asinma" in f):
        v = float(m.group().replace(",", "."))
        return next((w for w, (a, b) in FLOATS.items() if a <= v < b), None), f[:m.start()] + " " + f[m.end():]
    return None, f


def parse_variant(f: str):
    m = _NORMAL_RE.search(f)
    if m:
        return "normal", f[:m.start()] + " " + f[m.end():]
    for name, rx in (("stattrak", _ST_RE), ("souvenir", _SV_RE)):
        m = rx.search(f)
        if m:
            return name, f[:m.start()] + " " + f[m.end():]
    return None, f


def parse_phase(f: str):
    for name, rx in _PHASE_RE:
        m = rx.search(f)
        if m:
            return name, f[:m.start()] + " " + f[m.end():]
    return None, f


def _find_weapons(tokens, taken):
    """[(konum, uzunluk, silahlar, zayıf_mı)]"""
    out, i = [], 0
    while i < len(tokens):
        best = None
        for n in (3, 2, 1):
            if i + n > len(tokens):
                continue
            words = [t.split("'")[0] for t in tokens[i:i + n]]
            if n > 1 and any(len(w) > 9 for w in words):
                continue
            joined = "".join(words)
            for form in _stems(joined) if n == 1 or len(words[-1]) > 3 else [joined]:
                if form in _WEAPON_OF and not (n == 1 and form == "57" and not re.fullmatch(r"57", tokens[i])):
                    best = (i, n, _WEAPON_OF[form], form in _WEAK)
                    break
            if best is None and n == 2 and len(joined) >= 8:      # "dezert eagle", "flip nayf"
                near = _PAIR_PHON.get(phonetic(joined))
                if near and near[0] == joined[0]:
                    best = (i, n, _WEAPON_OF[near], False)
            if best:
                break
        if best is None:
            w = tokens[i].split("'")[0]
            if len(w) >= 5 and not _stop(w):
                best = next(((i, 1, _WEAPON_OF[k], False) for form in _stems(w) if len(form) >= 5 for k in _LONG_GUNS
                             if k[0] == form[0] and nlu.edit_distance(form, k, 1 if len(k) < 8 else 2) <= (1 if len(k) < 8 else 2)
                             or (len(k) >= 6 and phonetic(form) == phonetic(k) and len(phonetic(k)) >= 4)), None)
        if best:
            out.append(best)
            i += best[1]
        else:
            i += 1
    return out


_PAIR_PHON = {phonetic(k): k for k in _WEAPON_OF if len(k) >= 8 and k not in _WEAK and len(phonetic(k)) >= 5}
_LONG_GUNS = [k for k, v in _WEAPON_OF.items() if len(k) >= 5 and k not in _WEAK]


def _is_doppler(base):
    return bool(base) and "doppler" in base.lower()


def parse_segment(f: str, inherit: "Segment | None" = None) -> Segment:
    """Mesajın (ya da karşılaştırmanın bir tarafının) skin, silah, aşınma, sürüm ve fazını bulur."""
    seg = Segment(text=f, tokens=[])
    seg.wear, body = parse_wear(f)
    seg.variant, body = parse_variant(body)
    phase, no_phase = parse_phase(body)
    for cat, rx in _CATEGORY_RE:
        if rx.search(body):
            seg.category = cat
            break
    if not re.search(r"(gloves|eldiven)", body) and seg.category is None:
        for rx, guns in CLASS_RE:
            if rx.search(body):
                seg.weapons = [guns]
                body = rx.sub(" ", body)
    tokens = seg.tokens = _TOKEN_RE.findall(body)
    if not skin_data():
        seg.rest = body
        return seg
    idx = _index()

    guns = _find_weapons(tokens, set())
    strong = [g for g in guns if not g[3]]
    # Zayıf silah sözcüğü ("flip", "sport") ancak başka silah yoksa ya da kategorisi yazıldıysa silahtır
    if strong:
        guns = strong
    elif guns and seg.category is None and len(tokens) > 3:
        guns = [g for g in guns if g[3] is False]
    used = {i for g in guns for i in range(g[0], g[0] + g[1])}
    allowed = tuple(dict.fromkeys(w for g in guns for w in g[2])) or None
    if allowed is None and seg.category and seg.category in ("Knives", "Gloves"):
        allowed = tuple(w for w, v in idx["weapons"].items() if v["category"] == seg.category)
    if allowed is None and inherit is not None and inherit.weapons:
        allowed = tuple(inherit.weapons[0])
    if guns:
        seg.weapons = [g[2] for g in guns] + seg.weapons

    vanilla = next((i for i, t in enumerate(tokens) if t in ("vanilla", "vanila", "vanilya")), None)
    if vanilla is not None and allowed:
        name = next((f"★ {g}" for g in allowed if f"★ {g}" in idx["bases"]), None)
        if name:
            seg.subject = Subject(name, seg.wear, seg.variant, None, name.strip("★ "), 9)
            seg.rest = " ".join(t for i, t in enumerate(tokens) if i not in used and i != vanilla)
            return seg
    best = _best_part(tokens, used, idx, allowed, bool(guns) or seg.category in ("Knives", "Gloves"))
    if (best is None or best[0] < 5) and allowed:
        # Yazılan silahta yok: aynı adlı skin başka silahta mı?
        free = _best_part(tokens, used, idx, None, False)
        if free and free[0] >= 7.4 and (best is None or free[0] > best[0] + 2.5):
            best = (*free[:3], True)
    span = ()
    if best and best[0] >= 3.2:
        score, part, span, foreign = best
        gun = _pick_gun(part, None if foreign else allowed, idx)
        others = tuple(g for g in part["bases"] if g != gun) if allowed is None else ()
        seg.subject = Subject(base=part["bases"][gun], weapon=gun, score=score, others=others,
                              wrong_gun=tuple(allowed) if foreign and guns else ())
        joined = part["joined"]
        if phase and not (phase in joined or phase.replace(" ", "") in joined):
            seg.phase = phase
    elif phase and allowed and any(w in idx["weapons"] and idx["weapons"][w]["category"] == "Knives" for w in allowed):
        # "karambit ruby": Doppler fazı tek başına da skini belirler
        kind = "Gamma Doppler" if phase == "emerald" or "gamma" in tokens else "Doppler"
        name = next((n for g in allowed for n in [f"★ {g} | {kind}"] if n in idx["bases"]), None)
        if name:
            seg.subject = Subject(base=name, weapon=name.split("|")[0].strip("★ "), score=8)
            seg.phase = phase
    elif phase:
        seg.phase = phase
    if seg.phase or (seg.subject is None and phase):
        rest_tokens = _TOKEN_RE.findall(no_phase) if not span else [t for i, t in enumerate(tokens) if i not in span]
        if span:
            rest_tokens = _TOKEN_RE.findall(parse_phase(" ".join(rest_tokens))[1])
        gun_words = {tokens[i] for i in used}
        seg.rest = " ".join(t for t in rest_tokens if t not in gun_words)
    else:
        seg.rest = " ".join(t for i, t in enumerate(tokens) if i not in used and i not in span)
    if seg.subject:
        seg.subject = replace(seg.subject, wear=seg.wear, variant=seg.variant, phase=seg.phase)
    else:
        seg.unknown = [t for i, t in enumerate(tokens) if i not in used and _unknown(t.split("'")[0])]
    return seg


ORDINARY = set("""site sitesi siteye siteden sayfa kimsin gercek gercekten ucretli ucretsiz burada buradan burasi satin alabilir python kod kodu
real really human robot first second third fourth quick never friend friends after morning player players keep start button back small long short crash graph record mother child front light araba orange
charge charges charged percentage percent world work works working open close help need want know tell find thing things people money game play
sorabilirim yapabilirsin alabilirim misin musun sen siz biz canim sikildi haber hava""".split())


def _unknown(w):
    if len(w) < 3 or w.isdigit() or re.fullmatch(r"\d+\w*", w):
        return False
    return not any(_stop(s) for s in _stems(w)) and nlu._fix_keyword(w) == w


def _pick_gun(part, allowed, idx):
    guns = [g for g in part["bases"] if allowed is None or g in allowed] or list(part["bases"])
    bases = idx["bases"]
    return max(guns, key=lambda g: (bases.get(part["bases"][g]) or {}).get("importance") or 0)


def _best_part(tokens, used, idx, allowed, has_gun):
    """En iyi skin adı eşleşmesi: (puan, parça, {token konumları}, False) ya da None."""
    words = [t.split("'")[0] for t in tokens]
    best = None

    def offer(score, part, span):
        nonlocal best
        rank = score + min(part["imp"], 8) * 0.08 + len(span) * 0.01
        if best is None or rank > best[4]:
            best = (score, part, span, False, rank)

    n_words = len(words)
    for i in range(n_words):
        for n in (4, 3, 2, 1):
            if i + n > n_words or any(j in used for j in range(i, i + n)):
                continue
            chunk = words[i:i + n]
            joined = "".join(chunk)
            if len(joined) < 3 and not (has_gun and joined in _SKIN_ALIAS):
                continue
            if n == 1 and joined in _SKIN_ALIAS and (has_gun or len(joined) > 3) and _SKIN_ALIAS[joined] in idx["parts"]:
                p = idx["parts"][_SKIN_ALIAS[joined]]
                if allowed is None or any(g in p["bases"] for g in allowed):
                    offer(9.5, p, {i})
                    continue
            stops = sum(_stop(w) for w in chunk)
            for score, p in _match_whole(joined, chunk[-1], idx, allowed):
                exact = score > 9
                if n == 1 and not has_gun and (joined in AMBIGUOUS or p["joined"] in AMBIGUOUS):
                    continue
                if stops and not exact and (stops == n or score < (7.5 if has_gun else 8.6)):
                    continue
                if stops == n and not (n > 1 and exact) and not (n == 1 and has_gun and exact and joined not in nlu.COMMON):
                    continue
                if n > 1 and not has_gun and stops * 2 >= n and p["tokens"] != tuple(chunk):
                    continue
                offer(score + (n - 1) * 0.4 + min(len(p["joined"]), 12) * 0.03, p, set(range(i, i + n)))

    # Adın bir bölümü: "dragon" -> Dragon Lore, "ak neon" -> Neon Rider
    hits = {}
    for i, w in enumerate(words):
        if i in used or len(w) < 3 or _stop(w) or any(_stop(s) for s in _stems(w)[1:2]):
            continue
        for tok, conf in _match_token(w, idx).items():
            if len(tok) < 3 or not has_gun and conf < 0.74:
                continue
            for p in idx["by_token"][tok]:
                if allowed is not None and not any(g in p["bases"] for g in allowed):
                    continue
                cur = hits.setdefault(p["joined"], [p, {}, set()])
                if conf > cur[1].get(tok, 0):
                    cur[1][tok] = conf
                    cur[2].add(i)
    for p, toks, span in hits.values():
        cover = sum(len(t) * c for t, c in toks.items()) / max(1, len(p["joined"]))
        if not has_gun and (cover < 0.45 or all(t in AMBIGUOUS or len(t) < 5 for t in toks) and len(toks) < 2):
            continue
        offer(7.6 * min(1.0, cover) + (0.8 if len(toks) > 1 else 0), p, set(span))
    return best[:4] if best else None


_checked = [0.0]


def warm() -> None:
    """Panel açılınca (cevap gönderildikten sonra) okuma dizinini hazırlar."""
    if skin_data():
        _index()


def skin_data() -> bool:
    """Piyasa dizini hazır mı? Dizinin tazeliği bir soruda bir kez denetlenir (her denetim veritabanına gider)."""
    st = market_all._state
    now = time.monotonic()
    if st.get("rows") is None or st.get("loaded_at") is None or now - _checked[0] > 1:
        try:
            market_all._load_index()
        except Exception:
            return False
        _checked[0] = now
    return bool(st.get("rows"))


# --------------------------------------------------
# TUTAR, ADET, DÖNEM, YÖN
# --------------------------------------------------

_NUM_WORDS = {"on": 10, "yirmi": 20, "otuz": 30, "kirk": 40, "elli": 50, "altmis": 60, "yetmis": 70, "seksen": 80, "doksan": 90,
              "yuz": 100, "bin": 1000, "bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9,
              "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "thousand": 1000, "ten": 10, "five": 5,
              "two": 2, "three": 3, "four": 4, "one": 1, "six": 6, "seven": 7, "eight": 8, "nine": 9, "sixty": 60, "eighty": 80}
_W = "|".join(sorted(_NUM_WORDS, key=len, reverse=True))
_CUR = r"(?:\$|dolar|dollar|usd|bucks|papel|tl\b|tl'|₺|lira|try\b|euro|eur\b|€|£)"
_WORDNUM_RE = re.compile(rf"\b((?:a )?(?:{_W})(?: (?:{_W}))*)(?= {_CUR})")
_COUNTNUM_RE = re.compile(r"\b(iki|uc|dort|bes|alti(?= (?:tane|adet))|yedi|sekiz|on|two|three|four|five|ten)(?= (tane|adet|skin|farkli|different|silah|bicak|knives))")


def _words_to_number(text):
    total = cur = 0
    for w in text.split():
        v = _NUM_WORDS.get(w)
        if v is None:
            continue
        if v in (100, 1000):
            cur = max(1, cur) * v
            if v == 1000:
                total, cur = total + cur, 0
        else:
            cur += v
    return total + cur


@dataclass
class Money:
    low: float | None = None        # dolar
    high: float | None = None       # dolar
    amount: float | None = None     # yazılan (ilk) tutar, yazıldığı birimde
    currency: str | None = None     # USD | TRY | other | None (birim yazılmadı)
    explicit: bool = False          # "altı / üstü / arası" yazıldı (yalın "100 dolara" değil)
    no_rate: bool = False           # TL yazıldı ama kur yok


_N = r"(\d+(?:[.,]\d+)*)\s*(k\b|bin\b)?"
_C = r"(\$|dolar\w*|dollars?|usd|bucks?|papel\w*|tl\w{0,4}(?!\w)|₺|lira\w*|try\b|euro\w*|eur\b|€|£|sterlin\w*|pounds?)"
_AMOUNT_RE = re.compile(rf"(?:([$₺€£])\s*)?(?<![\w.,]){_N}\s*'?(?:{_C})?")
_UPPER_RE = re.compile(r"(\balti\b|\baltinda|\baltindaki|\bunder\b|\bbelow\b|less than|cheaper than|\bmax\w*|maksimum|en (?:fazla|cok) [$₺]?\d|\bkadar\b|"
                       r"gecme[yzs]\w*|asma[yzs]\w*|up to|at most|butce\w*|budget|dan ucuz|den ucuz|sinir\w*|limit\w*|no more than|within)")
_LOWER_RE = re.compile(r"(# +(pahali|fazla|yuksek|yukari)|\bustu\b|\bustunde|\buzeri\b|\buzerinde|\bover\b|\babove\b|more than|at least|\ben az\b|\bmin\w*|dan pahali|den pahali|"
                       r"\bdan fazla|\bden fazla|starting from)")
_BETWEEN_RE = re.compile(r"(\barasi\w*|\baralig\w*|\bbetween\b|\brange\b|\bfrom\b)")
_BUDGETISH_RE = re.compile(r"(butce|budget|\bparam\b|dolarim|liram|harca|spend|have|var\b)")


def _currency(word, sign):
    w = (word or "") + (sign or "")
    if not w:
        return None
    if re.search(r"(₺|^tl|lira|try)", w):
        return "TRY"
    if re.search(r"(€|£|eur|sterlin|pound)", w):
        return "other"
    return "USD"


def prep_numbers(f: str) -> str:
    f = _WORDNUM_RE.sub(lambda m: str(_words_to_number(m.group(1))), f)
    return _COUNTNUM_RE.sub(lambda m: str(_NUM_WORDS[m.group(1)]), f)


def parse_money(f: str, rate=None, count=None) -> tuple[Money | None, str]:
    """(tutar sınırı, tutarı çıkarılmış metin). f: clean() + prep_numbers() çıktısı."""
    from .ai_engine import parse_number
    found = []
    for m in _AMOUNT_RE.finditer(f):
        sign, num, mult, word = m.groups()
        value = parse_number(num)
        if value is None:
            continue
        value *= 1000 if mult else 1
        if count is not None and value == count and not (word or sign):
            continue          # "en çok düşen 3 ak": 3 adettir
        found.append([m.start(), m.end(), value, _currency(word, sign), mult])
    if not found:
        return None, f
    has_cur = any(x[3] for x in found)
    ctx_words = _UPPER_RE.search(f) or _LOWER_RE.search(f) or _BETWEEN_RE.search(f) or _BUDGETISH_RE.search(f)

    def countish(x):   # "5 tane", "son 30 gun", "ilk 3", "top 5", "%10"
        if x[2] > 50 and re.match(r"\s*(skin|silah|bicak|kni|gloves|eldiven|ak\b|awp|m4|deagle|usp|glock)", f[x[1]:x[1] + 14]):
            return False      # "bütçem 300 bıçak bakıyorum": 300 adet değil tutardır
        after, before = f[x[1]:x[1] + 14], f[max(0, x[0] - 8):x[0]]
        return bool(re.match(r"\s*'?(tane|adet|skin|farkli|gun|hafta|ay\b|yil|saat|dakika|day|week|month|year|hour|min|x\b|%|. ?faz|different|"
                             r"silah|bicak|knives|knife|gloves|eldiven|ak\b|awp|m4|deagle|usp|glock|kasa|case|sayac)", after)
                    or re.search(r"(son|ilk|top|first|last|faz|phase|%|yuzde) ?$", before))
    pair = None
    for a, b in zip(found, found[1:]):
        mid = f[a[1]:b[0]]
        if re.fullmatch(r"\s*'?(?:[a-z]{0,3}\s*)?(-|–|ile|to|and|ve|dan|den|and \$|to \$|/|\.\.+|'?dan|'?den)?\s*[$₺]?\s*", mid) \
                and not countish(a) and not countish(b) and (a[3] or b[3] or _BETWEEN_RE.search(f)):
            if re.search(r"(-|–|ile|to|and|ve|dan|den|/|\.\.)", mid) or _BETWEEN_RE.search(f):
                pair = (a, b)
                break
    if pair:
        a, b = pair
        cur = b[3] or a[3]
        lo, hi = a[2], b[2]
        if b[4] and not a[4] and lo < hi / 1000 * 1000 and lo < 1000 and hi >= 1000:
            lo = lo * 1000 if lo * 1000 < hi else lo
        if lo > hi:
            lo, hi = hi, lo
        text = f[:a[0]] + " " + f[b[1]:]
        return _to_usd(Money(lo, hi, hi, cur, True), rate), text
    pick = next((x for x in found if x[3]), None)
    if pick is None and not has_cur and ctx_words:
        pick = next((x for x in found if not countish(x) and x[2] >= 1), None)
    if pick is None:
        return None, f
    text = f[:pick[0]] + " # " + f[pick[1]:]
    around = f[max(0, pick[0] - 22):pick[0]] + "0 # " + f[pick[1]:pick[1] + 26]
    money = Money(None, None, pick[2], pick[3])
    if _LOWER_RE.search(around) and not re.search(r"(\balti\b|under|below)", around):
        money.low, money.explicit = pick[2], True
    else:
        money.high = pick[2]
        money.explicit = bool(re.search(r"(\balti\b|altinda|under|below|less than|max|maks|en fazla|gecme|asma|up to|at most|kadar|ucuz)", around))
    return _to_usd(money, rate), text


def _to_usd(m: Money, rate):
    if m.currency == "TRY":
        if not rate:
            m.no_rate, m.low, m.high = True, None, None
        else:
            m.low = m.low / rate if m.low else m.low
            m.high = m.high / rate if m.high else m.high
    elif m.currency == "other":
        m.low = m.high = None
    return m


_COUNT_RE = re.compile(r"\b(?:(?:ilk|top|first|en iyi|best)\s+(\d{1,2})\b|(\d{1,2})\s*(?:(?:populer|popular|ucuz|cheap|pahali|iyi|good|best|expensive|farkli|different)\s+)?(?:tane|adet|farkli|different|skin\w*|silah\w*|bicak\w*|knives|"
                       r"gloves|eldiven\w*|x\b|items?|pieces|kasa\w*|cases?|ak\b|awp|m4\w*|usp|deagle|glock|karambit|tabanca\w*|tufek\w*|gainers|losers))")


def parse_count(f: str):
    m = _COUNT_RE.search(f)
    n = int(m.group(1) or m.group(2)) if m else None
    return n if n and 1 <= n <= 50 else None


def parse_period(f: str):
    if re.search(r"(\bbugun|\btoday|gunluk|\bdaily|son 24|24 ?(saat|s\b|h)|\bdun\b|dunku|yesterday|last day|gun icinde|1 gun)", f):
        return "24h"
    if re.search(r"(\b3 ay|uc ay|90 (gun|day)|3 month|three month|ceyrek|quarter)", f):
        return "90d"
    if re.search(r"(\b(bu|son|gecen|1|bir|last|this|past) (ay|month)\w*|\b30 (gun|day)|aylik|monthly|\bayda\b|\bay icinde|\bmonth\b|4 hafta)", f):
        return "30d"
    if re.search(r"(\b(1|bir|bu|son|gecen) yil|yillik|\byear|365|12 ay)", f):
        return "1y"
    if re.search(r"(hafta(?! ?son)|\bweek|\b7 (gun|day))", f):
        return "7d"
    return None


UP_RE = re.compile(r"(yuksel(?!ir|ecek|me ih)|\bart(an|is|ti|mis|iyor)|kazandir(an|di)|deger kazan|gainer|\bgain(ed|ing|s)?\b|\bris(en|ing|ers?)\b|\brose\b|"
                   r"went up|going up|pahalan(an|di|mis)|\bpump|\bucan(lar)?\b|\buctu|firlayan|firladi|zamlan|climb|\bcosan|\brally|cikanlar)")
DOWN_RE = re.compile(r"(\bdus(en|us|tu|mus|uyor|enler)|deger kaybe|kaybe(den|tti|ttir)|ucuzla|\binen|\bindi\b|\bdrop|\bfall(en|ing|ers?)|\bfell\b|\blos(er|ing|t)|"
                     r"went down|going down|\bdump|cakil(an|di)|gerile|\beriyen|\bcoken|\bcoktu|dipte|\bdeclin|getting cheaper|became cheaper)")
