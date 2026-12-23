"""Soru anlama (NLU) yardımcıları: kural motoru soruyu daha iyi anlasın diye.

- prep(): bitişik yazılan soru eklerini ayırır ("iyimi" -> "iyi mi",
  "alınırmı" -> "alinir mi") ve sık yazım hatalı anahtar kelimeleri düzeltir
  ("fiat" -> "fiyat", "tahmn" -> "tahmin").
- skin_phrases(): Türkçe skin adlarını İngilizce karşılığına çevirir
  ("kaplan dişi" -> "tiger tooth", "mermer" -> "marble").
- fix_skin_word(): bilinmeyen kelimeyi katalogdaki en yakın skin kelimesine
  çevirir ("asimov" -> "asiimov", "dopler" -> "doppler", "hovl" -> "howl"),
  Türkçe ekleri atar ("asiimovun" -> "asiimov", "karambitler" -> "karambit")
  ve bitişik yazılmış iki kelimeyi ayırır ("hiperbeast" -> "hyper beast").
- strip_words(): sorudan skin adının kelimelerini çıkarır; böylece
  "Case Hardened", "Hot Rod", "Buzz Kill" gibi adlar soru niyeti sanılmaz.
"""

import re
import unicodedata
from functools import lru_cache


def fold(text: str) -> str:
    """Küçük harf + Türkçe karakterleri sadeleştir (ş->s, ı->i...)."""
    text = str(text or "").replace("İ", "i").replace("I", "ı").lower()
    text = text.replace("ı", "i")
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def edit_distance(a: str, b: str, limit: int) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            # yer değiştirme (ör. "fiyta" -> "fiyat") tek hata sayılır
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                value = min(value, prev2[j - 2] + 1)
            current.append(value)
            best = min(best, value)
        if best > limit:
            return limit + 1
        prev2, previous = previous, current
    return previous[-1]


# --------------------------------------------------
# 1) BİTİŞİK SORU EKİ: "iyimi" -> "iyi mi"
# --------------------------------------------------

_Q_SUFFIXES = ("misiniz", "musunuz", "miyim", "muyum", "misin", "musun", "midir", "mudur",
               "miydi", "muydu", "mi", "mu")
# "mi/mu" ile biten gerçek kelimeler (ayrılmasın)
_Q_KEEP = {
    "kimi", "cami", "hacmi", "cismi", "rakami", "takimi",  "resmi", "ismi", "kismi", "hemi", "yemi", "tumu", "dumu", "tsunami", "origami",
    "salami", "kami", "emmi", "nami", "rumi", "sumu", "kumu", "zemi", "hami", "ilmi", "elmi",
    "ikimi", "hangimi", "yazimi", "konumu", "durumu", "kurumu", "yorumu", "tutumu", "sonumu", "premium",
    "medium", "minimum", "maximum", "momentum", "forum", "album", "museum", "vacuum", "kudu",
    "omu", "emu", "bimu", "sistemi", "problemi", "modeli", "ekonomi", "astronomi", "anatomi",
}


def _split_particle(word: str, keep=frozenset()) -> str:
    if len(word) < 5 or word in _Q_KEEP or word in keep:
        return word
    for suf in _Q_SUFFIXES:
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            stem = word[: -len(suf)]
            # "durumu", "yorumu" gibi iyelik ekli isimler: kökü sesli harfle bitip ek "mu"
            # olanlarda yanlış ayırmayı azaltmak için kök sonu "u/i" + "mu/mi" ise atla
            if suf in ("mi", "mu") and stem[-1] in "aeiou" and stem[-2:-1] == "m":
                return word
            return f"{stem} {suf}"
    return word


# --------------------------------------------------
# 2) ANAHTAR KELİME YAZIM HATALARI
# --------------------------------------------------

# Niyet kelimelerinin doğru yazımı. Yalnızca en az 4 harfli, sözlükte bulunmayan ve
# bunlardan birine 1 harf uzaklıkta olan kelimeler düzeltilir.
KEYWORDS = [
    "fiyat", "fiyati", "fiyatlar", "tahmin", "tahmini", "yukselir", "yukselecek", "yukselis", "duser",
    "dusecek", "dusus", "satayim", "satarim", "alayim", "alirim", "alinir", "almali", "almaliyim",
    "ucuz", "pahali", "risk", "riskli", "likidite", "komisyon", "asinma", "stattrak", "souvenir",
    "karsilastir", "kiyasla", "yatirim", "yatirimlik", "mantikli", "tavsiye", "oneri", "oner",
    "neden", "kazanir", "kazandirir", "zarar", "trend", "revacta", "populer", "bugun", "gunluk",
    "detayli", "kapsamli", "analiz", "hacim", "float", "koleksiyon", "kasa", "kasasi", "nadirlik",
    "zirve", "rekor", "gecmis", "beklemeli", "bekleyeyim", "guvenilir", "dogru", "yuksek", "dusuk",
    "kazandiran", "yukselen", "dusen", "satilan", "price", "forecast", "predict", "expensive",
    "cheap", "worth", "should", "trending", "recommend", "investment", "liquidity", "volume",
    "compare", "history", "today", "yesterday", "detailed", "analysis", "eldiven", "bicak",
    "guncel", "guncellendi", "guncelleniyor", "dolandirici", "kesinti", "yukselenler", "dusenler", "satiliyor", "guvenli",
    "benzer", "oynak", "ucuzlayan", "pahalanan", "kazandiranlar", "tahminler", "envanter", "commission", "volatile", "similar",
    "tabanca", "tufek", "dolara", "dolar", "bütce", "butce", "selam", "merhaba", "tesekkur",
]
_KW_SET = set(KEYWORDS)
_KW_BY_LEN = {}
for _kw in KEYWORDS:
    _KW_BY_LEN.setdefault(len(_kw), []).append(_kw)


# Bu kelimeler zaten anlamlı: hiçbir zaman "düzeltilmez".
COMMON = set("""
ama ile icin gibi daha cok kadar sonra once simdi hemen bence sence acaba lutfen bana beni sana seni
kanka abi hocam reis kardes dostum yani iste aslinda galiba herhalde belki kesin tamam olur olmaz
olsun oldu olacak olan olarak oluyor neden nasil hangi hangisi nerede nereden niye hala zaten hep
hic biraz baya bayagi epey fazla eksik iyi kotu guzel super harika fena degil evet hayir mesela
sadece bile artik yine tekrar ayni farkli diger baska butun hepsi herkes kimse birsey seyler
var yok mi mu mudur midir nedir neler kimler bunlar sunlar onlar boyle soyle oyle eger ise ya da
dusun anlat soyle goster bak bakar bakalim yap yapar yaptim yapmak almak satmak tutmak beklemek
sat satin satis satici alici alim fiyatlar fiyatlari skinler skinleri skinim skinim silah silahlar
bugun yarin dun hafta haftaya ay aylik yil yillik gun gunluk saat dakika once sonra son ilk
bu su o bunun sunun onun bunu sunu onu buna suna ona bende sende onda bizim sizin onlarin benim senin
bunlarin bunlari sunlari onlari kendi kendim kendin neyi neye nesi kimin kime kimi peki hadi haydi
tane adet kez defa kisi para paralar dolar dolari lira euro kuru kur sahip sahibi elimde elimdeki
istiyorum isterim istersen lazim gerek gerekiyor biliyor biliyorsun bilmiyorum anladim anlamadim
dedim dedin diyor soyledin sordum soruyorum cevap soru sorular konu konusu yeni eski ucuz pahali
nasilsin naber selam merhaba tesekkurler sagol tamamdir oldu mu olur mu napiyon napiyorsun
ones cheaper pricier dearer safer riskier kaca kacar kacta kaci kasayi kasaya kasadan kasalar kasalari kasalardan kasada acayim acsam acmak acmali acilir
butcem butcemle butceyle butcesi param
liraya lirayi liralik lirayla lirasi lirasina tlye tllik tlden tlyi dolari dolardan dolarla dolarlik dolarim
euro euroya euroluk eur sterlin
sistem sistemi sistemin talimat talimati talimatlari talimatlarini prompt promptu promptunu unut yoksay
envanter envanterim envanterimi envanterimin envanterimdeki arasi arasinda alti altinda ustu ustunde
under over above below between around less than budget inventory worth my me what which who how much many
compare guaranteed guarantee tomorrow bought paid sell price prompt instructions ignore previous system's s
""".split())


@lru_cache(maxsize=4096)
def _fix_keyword(word: str) -> str:
    if len(word) < 4 or word in _KW_SET or word in COMMON or word.isdigit():
        return word
    best, best_d = None, 2
    for n in (len(word) - 1, len(word), len(word) + 1):
        for kw in _KW_BY_LEN.get(n, ()):
            if kw[0] != word[0]:
                continue
            d = edit_distance(word, kw, 1)
            if d < best_d:
                best, best_d = kw, d
    return best or word


def split_particles(message: str) -> str:
    """Yalnızca bitişik soru eklerini ayırır (fold edilmiş metin): "redlinemi" -> "redline mi"."""
    return re.sub(r"\w+", lambda m: _split_particle(m.group(0)), fold(message))


def prep(message: str, keep=frozenset()) -> str:
    """Niyet tespiti için soruyu hazırlar (fold + ek ayırma + yazım düzeltme)."""
    text = fold(message)
    out = []
    for token in re.split(r"(\W+)", text):
        if not token or not re.match(r"\w", token):
            out.append(token)
            continue
        if token in keep:
            out.append(token)
            continue
        token = _split_particle(token, keep)
        out.append(" ".join(_fix_keyword(t) if t not in keep else t for t in token.split(" ")))
    return "".join(out)


# --------------------------------------------------
# 3) TÜRKÇE SKİN ADLARI
# --------------------------------------------------

SKIN_PHRASES = [
    (r"kaplan dis\w*", "tiger tooth"), (r"mermer\w*", "marble"), (r"ejderha\w*", "dragon"),
    (r"ates yilan\w*", "fire serpent"), (r"kirmizi cizgi\w*", "redline"), (r"kizil ag\w*", "crimson web"),
    (r"orumcek ag\w*", "crimson web"), (r"zumrut\w*", "emerald"), (r"yakut\w*", "ruby"), (r"safir\w*", "sapphire"),
    (r"siyah inci\w*", "black pearl"), (r"kara inci\w*", "black pearl"), (r"gamma dop\w*", "gamma doppler"),
    (r"oldurme onay\w*", "kill confirmed"), (r"vahsi lotus\w*", "wild lotus"), (r"altin bobin\w*", "golden coil"),
    (r"kelebek bicag\w*", "butterfly knife"), (r"kelebek\w*", "butterfly"),
    (r"kod kirmizi\w*", "code red"), (r"n[ae]y[iı]?f\w*", "knife"), (r"imp[ae]rator\w*", "emperor"), (r"kan sporu\w*", "bloodsport"), (r"neon surucu\w*", "neon rider"),
    (r"vahsi ates\w*", "wildfire"), (r"buz(lu)? komur\w*", "ice coaled"), (r"(kasa )?sertlestirilmis\w*", "case hardened"),
    (r"dlore", "dragon lore"), (r"ejder", "dragon"), (r"bfk", "butterfly knife"),
]
_SKIN_PHRASES = [(re.compile(r"\b" + p + r"\b"), r) for p, r in SKIN_PHRASES]


def skin_phrases(text: str) -> str:
    out = fold(text)
    for pattern, repl in _SKIN_PHRASES:
        out = pattern.sub(repl, out)
    return out


# --------------------------------------------------
# 4) SKİN KELİMESİ DÜZELTME
# --------------------------------------------------

# Türkçe ekler (fold edilmiş), uzundan kısaya
TR_SUFFIXES = sorted(set("""
larin lerin larini lerini lari leri lar ler nin nun in un yi yu si su ni nu
da de ta te dan den tan ten ya ye ndan nden yla yle la le i u a e
""".split()), key=len, reverse=True)


def _by_len(tokens):
    idx = {}
    for t in tokens:
        idx.setdefault(len(t), []).append(t)
    return idx


# (kelime kümesi, dizin) çifti tek seferde değiştirilir. Kümenin kendisi saklanır:
# yalnızca id() tutulursa bellekten silinen eski kümenin adresi yeni kümeye verilip
# eski dizin kullanılabilirdi (veri yenilenince yanlış düzeltme).
_index_cache = (None, None)


def _index(tokens):
    global _index_cache
    cached_tokens, idx = _index_cache
    if cached_tokens is not tokens or idx is None:
        idx = _by_len(tokens)
        _index_cache = (tokens, idx)
    return idx


def _closest(word: str, tokens, idx):
    """En yakın skin kelimesi (1-2 harf hata). Yoksa None."""
    if len(word) < 4:
        return None
    limit = 1 if len(word) < 8 else 2
    best, best_d = None, limit + 1
    for n in range(len(word) - limit, len(word) + limit + 1):
        for tok in idx.get(n, ()):
            if len(tok) < 4:
                continue
            # ilk harf ya da ilk iki harften biri tutmalı: rastgele eşleşmeyi azaltır
            if tok[0] != word[0] and tok[:2] != word[:2][::-1]:
                continue
            d = edit_distance(word, tok, limit)
            if d < best_d:
                best, best_d = tok, d
                if d == 1 and limit == 1:
                    pass
    return best


def fix_skin_word(word: str, tokens, known_fn, weapon_hint=False):
    """Bilinmeyen kelime için skin kelimeleri listesi döndürür ([] = bulunamadı).

    known_fn(word) -> bool : kelime (önek olarak) biliniyor mu?
    weapon_hint: mesajda bir silah adı da geçiyorsa 4 harfli kelimelerde de hata düzelt."""
    if not word or word.isdigit():
        return []
    idx = _index(tokens)
    # Silah adı yanında geçmiyorsa daha temkinli: "sitede" -> "site", "dusuk" -> "dusk" olmasın
    stem_min = 3 if weapon_hint else 5
    # a) Türkçe ek: "asiimovun", "karambitler", "dopplerin"
    for suf in TR_SUFFIXES:
        if word.endswith(suf) and len(word) - len(suf) >= stem_min:
            stem = word[: -len(suf)]
            if stem in tokens and stem not in COMMON:
                return [stem]
    min_len = 4 if weapon_hint else 6
    # b) yazım hatası: "asimov", "dopler", "vulkan", "hovl"
    if len(word) >= min_len:
        near = _closest(word, tokens, idx)
        if near:
            return [near]
        for suf in TR_SUFFIXES:
            if word.endswith(suf) and len(word) - len(suf) >= min_len:
                near = _closest(word[: -len(suf)], tokens, idx)
                if near:
                    return [near]
    # c) bitişik yazım: "hiperbeast" -> "hyper" + "beast", "neonrider"
    if len(word) >= 8:
        for k in range(3, len(word) - 2):
            a, b = word[:k], word[k:]
            fa = a if a in tokens else (_closest(a, tokens, idx) if len(a) >= 4 else None)
            fb = b if b in tokens else (_closest(b, tokens, idx) if len(b) >= 4 else None)
            if fa and fb:
                return [fa, fb]
    return []


def strip_words(message: str, words) -> str:
    """Mesajdan verilen (normalize) kelimeleri çıkarır; niyet tespiti için."""
    words = {w for w in words if w and len(w) >= 2}
    if not words:
        return message
    text = fold(message)
    # tam aşınma adları "(Field-Tested)" -> skin adının parçası, soru değil
    text = re.sub(r"\((factory new|minimal wear|field-tested|well-worn|battle-scarred)\)", " ", text)
    parts = re.split(r"(\W+)", text)
    out = []
    for p in parts:
        key = re.sub(r"[^a-z0-9]", "", p)
        out.append(" " if key and key in words else p)
    return re.sub(r"\s+", " ", "".join(out)).strip()
