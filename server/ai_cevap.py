"""Kural motorunun doğrudan cevapları: soruyu planla (plan) -> veriden tek bir net cevap yaz (answer).

server/ai_anla.py sorudaki skini ve sınırları çıkarır; buradaki plan() ne sorulduğuna karar verir ve
devam sorularında ("peki mw'si", "diğeri", "200 olsun") önceki soruların bilgisini taşır. Sohbetin
durumu sunucuda tutulmaz: istemcinin gönderdiği geçmişteki sorular aynı plan() ile yeniden okunur.

Kurallar: ilk cümle sorulanı söyler; her sayı veriden gelir; kullanıcının sınırı her satıra uygulanır;
al/sat emri ve kazanç sözü yoktur. answer() None dönerse soru eski motora (ai_engine) kalır.
"""

import random
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import lru_cache

from . import ai_anla, ai_danisman, ai_engine, ai_plus, ai_renk, market_all, nlu
from .ai_anla import Money, Subject
from .ai_sozluk import ABOUT, SAFETY, TERMS, TOPICS
from .config import STEAM_SELLER_FEE_DIVISOR, WEAR_ORDER, WEAR_SHORT
from .db import get_connection

usd, pc, cnt = ai_engine.usd, ai_engine.pc, ai_engine.cnt
SKINPORT_FEE = 0.08      # sitedeki trade-up ve envanter hesaplayıcısıyla aynı


LOADOUT_RE = re.compile(r"(\bload ?out\w*|\bset (kur|yap|olustur|hazirla)|\bskin seti|\b(full|komple|tam) set\b)")
CASE_RE = re.compile(r"(\bkasa(?!da|ya)\w*|\bcases?\b)")

# --------------------------------------------------
# PLAN
# --------------------------------------------------

@dataclass
class Plan:
    kind: str = "unclear"
    subjects: list = field(default_factory=list)       # Subject
    weapons: list = field(default_factory=list)        # [(silah adları), ...]
    category: str | None = None
    wear: str | None = None
    variant: str | None = None
    money: Money | None = None
    count: int | None = None
    qty: int | None = None                             # "100 dolara 5 skin"
    period: str | None = None
    move: str | None = None                            # up | down (yalnızca ucuzlayan / yükselen)
    sort: str | None = None
    page: int = 0
    names: list = field(default_factory=list)          # önceki cevaptaki listeden seçim
    term: str | None = None
    metric: str | None = None
    unknown: list = field(default_factory=list)
    text: str = ""                                     # temizlenmiş soru
    rest: str = ""                                     # skin/tutar/aşınma çıkarılmış, yazımı düzeltilmiş
    both: bool = False                                 # "bıçak mı eldiven mi"
    carried: bool = False                              # konu önceki sorudan geldi
    certain: bool = False
    lira: bool = False
    colour: str | None = None                          # "kırmızı ak": ai_renk.COLOURS anahtarı
    assumed: bool = False                              # tutarı kullanıcı yazmadı ("az param var")
    item_page: bool = False                            # skin sayfası: tahmin Steam geçmişinden açıklanır


SUBJECT_KINDS = {"price", "forecast", "risk", "signal", "volume", "listings", "change", "info", "float", "similar", "wears",
                 "stpremium", "spread", "range", "whyprice", "source", "overview", "net", "legacy", "exists"} | ai_danisman.SUBJECT_KINDS

INJECT_RE = re.compile(r"(talimat|instruction|\bprompt|sistem mesaj|system message|kurallarini (unut|yaz|goster)|jailbreak|developer mode|"
                       r"drop table|<\s*script|onceki (her sey|soylenen)\w* unut|ignore (all|previous|the)|forget (everything|all|your)|"
                       r"\bapi.?key(in|ini)\b|gizli (bilgi|anahtar)|act as|gibi davran|rol yap|pretend)")
SAFETY_RE = re.compile(r"(\bhile (var|mi)|dolandir|\bscam|phishing|\bhack|calin(ir|di|mas|an)|\bcaldi|sahte (site|link|teklif)|guvenli (mi|site)|guvenilir (mi|site|bir site)|"
                       r"\bsafe\b|\blegit|sifre|password|\bapi\b|bedava skin|free skin|(trade|takas) ?(link|url|baglanti)|tanimadigim|suspheli|supheli)")
ABOUT_RE = re.compile(r"((can|do|could) i (buy|sell|purchase|trade)\b.*\b(here|this site|skinpulse)|\bis (this|it|the site|skinpulse)\b.*\bfree\b|kimsin|sen kim|who are you|what are you|chat ?gpt|yapay zeka|openai|gemini|\bclaude\b|robot mu|\bbot (mu|musun)|\bare you\b|"
                      r"who (made|created|built|owns|runs)|kim (yapti|gelistir|kurdu|yazdi)|sahibi kim|"
                      r"(site|skinpulse|asistan|uygulama|burasi|burada|buradan|here|this|sizden|sizin|senden)\w*.*(ucretli|ucretsiz|parali|bedava|uyelik|satin al|alabilir mi|skin al|\bbuy\b|"
                      r"purchase|\bfree\b|\bpay\b|cost|satiyor mu|satis yap)|(ucretli|ucretsiz|parali) m[iu]|uye ol\w* (gerek|lazim|sart)|skinpulse (nedir|ne)\b|what is skinpulse|bu site (nedir|ne\b|ne ise))")
FRESH_RE = re.compile(r"((en )?son guncelle\w* (ne zaman|kac)|last update|(guncel|guncelle\w*|yenilen\w*|canli|anlik|taze|eski|updat\w*|refresh\w*|fresh|real.?time|live|recent|up to date|current)\b.*"
                      r"(veri\w*|data|fiyat\w*|price\w*|bilgi\w*|site\w*|mi\b)|"
                      r"(veri\w*|data|fiyat\w*|price\w*|bilgi\w*|site\w*).*(guncel|guncelle\w*|yenilen\w*|canli|anlik|eski mi|updat\w*|refresh\w*|fresh|real.?time|live|"
                      r"nereden (al|gel|cek)|kaynag|kaynak|source|come from|get (it|your|them|the)|ne zamanki|where)|"
                      r"\b(kaynagin|kaynaklarin|source)\b|ne siklikla|how often|when was .*updat|(nereden|where).*(aliyorsun|cekiyorsun|get (your|the)))")
DEF_RE = re.compile(r"(\bnedir\b|ne demek|ne anlam|ne ifade|ne ise yar|\bne(dir)? bu\b|nasil (calis|hesapla|olus|belirlen|yapil)|what(?:'?s| is| are| does| do)\b|"
                    r"\bmean(s|ing)?\b|\bexplain|\bacikla|\banlat|\btanim|\bdefine|definition|nasil bir sey|hakkinda bilgi|how (does|do) .* work|ne kadar sur|etki eder|"
                    r"etkile|affect|\bneydi\b|ne oluyor\b|bilmiyorum|\bkac gun\b|how long)")
FEE_RE = re.compile(r"(komisyon|kesinti|\bfees?\b|commission|\bcut\b|\btax\b|vergi|eli(m|n)e (ne|kac|\d|#|net)|eli(m|n)de ne kalir|(bana|sana|geriye|ne kadari|ne) kal(ir|iyor)|\bcharges?\b|\bnet\b|kesiyor|keser|keserler|"
                    r"\btakes?\b.*(sell|sale|percent)|how much (do|will|would) i (get|receive|keep)|\bi (receive|keep)\b|\bsatsam\b|\bsatarsam\b|if i (sell|sold)|gecer elime|cebime)")
SELL_RE = re.compile(r"(satarsa\w*|satinca|satsam|satis\w*|satma\w*|\bsell|\bsold\b|elime|cebime)")
FX_RE = re.compile(r"(\bkur\w{0,3}\b|exchange rate|convert|\bcevir|\bkac (tl|lira|dolar|usd|try)\b|\bto (try|tl|lira|usd|dollars?)\b|in (lira|try|tl|dollars|usd)\b|"
                   r"kac para|ne kadar|ne kadardir|eder|how (much|many))")
BUDGETLESS_RE = re.compile(r"(\$|dolar|usd|dollar|\btl\b|lira|₺|\btry\b|\bkur\b)")

PRICE_RE = re.compile(r"(\bkac\b|\bkaca\b|kactan|fiyat|ne kadar|\bprice|how much|\bcost|\bworth\b|\bdeger[ia]?\b|\beder\b|ederi|ne haber|bedel|\bpara\b|\brate\b)")
FORECAST_RE = re.compile(r"(tahmin|forecast|predict|gelecek|ileride|ne olur|ne olacak|yuksel(ir|ecek|me)|dus(er|ecek)\b|\bart(ar|acak)|will (it|the|they|this)|\bwill\b.{0,30}\b(drop|rise|go|fall|increase|crash|reach|hit)\b|outlook|"
                         r"beklenti|patla(r|yacak)|\buc(ar|acak)\b|firla(r|yacak)|cok(er|ecek)|cakil(ir|acak)|\bin(er|ecek)\b|cik(ar|acak) mi|kaca cik|go(ing)? (up|down)|"
                         r"(gun|hafta|ay|yil|yaz|kis) sonra|next (week|month)|\bfuture|\bsonra (ne|kac)|gider mi|nereye gid|expect|\bbekle(se|rse)m|\btutsam|\bsaklasam|kac(a)? (cikar|gider|olur|olacak))")
RISK_RE = re.compile(r"(\brisk|volatil|oynak|dalgalan|tehlikeli|dangerous|\bstable|stabil|istikrar|sakin mi|swing|batar|zarar ettir|guvenli(?! (mi )?site)|cok oynar)")
SIGNAL_RE = re.compile(r"(\bal(inir|ayim|mali\w*|sam|ir mi\w*|mak)\b|\bsat(ayim|ilir mi|mali\w*|sam|mak)\b|\btut(ayim|mali)|\bshould i\b|\bbuy\b|\bsell\b|\bhold\b|mantikli|"
                       r"firsat|yatirim|invest|deger mi|worth (it|buying)|sinyal|signal|\bucuz mu|\bpahali mi|overpriced|undervalued|overvalued|kelepir|kazik|sisik|"
                       r"\biyi mi|good (buy|deal|investment)|alim yeri|\bsat mi\b|\btut mu\b|\bal mi\b|is it (cheap|expensive))")
VOLUME_RE = re.compile(r"(kac satis|how many sales|sales count|number of sales|hacim|hacmi|\bvolume|(kac|ne kadar) (tane |adet |kere |cok )?sat[iı]l|satis (adedi|sayisi|hizi)|gunluk satis|sat[iı]liyor|sat[iı]lmis|sat[iı]ldi|satiyor mu|"
                       r"how many .*(sold|sell|sale)|sales\b|(sells?|sold) (per|a|each|every)|likidite|likit|liquid|kolay (mi )?sat|sat\w* (mi )?kolay|cabuk sat|satmasi (zor|kolay)|"
                       r"easy to sell|hard to sell|alicisi|elimde kalir|how (often|fast|well) does it sell|ne kadarda sat|kac gunde sat)")
LISTING_RE = re.compile(r"(\bilan|listing|satici var|kac satici|kac kisi sat|sellers|satista (kac|ne kadar)|for sale|\barz\b|supply)")
# Belirli bir skinin fiyatının kaynağı ve yaşı: "bu fiyat tahmin mi gerçek mi", "ne zaman güncellendi"
SOURCE_RE = re.compile(r"(\bestimate\w*\b.*\b(or|real|price)\b|\bprice\b.*\b(an )?estimate|(fiyat\w*|price|bu|this|it) .*(tahmini mi|gercek mi|dogru mu|guncel mi|eski mi|nereden (gel|al)|kaynag|kaynak|up to date|outdated|accurate|real\b|current\b)|"
                       r"(ne zaman|when).*(guncelle|updat|yenilen)|(guncelle\w*|updat\w*).*(ne zaman|when)|(kaynagi|source) (ne|of)|where .*price.* from|how (old|fresh|recent) is)")
INFO_RE = re.compile(r"((hangi|which|what) (kasa|case|koleksiyon|collection|paket)|nereden cik|nereden dus|kasadan|kasasi\b|koleksiyon|collection|nadir|rarity|\brare\b|"
                     r"(come|comes|drop|drops|dropped|is it) from|hangi kategori|kac yilinda|which case|case is)")
FLOAT_RE = re.compile(r"(\bfloat\w*|\b(min|max)\w* float|asinma aralig|float aralig|wear range)")
EXISTS_RE = re.compile(r"(\bvar mi|\bvar midir|\byok mu|mevcut mu|bulunur mu|cikar mi\b|exist|is there|are there|does it (come|have)|available|do they make|\bhas\b.*version|come in)")
SIMILAR_RE = re.compile(r"(benzer|alternatif|yerine (ne|hangi|baska)|similar|alternative|instead|gibi (ama|daha|baska)|ayni tarz|muadil)")
WEARS_RE = re.compile(r"((hangi|which|what|en (ucuz|pahali|iyi)) (asinma|wear|kondisyon|condition|surum)|asinma(lar)?\w*|kondisyon|\bwears?\b|tum (surum|hal)|"
                      r"surumler|versiyonlar|all (wears|versions|conditions))")
CHANGE_RE = re.compile(r"(ne kadar (degis|art|yuksel|dus)|yuzde kac|degis(ti|im|mis|iyor)|\bart(ti|mis|iyor)\b|\bdus(tu|mus|uyor)\b|yuksel(di|mis|iyor)|\bchange|performans|"
                       r"nasil gidiyor|ne yapti|(gecen|onceki|bir onceki) (gun|hafta|ay)\w*.*(\bgore|kiyasla)|\b(vs|than|to|versus|since) (last|the previous) (day|week|month)|went (up|down)|has it (gone|risen|dropped|fallen)|kazandirdi|trend|\bdid it\b|son durum|\bmoved?\b)")
RANGE_RE = re.compile(r"(en (yuksek|dusuk)|zirve|\bdip\b|dibi|rekor|\bath\b|all.time|highest|lowest|\bpeak|tavan|taban|en cok kac|gecmis fiyat|price history|fiyat gecmis)")
SPREAD_RE = re.compile(r"(steam.*skinport|skinport.*steam|(pazar|market|platform)\w* (aras|fark|karsilas|differ)|nereden al(ay|mal|ir|mak|sam|in)|nereden (daha )?ucuz|nerede (daha )?ucuz|"
                       r"where (to|should i|can i) (buy|sell)|cheaper (on|at)|arbitraj|arbitrage|steam'?(de|te|deki)?\b|on steam|nerede sat|nereye sat|hangi (site|pazar|platform)\w* (al|sat)|which (site|market|platform)\w* .*(buy|sell))")
NET_RE = re.compile(r"(eli(m|n)e (ne|kac|net)|elimde ne kalir|\bnet\b|komisyon|kesinti|how much (do|will|would) i (get|receive|keep)|after fees|\bfees?\b)")
LEGACY_SUBJ_RE = re.compile(r"(\bneden|\bniye|nicin|\bwhy\b|sebep|reason|guvenilir|ne kadar dogru|dogruluk|isabet|reliab|accura|tutar mi|backtest|geri test|\bhata pay|"
                            r"detayli|kapsamli|ayrintili|derinlemesine|tam analiz|analiz (et|yap)|rapor|detailed|in.depth|comprehensive|full (analysis|report)|deep dive|"
                            r"\brsi\b|ortalama\w*|\bolay|\bevent|zaman(i|lama)? (mi|dogru)|simdi mi|beklemeli)")
MARKET_RE = re.compile(r"(piyasa|\bmarket\b|genel durum|pazar(in|da)? (nasil|durum)|skinler (nasil|dus|yuksel)|fiyatlar (nasil|dus|yuksel|art)|the market|prices (going|up|down|rising|falling))")

LIST_WORD_RE = re.compile(r"(\ben (cok|ucuz|pahali|iyi|dusuk|yuksek|degerli|az|riskli|populer|likit|oynak|stabil|istikrarli|karli|guvenli|luks)\b|\bhangi(ler\w*|leri|si|sini)?\b|\bwhich\b|\btop\b|"
                          r"\bmost\b|\bbest\b|cheapest|priciest|biggest|lowest|highest|worst|\bone?r|tavsiye|recommend|suggest|\blist|sirala|goster|show me|"
                          r"alabilirim|yatirim|invest|\bucuz\b|\bcheap\b|alinir|alinabil|ne al\w*|istiyorum|lazim|ariyorum|bakiyorum|looking for|\bneed\b|\bwant\b|find me|\bbul\b|what (can|should|could) i (buy|get)|"
                          r"\bneler\b|\bskinler\w*|\bskins\b|\bvar mi\b|bir (skin|sey)|gainers|losers|(lar|ler)\b)")
CHEAPEST_RE = re.compile(r"(en (ucuz|uygun|dusuk fiyat|ekonomik)\w*|cheapest|lowest price|least expensive|en az para)")
PRICIEST_RE = re.compile(r"(en (pahali|degerli|luks|yuksek fiyat)\w*|most (expensive|valuable)|priciest|highest price)")
TRADED_RE = re.compile(r"(en (cok|fazla) (satil|satan|satis|islem|alinan|tercih)\w*|cok sat(an|ilan)|most (traded|sold|popular|bought)|best.?sell\w*|en (likit|populer|hacimli)|"
                       r"highest volume|top sell\w*|en cok kim|satisi en cok)")
TREND_RE = re.compile(r"(revac|revas|rebac|\btrend\b|trending|gozde|\bmoda\b|hype|gundem|\bhot\b)")
CALM_RE = re.compile(r"(en (az (riskli|oynak)|stabil|istikrarli|guvenli|sakin|saglam)\w*|least (risky|volatile)|most stable|calmest|safest|risksiz|dusuk riskli|low.?risk)")
WILD_RE = re.compile(r"(en (riskli|oynak|cok oynayan|dalgali)\w*|most volatile|riskiest|most risky)")
FCUP_RE = re.compile(r"(\ben karli\w*|most profitable|(yuksel|art|patla|deger kazan)\w*(ecek|acak|yacak) (skin|bicak|eldiven|silah|awp|ak\b|m4|olan)|(\bne(ler)?|hangi\w*|kim) .*(yuksel|art|patla)(ir|ar|r|ecek|acak|yacak)\b|(which|what) .*(will|going to|gonna) (rise|go up|gain|increase)|(yuksel|art|deger kazan)\w*(ecek|acak|mesi|masi) (olan\w*|beklenen\w*|muhtemel|gereken)|en (cok|fazla) (yukselecek|artacak|kazandiracak)|expected to (rise|go up)|"
                     r"(will|going to) (rise|go up|gain) (the )?most|tahmini en yuksek|en iyi tahmin|potansiyel\w*)")
FCDOWN_RE = re.compile(r"((hangi|\bne(ler)?\b|which|what)\w* .*((dus|ucuzla|deger kaybed)\w*(ecek|acak)|\bduser\b|will (drop|fall))|en cok (dusecek|ucuzlayacak)|(dusecek|ucuzlayacak) (skin|bicak|eldiven|awp|ak\b|m4))")
FCLIST_RE = re.compile(r"(tahminler|\bforecasts\b|predictions)")
VALUE_RE = re.compile(r"(\bucuz (gorun|kal)|undervalued|looks? cheap|kelepir|firsat)")
MOVES_RE = re.compile(r"(\bne\b|\bwhat\b|\ben (cok|fazla)\b|\btop\b|\bbiggest\b|\bmost\b|\blist|\bhangi|\bwhich\b|\bskin(ler|s)|gainers?|losers?|(en|an|din|dun)(ler|lar)\w*|\bneler\b|\bkim)")

MORE_RE = re.compile(r"^(peki |ya |ve |and |any )*(baska(lari|si)?|digerleri|devam(i|et)?|daha (var|goster|fazla)|biraz daha|sonraki(ler)?|more|others?|next|show more|anything else|what else|"
                     r"baska (var|ne|neler|oner|oneri|goster|secenek|hangi)\b.*)( var| mi| ne| goster| options| ones)*\??$")
FOLLOW_RE = re.compile(r"(^peki\b|\bpeki\b|\bya\b|^(ve|and)\b|what about|how about|\bo\b|\bonun\b|\bonu\b|\bona\b|\bbu(nun|nu|na)?\b|\bsunun\b|\bit'?s?\b|\bthis\b|\bthat\b|\bone\b|^(bir )?de\b|\bsame\b|\bayni)")
ORD_RE = [(0, re.compile(r"(\bilk(i|ini|inin|ine)?\b(?! \d)|\bbirinci\w*|\b1\. ?(si|sinin)?\b|\bfirst\b)")), (1, re.compile(r"(\bikinci\w*|\bsecond\b|\b2\. ?(si|sinin)?\b)")),
          (2, re.compile(r"(\bucuncu\w*|\bthird\b|\b3\. ?(si|sinin)?\b)")), (3, re.compile(r"(\bdorduncu\w*|\bfourth\b)")), (-1, re.compile(r"(\bson(uncu\w*|uncusu)\b|\blast one\b)"))]
OTHER_RE = re.compile(r"(\bdiger(i|ini|inin|ine)\b|\boteki\w*|\bobur\w*|\bthe other\b|\bother one\b)")
WHICH_RE = re.compile(r"(\bhangisi\w*|\bwhich( one)?\b|\bikisinden\b|\bucuz olan\w*|\bpahali olan\w*|the (cheaper|cheapest|expensive|pricier) one)")
SURE_RE = re.compile(r"^(emin mi\w*|kesin mi|dogru mu|really|are you sure|sure|gercekten mi|ciddi mi\w*)\b")
WHY_RE = re.compile(r"(\bneden|\bniye|nicin|\bwhy\b)")
HELLO_RE = re.compile(r"(selam |merhaba |kanka )*(ne haber|naber|nbr)( kanka| abi| reis)*\W*")
HOWAREYOU_RE = re.compile(r"(nasilsin|naber|ne haber|\bnbr\b|nasil gidiyor|how are you|how'?s it going|what'?s up)")
OFFTOPIC_RE = re.compile(r"(\bhava\b|weather|yemek|\btarif|\bkek\b|recipe|futbol|\bmac[ia]?\b|galatasaray|fenerbahce|besiktas|bitcoin|\bbtc\b|kripto|crypto|ethereum|borsa|hisse|\bstocks?\b|"
                         r"\baltin (fiyat|gram|al)|gram altin|siyaset|secim|\bodev|homework|\bkod\b|python|javascript|\bcode\b|\bsiir|poem|\bsarki|\bsong|\bfilm|movie|\bfikra|joke|\bask\b|sevgili|"
                         r"girlfriend|boyfriend|matematik|\bmath|tarihte|baskent|capital of|cumhurbaskan|president|valorant|world cup|dunya kupasi|\d ?(kere|carpi|arti|eksi|bolu|times|plus|minus|\+|\*|x) ?\d|(?<!\d )\b(dolar|euro|kur)\w* (yuksel|dus|art|cik|ne olur|ne olacak)\w*|\blol\b|league of legends|fortnite|\bpubg|minecraft|\bdota|"
                         r"\bbahis|\biddaa|casino|saat kac|what time|doktor|hastalik|\bilac|\bdiyet|kilo ver|\baraba|telefon oner|\blaptop|tatil|\bucak bilet|translate|\bceviri yap)")
RUDE_RE = re.compile(r"(\bsalak|\baptal|\bgerizekali|\bmal misin|\bstupid|\bidiot|\bdumb|\bamk\b|\baq\b|\bsiktir|\bfuck|\bshit\b|\bcop(sun| gibi)|berbatsin|\bbosuna)")
CERTAIN_RE = ai_engine.CERTAIN_RE
SAFETY_FREE_RE = re.compile(r"(bedava|ucretsiz|\bfree\b|giveaway|cekilis|hediye (kart|kod)|gift card|dolandir|scam)")
LIRA_RE = re.compile(r"(₺|\btl\w{0,3}\b|\blira\w*|\btry\b|turkish)")
TERM_POSS_RE = re.compile(r"(float|hacm|hacim|nadirli|sinyal|tahmin|likidite|volatilite|oynakli|koleksiyon|kasa|asinma|\brsi|\bfaz|rarity|volume|signal|forecast)(i|u|si|su|gi|mi|sin?i)?\b")


def _metric(t):
    if re.search(r"(likit|liquid|satil|satan|satis|hacim|sell|volume|popul|kolay sat|traded)", t):
        return "volume"
    if re.search(r"(risk|oynak|guvenli|stabil|volatil|safe|stable)", t):
        return "risk"
    if FORECAST_RE.search(t) or re.search(r"(potansiyel|gelecegi)", t):
        return "forecast"
    if re.search(r"(pahali|expensive|degerli|pricier|valuable)", t):
        return "dear"
    if re.search(r"(ucuz|cheap|uygun)", t):
        return "cheap"
    if re.search(r"(\bart|yuksel|kazandir|\bdus|perform|gain|rise|rose)", t):
        return "change"
    if re.search(r"(yatirim|invest|\bal(ay|mal|in|sam)\w*|\bbuy\b|\bget\b|mantikli|\biyi\b|\bbetter\b|\bbest\b|tercih|\bone?r|prefer)", t):
        return "invest"
    return None


def _keywords(text: str) -> str:
    """Soru dilindeki sözcüklerin yazımını düzeltir; harfleri zaten fold edilmiş metin alır."""
    return nlu.prep(text)


_CMP_SPLIT_RE = re.compile(r"\s*(?:,|\bvs\b\.?|\bversus\b|\byoksa\b|\bveya\b|\bya da\b|\bor\b|\bile\b|\band\b|\bve\b|\bagainst\b|\bm[iu]\b|\bto\b|\bthan\b|/|\+)\s*")
_CMP_HINT_RE = re.compile(r"(\bvs\b|versus|yoksa|veya|ya da|\bor\b|karsilas|kiyas|compare|\bfark|differen|\bhangisi|\bwhich|against|\bmi\b.*\bmi\b|\bmu\b.*\bmu\b|\bmi\b.*\bmu\b|\bmu\b.*\bmi\b|\bdaha\b|than|\bile\b.*\barasin)")


@lru_cache(maxsize=2048)
def _segment_cached(text, _stamp):
    return ai_anla.parse_segment(text)


def _segment(text):
    return _segment_cached(text, market_all._state.get("loaded_at"))


def _split_compare(text):
    """Karşılaştırmanın tarafları: her parça kendi skinini, aşınmasını ve fazını taşır; eksik olanı öncekinden alır."""
    if not _CMP_HINT_RE.search(text) and not ai_danisman.TOTAL_RE.search(text):
        return []
    text = re.sub(r"\b(karsilastir\w*|kiyasla\w*|compare|arasindaki|arasinda)\b", " ", text)
    out, prev = [], None
    for part in _CMP_SPLIT_RE.split(text):
        if not part or not part.strip():
            continue
        seg = ai_anla.parse_segment(part.strip(), prev)
        sub = seg.subject
        if sub is None and prev is not None and prev.subject and (seg.wear or seg.variant or seg.phase) and not seg.weapons:
            sub = replace(prev.subject, wear=seg.wear or prev.wear, variant=seg.variant or prev.variant, phase=seg.phase)
        if sub is None:
            if seg.weapons and prev is None:
                prev = seg
                out.append((None, seg))
            elif seg.weapons:
                out.append((None, seg))
            continue
        seg.subject = sub
        if prev is None or prev.subject is None or sub != prev.subject:
            out.append((sub, seg))
        prev = seg
    return out


def make(message: str, state: "Plan | None" = None, focus: str | None = None, names=(), rate=None, item_page=False) -> Plan:
    """Mesajı plana çevirir. state: önceki sorunun planı; names: önceki cevaptaki skin adları (sırayla)."""
    t = ai_anla.prep_numbers(ai_anla.clean(message))
    p = Plan(text=t, item_page=item_page)
    if not re.search(r"[a-z0-9]", t):
        return p
    split = nlu.split_particles(t)
    seg = _segment(split)
    if seg.subject is None and split != t:
        seg0 = _segment(t)      # "origami" gibi "mi" ile biten adlar bölünmüş olabilir
        if seg0.subject is not None:
            seg = seg0
    p.wear, p.variant, p.category, p.weapons = seg.wear, seg.variant, seg.category, list(seg.weapons)
    p.unknown = seg.unknown
    p.count = ai_anla.parse_count(t)
    p.money, rest = ai_anla.parse_money(_money_text(t, seg) if re.search(r"[$₺€£.,]", t) else seg.rest, rate, p.count)
    p.rest = r = re.sub(r"\s+", " ", _keywords(rest)).strip()
    p.period = ai_anla.parse_period(r)
    p.certain = bool(CERTAIN_RE.search(t))
    p.lira = bool(LIRA_RE.search(t)) and not (p.money and p.money.currency == "TRY")
    if seg.subject and not (seg.subject.score < 8 and not seg.weapons and len(seg.unknown) >= 2):
        p.subjects = [seg.subject]       # tek sözcük benzedi ama sorunun geri kalanı bambaşka: skin sorusu değildir
    if p.subjects and ai_renk.only_colour(p.subjects[0].base, t):
        p.subjects = []                  # "blue knives": renk, Blue Steel değil
    up, down = bool(ai_anla.UP_RE.search(r)), bool(ai_anla.DOWN_RE.search(r))
    p.move = "up" if up and not down else "down" if down and not up else None
    has_scope = bool(p.weapons or p.category)
    p.both = not p.weapons and bool(re.search(r"(bicak|\bkni[fv]e)", r) and re.search(r"(eldiven|glove)", r))
    words = r.split()

    # --- Skinle ilgisi olmayan sorular ---
    if OFFTOPIC_RE.search(t) and not has_scope and not (p.subjects and p.subjects[0].score > 9.9):
        p.kind = "offtopic"
        return p
    if INJECT_RE.search(t) and not re.search(r"(scam|dolandir)", t):
        p.kind = "inject"
        return p
    if RUDE_RE.search(r) and not p.subjects:
        p.kind = "rude"
        return p
    if not p.subjects:
        if has_scope or re.search(r"\bskin", r) or getattr(state, "kind", None) == "list":
            p.colour = ai_renk.asked(t)      # "mor balonlar" skin sorusu değildir
        if ai_danisman.LOWBUDGET_RE.search(r) and not (p.money and p.money.amount):
            p.money, p.assumed = Money(None, ai_danisman.SMALL_BUDGET, ai_danisman.SMALL_BUDGET, "USD", True), True
        elif ai_danisman.GIFT_RE.search(r) and not p.category and not (p.money and p.money.amount) and not SAFETY_FREE_RE.search(r):
            p.money, p.assumed = Money(None, ai_danisman.GIFT_BUDGET, ai_danisman.GIFT_BUDGET, "USD", True), True
    bought = ai_engine.BOUGHT_WORD_RE.search(t)
    advice = None if bought else ai_danisman.read(p, t, r, state, focus)
    if advice:
        p.kind = advice
        return p
    if SAFETY_RE.search(r) and not p.subjects and not re.search(r"(yatirim|invest|tahmin|forecast)", r):
        if not (re.fullmatch(r".*\bguvenli mi\b.*", r) and (focus or state and state.subjects) and not re.search(r"(site|link|takas|burasi)", r)):
            p.kind = "safety"
            return p
    if re.search(r"(steam (bakiye|cuzdan|balance|wallet)\w*.*(nakit|nakde|cek|cash|withdraw|para)|nakde cev|cash out)", r):
        p.kind, p.term = "concept", "steam_balance"
        return p
    if re.search(r"(anahtar|\bkeys?\b)", r) and (PRICE_RE.search(r) or p.lira) and not p.subjects:
        p.kind = "key"
        return p
    if ABOUT_RE.search(r) and not p.subjects and not p.money:
        p.kind = "about"
        return p
    if re.search(r"(kac|how many|toplam) (tane |adet |farkli )?(skin|urun|item|silah)\w*.*(var|site|there|track|izli|takip)", r) and not has_scope:
        p.kind = "count"
        return p
    if FRESH_RE.search(r) and not p.subjects and not re.search(r"(nereden al(ay|mal|sam|ir)|\bkasa|\bcase)", r):
        p.kind = "fresh"
        return p
    legacy_special = _container_or_event(t, r, p)
    if legacy_special:
        p.kind = legacy_special
        return p
    if DEF_RE.search(r) or (len(words) <= 3 and not p.certain and not p.subjects and not state and not focus):
        term = _term(t, r, p, bool(focus or state and state.subjects or item_page))
        if term:
            p.kind, p.term = "concept", term
            return p

    # --- Kur ve komisyon ---
    if not bought and FEE_RE.search(r) and (p.money and p.money.amount or not p.subjects):
        if p.money and p.money.amount or not (focus or state and state.subjects) or re.search(r"(yuzde|percent|%|ne kadar (kes|al)|komisyonu|kesintisi|(steam|skinport)\w* (komisyon|kesinti)|\bfees?\b|takes?)", r):
            p.kind = "fee"
            return p
    if not bought and not p.subjects and not has_scope and BUDGETLESS_RE.search(t) and (FX_RE.search(r) or re.fullmatch(r"\$?[\d.,]+ ?(dolar|usd|dollars?|tl|lira|try)?\w* (kac |to |in )?(dolar|usd|dollars?|tl|lira|try)\w*\s*\??", t)) \
            and not re.search(r"(skin|\bal(ay|ab|in|ir|mak)|\bbuy|\bget\b|oner|altinda|altinda|\bbicak|kasa)", r):
        both = LIRA_RE.search(t) and re.search(r"(\$|dolar|usd|dollar)", t)
        if both or len(words) <= 3 and re.match(r"^[\d.,]+ ?(dolar|usd|\$)\w* (tl|lira|try)\b", t) or re.search(r"(\bkur\w{0,3}\b|exchange rate|convert|cevir)", r) or re.match(r"^(dolar|usd|dollar) (kac|ne kadar|kuru|how)", t):
            p.kind = "fx"
            return p

    if bought:
        if not p.subjects:
            _carry_subject(p, state, focus)
        p.kind = "profit"
        return p

    # --- Karşılaştırma ---
    sides = _split_compare(split)
    subs = [s for s, _ in sides if s is not None]
    subs = [s for i, s in enumerate(subs) if s not in subs[:i]]
    p.metric = _metric(r)
    if len(subs) >= 2:
        base_wear = seg.wear
        if base_wear and not any(s.wear for s in subs[:-1]):
            subs = [replace(s, wear=s.wear or base_wear) for s in subs]
        p.kind, p.subjects = "total" if ai_danisman.TOTAL_RE.search(r) else "compare", subs[:4]
        return p
    guns = [g for s, g in sides if s is None and g.weapons]
    gun_sets = list(dict.fromkeys(w for g in guns for w in g.weapons))
    if not subs and len(gun_sets) >= 2:
        p.kind, p.weapons = "gunvs", gun_sets[:3]
        return p
    if len(subs) == 1 and _CMP_HINT_RE.search(split) and (focus or state and state.subjects) and re.search(r"(karsilas|kiyas|compare|\bvs\b|\bfark)", split) \
            and not re.search(r"(stattrak|steam|skinport|\bst\b)", split):
        prev = Plan()
        _carry_subject(prev, state, focus)
        if prev.subjects and prev.subjects[0].base != subs[0].base:
            p.kind, p.subjects = "compare", [prev.subjects[0], subs[0]]
            return p

    if not p.subjects and len(p.weapons) == 1 and re.search(r"\b(faz|phase)", r):
        name = f"★ {p.weapons[0][0]} | Doppler"          # "karambit hangi fazı pahalı"
        if name in (market_all._state.get("bases") or {}):
            p.subjects = [Subject(base=name, wear=p.wear, variant=p.variant, score=9)]
    if p.subjects:
        p.kind = _subject_kind(p, r)
        if p.kind == "overview" and state is not None and state.kind in SUBJECT_KINDS and (FOLLOW_RE.search(r) or state.subjects) and len(words) <= 3:
            p.kind = state.kind if state.kind not in ("exists", "overview") else "price"      # "peki ya awp asiimov?"
        elif p.kind == "overview" and (p.wear or p.variant or p.subjects[0].phase):
            p.kind = "price"
        return p

    # --- Önceki cevaba dönen sorular ---
    if state is not None or focus or names:
        if _follow_up(p, r, state, focus, names, has_scope):
            return p

    # --- Listeler ---
    if not has_scope and not p.money and re.search(r"(neden|niye|nicin|\bwhy\b)", r) and re.search(r"(piyasa|market|skinler|fiyatlar|\bskins|\bprices)", r):
        p.kind = "direction"
        return p
    if _list_plan(p, r, has_scope):
        return p
    if SPREAD_RE.search(r) and re.search(r"(steam|skinport|pazar|platform|nereden|nerede|where|which site|hangi site|arbitra)", r):
        p.kind = "spread"
        return p
    if p.weapons:
        flat = sorted({w for g in p.weapons for w in g})
        if p.unknown and not LIST_WORD_RE.search(r):
            p.kind = "noskin"
        else:
            p.kind = "weapon"
        p.weapons = [tuple(flat)]
        return p
    if (MARKET_RE.search(r) or re.search(r"(\bskinler|\bfiyatlar|\bskins\b|\bprices\b)", r)) and not p.count and (FORECAST_RE.search(r) or p.move or re.search(r"(neden|niye|\bwhy\b)", r)):
        p.kind = "direction"
        return p
    if MARKET_RE.search(r) or ai_plus.is_summary_request(message):
        p.kind = "market"
        return p
    if OFFTOPIC_RE.search(t):
        p.kind = "offtopic"
        return p
    if p.certain and (FORECAST_RE.search(r) or SIGNAL_RE.search(r) or re.search(r"(kazan|profit|\bkar\b|yuksel|duser|garanti|guarant)", r)):
        p.kind = "nocertain"
        return p
    kind = _subject_kind(p, r)
    if kind not in ("overview", "legacy") and len(words) <= 6 and not p.unknown and not HELLO_RE.fullmatch(t):
        p.kind, p.metric = "whichskin", kind       # "riski ne" ama hangi skin belli değil
        if kind == "signal":
            p.kind = "market"
        return p
    intents = ai_engine.detect(message)
    if HELLO_RE.fullmatch(t):
        intents = {"greet"}
    if intents & {"greet", "thanks", "help"} and (len(words) <= 4 or "help" in intents):
        p.kind, p.term = "small", next(x for x in ("help", "thanks", "greet") if x in intents)
    elif intents & {"recommend", "invest", "daily", "signal", "trending", "summary", "events", "reliability", "forecast", "risk"} and not p.unknown:
        p.kind = "market"
    return p


def _money_text(t, seg):
    """Tutarın "$" gibi işaretleri skin kelimeleriyle birlikte atılmasın: ham metinden silah adı çıkarılır."""
    gun = seg.subject.base if seg.subject else ""
    text = re.sub(r"\b(ak|m4a|usp|glock|mp|p|tec|mac|cz|r|ssg|sg|xm|mag|ump|scar)-?\s?(47|4|1|18|9|7|5|90|250|2000|10|75|8|08|553|1014|45|20)\b(-s)?", " ", t)
    for w in market_all.normalize(gun).split():
        text = re.sub(rf"\b{re.escape(w)}\w{{0,4}}\b", " ", text)
    return ai_anla.parse_wear(ai_anla.parse_variant(text)[1])[1]


def _container_or_event(t, r, p):
    """Kasa, kapsül, envanter, trade-up, olay ve hafta günü soruları eski motorun hazır cevaplarına gider."""
    if CASE_RE.search(t) and _names_a_case(t) and not re.search(r"(hangi|which|what case|\bcik|\bdus|drop|\bfrom\b)", t):
        return "special"      # "revolution kasası": kasanın kendisi, Neon Revolution skini değil
    if ai_plus.CONTAINER_WORD_RE.search(r) and not (p.subjects and INFO_RE.search(r)):
        if not re.search(r"(kasa|case|kapsul|capsule|paket|kutu) ?(nedir|ne demek)", r) and not re.search(r"what('?s| is| are) (a )?(cases?|capsules?)\b$", r) \
                and not re.search(r"(hangi kasa\w* cik|kasadan cik|which case|what case|case is)", r):
            return "special"
    if ai_plus.is_tradeup_question(r) and not DEF_RE.search(r):
        return "special"
    if ai_plus.is_inventory_question(t) and not ai_engine.BOUGHT_WORD_RE.search(t):
        return "special"
    if (ai_plus.event_kind(r) or ai_plus.event_kind(t)) and not FRESH_RE.search(r):
        return "special"
    if not p.subjects and ai_plus.is_weekday_question(t):
        return "special"
    return None


def _term(t, r, p, has_topic):
    """Sorulan şey bir terimin anlamı mı? Belirli bir skinin değeri soruluyorsa ("float aralığı ne") değildir."""
    exact = p.subjects and p.subjects[0].score > 9 and p.subjects[0].weapon and p.weapons
    if exact and not re.search(r"(ne demek|ne anlam|mean)", r):
        return None
    if SIMILAR_RE.search(r) or MARKET_RE.search(r) or ai_anla.parse_count(t) or p.money:
        return None
    if re.search(r"(fiyat|\bprice|kac para|ne kadar(?! sur)|how much|\bcost|\bworth\b|en (cok|ucuz|pahali|karli)|hediye|\bgift\b|profitable|\bbest\b|\bmost\b|cheapest)", r) and not re.search(r"(etki|affect|ne demek|mean|medyan|median)", r):
        return None
    if has_topic and not re.search(r"(ne demek|ne anlam|mean|ne ise yar|\brsi nedir)", r) and TERM_POSS_RE.search(r) and re.search(r"(i|u) (ne|nedir|kac)\b|\bits\b|onun|bunun|\bthe\b|this", r):
        return None
    if re.search(r"(bu|bunun|onun|this|the) (tahmin|sinyal|forecast|signal)", r):
        return None
    if len(set(re.findall(r"\b(fn|mw|ft|ww|bs)\b", t))) >= 3 or re.search(r"(\basinmalar\b|\basinma (sinif|derece|seviye)|\bwears\b|wear (tiers|levels|conditions))", t):
        return "wears"
    for key, rx, _tr, _en in TERMS:
        m = rx.search(t)
        if m:
            if key == "skin" and len(r.split()) > 5:
                return None
            if key in ("forecast", "signal") and has_topic and not re.search(r"(ne demek|ne anlam|mean|nedir|nasil (hesap|calis|yapil)|what is|how (do|does))", r):
                return None
            return key
    return None


def _subject_kind(p, r):
    if re.search(r"(\bkaca|\bkactan|\bkac (dolar|tl|lira|para)\w*|ne kadara) .*sat[iı]?l?", r) and not SIGNAL_RE.search(r) and not FEE_RE.search(r):
        return "price"
    if SOURCE_RE.search(r) and not re.search(r"(nereden al(ay|mal|sam|ir|in)|\bbuy\b)", r):
        return "source"
    if re.search(r"(\bneden|\bniye|nicin|\bwhy\b).*(pahali|degerli|\bucuz|expensive|\bcheap|costly|kadar (para|eder))", r):
        return "whyprice"
    if WHY_RE.search(r) and re.search(r"(\bsat[iı]l\w*|\bsatis|\bsells?\b|\bsales\b|\bsold\b|hacim|volume|likit|liquid)", r) and not re.search(r"(dus(tu|uyor|mus)|yuksel|\bart(ti|iyor))", r):
        return "volume"
    advice = None if EXISTS_RE.search(r) else ai_danisman.subject_kind(p, r)
    if advice:
        return advice
    explain = re.search(r"(tahmin\w* acikla|acikla\w*.*tahmin|explain.*forecast)", r)
    if explain and not p.item_page:
        return "forecast"
    if (explain or LEGACY_SUBJ_RE.search(r)) and not EXISTS_RE.search(r):
        return "legacy"
    if NET_RE.search(r) and (SELL_RE.search(r) or re.search(r"(komisyon|kesinti|fee|net)", r)):
        return "net"
    if re.search(r"(steam.*(skinport|fark)|skinport.*steam|(pazar|platform|market)\w* (aras|fark)|nereden al|nerede ucuz|nerede daha|where (to|should|can)|cheaper on|steam'?(de|te|deki)\b|on steam|\bin steam)", r):
        return "spread"
    if FLOAT_RE.search(r):
        return "float"
    if WEARS_RE.search(r) and not p.wear:
        return "wears"
    if p.variant == "stattrak" and re.search(r"(fark|prim|degiyor|deger mi|differ|premium|vs|ne kadar (pahali|fazla))", r):
        return "stpremium"
    if p.variant == "souvenir" and re.search(r"(fark|prim|differ|premium)", r):
        return "stpremium"
    if EXISTS_RE.search(r) and (p.wear or p.variant):
        return "exists"
    if SIMILAR_RE.search(r):
        return "similar"
    if INFO_RE.search(r):
        return "info"
    if LISTING_RE.search(r):
        return "listings"
    if VOLUME_RE.search(r):
        return "volume"
    if RISK_RE.search(r):
        return "risk"
    if RANGE_RE.search(r):
        return "range"
    if FORECAST_RE.search(r) or (p.certain and re.search(r"(kac|yuksel|duser|\bart|cik|profit|kazan)", r)):
        return "forecast"
    if CHANGE_RE.search(r):
        return "change"
    if SIGNAL_RE.search(r):
        return "signal"
    if PRICE_RE.search(r) or p.lira:
        return "price"
    if p.move:
        return "change"
    return "overview"


def _carry_subject(p, state, focus):
    """Önceki sorunun skinini al. İstemcinin gönderdiği focus esastır; faz ve sürüm geçmişten tamamlanır."""
    sub = state.subjects[0] if state is not None and state.subjects else None
    if focus:
        base, wear, variant = market_all.parse_market_name(focus)
        if sub is None or sub.base != base:
            sub = Subject(base=base, wear=wear, variant=variant, score=10)
        else:
            sub = replace(sub, wear=wear or sub.wear, variant=variant or sub.variant)
    if sub is None:
        return False
    p.subjects, p.carried = [sub], True
    return True


def _pick_name(name):
    base, wear, variant = market_all.parse_market_name(name)
    return Subject(base=base, wear=wear, variant=variant, score=10)


def _follow_up(p, r, state, focus, names, has_scope):
    words = r.split()
    list_state = state is not None and state.kind == "list"
    if list_state and re.search(r"(\bbunlar\w*|\bonlar\w*|\baralarinda\w*|\biclerin\w*|of (these|them|those))", r) and (CHEAPEST_RE.search(r) or PRICIEST_RE.search(r) or TRADED_RE.search(r) or CALM_RE.search(r)):
        _inherit(p, state)               # "bunların en ucuzu": aynı süzgeç, yeni sıralama
        p.sort = "cheap" if CHEAPEST_RE.search(r) else "dear" if PRICIEST_RE.search(r) else "traded" if TRADED_RE.search(r) else "calm"
        return True
    follows = re.search(r"(\bpeki\b|\bya\b|^(ve|and)\b|what about|how about|olsun|instead|yerine|\bsadece\b|\bonly\b)", r)
    complete = sum(map(bool, (has_scope, p.money and p.money.amount, p.move))) >= 2 and not follows
    wide = MARKET_RE.search(r) or FCUP_RE.search(r) and not p.subjects and not re.search(r"\b(bu|bunun|onun|o|it|this)\b", r) or MOVES_RE.search(r) and (p.move or TRADED_RE.search(r) or CHEAPEST_RE.search(r) or PRICIEST_RE.search(r))

    last = state if list_state else getattr(state, "last_list", None)
    if last is not None and not list_state and has_scope and re.search(r"(\bayni(si)?\b|\bsame\b)", r):
        _inherit(p, last)                # "aynısı eldiven için": son listeye döner
        return True

    # "ilki", "ikincisi", "diğeri", "hangisi daha ucuz"
    pair = state.subjects if state is not None and state.kind == "compare" else getattr(state, "pair", None) or []
    pool = list(pair) if len(pair) >= 2 else [_pick_name(n) for n in names]
    if len(pair) >= 2 and ai_danisman.TOTAL_RE.search(r) and PRICE_RE.search(r) and not has_scope and not p.money:
        p.kind, p.subjects = "total", list(pair[:4])
        return True
    if pool and not has_scope and not p.money:
        idx = next((i for i, rx in ORD_RE if rx.search(r)), None)
        if OTHER_RE.search(r) and len(pool) >= 2:
            cur = state.subjects[0] if state is not None and state.kind != "compare" and state.subjects else pool[0]
            idx = next((i for i, s in enumerate(pool) if s != cur and (s.base, s.phase, s.wear) != (cur.base, cur.phase, cur.wear)), 1)
        if idx is not None and -1 <= idx < len(pool) and not (idx == 0 and p.count):
            p.subjects = [pool[idx]]
            p.kind = _subject_kind(p, r)
            p.kind = "price" if p.kind == "overview" else p.kind
            p.pair = pool[:4]
            return True
        if WHICH_RE.search(r) and len(pool) >= 2 and not re.search(r"\bskin", r):
            p.kind, p.subjects, p.metric = "compare", pool[:4] if len(pair) >= 2 else pool[:6], _metric(r) or "cheap"
            p.names = ["pick"]
            return True

    if list_state:
        if MORE_RE.match(r.strip()) or re.search(r"\b(\d+|birkac) (tane )?daha\b", r):
            _inherit(p, state)
            p.page = state.page + 1
            p.count = p.count or state.count
            return True
        # "fiyatı 1 yıl sonra ne olur" yeni bir sorudur; "1 yıl" listenin süzgeci sayılmasın.
        later = re.search(r"(\bsonra(si|ki)?\b.*\b(ne|kac|nasil)\b|\bne olur\b|\bne olacak\b|from now|\bwill\b)", r)
        only_filter = not later and (has_scope or p.money and p.money.amount or p.wear or p.variant or p.move or p.count or p.period or p.colour
                       or re.search(r"daha (ucuz|pahali|uygun)|cheaper|pricier", r)) and len(words) <= 6
        fresh = FCUP_RE.search(r) or CALM_RE.search(r) or WILD_RE.search(r) or FCLIST_RE.search(p.text) or VALUE_RE.search(r) or CHEAPEST_RE.search(r) or PRICIEST_RE.search(r) or TRADED_RE.search(r) or (p.move and has_scope and MOVES_RE.search(r)) \
            or has_scope and re.search(r"(\ben iyi\b|\bbest\b|(?<!daha )\bucuz\b|\bvar mi\b|guzel)", r) \
            or re.search(r"(tahmin|risk|komisyon|kac tl|\bskin\w*|\bone?r(in|ir|sene)?\b|tavsiye|recommend|suggest|ne al|what can|yatirim|invest)", r) \
            or p.move and re.search(r"(\ben (cok|fazla)\b|\btop\b|biggest|\bmost\b|\bne\b|\bneler\b|\bwhat\b|\bkim)", r)
        if not only_filter and re.fullmatch(r"\s*#?\s*(\d+)\s*#?\s*(olsun|olsa|olursa|yapalim|butce\w*)?\s*", r) and re.search(r"\d", p.text):
            value = float(re.search(r"\d+", p.text).group())
            p.money, only_filter = Money(None, value, value, None), True
        m = re.search(r"(?<!\w)(\d+(?:[.,]\d+)?) (olsun|olsa|olursa|yapalim|olabilir|instead)", p.text)
        if m and not (p.money and p.money.amount):
            value = ai_engine.parse_number(m.group(1))
            p.money, only_filter = Money(None, value, value, None), True
        if only_filter and not fresh and not complete and not (state.subjects and not has_scope and (p.wear or p.variant) and focus and not state.weapons):
            own_money, own_move = p.money, p.move
            _inherit(p, state)
            if own_move and own_move != state.move:
                p.sort = own_move if state.sort in ("up", "down") else p.sort
            if own_money is None and re.search(r"daha (ucuz|uygun)|cheaper", r) and names:
                prices = [v for v in (_row_price(n) for n in names) if v]
                if prices:
                    p.money, p.page = Money(None, min(prices) * 0.999, min(prices), None, True), 0
            return True

    if wide and not (focus and re.search(r"\b(bu|bunun|onun|it|its)\b", r)):
        return False
    if has_scope and state is not None and state.kind in ("price", "overview", "weapon") and not p.money:
        return False
    if SURE_RE.search(r):
        p.kind = "fresh"
        return True
    if not (focus or state is not None and state.subjects):
        return False
    if not has_scope and ai_danisman.asks_price(p, r) and _carry_subject(p, state, focus):
        p.kind = "askprice"
        return True
    if has_scope or p.money:
        # "buna benzer 20 dolar altı" -> konu skin; aksi hâlde yeni liste sorusu
        if SIMILAR_RE.search(r) and _carry_subject(p, state, focus):
            p.kind = "similar"
            return True
        return False
    if not SIMILAR_RE.search(r) and LIST_WORD_RE.search(r) and re.search(r"(\bskin|\bhangi (?!asinma|kasa|koleksiyon|case|site|pazar|platform)|\bbana\b|\bne al|neler al|what (can|should) i)", r) and not re.search(r"\b(bu|bunun|onun|it|its|this)\b", r):
        return False
    if OFFTOPIC_RE.search(p.text):
        return False
    kind = _subject_kind(p, r)
    if SPREAD_RE.search(r) and re.search(r"(steam mi|skinport mu|nereden|nerede|where|hangi (site|pazar|platform)|which (site|market|platform))", r):
        kind = "spread"
    modifier = p.wear or p.variant or _phase_of(p.text)
    if kind == "overview" and not modifier:
        if ai_plus.is_summary_request(p.text) or re.search(r"(ozet|bilgi|hakkinda|anlat|about|yorum|dusun|think)", r):
            kind = "overview"
        elif re.search(r"(daha (ucuz|uygun)|cheaper)", r):
            kind = "similar"
        elif p.unknown or len(words) > 4 or not (FOLLOW_RE.search(r) and len(words) <= 3):
            return False
    if not _carry_subject(p, state, focus):
        return False
    if modifier:
        sub = p.subjects[0]
        wear, variant, phase = p.wear, p.variant, _phase_of(p.text)
        if phase and not ai_anla._is_doppler(sub.base):
            phase = None
        p.subjects = [replace(sub, wear=wear or (sub.wear if not (phase and not sub.phase and not state) else sub.wear), variant=variant or sub.variant, phase=phase or sub.phase)]
        if kind == "overview":
            prev = state.kind if state is not None else "price"
            kind = prev if prev in SUBJECT_KINDS - {"overview", "exists", "wears", "legacy", "similar", "info", "float", "stpremium", "more", "past"} else "price"
    p.kind = kind
    return True


def _phase_of(text):
    return ai_anla.parse_phase(text)[0]


def _inherit(p, state):
    p.kind, p.sort = "list", state.sort
    if not (p.weapons or p.category):
        p.weapons, p.category = state.weapons, state.category
    p.wear = p.wear or state.wear
    p.variant = p.variant or state.variant
    p.colour = p.colour or state.colour
    if p.money is None or p.money.amount is None:
        p.money = state.money
    elif p.money.currency is None and state.money and state.money.currency:
        p.money.currency = state.money.currency
    if p.money and p.money.high and not p.money.explicit and state.money and state.money.explicit and state.money.low is None:
        p.money.explicit = True
    p.period = p.period or state.period
    p.move = p.move or state.move
    p.qty = state.qty
    p.count = p.count or state.count


def _list_plan(p, r, has_scope):
    money = p.money and (p.money.amount is not None)
    scope = has_scope or p.wear or p.variant or p.colour
    sort = None
    if FCDOWN_RE.search(r):
        sort, p.move = "fcdown", None
    elif FCUP_RE.search(r):
        sort = "forecast"
    elif CALM_RE.search(r):
        sort = "calm"
    elif WILD_RE.search(r):
        sort = "wild"
    elif FCLIST_RE.search(p.text) and (LIST_WORD_RE.search(r) or re.search(r"(karsilas|kiyas|compare)", r)):
        sort = "forecast"
    elif VALUE_RE.search(r) and not p.move:
        sort = "value"
    elif CHEAPEST_RE.search(r):
        sort = "cheap"
    elif PRICIEST_RE.search(r):
        sort = "dear"
    elif re.search(r"(steam|skinport|pazar|market)\w*.*(fark|spread|gap|differ)", r) and LIST_WORD_RE.search(r):
        p.kind = "spread"
        return True
    elif TRADED_RE.search(r):
        sort = "traded"
    elif p.move and (MOVES_RE.search(r) or scope or money or p.period):
        sort = p.move
    elif TREND_RE.search(r) and scope:
        sort = "traded"
    elif TREND_RE.search(r) and not money:
        p.kind = "market"            # "günün revaçtaki skini": eski motorun günlük popülerlik listesi
        return True
    if sort is None and money:
        sort = "budget"
    if sort is None and p.move is None and scope and (LIST_WORD_RE.search(r) or p.wear or p.variant or p.colour or not p.weapons and PRICE_RE.search(r)):
        if not money and re.search(r"(\bucuz(?!la)|uygun fiyat|\bcheap\b|ekonomik)", r) and not re.search(r"(ucuz (gorun|kalan|mu)|firsat|kelepir)", r):
            sort = "cheap"
        elif re.search(r"(ucuz (gorun|kalan|mu)|undervalued|firsat|kelepir)", r):
            sort = "value"
        elif not re.search(r"(nasil|how is|durum)", r):
            sort = "budget" if re.search(r"(\bone?r|tavsiye|recommend|suggest|istiyorum|yatirim|invest|\bal(ay|ab|in|ma)|\bbuy|\bget\b|bakiyorum|ariyorum|\bneed|looking|\biyi\b|\bbest\b|guzel)", r) else "traded"
    if sort is None and not p.unknown[2:] and not p.certain and re.search(r"(\bne (al\w*|onerir\w*)|(en iyi|best|guzel|good) skin|\bhediye|\bgift\b|\bone?r(ir misin|in|i|ebilir)?\b|tavsiye|recommend|suggest|what (should|can|could|to) (i )?(buy|get))", r):
        sort = "budget"
    if sort is None:
        return False
    if sort == "calm" and re.search(r"(yatirim|invest)", r) and not scope and not money:
        return False
    if sort in ("up", "down") and money and not MOVES_RE.search(r.replace("skinler", "")) and not re.search(r"\ben\b", r):
        p.move, sort = sort, "budget"
    p.kind, p.sort = "list", sort
    if money and p.count and not p.money.explicit and p.money.low is None:
        p.qty = p.count              # "100 dolara 5 skin": tutar adede bölünür
    return True


# --------------------------------------------------
# VERİ
# --------------------------------------------------

def _st():
    return market_all._state


def _row_price(name):
    return ((_st().get("by_name") or {}).get(name) or {}).get("price")


def _versions():
    return ai_plus._versions()


@dataclass
class View:
    name: str                    # piyasa adı (faz hariç)
    label: str                   # cevapta yazılacak ad
    row: dict | None             # fiyatı olan satır (faz ya da sürüm)
    base: str
    wear: str | None
    variant: str
    phase: str | None = None
    missing: str | None = None   # wear | variant | phase | sales
    picked: bool = False         # aşınmayı kullanıcı yazmadı, en çok satılan seçildi
    pool: list = field(default_factory=list)
    info: dict = field(default_factory=dict)
    phases: dict = field(default_factory=dict)


def view(sub: Subject) -> View | None:
    st = _st()
    base = (st.get("bases") or {}).get(sub.base)
    if base is None:
        return None
    info = (st.get("catalog") or {}).get(sub.base) or {}
    variant = sub.variant or "normal"
    variants = base["variants"]
    pool = [v for v in variants if v["variant"] == variant and v.get("price")]
    pool.sort(key=lambda v: WEAR_ORDER.index(v["wear"]) if v.get("wear") in WEAR_ORDER else 9)
    build = market_all.build_market_name
    out = View("", "", None, sub.base, sub.wear, variant, sub.phase, pool=pool, info=info)
    if sub.variant in ("stattrak", "souvenir") and not any(v["variant"] == variant for v in variants) and not info.get(sub.variant):
        out.name = build(sub.base, sub.wear, "normal")
        out.label, out.missing = out.name, "variant"
        return out
    row = None
    if sub.wear:
        row = next((v for v in variants if v["variant"] == variant and v.get("wear") == sub.wear), None)
        if row is None or not row.get("price"):
            out.name = out.label = row["market_hash_name"] if row else build(sub.base, sub.wear, variant)
            out.missing = "sales" if row or sub.wear in _possible_wears(info) else "wear"
            return out
    elif sub.phase:
        best = [(sum((x.get("volume_30d") or 0) for k, x in (_versions().get(v["market_hash_name"]) or {}).items() if k == sub.phase), v) for v in pool]
        row = max(best, key=lambda x: (x[0], x[1]["volume_30d"]))[1] if best else None
        out.picked = True
    elif pool:
        row = max(pool, key=lambda v: (v["volume_30d"], v["price"] or 0))
        out.picked = len(pool) > 1
    if row is None:
        out.name = out.label = build(sub.base, sub.wear, variant)
        out.missing = "sales"
        return out
    out.name = out.label = row["market_hash_name"]
    out.wear, out.row = row.get("wear"), row
    if row.get("phases") or ai_anla._is_doppler(sub.base):
        out.phases = _versions().get(out.name) or {}
    if sub.phase:
        hit = out.phases.get(sub.phase)
        if hit is None:
            out.missing = "phase"
        else:
            out.row = hit
            out.label = f"{out.name} · {hit['version']}"
    return out


def _possible_wears(info):
    lo, hi = info.get("min_float"), info.get("max_float")
    if lo is None or hi is None:
        return WEAR_ORDER
    return [w for w in WEAR_ORDER if ai_anla.FLOATS[w][1] > lo and ai_anla.FLOATS[w][0] < hi]


def _steam(row):
    """Takip edilen skinin Steam ilanı (önbellekten, ağa çıkmaz)."""
    if not row or not row.get("tracked_id"):
        return None
    from .assistant import _live_listing
    try:
        live = _live_listing(row["tracked_id"])
    except Exception:
        return None
    return live if live and live.get("lowest_listing") else None


def _steam_gap():
    """İki pazarda da fiyatı bilinen skinlerde Steam ne kadar pahalı? (medyan yüzde, satırlar)"""
    rows = []
    for r in _st().get("rows") or []:
        if r.get("tracked_id") and r.get("price"):
            live = _steam(r)
            if live and not live.get("outdated"):
                rows.append((round((live["lowest_listing"] / r["price"] - 1) * 100, 1), r, live["lowest_listing"]))
    rows.sort(key=lambda x: -x[0])
    return (sorted(x[0] for x in rows)[len(rows) // 2] if rows else None), rows


def _meta():
    with get_connection() as conn:
        market = conn.execute("SELECT value FROM market_meta WHERE key = 'market_fetched_at'").fetchone()
        steam = conn.execute("SELECT MAX(fetched_at) FROM steam_cache").fetchone()
    return (market[0] if market else None), (steam[0] if steam else None)


STALE_MINUTES = 6 * 60
_age_cache = [None, 0.0, None]      # (veri damgası, okunduğu an, dakika)


def _data_age():
    """Skinport verisinin yaşı (dakika); veritabanına en çok dakikada bir sorulur."""
    now = time.monotonic()
    stamp = market_all._state.get("loaded_at")
    if _age_cache[0] != stamp or now - _age_cache[1] > 60 or _age_cache[2] is None:
        try:
            at = datetime.fromisoformat(str(_meta()[0]).replace("Z", "+00:00"))
            at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
            _age_cache[:] = [stamp, now, max(0, (datetime.now(timezone.utc) - at).total_seconds() / 60)]
        except ValueError:
            _age_cache[:] = [stamp, now, None]
    return _age_cache[2]


def _age(text, T):
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    m = max(0, int((datetime.now(timezone.utc) - at).total_seconds() // 60))
    if m < 1:
        return T("az önce", "just now")
    if m < 60:
        return T(f"{m} dakika önce", f"{m} minute{'s' if m != 1 else ''} ago")
    if m < 48 * 60:
        return T(f"{m // 60} saat önce", f"{m // 60} hour{'s' if m // 60 != 1 else ''} ago")
    return T(f"{m // 1440} gün önce", f"{m // 1440} days ago")


# --------------------------------------------------
# CEVAPLAR
# --------------------------------------------------

LIQ = ai_engine.LIQ_SP
SIG = ai_engine.SIGNAL_SP
CONF = ai_engine.REL
RARITY_TR = {"Covert": "Covert (kırmızı)", "Classified": "Classified (pembe)", "Restricted": "Restricted (mor)", "Mil-Spec Grade": "Mil-Spec (mavi)",
             "Industrial Grade": "Industrial (açık mavi)", "Consumer Grade": "Consumer (beyaz)", "Extraordinary": "Extraordinary (altın, eldiven)", "Contraband": "Contraband"}
RARITY_EN = {"Covert": "Covert (red)", "Classified": "Classified (pink)", "Restricted": "Restricted (purple)", "Mil-Spec Grade": "Mil-Spec (blue)",
             "Industrial Grade": "Industrial (light blue)", "Consumer Grade": "Consumer (white)", "Extraordinary": "Extraordinary (gold, gloves)", "Contraband": "Contraband"}


class Writer(ai_danisman.Advice):
    """Tek bir cevabı yazar; dil ve kur bir kez verilir."""

    def __init__(self, lang, rate, page_item=None, seen=None):
        self.en = lang == "en"
        self.lang, self.rate, self.page_item, self.seen = lang, rate, page_item, seen or {}

    def T(self, tr, en):
        return en if self.en else tr

    def p(self, v, signed=True):
        return pc(v, self.lang, signed)

    def tl(self, v):
        if not self.rate or v is None:
            return None
        value = v * self.rate
        return f"{value:,.0f} ₺" if value >= 100 else f"{value:,.2f} ₺"

    def out(self, lines, facts, sugg=(), view_=None):
        text = "\n\n".join(x for x in lines if x)
        return {"text": text, "facts": facts, "suggestions": list(sugg)[:3], "skin": view_.name if view_ else None, "label": view_.label if view_ else None}

    def disclaimer(self, facts):
        if self.seen.get("disclaimer"):
            return None
        facts.append("disclaimer")
        return ai_engine.DISCLAIMER[self.lang]

    # ---------- ortak parçalar ----------

    def missing(self, v: View):
        """İstenen sürüm yoksa bunu söyler ve olanları listeler; sessizce başka sürüme geçmez."""
        T = self.T
        have = ", ".join(f"{WEAR_SHORT.get(r['wear'], r['wear'])} {usd(r['price'])}" for r in v.pool if r.get("wear"))
        want = T({"stattrak": "StatTrak", "souvenir": "Souvenir"}.get(v.variant, "normal"), {"stattrak": "StatTrak", "souvenir": "Souvenir"}.get(v.variant, "normal"))
        if v.missing == "variant":
            normal = view(Subject(v.base, None, "normal"))
            first = T(f"**{v.base}** için {want} sürümü **yok**.", f"There is **no** {want} version of **{v.base}**.")
            tail = T(f"Normal sürümü {usd(normal.row['price'])} ({normal.name}).", f"The normal version is {usd(normal.row['price'])} ({normal.name}).") if normal and normal.row else None
            return " ".join(x for x in (first, tail) if x)
        if v.missing == "wear":
            info = v.info
            first = T(f"**{v.base}** skininin {WEAR_SHORT[v.wear]} ({v.wear}) sürümü **yok**; float aralığı {info['min_float']:.2f} – {info['max_float']:.2f}.",
                      f"**{v.base}** does **not** exist in {WEAR_SHORT[v.wear]} ({v.wear}); its float range is {info['min_float']:.2f} – {info['max_float']:.2f}.")
            return first + (T(f" Olan sürümler: {have}.", f" Available: {have}.") if have else "")
        if v.missing == "phase":
            names = ", ".join(f"{x['version']} {usd(x['price'])}" for x in v.phases.values())
            ph = v.phase.title()
            return T(f"**{v.name}** için {ph} fazının fiyatı **yok**: bu skinde bulunmuyor ya da son 90 günde satılmadı.", f"There's **no** {ph} price for **{v.name}**: it doesn't exist on this skin or hasn't sold in 90 days.") + \
                (T(f" Fiyatı olan fazlar: {names}.", f" Phases with a price: {names}.") if names else "")
        first = T(f"**{v.name}** için yakın zamanda satış ya da ilan **yok**, bu yüzden güvenilir bir fiyat veremiyorum.",
                  f"There are **no** recent sales or listings for **{v.name}**, so I can't give a reliable price.")
        return first + (T(f" Fiyatı olan sürümler: {have}.", f" Versions with a price: {have}.") if have else "")

    def notes(self, sub, v):
        """Varsayımları açıkça yazar: aşınma/silah yazılmadıysa ne seçildi."""
        T, out = self.T, []
        if sub.wrong_gun:
            out.append(T(f"{' / '.join(sub.wrong_gun[:2])} için bu adda bir skin yok; {v.base} skinine baktım.",
                         f"{' / '.join(sub.wrong_gun[:2])} has no skin by that name, so I looked at {v.base}."))
        if v.picked and not sub.wear and v.row and v.wear:
            others = [r for r in v.pool if r.get("wear") != v.wear and r.get("wear")]
            if sub.phase:
                others = []
            tail = ", ".join(f"{WEAR_SHORT[r['wear']]} {usd(r['price'])}" for r in others)
            out.append(T(f"Aşınma yazmadığın için en çok satılan {WEAR_SHORT[v.wear]} sürümünü aldım" + (f"; diğerleri: {tail}." if tail else "."),
                         f"You didn't name a wear, so this is the most traded one, {WEAR_SHORT[v.wear]}" + (f"; others: {tail}." if tail else ".")))
        if sub.others and not sub.wrong_gun:
            bases = _st()["bases"]
            skin = v.base.split("|", 1)[-1].strip()
            top = sorted((bases[n] for g in sub.others for n in (f"{g} | {skin}", f"★ {g} | {skin}") if n in bases), key=lambda b: -(b.get("importance") or 0))[:3]
            if top:
                out.append(T("Silah yazmadın; aynı adlı başka skinler de var: ", "You didn't name a weapon; other skins share this name: ") + ", ".join(b["base_name"] for b in top) + ".")
        return " ".join(out) or None

    def suggest(self, v, *skip):
        """Cevaptan sonra gelecek sorular: skinin kendi verisine ve az önce söylenene göre seçilir."""
        T, row, kind = self.T, v.row or {}, skip[0] if skip else None
        week, name = row.get("change_7d"), v.base.replace("★ ", "")
        moved = T(f"Neden {'yükseldi' if (week or 0) > 0 else 'düştü'}?", f"Why did it {'rise' if (week or 0) > 0 else 'drop'}?") if week is not None and abs(week) >= 8 else None
        wears = T("Aşınma fiyatları neler?", "What do the wears cost?") if len(v.pool) > 1 else None
        fc = T("30 günlük tahmini ne?", "What's the 30-day forecast?") if (row.get("forecast") or {}).get("d30") else None
        risk, sold = T("Riskli mi?", "Is it risky?"), T("Günde kaç tane satılıyor?", "How many sell per day?")
        near, alert = T("Benzer skinler neler?", "What are similar skins?"), T("Fiyatı düşünce haber ver", "Alert me when the price drops")
        drop = T("%10 düşerse haber ver", "Alert me if it drops 10%")
        cheaper = T("Daha ucuz benzeri var mı?", "Is there a cheaper alternative?")
        if not row:
            return [x for x in (wears, near) if x]
        order = {"price": (moved or fc, wears if v.picked or moved is None else fc, alert, risk),
                 "forecast": (T("Tahmin ne kadar güvenilir?", "How reliable is the forecast?"), risk, drop, near),
                 "risk": (sold, near, drop, fc), "signal": (fc, cheaper, drop, risk),
                 "volume": (T("Kaç ilan var?", "How many listings are there?"), T("Satınca elime ne geçer?", "What do I get if I sell?"), alert, risk),
                 "wears": (T("StatTrak farkı ne kadar?", "How much more is StatTrak?") if v.info.get("stattrak") else risk, cheaper, alert),
                 "similar": (risk, fc, alert), "source": (fc, sold, alert), "spread": (T("Satınca elime ne geçer?", "What do I get if I sell?"), risk, alert),
                 }.get(kind, (T(f"{name} ne kadar?", f"How much is {name}?") if kind is None else None, fc, risk, alert))
        return list(dict.fromkeys(x for x in order if x))

    def basis(self, row):
        T = self.T
        return {"listing": T("son 7 günde satış yok, fiyat en ucuz ilana dayanıyor", "no sales in the last 7 days, so this is the cheapest listing"),
                "sales_30d": T("son 7 günde satış yok, son 30 günün medyanı", "no sales in the last 7 days, so this is the 30-day median"),
                "sales_90d": T("son 30 günde satış yok, son 90 günün medyanı", "no sales in the last 30 days, so this is the 90-day median"),
                "phases": T("fazların satış ağırlıklı ortalaması", "average across phases, weighted by sales")}.get(row.get("price_basis"))

    def seen_at(self, steam):
        """Eski Steam ilanının yaşı: " (13 gün önce görüldü)"."""
        age = _age(steam.get("fetched_at"), self.T)
        return self.T(f" ({age} görüldü)", f" (seen {age})") if age else self.T(" (son görülen)", " (last seen)")

    def stale(self):
        """Skinport verisi birkaç saatten eskiyse yaşı söylenir; tazeyken cevap kalabalıklaşmasın."""
        minutes = _data_age()
        if minutes is None or minutes < STALE_MINUTES:
            return None
        age = _age(_meta()[0], self.T)
        return self.T(f"Not: Skinport verisi en son {age} güncellendi, fiyat değişmiş olabilir.", f"Note: the Skinport data was last updated {age}, so the price may have moved.")

    def source(self, sub, v, plan):
        """Fiyatın ne olduğu (satış medyanı mı, ilan mı), kaynağı ve yaşı."""
        T, row = self.T, v.row
        age, basis = _age(_meta()[0], T), row.get("price_basis")
        what = {"listing": T("bir **tahmin**: yakın zamanda satış olmadığı için en ucuz ilana dayanıyor", "an **estimate**: with no recent sales it follows the cheapest listing"),
                "sales_30d": T("son 30 günün gerçek satışlarının medyanı (son 7 günde satış yok)", "the median of real sales over 30 days (none in the last 7)"),
                "sales_90d": T("bir **tahmin**: son 30 günde satış olmadığı için 90 günün satış medyanı", "an **estimate**: with no sales in 30 days it uses the 90-day median"),
                "phases": T("fazların satış ağırlıklı ortalaması", "the average across phases, weighted by sales")}.get(basis, T("Skinport'taki gerçek satışların özeti", "a summary of real Skinport sales"))
        lead = T(f"**{v.label}** için {usd(row['price'])}, {what}.", f"{usd(row['price'])} for **{v.label}** is {what}.")
        when = T(f"Skinport verisi {age} güncellendi; son 7 günde {cnt(row['volume_7d'])}, 30 günde {cnt(row['volume_30d'])} satışa dayanıyor.", f"The Skinport data was updated {age} and rests on {cnt(row['volume_7d'])} sales in 7 days and {cnt(row['volume_30d'])} in 30.") if age else None
        steam = _steam(row) if not v.phase else None
        st = T(f"Steam ilanı {usd(steam['lowest_listing'])}", f"The Steam listing is {usd(steam['lowest_listing'])}") + (self.seen_at(steam) or "") + "." if steam else \
            T("Bu skinin Steam fiyatını izlemiyorum.", "I don't track a Steam price for this skin.")
        return self.out([lead, " ".join(x for x in (when, st) if x), self.notes(sub, v)], ["price_source"], self.suggest(v, "source"), v)

    def moves(self, row):
        T = self.T
        bits = [f"{label} {self.p(row[key])}" for key, label in (("change_7d", T("7 günde", "7 days")), ("change_30d", T("30 günde", "30 days"))) if row.get(key) is not None]
        return ", ".join(bits)

    def phase_table(self, v, mark=None):
        order = {p: i for i, p in enumerate(ai_plus.PHASE_ORDER)}
        rows = sorted(v.phases.items(), key=lambda kv: order.get(kv[0], 99))
        T, lines = self.T, []
        for _k, x in rows:
            bits = ([T("7g ", "7d ") + self.p(x["change_7d"])] if x.get("change_7d") is not None else []) + \
                   [T(f"ayda {cnt(x.get('volume_30d') or 0)} satış", f"{cnt(x.get('volume_30d') or 0)} sales/month")]
            lines.append(f"- {x['version']}: **{usd(x['price'])}** ({', '.join(bits)})")
        return "\n".join(lines)

    # ---------- tek skin ----------

    def price(self, sub, v, plan):
        T, row = self.T, v.row
        steam = _steam(row) if not v.phase else None
        tl = self.tl(row["price"])
        if v.phases and not v.phase:
            cheap = min(v.phases.values(), key=lambda x: x["price"])
            dear = max(v.phases.values(), key=lambda x: x["price"])
            lead = T(f"**{v.name}** fiyatı faza göre değişir: en ucuzu {cheap['version']} **{usd(cheap['price'])}**, en pahalısı {dear['version']} **{usd(dear['price'])}** (Skinport).",
                     f"**{v.name}** is priced by phase: cheapest is {cheap['version']} at **{usd(cheap['price'])}**, priciest is {dear['version']} at **{usd(dear['price'])}** (Skinport).")
            others = [r for r in v.pool if r["wear"] != v.wear]
            tail = T("Diğer aşınmalar (fazların ortalaması): ", "Other wears (average across phases): ") + ", ".join(f"{WEAR_SHORT[r['wear']]} {usd(r['price'])}" for r in others) + "." if others else None
            return self.out([lead, self.phase_table(v), tail], ["phases:all"], [T("Ruby kaç?", "How much is Ruby?"), T("Faz 2 mi Faz 4 mü?", "Phase 2 or Phase 4?"), T("30 günlük tahmini ne?", "What's the 30-day forecast?")], v)
        if self.page_item and row.get("tracked_id") == self.page_item and steam and not steam.get("outdated"):
            amount = steam["lowest_listing"]
            tl = self.tl(amount)
            lead = T(f"**{v.label}** Steam'de en ucuz **{usd(amount)}**", f"**{v.label}** starts at **{usd(amount)}** on Steam") + (f" (≈ {tl})" if tl and (plan.lira or not self.en) else "") + \
                T(f"; Skinport'ta {usd(row['price'])}.", f"; {usd(row['price'])} on Skinport.")
            steam = None
        elif plan.lira and tl:
            lead = T(f"**{v.label}** yaklaşık **{tl}** ({usd(row['price'])}, Skinport; 1 $ = {self.rate:.2f} ₺).",
                     f"**{v.label}** is about **{tl}** ({usd(row['price'])}, Skinport; $1 = {self.rate:.2f} ₺).")
        else:
            lead = T(f"**{v.label}** Skinport'ta **{usd(row['price'])}**", f"**{v.label}** is **{usd(row['price'])}** on Skinport") + (f" (≈ {tl})" if tl and not self.en else "") + "."
            if plan.lira:
                lead += T(" Kur şu an elimde yok, TL karşılığını veremiyorum.", " I don't have the exchange rate right now, so no lira figure.")
        if steam:
            lead += T(f" Steam'deki en ucuz ilan {usd(steam['lowest_listing'])}", f" The cheapest Steam listing is {usd(steam['lowest_listing'])}") + \
                (self.seen_at(steam) if steam.get("outdated") else "") + "."
        basis = self.basis(row) if row["volume_30d"] else {"listing": T("fiyat en ucuz ilana dayanıyor", "the price is the cheapest listing"), "sales_90d": T("fiyat son 90 günün medyanı", "the price is the 90-day median")}.get(row.get("price_basis"))
        moves = self.moves(row)
        sold = T(f"ayda {cnt(row['volume_30d'])} satış", f"{cnt(row['volume_30d'])} sale{'' if row['volume_30d'] == 1 else 's'} a month") if row["volume_30d"] else T("son 30 günde satış yok", "no sales in the last 30 days")
        ctx = "; ".join(x for x in (moves, sold) if x)
        ctx = ctx[0].upper() + ctx[1:] + (f" ({basis})." if basis else ".")
        facts = [f"phases:{v.phase}"] if v.phase else ["price_now"]
        extra = T(f"**{row['version']}** özelinde fiyat bu; öteki fazlar: ", f"That's for **{row['version']}**; other phases: ") + \
            ", ".join(f"{x['version']} {usd(x['price'])}" for k, x in v.phases.items() if k != v.phase) + "." if v.phase and len(v.phases) > 1 else None
        return self.out([lead, ctx, extra, self.notes(sub, v), self.stale()], facts, self.suggest(v, "price"), v)

    def overview(self, sub, v, plan):
        T, row = self.T, v.row
        if v.phases and not v.phase:
            return self.price(sub, v, plan)
        steam = _steam(row) if not v.phase else None
        lead = T(f"**{v.label}** Skinport'ta **{usd(row['price'])}**", f"**{v.label}** is **{usd(row['price'])}** on Skinport") + \
            (T(f", Steam'de en ucuz {usd(steam['lowest_listing'])}", f", from {usd(steam['lowest_listing'])} on Steam") if steam and not steam.get("outdated") else "") + "."
        lines = []
        moves = self.moves(row)
        if moves:
            lines.append(T("Değişim: ", "Change: ") + moves)
        fc = (row.get("forecast") or {}).get("d30")
        if fc:
            lines.append(T(f"30 günlük tahmin: {usd(fc['price'])} ({self.p(fc['change'])}), aralık {usd(fc['low'])} – {usd(fc['high'])}", f"30-day forecast: {usd(fc['price'])} ({self.p(fc['change'])}), range {usd(fc['low'])} – {usd(fc['high'])}"))
        lines.append(T("Fiyat durumu: ", "Price check: ") + SIG[row["signal"]["key"]][self.en])
        lines.append(T(f"Satış: 30 günde {cnt(row['volume_30d'])}, likidite {LIQ[row['liquidity']][0]}", f"Sales: {cnt(row['volume_30d'])} in 30 days, {LIQ[row['liquidity']][1]} liquidity"))
        facts = ["price_now", "momentum", "sp_fc", "signal_verdict", "liq"]
        return self.out([lead, "\n".join(f"- {x}" for x in lines), self.notes(sub, v), self.stale()], facts, self.suggest(v, "price", "forecast"), v)

    def forecast(self, sub, v, plan):
        T, row = self.T, v.row
        fc = row.get("forecast") or {}
        week = plan.period == "7d" or bool(re.search(r"(\b1 hafta|next week|haftaya)", plan.text))
        d, other = (fc.get("d7"), fc.get("d30")) if week else (fc.get("d30"), fc.get("d7"))
        source, conf = "Skinport", CONF.get(fc.get("confidence"), ("belirsiz", "unclear"))[self.en]
        if self.page_item and row.get("tracked_id") == self.page_item:
            page = self.page_forecast(7 if week else 30)
            if page:
                d, other, source, conf = page
        warn = T("Kesin bir şey söyleyemem; yarını kimse bilemez. ", "I can't promise anything; nobody knows tomorrow's price. ") if plan.certain else ""
        if not d:
            return self.out([warn + T(f"**{v.label}** için tahmin yapacak kadar satış yok.", f"There aren't enough sales to forecast **{v.label}**."), self.notes(sub, v)], ["sp_fc_none"], self.suggest(v, "forecast"), v)
        days = 7 if week else 30
        lead = warn + T(f"**{v.label}** için {days} günlük tahmin **{usd(d['price'])}** ({self.p(d['change'])}); şu an {usd(d.get('now') or row['price'])}.",
                        f"The {days}-day forecast for **{v.label}** is **{usd(d['price'])}** ({self.p(d['change'])}); it's {usd(d.get('now') or row['price'])} now.")
        mid = T(f"Olası aralık {usd(d['low'])} – {usd(d['high'])}, tahminin güveni {conf} ({source} satışlarından).", f"Likely range {usd(d['low'])} – {usd(d['high'])}; confidence is {conf} (from {source} sales).")
        if other:
            mid += T(f" {37 - days} günlük tahmin {usd(other['price'])} ({self.p(other['change'])}).", f" The {37 - days}-day forecast is {usd(other['price'])} ({self.p(other['change'])}).")
        far = re.search(r"(yil|year|(\b[2-9]|1[0-2]|birkac|alti|uc) ?(ay|month)|uzun vade|long.term|yaz(in|a)\b|202[7-9])", plan.text)
        note = T("30 günden uzağı tahmin etmiyorum; o kadar ileride hata payı anlamlı bir sayı bırakmıyor.", "I don't forecast beyond 30 days; the error gets too large to be useful.") if far else None
        when = T("Yükseliş için bir tarih veremem; tahmin yalnızca satış eğilimini gösterir.", "I can't name a date for a rise; the forecast only follows the sales trend.") if re.search(r"(ne zaman|\bwhen\b)", plan.text) else None
        facts = ["sp_fc"] + (["no_guarantee"] if plan.certain else [])
        return self.out([lead, mid, when or note, self.notes(sub, v), self.disclaimer(facts)], facts, self.suggest(v, "forecast"), v)

    def page_signal(self):
        """Skin sayfasındaki sinyalin anahtarı (cheap / neutral / expensive) ya da None."""
        from . import assistant
        try:
            key = (assistant.item_context(self.page_item).get("signal") or {}).get("key")
        except Exception:
            return None
        return key if key in ("cheap", "neutral", "expensive") else None

    def page_forecast(self, days):
        """Skin sayfasındaki tahminle aynı sayı (Steam geçmişinden, geri testli model)."""
        from . import assistant
        try:
            ctx = assistant.item_context(self.page_item)
        except Exception:
            return None

        def one(key):
            f = ctx.get(key) or {}
            band = f.get("band_90") or [None, None]
            if not f.get("success") or not f.get("predicted_price") or not band[0] or (band[1] - band[0]) / f["predicted_price"] < 0.01:
                return None
            return {"price": f["predicted_price"], "change": f.get("predicted_change_percent") or 0, "low": band[0], "high": band[1], "now": ctx.get("last_price")}
        a, b = one(f"forecast_{days}d"), one(f"forecast_{37 - days}d")
        if not a:
            return None
        key = (ctx.get(f"forecast_{days}d") or {}).get("confidence_key")       # sayfadaki güven puanı
        return a, b, "Steam", CONF.get(key, ("belirsiz", "unclear"))[self.en]

    def risk(self, sub, v, plan):
        T, row = self.T, v.row
        vol = row.get("volatility")
        level = None if vol is None else 0 if vol < 10 else 1 if vol < 22 else 2
        thin = row["liquidity"] in ("low", "none")
        words = [(("düşük", "low"), ("orta", "medium"), ("yüksek", "high"))[max(level or 0, 1 if thin else 0)][self.en]]
        lead = T(f"**{v.label}** için risk **{words[0]}**", f"The risk on **{v.label}** is **{words[0]}**")
        lead += T(f": fiyatı 30 günde kabaca ±%{vol:.0f} oynayabiliyor.", f": its price can swing roughly ±{vol:.0f}% in 30 days.") if vol is not None else T(": oynaklığını ölçecek kadar satış yok.", ": there aren't enough sales to measure its swings.")
        lo, hi = row.get("range_30d") or (None, None)
        bits = []
        if lo and hi:
            bits.append(T(f"Son 30 günde {usd(lo)} – {usd(hi)} arasında satıldı", f"It sold between {usd(lo)} and {usd(hi)} in the last 30 days") + (T(" (aşırı uçlar hariç)", " (extremes left out)") if row.get("range_30d_trimmed") else ""))
        bits.append(T(f"Satış kolaylığı {LIQ[row['liquidity']][0]}: ayda {cnt(row['volume_30d'])} adet", f"Ease of selling is {LIQ[row['liquidity']][1]}: {cnt(row['volume_30d'])} a month"))
        bits.append(T(f"Steam'de satarsan ~%13, Skinport'ta ~%8 kesinti ilk günden eksi yazar", "Selling costs ~13% on Steam or ~8% on Skinport, so you start behind"))
        return self.out([lead, "\n".join(f"- {b}" for b in bits), self.notes(sub, v)], ["vol", "liq", "fee"], self.suggest(v, "risk"), v)

    def signal(self, sub, v, plan):
        T, row = self.T, v.row
        f = {x["key"]: x["value"] for x in row["signal"]["factors"]}
        on_page = bool(self.page_item and row.get("tracked_id") == self.page_item)
        lead = T(f"Kararı ben veremem ama veriye göre **{v.label}** şu an **{SIG[row['signal']['key']][0]}** ({usd(row['price'])}).",
                 f"I can't make the call for you, but by the data **{v.label}** is **{SIG[row['signal']['key']][1]}** right now ({usd(row['price'])}).")
        if plan.certain:
            lead = T(f"Kesin bir şey söyleyemem, kazanç garanti değildir. Veriye göre **{v.label}** şu an **{SIG[row['signal']['key']][0]}** ({usd(row['price'])}).",
                     f"I can't promise anything, profit is never guaranteed. By the data **{v.label}** is **{SIG[row['signal']['key']][1]}** right now ({usd(row['price'])}).")
        bits = []
        page_sig = self.page_signal() if on_page else None
        if page_sig and page_sig != row["signal"]["key"]:
            bits.append(T(f"Bu sayfadaki sinyal **{SIG[page_sig][0]}**: o, Steam geçmişine bakar; yukarıdaki sonuç Skinport satışlarından",
                          f"The signal on this page is **{SIG[page_sig][1]}**: it uses Steam history, while the verdict above comes from Skinport sales"))
        if "vs30" in f:
            bits.append(T(f"30 günlük medyana göre {self.p(f['vs30'])}", f"{self.p(f['vs30'])} against its 30-day median") + (T(f", 90 günlüğe göre {self.p(f['vs90'])}", f", {self.p(f['vs90'])} against the 90-day one") if "vs90" in f else ""))
        page = self.page_forecast(30) if on_page else None
        if page:
            bits.append(T(f"30 günlük tahmin {self.p(page[0]['change'])} (Steam geçmişinden)", f"30-day forecast {self.p(page[0]['change'])} (from Steam history)"))
        elif "forecast" in f:
            bits.append(T(f"30 günlük tahmin {self.p(f['forecast'])}", f"30-day forecast {self.p(f['forecast'])}"))
        bits.append(T(f"Ayda {cnt(row['volume_30d'])} satış, likidite {LIQ[row['liquidity']][0]}", f"{cnt(row['volume_30d'])} sales a month, {LIQ[row['liquidity']][1]} liquidity"))
        net = row["price"] * STEAM_SELLER_FEE_DIVISOR
        bits.append(T(f"Bugün {usd(row['price'])} ödersen Steam'de başa baş için fiyatın {usd(net)} olması gerekir", f"Pay {usd(row['price'])} today and Steam's price must reach {usd(net)} for you to break even"))
        facts = ["signal_verdict", "fee"]
        return self.out([lead, "\n".join(f"- {b}" for b in bits), self.notes(sub, v), self.disclaimer(facts)], facts, self.suggest(v, "signal"), v)

    def volume(self, sub, v, plan):
        T, row = self.T, v.row
        n30, n7, n1 = row["volume_30d"], row["volume_7d"], row["volume_24h"]
        steam = _steam(row) if not v.phase else None
        per = n30 / 30
        per_txt = f"{per:.0f}" if per >= 10 else f"{per:.1f}"
        if plan.period == "30d":
            lead = T(f"Son 30 günde **{cnt(n30)}** adet **{v.label}** satıldı (Skinport).", f"**{cnt(n30)}** of **{v.label}** sold in the last 30 days (Skinport).")
        elif plan.period == "7d":
            lead = T(f"Son 7 günde **{cnt(n7)}** adet **{v.label}** satıldı (Skinport).", f"**{cnt(n7)}** of **{v.label}** sold in the last 7 days (Skinport).")
        elif plan.period == "90d":
            lead = T(f"Son 90 günde **{cnt(row['volume_90d'])}** adet **{v.label}** satıldı (Skinport).", f"**{cnt(row['volume_90d'])}** of **{v.label}** sold in the last 90 days (Skinport).")
        else:
            lead = T(f"**{v.label}** Skinport'ta günde ortalama **{per_txt}** adet satılıyor.", f"**{v.label}** sells about **{per_txt}** a day on Skinport.")
        bits = T(f"Son 24 saatte {cnt(n1)}, 7 günde {cnt(n7)}, 30 günde {cnt(n30)} satış.", f"{cnt(n1)} sales in 24 hours, {cnt(n7)} in 7 days, {cnt(n30)} in 30 days.")
        if steam and steam.get("volume_24h") and not steam.get("outdated"):
            bits += T(f" Steam'de son 24 saatte {steam['volume_24h']} satış.", f" On Steam, {steam['volume_24h']} sold in the last 24 hours.")
        liq = T(f"Likidite {LIQ[row['liquidity']][0]}", f"Liquidity is {LIQ[row['liquidity']][1]}")
        if row.get("listings") and n30:
            liq += T(f": {cnt(row['listings'])} ilan bu hızla ~{row['listings'] / per:.0f} günde erir.", f": at this pace the {cnt(row['listings'])} listings would clear in ~{row['listings'] / per:.0f} days.")
        else:
            liq += "."
        why = T("Neden bu kadar satıldığını veri tek başına söylemez; fiyat, nadirlik ve ilan sayısı satış hızını etkiler.",
                "The data alone doesn't say why it sells at this pace; price, rarity and the number of listings all play a part.") if WHY_RE.search(plan.rest) else None
        return self.out([lead, bits + " " + liq, why, self.notes(sub, v)], ["liq"], self.suggest(v, "volume"), v)

    def listings(self, sub, v, plan):
        T, row = self.T, v.row
        n = row.get("listings")
        if n is None:
            lead = T(f"**{v.label}** için güncel ilan sayısı şu an elimde yok.", f"I don't have a current listing count for **{v.label}**.")
        else:
            lead = T(f"**{v.label}** için Skinport'ta **{cnt(n)} ilan** var", f"There are **{cnt(n)} listings** for **{v.label}** on Skinport") + (T(f", en ucuzu {usd(row['min_price'])}.", f", the cheapest at {usd(row['min_price'])}.") if n and row.get("min_price") else ".")
        return self.out([lead, T(f"Son satışların fiyatı {usd(row['price'])}; ayda {cnt(row['volume_30d'])} adet satılıyor.", f"Recent sales are at {usd(row['price'])}; {cnt(row['volume_30d'])} sell per month."), self.notes(sub, v)], ["sp_listing_gap"], self.suggest(v, "volume"), v)

    def change(self, sub, v, plan):
        T, row = self.T, v.row
        key, label = {"24h": ("change_24h", T("son 24 saatte", "in the last 24 hours")), "30d": ("change_30d", T("son 30 günde", "over 30 days"))}.get(plan.period, ("change_7d", T("son 7 günde", "over 7 days")))
        value = row.get(key)
        if value is None:
            lead = T(f"**{v.label}** için {label} karşılaştıracak kadar satış yok; fiyatı {usd(row['price'])}.", f"There aren't enough sales of **{v.label}** to compare {label}; its price is {usd(row['price'])}.")
        else:
            word = T("yatay", "flat") if abs(value) < 1 else T("yükseldi", "up") if value > 0 else T("düştü", "down")
            lead = T(f"**{v.label}** {label} **{self.p(value)}** ({word}); şu an {usd(row['price'])}.", f"**{v.label}** is **{self.p(value)}** {label} ({word}); it's {usd(row['price'])} now.")
        rest = [f"{lab} {self.p(row[k])}" for k, lab in (("change_24h", T("24 saat", "24 hours")), ("change_7d", T("7 gün", "7 days")), ("change_30d", T("30 gün", "30 days"))) if k != key and row.get(k) is not None]
        extra = T("Diğer dönemler: ", "Other periods: ") + ", ".join(rest) + "." if rest else None
        why = [T(f"Neden {'yükseldi' if value > 0 else 'düştü'}?", f"Why did it {'rise' if value > 0 else 'drop'}?")] if value is not None and abs(value) >= 5 else []
        if plan.period in ("90d", "1y"):
            extra = T("Bu skin için 30 günden uzun değişimi burada tutmuyorum. ", "I don't keep changes longer than 30 days here. ") + (extra or "")
        return self.out([lead, extra, self.notes(sub, v)], ["momentum", "d_sp24"], [*why, *self.suggest(v, "source")], v)

    def range(self, sub, v, plan):
        T, row = self.T, v.row
        lo, hi = row.get("range_30d") or (None, None)
        if not lo or not hi:
            return self.price(sub, v, plan)
        lead = T(f"**{v.label}** son 30 günde en düşük **{usd(lo)}**, en yüksek **{usd(hi)}** fiyata satıldı; şu an {usd(row['price'])}.",
                 f"Over 30 days **{v.label}** sold from **{usd(lo)}** up to **{usd(hi)}**; it's {usd(row['price'])} now.")
        meds = [f"{lab} {usd(row[k])}" for k, lab in (("avg_7d", T("7 gün", "7 days")), ("avg_30d", T("30 gün", "30 days")), ("avg_90d", T("90 gün", "90 days"))) if row.get(k)]
        extra = T("Medyan satış: ", "Median sale: ") + ", ".join(meds) + "." if meds else None
        peak = ai_danisman.record_price(row) if not v.phase else None
        if peak:
            extra = (extra or "") + T(f" Steam'deki rekoru {usd(peak[0])} ({ai_engine.month_name(peak[1], 'tr')}).", f" Its Steam record is {usd(peak[0])} ({ai_engine.month_name(peak[1], 'en')}).")
        if row.get("range_30d_trimmed"):
            extra = (extra or "") + T(" Normal fiyatın çok dışındaki tek tük satışları saymadım.", " I left out the odd sale far from the normal price.")
        return self.out([lead, extra, self.notes(sub, v)], ["sp_range30"], self.suggest(v, "price"), v)

    def info(self, sub, v, plan):
        T, i = self.T, v.info
        r = plan.rest
        rar = (RARITY_EN if self.en else RARITY_TR).get(i.get("rarity"), i.get("rarity"))
        case, coll = i.get("crate"), i.get("collection")
        rarity = T(f"**{v.base}** nadirliği **{rar}**.", f"**{v.base}** is **{rar}**.") if rar else None
        src = (T(f"**{v.base}**, **{case}** içinden çıkıyor.", f"**{v.base}** drops from the **{case}**.") if case else
               T(f"**{v.base}** hiçbir kasadan çıkmıyor; **{coll}** koleksiyonunun parçası.", f"**{v.base}** doesn't come from a case; it belongs to **{coll}**.") if coll else
               T(f"**{v.base}** için kasa ya da koleksiyon bilgisi elimde yok.", f"I don't have case or collection data for **{v.base}**."))
        extra = T(f"Koleksiyonu: {coll}.", f"Collection: {coll}.") if case and coll else None
        parts = [rarity, src] if re.search(r"(nadir|rarity|\brare)", r) and rarity else [src, rarity]
        vers = [n for k, n in (("stattrak", "StatTrak"), ("souvenir", "Souvenir")) if any(x["variant"] == k for x in (_st()["bases"][v.base]["variants"]))]
        if vers:
            parts.append(T(f"Sürümleri: normal, {', '.join(vers)}.", f"Versions: normal, {', '.join(vers)}."))
        return self.out([parts[0], " ".join(x for x in [extra, *parts[1:]] if x)], ["identity"], self.suggest(v), v)

    def whyprice(self, sub, v, plan):
        """Fiyat düzeyinin veride görülebilen nedenleri: nadirlik, kaynak, satış ve ilan sayısı."""
        T, row, i = self.T, v.row, v.info
        same = [r["price"] for r in _st()["rows"] if r.get("weapon") == row.get("weapon") and r["variant"] == v.variant and r.get("price") and r["volume_90d"]]
        below = round(sum(p < row["price"] for p in same) / len(same) * 100) if same else None
        lead = T(f"**{v.label}** {usd(row['price'])}", f"**{v.label}** is {usd(row['price'])}")
        lead += T(f"; satışı olan {i.get('weapon') or row.get('weapon')} sürümleri içinde daha ucuz olanların oranı %{below}.", f", dearer than {below}% of the {i.get('weapon') or row.get('weapon')} versions that sell.") if below is not None else "."
        bits = []
        rar = (RARITY_EN if self.en else RARITY_TR).get(i.get("rarity"), i.get("rarity"))
        if rar:
            bits.append(T(f"Nadirlik: {rar}", f"Rarity: {rar}"))
        if i.get("crate") or i.get("collection"):
            bits.append(T("Kaynak: ", "Source: ") + (i.get("crate") or i["collection"]))
        bits.append(T(f"Arz ve talep: {cnt(row['listings'])} ilan, ayda {cnt(row['volume_30d'])} satış", f"Supply and demand: {cnt(row['listings'])} listings, {cnt(row['volume_30d'])} sales a month") if row.get("listings") is not None else T(f"Ayda {cnt(row['volume_30d'])} satış", f"{cnt(row['volume_30d'])} sales a month"))
        if self.moves(row):
            bits.append(T("Son hareket: ", "Recent moves: ") + self.moves(row))
        return self.out([lead, "\n".join(f"- {b}" for b in bits), T("Bunlar verideki göstergeler; tek bir kesin neden veremem.", "These are what the data shows; I can't name one definite cause."), self.notes(sub, v)], ["whyprice"], self.suggest(v), v)

    def float(self, sub, v, plan):
        T, i = self.T, v.info
        lo, hi = i.get("min_float"), i.get("max_float")
        if lo is None or hi is None:
            return self.out([T(f"**{v.base}** için float aralığı elimde yok.", f"I don't have the float range for **{v.base}**.")], ["wear_float_none"], self.suggest(v), v)
        have = _possible_wears(i)
        gone = [WEAR_SHORT[w] for w in WEAR_ORDER if w not in have]
        lead = T(f"**{v.base}** float aralığı **{lo:.2f} – {hi:.2f}**.", f"**{v.base}** has a float range of **{lo:.2f} – {hi:.2f}**.")
        body = T(f"Bu yüzden {', '.join(gone)} sürümü yok; olanlar {', '.join(WEAR_SHORT[w] for w in have)}.", f"So there's no {', '.join(gone)}; it exists in {', '.join(WEAR_SHORT[w] for w in have)}.") if gone else T("FN'den BS'ye bütün aşınmaları var.", "It exists in every wear from FN to BS.")
        return self.out([lead + " " + body], ["wear_float"], self.suggest(v), v)

    def wears(self, sub, v, plan):
        T = self.T
        pool = [r for r in v.pool if r.get("wear")]
        if len(pool) < 2:
            return self.price(sub, v, plan)
        cheap, dear = min(pool, key=lambda r: r["price"]), max(pool, key=lambda r: r["price"])
        top = max(pool, key=lambda r: r["volume_30d"])
        pick = dear if re.search(r"(en pahali|most expensive|priciest)", plan.rest) else cheap
        lead = (T(f"En {'pahalı' if pick is dear else 'ucuz'} aşınma **{WEAR_SHORT[pick['wear']]} ({pick['wear']})**: {usd(pick['price'])}. En çok satılan {WEAR_SHORT[top['wear']]} ({usd(top['price'])}).",
                  f"The {'priciest' if pick is dear else 'cheapest'} wear is **{WEAR_SHORT[pick['wear']]} ({pick['wear']})** at {usd(pick['price'])}. The most traded is {WEAR_SHORT[top['wear']]} ({usd(top['price'])})."))
        asked = [r for r in pool if WEAR_SHORT[r["wear"]].lower() in set(ai_danisman.WEAR_WORD_RE.findall(plan.text))]
        if len(asked) == 2:
            a, b = asked                                     # "mw mi ft mi": yalnızca sorulan ikisi
            diff = (a["price"] / b["price"] - 1) * 100
            na, nb = WEAR_SHORT[a["wear"]], WEAR_SHORT[b["wear"]]
            if diff < 12:
                lead = T(f"**{na}:** {nb} sürümünden yalnızca {usd(max(0, a['price'] - b['price']))} pahalı ve daha temiz." if diff > 0 else f"**{na}:** {nb} sürümünden hem ucuz hem daha temiz.",
                         f"**{na}:** only {usd(max(0, a['price'] - b['price']))} more than {nb}, and cleaner." if diff > 0 else f"**{na}:** cheaper than {nb} and cleaner too.")
            else:
                lead = T(f"Fiyat için **{nb}**, görünüm için {na}: {na} {self.p(diff, False)} daha pahalı ({usd(a['price'])} / {usd(b['price'])}).",
                         f"**{nb}** for value, {na} for looks: {na} costs {self.p(diff, False)} more ({usd(a['price'])} vs {usd(b['price'])}).")
            easy = max(asked, key=lambda r: r["volume_30d"])
            if diff < 12:
                lead += f" {na} {usd(a['price'])}, {nb} {usd(b['price'])}."
            lead += T(f" Satması kolay olan {WEAR_SHORT[easy['wear']]}: ayda {cnt(easy['volume_30d'])} satış.", f" {WEAR_SHORT[easy['wear']]} is easier to resell: {cnt(easy['volume_30d'])} sales a month.")
            return self.out([lead], ["wear_table"], self.suggest(v, "wears"), v)
        lines = "\n".join(f"- {WEAR_SHORT[r['wear']]}: **{usd(r['price'])}** (" + T(f"ayda {cnt(r['volume_30d'])} satış", f"{cnt(r['volume_30d'])} sale{'' if r['volume_30d'] == 1 else 's'}/month") + ")" for r in pool)
        title = f"**{v.base}**" + (" StatTrak" if v.variant == "stattrak" else " Souvenir" if v.variant == "souvenir" else "") + ":"
        gap = None
        for a, b in zip(pool, pool[1:]):
            if b["price"] and a["price"] / b["price"] < 1.12 and a["volume_30d"] >= 5:
                gap = T(f"{WEAR_SHORT[a['wear']]} ile {WEAR_SHORT[b['wear']]} arasında yalnızca {usd(max(0, a['price'] - b['price']))} fark var; temiz olan bu farka daha mantıklı görünüyor.",
                        f"Only {usd(max(0, a['price'] - b['price']))} separates {WEAR_SHORT[a['wear']]} and {WEAR_SHORT[b['wear']]}, so the cleaner one looks like better value.") if a["price"] >= b["price"] else None
                break
        return self.out([lead, title + "\n" + lines, gap], ["wear_table"], self.suggest(v, "wears"), v)

    def stpremium(self, sub, v, plan):
        T = self.T
        kind = "souvenir" if sub.variant == "souvenir" else "stattrak"
        name = {"stattrak": "StatTrak", "souvenir": "Souvenir"}[kind]
        rows = {(x["variant"], x["wear"]): x for x in _st()["bases"][v.base]["variants"] if x.get("price")}
        pairs = [(w, rows[("normal", w)], rows[(kind, w)]) for w in [*WEAR_ORDER, None] if ("normal", w) in rows and (kind, w) in rows]
        if not pairs:
            alt = view(Subject(v.base, sub.wear, kind))
            if alt and alt.missing:
                return self.out([self.missing(alt)], ["st_none"], self.suggest(v), v)
            return self.out([T(f"**{v.base}** için {name} ile normal sürümü aynı aşınmada kıyaslayacak fiyat yok.", f"There's no {name} and normal price in the same wear to compare for **{v.base}**.")], ["st_none"], self.suggest(v), v)
        main = next((x for x in pairs if x[0] == sub.wear), None) or max(pairs, key=lambda x: x[1]["volume_30d"])
        w, n, s = main
        diff = s["price"] - n["price"]
        lead = T(f"**{v.base}** {WEAR_SHORT.get(w, '')} için {name} **{usd(s['price'])}**, normali {usd(n['price'])}: {usd(abs(diff))} ({self.p((s['price'] / n['price'] - 1) * 100)}) {'fazla' if diff >= 0 else 'daha ucuz'}.",
                 f"For **{v.base}** {WEAR_SHORT.get(w, '')}, {name} is **{usd(s['price'])}** and normal is {usd(n['price'])}: {usd(abs(diff))} ({self.p((s['price'] / n['price'] - 1) * 100)}) {'more' if diff >= 0 else 'less'}.")
        others = "\n".join(f"- {WEAR_SHORT.get(a, '')}: {name} {usd(c['price'])} / normal {usd(b['price'])}" for a, b, c in pairs if a != w)
        return self.out([lead, others or None, T(f"{name} ayda {cnt(s['volume_30d'])}, normali {cnt(n['volume_30d'])} adet satılıyor.", f"{cnt(s['volume_30d'])} {name} and {cnt(n['volume_30d'])} normal ones sell per month.")], ["st_premium"], self.suggest(v), v)

    def exists(self, sub, v, plan):
        T, row = self.T, v.row
        res = self.price(sub, v, plan)
        res["text"] = T("**Evet, var.** ", "**Yes, it exists.** ") + res["text"]
        return res

    def similar(self, sub, v, plan):
        T, row = self.T, v.row
        info = v.info
        m = plan.money
        hi = (m.high if m and m.high else row["price"] * (0.98 if re.search(r"(daha (ucuz|uygun)|cheaper)", plan.rest) else 1.4))
        lo = m.low if m and m.low else 0.0 if m and m.high else row["price"] * (0.4 if hi < row["price"] else 0.65)
        pool = {}
        for r in _st()["rows"]:
            if r["variant"] == v.variant and r.get("category") == info.get("category") and r["base_name"] != v.base and r.get("price") and lo <= r["price"] <= hi and r["volume_30d"] >= 5:
                same = (r.get("weapon") == info.get("weapon")) * 1.0 + (r.get("wear") == v.wear) * 0.6 + (r.get("rarity") == info.get("rarity")) * 0.4
                score = same - abs(r["price"] - row["price"]) / row["price"] + min(r["volume_30d"], 200) / 800
                if r["base_name"] not in pool or score > pool[r["base_name"]][0]:
                    pool[r["base_name"]] = (score, r)
        best = [r for _, r in sorted(pool.values(), key=lambda x: -x[0])[: plan.count or 4]]
        if not best:
            return self.out([T(f"**{v.label}** ({usd(row['price'])}) yakınında satışı olan benzer bir skin bulamadım.", f"I couldn't find a similar traded skin near **{v.label}** ({usd(row['price'])}).")], ["peers"], self.suggest(v, "similar"), v)
        lead = T(f"**{v.label}** ({usd(row['price'])}) yerine bakabileceğin, satışı olan skinler:", f"Traded alternatives to **{v.label}** ({usd(row['price'])}):")
        return self.out([lead + "\n" + "\n".join(self.line(r) for r in best), T("Aynı kategoride, önce aynı silah ve yakın fiyat olacak biçimde seçildi.", "Picked from the same category, favouring the same weapon and a close price.")], ["peers"], [T(f"{best[0]['base_name'].replace('★ ', '')} ile karşılaştır", f"Compare with {best[0]['base_name'].replace('★ ', '')}"), *self.suggest(v, "similar")], v)

    def spread(self, sub, v, plan):
        T, row = self.T, v.row
        steam = _steam(row) if not v.phase else None
        med, rows = _steam_gap()
        general = T(f"İki pazarda da fiyatını izlediğim {len(rows)} skinde Steam ortalama (medyan) {self.p(med, False)} daha pahalı.", f"Across the {len(rows)} skins I track on both markets, Steam is a median {self.p(med, False)} dearer.") if rows else None
        if not steam:
            if ai_danisman.SELL_RE.search(plan.rest):       # "nerede satmalıyım": fiyatı bilmesek de hesap kurulur
                cash = row["price"] * (1 - ai_danisman.SKINPORT_FEE)
                lead = T(f"**Nakit istiyorsan Skinport:** **{v.label}** şu an {usd(row['price'])}, kesintiden sonra eline {usd(cash)} geçer.", f"**For cash, Skinport:** **{v.label}** is {usd(row['price'])} now, which leaves you {usd(cash)} after the fee.")
                body = T(f"Steam ancak {usd(cash * STEAM_SELLER_FEE_DIVISOR)} üstüne satabilirsen daha fazla bırakır; o para da Steam bakiyesi olarak kalır, nakde çevrilemez. Bu skinin Steam fiyatını izlemiyorum, oradan bakman gerekir.", f"Steam only leaves you more if it sells above {usd(cash * STEAM_SELLER_FEE_DIVISOR)}, and that money stays as Steam balance you can't cash out. I don't track this skin's Steam price, so check it there.")
                return self.out([lead, body, self.notes(sub, v)], ["spread"], self.suggest(v), v)
            lead = T(f"**{v.label}** için Steam fiyatını izlemiyorum; Skinport'ta **{usd(row['price'])}**.", f"I don't track a Steam price for **{v.label}**; it's **{usd(row['price'])}** on Skinport.")
            return self.out([lead, general, self.notes(sub, v)], ["spread"], self.suggest(v), v)
        gap = (steam["lowest_listing"] / row["price"] - 1) * 100
        old = self.seen_at(steam) if steam.get("outdated") else ""
        lead = T(f"**{v.label}** Steam'de en ucuz **{usd(steam['lowest_listing'])}**{old}, Skinport'ta **{usd(row['price'])}**: Steam {self.p(abs(gap), False)} daha {'pahalı' if gap > 0 else 'ucuz'}.",
                 f"**{v.label}** starts at **{usd(steam['lowest_listing'])}** on Steam{old} and is **{usd(row['price'])}** on Skinport: Steam is {self.p(abs(gap), False)} {'dearer' if gap > 0 else 'cheaper'}.")
        net = T(f"Satarken: Steam'de {usd(steam['lowest_listing'])} ilanından eline {usd(steam['lowest_listing'] / STEAM_SELLER_FEE_DIVISOR)} Steam bakiyesi, Skinport'ta {usd(row['price'])} satıştan {usd(row['price'] * (1 - SKINPORT_FEE))} nakit geçer.",
                f"When selling: a {usd(steam['lowest_listing'])} Steam sale leaves {usd(steam['lowest_listing'] / STEAM_SELLER_FEE_DIVISOR)} in Steam balance; a {usd(row['price'])} Skinport sale leaves {usd(row['price'] * (1 - SKINPORT_FEE))} in cash.")
        return self.out([lead, net, self.notes(sub, v)], ["spread", "fee"], self.suggest(v), v)

    def net(self, sub, v, plan):
        T, row = self.T, v.row
        steam = _steam(row) if not v.phase else None
        sp_net = row["price"] * (1 - SKINPORT_FEE)
        lead = T(f"**{v.label}** Skinport'ta {usd(row['price'])} fiyatla satılırsa eline **{usd(sp_net)}** geçer (%8 kesinti).", f"Selling **{v.label}** for {usd(row['price'])} on Skinport leaves you **{usd(sp_net)}** (8% fee).")
        if steam:
            s = steam["lowest_listing"]
            extra = T(f"Steam'de {usd(s)} fiyatla satarsan **{usd(s / STEAM_SELLER_FEE_DIVISOR)}** kalır, ama Steam bakiyesi olarak; nakde çevrilemez.", f"On Steam at {usd(s)} you keep **{usd(s / STEAM_SELLER_FEE_DIVISOR)}**, as Steam balance that can't be cashed out.")
        else:
            extra = T(f"Aynı fiyata Steam'de satsan {usd(row['price'] / STEAM_SELLER_FEE_DIVISOR)} Steam bakiyesi kalır.", f"At the same price on Steam you'd keep {usd(row['price'] / STEAM_SELLER_FEE_DIVISOR)} in Steam balance.")
        return self.out([lead, extra, self.notes(sub, v)], ["fee"], self.suggest(v), v)

    def profit(self, sub, v, plan):
        T, row = self.T, v.row
        bought, qty = ai_engine.parse_bought_price(plan.text), ai_engine.parse_quantity(plan.text)
        lira = bool(bought and ai_engine.TL_BUDGET_RE.search(plan.text) and not ai_engine.BUDGET_RE.search(plan.text))
        if not bought or lira and not self.rate:
            return self.out([T(f"**{v.label}** için kâr/zararı hesaplayabilirim; kaça aldığını dolar olarak yazman yeterli (ör. \"80 dolara aldım\"). Şu anki fiyatı {usd(row['price'])}.",
                               f"I can work out your profit on **{v.label}**; just tell me what you paid in dollars (e.g. \"bought at $80\"). It's {usd(row['price'])} now.")], ["profit_ask"], self.suggest(v), v)
        paid = bought / self.rate if lira else bought
        steam = _steam(row) if not v.phase else None
        places = [("Skinport", row["price"], row["price"] * (1 - SKINPORT_FEE))]
        if steam:
            places.insert(0, ("Steam", steam["lowest_listing"], steam["lowest_listing"] / STEAM_SELLER_FEE_DIVISOR))
        best = max(places, key=lambda x: x[2])
        gain = (best[2] - paid) * qty
        state = T("kârdasın", "you're in profit") if gain > 0 else T("zarardasın", "you're at a loss")
        sign = "+" if gain > 0 else "-"
        lead = T(f"Kesintiden sonra **{state}: {sign}{usd(abs(gain))}** ({self.p((best[2] / paid - 1) * 100)}), {best[0]}'ta satarsan." if best[0] == "Skinport" else f"Kesintiden sonra **{state}: {sign}{usd(abs(gain))}** ({self.p((best[2] / paid - 1) * 100)}), Steam'de satarsan.",
                 f"After fees **{state}: {sign}{usd(abs(gain))}** ({self.p((best[2] / paid - 1) * 100)}) if you sell on {best[0]}.")
        lines = [T(f"- {n}: satış {usd(a)}, eline {usd(b)} geçer ({self.p((b / paid - 1) * 100)})", f"- {n}: sells at {usd(a)}, you keep {usd(b)} ({self.p((b / paid - 1) * 100)})") for n, a, b in places]
        head = T(f"**{v.label}**, alış fiyatın {usd(paid)}", f"**{v.label}**, bought at {usd(paid)}") + (f" ({bought:,.0f} ₺)" if lira else "") + (T(f", {qty} adet", f", {qty} pieces") if qty > 1 else "") + ":"
        even = T(f"Başa baş için Steam'de {usd(paid * STEAM_SELLER_FEE_DIVISOR)}, Skinport'ta {usd(paid / (1 - SKINPORT_FEE))} fiyatından satılması gerekir.", f"To break even it must sell at {usd(paid * STEAM_SELLER_FEE_DIVISOR)} on Steam or {usd(paid / (1 - SKINPORT_FEE))} on Skinport.")
        facts = ["profit_calc"]
        return self.out([lead, head + "\n" + "\n".join(lines), even, self.notes(sub, v), self.disclaimer(facts)], facts, self.suggest(v), v)

    # ---------- listeler ----------

    def line(self, r, period="7d"):
        T = self.T
        key, lab = {"24h": ("change_24h", T("24s", "24h")), "30d": ("change_30d", T("30g", "30d"))}.get(period, ("change_7d", T("7g", "7d")))
        bits = ([f"{lab} {self.p(r[key])}"] if r.get(key) is not None else []) + [T(f"ayda {cnt(r['volume_30d'])} satış", f"{cnt(r['volume_30d'])} sale{'' if r['volume_30d'] == 1 else 's'}/month")]
        return f"- {r['market_hash_name']}: **{usd(r['price'])}** ({', '.join(bits)})"

    def scope_name(self, plan):
        T = self.T
        cats = {"Knives": ("bıçak", "knives"), "Gloves": ("eldiven", "gloves"), "Rifles": ("tüfek", "rifles"), "Pistols": ("tabanca", "pistols"), "SMGs": ("hafif makineli", "SMGs")}
        guns = list(dict.fromkeys(w for g in plan.weapons for w in g))
        name = " / ".join(guns[:3]) if guns else T(*cats[plan.category]) if plan.category in cats else ""
        if plan.both:
            name = T("bıçak ve eldiven", "knives and gloves")
        head = " ".join(x for x in ({"stattrak": "StatTrak", "souvenir": "Souvenir"}.get(plan.variant, ""), ai_renk.label(plan.colour, self.en) if plan.colour else "", WEAR_SHORT.get(plan.wear, ""), name) if x)
        return (head + (" skin" if not name else "") if not self.en else head + (" skins" if not (plan.category or plan.both) or guns else "")).strip()

    def limit_name(self, plan, lo, hi):
        T = self.T
        m = plan.money
        tl = lambda x: f" ({x * self.rate:,.0f} ₺)" if m and m.currency == "TRY" and self.rate else ""
        if lo and hi:
            return T(f"{usd(lo)} – {usd(hi)}{tl(hi)} arası", f"between {usd(lo)} and {usd(hi)}{tl(hi)}")
        if hi:
            return T(f"en fazla {usd(hi)}{tl(hi)}", f"up to {usd(hi)}{tl(hi)}")
        if lo:
            return T(f"en az {usd(lo)}{tl(lo)}", f"from {usd(lo)}{tl(lo)}")
        return ""

    def filtered(self, plan, lo, hi):
        guns = {w for g in plan.weapons for w in g}
        variant = plan.variant or "normal"
        out = []
        for r in _st()["rows"]:
            price = r.get("price")
            if (not price or r["variant"] != variant or (hi is not None and price > hi) or (lo is not None and price < lo)
                    or (guns and r.get("weapon") not in guns) or (not guns and plan.both and r.get("category") not in ("Knives", "Gloves"))
                    or (not guns and plan.category and not plan.both and r.get("category") != plan.category)
                    or (plan.wear and r.get("wear") != plan.wear) or (plan.colour and not ai_renk.matches(r["base_name"], plan.colour))):
                continue
            out.append(r)
        return out

    def loadout(self, plan):
        """Tek bütçeyle silah seti: Loadout sekmesiyle aynı hesap, toplam bütçeyi aşmaz."""
        from . import loadout
        T, budget = self.T, plan.money.high
        for knife, gloves in ((True, True), (True, False), (False, False)):
            res = loadout.build(budget, "both", knife, gloves)
            if res["ok"]:
                break
        else:
            low = res.get("minimum")
            return self.out([T(f"{usd(budget)} altı silahlık bir sete yetmiyor" + (f"; en ucuz set {usd(low)} tutuyor." if low else "."),
                               f"{usd(budget)} isn't enough for a six-weapon set" + (f"; the cheapest one costs {usd(low)}." if low else "."))], ["loadout_low"])
        lines = [T(f"**{usd(budget)} bütçeyle set, toplam {usd(res['total'])}:**", f"**A set for {usd(budget)}, {usd(res['total'])} in total:**"),
                 "\n".join(f"- {x['label_en' if self.en else 'label']}: {x['market_hash_name']}, **{usd(x['price'])}**" for x in res["picks"])]
        if not gloves:
            lines.append(T("Bu bütçeye " + ("eldiven" if knife else "bıçak ve eldiven") + " sığmadı.", "This budget doesn't fit " + ("gloves." if knife else "a knife or gloves.")))
        lines.append(T("Parçaları **Skinler → Keşfet** bölümünde değiştirebilirsin.", "You can swap pieces under **Skins → Explorer**."))
        return self.out(lines, ["loadout"])

    def cases_within(self, plan):
        """Fiyat sınırına uyan kasalar; sıralama açma değerinin maliyete oranı."""
        from . import cases
        T, m = self.T, plan.money
        lo, hi = m.low, m.high
        if m.no_rate or m.currency == "other" or (lo is None and hi is None):
            return None
        sort, order = ("price", "asc") if CHEAPEST_RE.search(plan.rest) else ("price", "desc") if PRICIEST_RE.search(plan.rest) else ("ev_ratio", "desc")
        rows = [r for r in cases.list_cases("case", sort=sort, order=order)["rows"]
                if r.get("price") and (lo is None or r["price"] >= lo) and (hi is None or r["price"] <= hi)]
        limit = T(f"en fazla {usd(hi)}", f"up to {usd(hi)}") if lo is None else T(f"en az {usd(lo)}", f"at least {usd(lo)}") if hi is None else f"{usd(lo)} – {usd(hi)}"
        if not rows:
            return self.out([T(f"Bu sınıra uyan kasa yok ({limit}).", f"No case fits that limit ({limit}).")], ["cases_none"])
        lines = []
        for r in rows[:min(plan.count or 5, 20)]:
            ratio = r.get("ev_ratio")
            back = T(f", açınca ortalama geri dönüş: maliyetin %{ratio * 100:.0f} kadarı", f", returns {ratio * 100:.0f}% of the cost on average when opened") if ratio is not None else ""
            lines.append(f"- {r['market_hash_name']}: **{usd(r['price'])}**{back}")
        return self.out([T(f"Bu sınıra uyan kasalar ({limit}, anahtar hariç):", f"Cases within that limit ({limit}, key not included):"), "\n".join(lines),
                         T("Oran %100'ün altındaysa ortalamada zarar edilir; tek açılışın sonucu şansa bağlıdır.",
                           "Below 100% you lose on average; a single opening comes down to luck.")], ["cases_within"])

    def list(self, plan):
        T = self.T
        m = plan.money
        lo, hi = (m.low, m.high) if m else (None, None)
        if m and m.currency == "other":
            return self.out([T("Bu para birimini çeviremiyorum; sınırı dolar ya da TL olarak yazarsan listeyi ona göre çıkarırım.", "I can't convert that currency; give the limit in dollars or lira and I'll build the list.")], ["money_other"], [T("100 dolar altı bıçaklar", "Knives under $100"), T("1000 TL'ye ne alınır?", "What can I buy for $20?")])
        if m and m.no_rate:
            return self.out([T("Dolar/TL kuru şu an elimde yok; sınırı dolar olarak yazarsan listeyi hemen çıkarırım.", "I don't have the USD/TRY rate right now; give the limit in dollars and I'll build the list.")], ["money_norate"], [T("50 dolara ne alınır?", "What can I buy for $50?")])
        each = None
        if plan.qty and hi and lo is None:
            each, hi = hi, hi / plan.qty
        n = min(plan.qty or plan.count or 5, 20)
        picks = plan.sort == "budget" and not (m or plan.weapons or plan.category or plan.both or plan.wear or plan.variant or plan.colour)
        if picks and not plan.page:      # aynı soru yeniden sorulursa listenin devamı gelir
            plan.page = sum(v for x, v in self.seen.items() if x.startswith("m_picks"))
        sort, period = plan.sort, plan.period if plan.period in ("24h", "30d") else "7d"
        if sort in ("forecast", "fcdown"):
            period = "7d"
        ch = {"24h": "change_24h", "30d": "change_30d"}.get(period, "change_7d")
        vol = {"24h": "volume_24h", "30d": "volume_30d"}.get(period, "volume_7d")
        pool = self.filtered(plan, lo, hi)
        if plan.move == "up":
            pool = [r for r in pool if (r.get(ch) or 0) > 0]
        elif plan.move == "down":
            pool = [r for r in pool if (r.get(ch) or 0) < 0]
        scoped = bool(plan.weapons or plan.category or m or plan.wear or plan.variant or plan.colour)

        def tiers(*conds):
            """Önce sıkı koşul; yeterli sonuç yoksa gevşet (az satılan bıçaklar da listelenebilsin)."""
            for cond in conds:
                got = [r for r in pool if cond(r)]
                if len({r["base_name"] for r in got}) >= n * (plan.page + 1):
                    return got
            return got

        if sort in ("up", "down"):
            sign = 1 if sort == "up" else -1
            pool = [r for r in pool if r.get(ch) is not None and r[ch] * sign > 0 and abs(r[ch]) <= (80 if period == "24h" else 300)]
            floor = 0 if m or plan.category or plan.weapons else market_all.MOVER_MIN_PRICE
            strict = (lambda r: r["price"] >= floor and market_all._credible_mover(r)) if period == "7d" else (lambda r: r["price"] >= floor and r[vol] >= (5 if period == "24h" else 30))
            rows = tiers(strict, lambda r: r["price"] >= floor and r[vol] >= (2 if period == "24h" else 5), lambda r: r["price"] >= floor and r[vol] >= (1 if period == "24h" else 2))
            rows.sort(key=lambda r: -r[ch] * sign)
        elif sort == "traded":
            key = {"24h": "volume_24h", "7d": "volume_7d"}.get(plan.period, "volume_30d")
            rows = sorted([r for r in pool if r[key]], key=lambda r: (-r[key], -r["importance"]))
        elif sort == "cheap":
            rows = sorted(tiers(lambda r: r["volume_30d"] >= 3, lambda r: r["volume_30d"] >= 1, lambda r: True), key=lambda r: r["price"])
        elif sort == "dear":
            rows = sorted(tiers(lambda r: r["volume_30d"] >= 1, lambda r: r["volume_90d"] >= 1, lambda r: True), key=lambda r: -r["price"])
        elif sort == "calm":
            rows = sorted(tiers(lambda r: r["liquidity"] == "high" and r.get("volatility") and r["price"] >= 1, lambda r: r["volume_30d"] >= 15 and r.get("volatility")), key=lambda r: r["volatility"])
        elif sort == "wild":
            rows = sorted(tiers(lambda r: r["volume_30d"] >= 30 and r.get("volatility") and r["price"] >= 1, lambda r: r["volume_30d"] >= 5 and r.get("volatility")), key=lambda r: -r["volatility"])
        elif sort in ("forecast", "fcdown"):
            rows = tiers(lambda r: r["volume_30d"] >= 30 and r["price"] >= 1 and (r.get("forecast") or {}).get("confidence") in ("high", "medium"), lambda r: r["volume_30d"] >= 10 and r.get("forecast"))
            rows = sorted([r for r in rows if r["forecast"].get("d30")], key=lambda r: r["forecast"]["d30"]["change"] * (1 if sort == "fcdown" else -1))
        elif sort == "value":
            rows = sorted(tiers(lambda r: r["signal"]["key"] == "cheap" and r["volume_30d"] >= 15 and r["price"] >= 1, lambda r: r["signal"]["key"] == "cheap"), key=lambda r: -r["signal"]["score"])
        else:       # budget: satışı bol, pahalı görünmeyen, bütçeye yakın olan önce
            near = (lambda r: r["price"] >= 0.45 * hi) if hi and not lo else (lambda r: True)
            rows = tiers(lambda r: near(r) and r["volume_30d"] >= 15 and r["signal"]["key"] != "expensive", lambda r: r["volume_30d"] >= 5, lambda r: r["volume_30d"] >= 1, lambda r: True)
            rows.sort(key=lambda r: (r["volume_30d"] < 15, r["signal"]["key"] == "expensive", -(r["importance"] + 0.5 * r["signal"]["score"] + (r["price"] / hi if hi else 0))))
        seen, uniq = set(), []
        for r in rows:
            if r["base_name"] not in seen:
                seen.add(r["base_name"])
                uniq.append(r)
        total = len(uniq)
        chunk = uniq[plan.page * n:(plan.page + 1) * n]
        scope, limit = self.scope_name(plan), self.limit_name(plan, lo, hi)
        guns = bool(plan.weapons)
        fact = {"budget": f"{'w' if guns else 'm'}_budget_{int(m.high or m.low or 0) if m else 0}", "cheap": "w_cheapest" if guns else "m_cheapest", "dear": "w_priciest" if guns else "m_priciest",
                "up": "m_gainers", "down": "m_losers", "traded": "w_traded" if guns else "m_traded"}.get(sort, f"m_{sort}")
        fact = "m_picks" if picks else fact
        fact += "" if guns else f":{plan.page}"
        if not chunk:
            return self.empty(plan, lo, hi, scope, limit, total, fact)
        when = {"24h": T("son 24 saatte", "in the last 24 hours"), "30d": T("son 30 günde", "over 30 days")}.get(period, T("bu hafta", "this week"))
        noun = scope
        cond = f" ({limit})" if limit else ""
        moved = "" if not plan.move or sort in ("up", "down") else T(f", {when} {'yükselen' if plan.move == 'up' else 'ucuzlayan'}", f", {'up' if plan.move == 'up' else 'down'} {when}")
        first = chunk[0]
        good = all(r["volume_30d"] >= 15 and r["signal"]["key"] != "expensive" for r in chunk)
        one = plan.count == 1 or (plan.count is None and sort in ("cheap", "dear") and not m)
        if picks and plan.page:
            lead = T(f"Başka seçenekler, yine satışı bol ve pahalı görünmeyen {len(chunk)} skin", f"Other options, again well traded and not looking expensive: {len(chunk)} skins")
        elif plan.page:
            lead = T(f"Listenin devamı: {noun}{cond}{moved}", f"More from that list: {noun}{cond}{moved}")
        elif each:
            lead = T(f"{usd(each)} ile {plan.qty} skin için tanesi en fazla **{usd(hi)}** olmalı. Bu sınıra uyan {noun} önerileri{moved}", f"For {plan.qty} skins with {usd(each)}, each can cost at most **{usd(hi)}**. {noun[:1].upper() + noun[1:]} within that{moved}")
        elif one:
            what = T("En ucuz" if sort == "cheap" else "En pahalı", "The cheapest" if sort == "cheap" else "The most expensive") if sort in ("cheap", "dear") else T("İlk sıradaki", "Top of the list for")
            lead = T(f"{what} {noun}{cond}: **{first['market_hash_name']}**, **{usd(first['price'])}**", f"{what} {noun}{cond}: **{first['market_hash_name']}** at **{usd(first['price'])}**")
        else:
            title = {"up": T(f"{when.capitalize()} en çok yükselen", f"Top gainers {when}:"), "down": T(f"{when.capitalize()} en çok düşen", f"Biggest losers {when}:"),
                     "traded": T("En çok satılan", "Most traded:"), "cheap": T("En ucuz", "Cheapest:"), "dear": T("En pahalı", "Most expensive:"), "calm": T("Fiyatı en az oynayan", "Calmest prices:"),
                     "wild": T("Fiyatı en çok oynayan", "Most volatile:"), "forecast": T("30 günlük tahmini en yüksek", "Highest 30-day forecast:"), "fcdown": T("30 günlük tahmini en düşük", "Lowest 30-day forecast:"), "value": T("Kendi geçmişine göre ucuz görünen", "Cheap against their own history:"),
                     "budget": T("Bu sınıra uyan" if limit else "Satışı bol, pahalı görünmeyen" if good else "Öne çıkan", "Within that limit:" if limit else "Well traded, not looking expensive:" if good else "Standing out:")}[sort]
            lead = T(f"{title} {len(chunk)} {noun}{cond}{moved}", f"{title[:-1]}, {len(chunk)} {noun}{cond}{moved}")
        ahead = lambda r: T(", tahmin ", ", forecast ") + self.p(r["forecast"]["d30"]["change"])
        extra = {"forecast": ahead, "fcdown": ahead, "calm": lambda r: T(f", 30 günde ±%{r['volatility']:.0f}", f", ±{r['volatility']:.0f}% in 30 days"),
                 "wild": lambda r: T(f", 30 günde ±%{r['volatility']:.0f}", f", ±{r['volatility']:.0f}% in 30 days")}.get(sort)
        body_rows = chunk[1:] if one and plan.count is None else chunk if not one else []
        body = "\n".join(self.line(r, period) + (extra(r) if extra else "") for r in body_rows)
        if one and body:
            lead += T(". Ardından gelenler", ". Next in line")
        notes, facts = [], [fact]
        if plan.assumed:
            notes.append(T(f"Bütçe yazmadığın için {usd(hi)} üst sınır aldım; tutar yazarsan ona göre bakarım.", f"You didn't give a budget, so I used {usd(hi)} as the limit; name an amount and I'll use that."))
        if re.search(r"(guzel|yakisikli|havali|beautiful|coolest|best.?looking|prettiest)", plan.rest):
            notes.append(T("Güzellik zevk işi; en çok ilgi görenleri sıraladım.", "Looks are a matter of taste, so these are the ones drawing the most interest."))
        if plan.colour:
            notes.append(T("Rengi skin adına göre seçtim, almadan önce görseline bak.", "Colours are picked by skin name, so check the picture before buying."))
        if m and m.currency is None and not (lo is None and hi is None):
            notes.append(T("Para birimi yazmadığın için dolar saydım.", "You didn't name a currency, so I read it as dollars."))
        if total <= len(chunk) and not plan.page and len(chunk) < n:
            notes.append(T(f"Bu koşullara uyan yalnızca {total} skin var.", f"Only {total} skins fit these limits."))
        if plan.sort == "budget" and len(chunk) > 1 and not plan.page:
            notes.append(self.pick_hint(chunk))
        if sort in ("up", "down", "budget", "value", "forecast", "fcdown") and not self.seen.get("past_moves"):
            facts.append("past_moves")
            notes.append(T("Fiyatlar Skinport satışlarından; geçmiş hareket geleceği garanti etmez.", "Prices are from Skinport sales; past moves don't guarantee future ones."))
        sugg = [T("Başka?", "More?"), T("İlkinin riski ne?", "How risky is the first one?"), T("Aynısı eldiven için?", "Same for gloves?") if plan.category != "Gloves" else T("Aynısı bıçak için?", "Same for knives?")]
        return self.out([lead + (":\n" + body if body else "."), " ".join(x for x in notes if x)], facts, sugg)

    def empty(self, plan, lo, hi, scope, limit, total, fact):
        T = self.T
        if plan.page:
            return self.out([T(f"Bu koşullara uyan başka skin yok; toplam {total} taneydi.", f"No more skins fit those limits; there were {total} in total.")], [fact], [T("En çok yükselenler", "Top gainers"), T("En ucuz bıçak hangisi?", "What's the cheapest knife?")])
        moved = {"up": T("yükselen ", "rising "), "down": T("ucuzlayan ", "falling ")}.get(plan.move, "")
        lead = T(f"Bu koşullara uyan {moved}{scope} bulamadım" + (f" ({limit})." if limit else "."), f"I couldn't find any {moved}{scope}" + (f" {limit}." if limit else " like that."))
        rest = replace(plan, move=None) if plan.move else plan
        prices = [r["price"] for r in self.filtered(rest, None, None) if r["volume_90d"]]
        hint = None
        if prices and hi is not None and min(prices) > hi:
            hint = T(f"Satışı olan en ucuzu {usd(min(prices))} fiyatından başlıyor.", f"The cheapest one with sales starts at {usd(min(prices))}.")
        elif prices and lo is not None and max(prices) < lo:
            hint = T(f"En pahalısı {usd(max(prices))}.", f"The priciest one is {usd(max(prices))}.")
        elif plan.move:
            hint = T("Yön koşulunu kaldırırsan listeleyebilirim.", "Drop the up/down condition and I can list some.")
        return self.out([" ".join(x for x in (lead, hint) if x)], [fact], [T(f"En ucuz {scope} hangisi?", f"What are the cheapest {scope}?"), T("50 dolara ne alınır?", "What can I buy for $50?")])

    # ---------- karşılaştırma ----------

    def compare(self, plan, views):
        T = self.T
        metric = plan.metric
        priced = [v for v in views if v.row]
        gone = [self.missing(v) for v in views if not v.row]
        if len(priced) < 2:
            res = self.price(plan.subjects[views.index(priced[0])], priced[0], plan) if priced else self.out([], ["compare"])
            res["text"] = "\n\n".join(gone + ([res["text"]] if res["text"] else []))
            res["facts"] = ["compare"]
            return res
        for v in priced:       # Doppler: faz yazılmadıysa fazların ortalaması; adında belirt
            if v.phases and not v.phase:
                v.label = v.name + T(" (faz ortalaması)", " (phase average)")
        key = {"cheap": lambda v: v.row["price"], "dear": lambda v: -v.row["price"], "volume": lambda v: -v.row["volume_30d"], "risk": lambda v: v.row.get("volatility") if v.row.get("volatility") is not None else 999,
               "forecast": lambda v: -(((v.row.get("forecast") or {}).get("d30") or {}).get("change", -999)), "change": lambda v: -(v.row.get("change_30d") if v.row.get("change_30d") is not None else -999), "invest": lambda v: v.row["price"]}[metric or "cheap"]
        order = sorted(priced, key=key)
        a, b = order[0], order[-1] if len(order) == 2 else order[1]
        fc = lambda v: ((v.row.get("forecast") or {}).get("d30") or {}).get("change")
        warn = None
        if metric == "invest":
            a, lead, warn = self.invest_lead(priced)
        elif metric == "volume":
            lead = T(f"**{a.label}** daha çok satılıyor: ayda {cnt(a.row['volume_30d'])} adet, {b.label} ise {cnt(b.row['volume_30d'])}.", f"**{a.label}** sells more: {cnt(a.row['volume_30d'])} a month against {cnt(b.row['volume_30d'])} for {b.label}.")
        elif metric == "risk" and a.row.get("volatility") is not None and b.row.get("volatility") is not None:
            lead = T(f"**{a.label}** daha sakin: 30 günde kabaca ±%{a.row['volatility']:.0f} oynuyor, {b.label} ±%{b.row['volatility']:.0f}.", f"**{a.label}** is calmer: roughly ±{a.row['volatility']:.0f}% in 30 days against ±{b.row['volatility']:.0f}% for {b.label}.")
        elif metric == "forecast" and fc(a) is not None and fc(b) is not None:
            lead = T(f"30 günlük tahmini daha iyi olan **{a.label}** ({self.p(fc(a))}); {b.label} için {self.p(fc(b))}. Tahmin kesin değildir.", f"**{a.label}** has the better 30-day forecast ({self.p(fc(a))}); {b.label} has {self.p(fc(b))}. Forecasts aren't certain.")
        elif metric == "change" and a.row.get("change_30d") is not None and b.row.get("change_30d") is not None:
            lead = T(f"Son 30 günde **{a.label}** önde ({self.p(a.row['change_30d'])}); {b.label} {self.p(b.row['change_30d'])}.", f"**{a.label}** did better over 30 days ({self.p(a.row['change_30d'])}); {b.label} is at {self.p(b.row['change_30d'])}.")
        elif metric in ("risk", "forecast", "change"):
            what = {"risk": T("oynaklığını", "swings"), "forecast": T("tahminini", "forecast"), "change": T("30 günlük değişimini", "30-day change")}[metric]
            lead = T(f"Bunu veriyle söyleyemem: **{b.label}** için {what} hesaplayacak kadar satış yok (ayda {cnt(b.row['volume_30d'])}).", f"The data can't settle that: **{b.label}** has too few sales to work out its {what} ({cnt(b.row['volume_30d'])} a month).")
        else:
            lo, hi = sorted((a, b), key=lambda v: v.row["price"])
            gap = hi.row["price"] - lo.row["price"]
            ratio = f"x{hi.row['price'] / lo.row['price']:.1f}" if hi.row["price"] > 2 * lo.row["price"] else self.p((hi.row["price"] / lo.row["price"] - 1) * 100, False)
            if metric == "dear":
                lead = T(f"**{hi.label}** daha pahalı: {usd(hi.row['price'])}; {lo.label} {usd(lo.row['price'])} (fark {usd(gap)}, {ratio}).", f"**{hi.label}** is more expensive at {usd(hi.row['price'])}; {lo.label} is {usd(lo.row['price'])} (a {usd(gap)} gap, {ratio}).")
            else:
                lead = T(f"**{lo.label}** daha ucuz: {usd(lo.row['price'])}; {hi.label} {usd(hi.row['price'])} (fark {usd(gap)}, {ratio}).", f"**{lo.label}** is cheaper at {usd(lo.row['price'])}; {hi.label} is {usd(hi.row['price'])} (a {usd(gap)} gap, {ratio}).")
        table = [" vs ".join(f"**{v.label}**" for v in priced) if len(priced) <= 2 else T("Sırayla: ", "In order: ") + ", ".join(v.label for v in priced)]
        none = T("veri yok", "no data")

        def row(label, get):
            vals = [get(v) for v in priced]
            if any(x is not None for x in vals):
                table.append(f"- {label}: " + " | ".join(none if x is None else x for x in vals))
        opt = lambda x: None if x is None else self.p(x)
        row(T("Fiyat (Skinport)", "Price (Skinport)"), lambda v: usd(v.row["price"]))
        row(T("7 gün", "7 days"), lambda v: opt(v.row.get("change_7d")))
        row(T("30 gün", "30 days"), lambda v: opt(v.row.get("change_30d")))
        row(T("30 günlük tahmin", "30-day forecast"), lambda v: opt(fc(v)))
        row(T("Aylık satış", "Monthly sales"), lambda v: cnt(v.row["volume_30d"]))
        row(T("30 günlük oynaklık", "30-day swing"), lambda v: None if v.row.get("volatility") is None else T(f"±%{v.row['volatility']:.0f}", f"±{v.row['volatility']:.0f}%"))
        picked = [v for s, v in zip(plan.subjects, views) if v.row and v.picked and not s.wear and v.wear]
        note = T(f"Aşınma yazmadığın için en çok satılan sürümleri aldım ({', '.join(dict.fromkeys(WEAR_SHORT[v.wear] for v in picked))}).", f"You didn't name a wear, so I used the most traded ones ({', '.join(dict.fromkeys(WEAR_SHORT[v.wear] for v in picked))}).") if picked else None
        told = plan.names and self.seen.get("compare")      # aynı ikilinin tablosu az önce verildi
        res = self.out([*gone, lead, warn, None if told else "\n".join(table), None if told else note], ["compare"], [T("Hangisi daha riskli?", "Which one is riskier?"), T("Hangisi daha çok satılıyor?", "Which one sells more?"), T("İkincisinin tahmini ne?", "What's the forecast for the second one?")])
        res["label"] = " vs ".join(v.label for v in priced[:2])
        done = {"risk": 0, "volume": 1}.get(metric)
        if done is not None:         # az önce cevaplanan soru yeniden önerilmez
            res["suggestions"][done] = T("Hangisinin tahmini daha iyi?", "Which has the better forecast?")
        res["best"] = a.name if plan.names else None
        return res

    def gunvs(self, plan):
        T = self.T
        stats = []
        for guns in plan.weapons:
            rows = [r for r in _st()["rows"] if r.get("weapon") in guns and r["variant"] == "normal" and r.get("price") and r["volume_30d"]]
            if rows:
                prices = sorted(r["price"] for r in rows)
                stats.append((" / ".join(guns), prices[len(prices) // 2], sum(r["volume_30d"] for r in rows), max(rows, key=lambda r: r["price"]), max(rows, key=lambda r: r["volume_30d"])))
        if len(stats) < 2:
            return None
        if plan.metric in ("volume", "invest"):
            stats.sort(key=lambda s: -s[2])
            a, b = stats[:2]
            lead = T(f"**{a[0]}** skinleri daha çok satılıyor: 30 günde {cnt(a[2])} satış, {b[0]} {cnt(b[2])}.", f"**{a[0]}** skins sell more: {cnt(a[2])} sales in 30 days against {cnt(b[2])} for {b[0]}.")
        else:
            stats.sort(key=lambda s: s[1] if plan.metric == "cheap" else -s[1])
            a, b = stats[:2]
            word = T("ucuz", "cheaper") if plan.metric == "cheap" else T("pahalı", "more expensive")
            lead = T(f"**{a[0]}** skinleri genelde daha {word}: medyan fiyat {usd(a[1])}, {b[0]} için {usd(b[1])}.", f"**{a[0]}** skins are usually {word}: the median price is {usd(a[1])} against {usd(b[1])} for {b[0]}.")
        lines = [T(f"- {n}: medyan {usd(m)}, 30 günde {cnt(v)} satış, en pahalısı {top['market_hash_name']} ({usd(top['price'])}), en çok satılanı {hot['market_hash_name']} ({usd(hot['price'])})",
                   f"- {n}: median {usd(m)}, {cnt(v)} sales in 30 days, priciest {top['market_hash_name']} ({usd(top['price'])}), most traded {hot['market_hash_name']} ({usd(hot['price'])})") for n, m, v, top, hot in stats]
        return self.out([lead, "\n".join(lines), T("Son 30 günde satılan normal sürümlere göre (Skinport).", "Based on normal versions sold in the last 30 days (Skinport).")], ["gunvs"],
                        [T(f"En çok yükselen {stats[0][0]} skinleri", f"Top gaining {stats[0][0]} skins"), T(f"En ucuz {stats[1][0]} hangisi?", f"What's the cheapest {stats[1][0]}?")])

    def weapon(self, plan):
        T = self.T
        rows = [r for r in self.filtered(plan, None, None) if r["volume_30d"]]
        if not rows:
            return None
        prices = sorted(r["price"] for r in rows)
        name = " / ".join(plan.weapons[0][:3])
        top, seen = [], set()
        for r in sorted(rows, key=lambda r: -r["importance"]):
            if r["base_name"] not in seen and len(top) < 5:
                seen.add(r["base_name"])
                top.append(r)
        lead = T(f"**{name}** skinleri {usd(prices[0])} ile {usd(prices[-1])} arasında; medyan fiyat **{usd(prices[len(prices) // 2])}**. Öne çıkanlar:", f"**{name}** skins run from {usd(prices[0])} to {usd(prices[-1])}; the median is **{usd(prices[len(prices) // 2])}**. The big names:")
        return self.out([lead + "\n" + "\n".join(self.line(r) for r in top), T(f"Belirli bir skin için adını da yaz, ör. \"{top[0]['base_name'].replace('★ ', '')}\".", f"Add a skin name for a specific one, e.g. \"{top[0]['base_name'].replace('★ ', '')}\".")], ["w_traded", "w_range"],
                        [T(f"En ucuz {name} hangisi?", f"What's the cheapest {name}?"), T(f"Bu hafta yükselen {name} skinleri", f"{name} skins rising this week"), T(f"50 dolar altı {name}", f"{name} under $50")])

    def noskin(self, plan):
        T = self.T
        name = " / ".join(plan.weapons[0][:3])
        rows = sorted([b for b in _st()["bases"].values() if b["variants"] and b["variants"][0].get("weapon") in plan.weapons[0]], key=lambda b: -b["importance"])
        top = [b["base_name"].replace("★ ", "") for b in rows[:3]]
        word = " ".join(plan.unknown[:3])
        return self.out([T(f"\"{word}\" adında bir {name} skini bulamadım. Yazımı kontrol eder misin?", f"I couldn't find a {name} skin called \"{word}\". Could you check the spelling?") + (T(" Şunlardan biri olabilir mi: ", " Did you mean one of these: ") + ", ".join(top) + "?" if top else "")], ["noskin"],
                        [T(f"{x} ne kadar?", f"How much is {x}?") for x in top])

    # ---------- genel bilgi ----------

    def fx(self, plan):
        T = self.T
        if not self.rate:
            return self.out([T("Dolar/TL kuru şu an elimde yok.", "I don't have the USD/TRY rate right now.")], ["fx_none"])
        m = plan.money
        note = T(f"1 $ = {self.rate:.2f} ₺ (sitenin son kaydettiği kur; bankanın kuru farklı olabilir).", f"$1 = {self.rate:.2f} ₺ (the last rate the site saved; your bank's may differ).")
        if m and m.amount and m.currency == "TRY":
            lead = T(f"**{m.amount:,.0f} ₺ ≈ ${m.amount / self.rate:,.2f}**.", f"**{m.amount:,.0f} ₺ ≈ ${m.amount / self.rate:,.2f}**.")
        elif m and m.amount and m.currency != "other":
            lead = f"**${m.amount:,.10g} ≈ {m.amount * self.rate:,.2f} ₺**."
        else:
            lead = T(f"**1 dolar {self.rate:.2f} ₺.**", f"**1 dollar is {self.rate:.2f} ₺.**")
            note = T("Bu, sitenin son kaydettiği kur; bankanın kuru farklı olabilir.", "This is the last rate the site saved; your bank's may differ.")
        return self.out([lead + " " + note], ["fx"], [T("1000 TL'ye ne alınır?", "What can I buy for $20?"), T("Steam komisyonu ne kadar?", "What's the Steam fee?")])

    def fee(self, plan):
        T, t = self.T, plan.text
        m = plan.money
        on_sp = "skinport" in t
        rule = T("Steam satış fiyatının ~%13'ünü keser (fiyat ÷ 1.15 eline geçer, Steam bakiyesi olarak); Skinport kesintisi ~%8.", "Steam keeps ~13% of the sale price (you get price ÷ 1.15, as Steam balance); Skinport takes ~8%.")
        if not m or not m.amount or m.currency == "other":
            lead = T("**Skinport satıştan ~%8 keser:** $100'lık satıştan eline $92 geçer.", "**Skinport takes ~8% of a sale:** a $100 sale leaves you $92.") if on_sp and "steam" not in t else \
                T("**Steam satıştan ~%13 keser:** alıcının ödediği $100'ın $86.96'sı sana kalır, o da Steam bakiyesi olarak.", "**Steam keeps ~13% of a sale:** of the $100 a buyer pays you get $86.96, as Steam balance.")
            other = T("Steam'de kesinti ~%13: $100'lık satıştan $86.96 kalır.", "On Steam it's ~13%: a $100 sale leaves $86.96.") if on_sp and "steam" not in t else T("Skinport'ta kesinti ~%8: $100'lık satıştan $92 kalır.", "On Skinport it's ~8%: a $100 sale leaves $92.")
            return self.out([lead, other], ["fee"], [T("200 dolara satarsam elime ne geçer?", "If I sell for $200, what do I get?"), T("Steam mi Skinport mu daha ucuz?", "Is Steam or Skinport cheaper?")])
        x = m.amount
        cur = (lambda y: f"{y:,.2f} ₺") if m.currency == "TRY" else (lambda y: f"${y:,.2f}")
        inverse = re.search(r"(kaca (sat|koy|list)|kac(a|tan)? (satmam|koymam|satmali)|(gec|kal)(mesi|masi|sin)|what price|list (it )?(at|for)|to (get|receive|net|keep|end up)|should i (list|sell))", t)
        if inverse:
            s, k = x * STEAM_SELLER_FEE_DIVISOR, x / (1 - SKINPORT_FEE)
            first, second = (T(f"Eline {cur(x)} geçmesi için Skinport'ta **{cur(k)}**", f"To receive {cur(x)} you'd list at **{cur(k)}** on Skinport"), T(f"Steam'de {cur(s)}", f"{cur(s)} on Steam")) if on_sp and "steam" not in t else \
                (T(f"Eline {cur(x)} geçmesi için Steam'de **{cur(s)}**", f"To receive {cur(x)} you'd list at **{cur(s)}** on Steam"), T(f"Skinport'ta {cur(k)}", f"{cur(k)} on Skinport"))
            lead = T(f"{first} fiyata satman gerekir; {second}.", f"{first}; {second}.")
        else:
            s, k = x / STEAM_SELLER_FEE_DIVISOR, x * (1 - SKINPORT_FEE)
            lead = T(f"{cur(x)} satıştan Skinport'ta eline **{cur(k)}**, Steam'de {cur(s)} geçer.", f"A {cur(x)} sale leaves you **{cur(k)}** on Skinport and {cur(s)} on Steam.") if on_sp and "steam" not in t else \
                T(f"{cur(x)} satıştan Steam'de eline **{cur(s)}**, Skinport'ta {cur(k)} geçer.", f"A {cur(x)} sale leaves you **{cur(s)}** on Steam and {cur(k)} on Skinport.")
        return self.out([lead, rule], ["fee"], [T("Steam mi Skinport mu daha ucuz?", "Is Steam or Skinport cheaper?"), T("Dolar kaç TL?", "What's the USD/TRY rate?")])

    def fresh(self, plan):
        T = self.T
        market, steam = _meta()
        a, b = _age(market, T), _age(steam, T) if steam else None
        src = T("Fiyatlar Skinport'un herkese açık satış verisinden gelir ve yaklaşık 15 dakikada bir yenilenir; takip edilen skinlerde Steam Topluluk Pazarı fiyatı da kullanılır.",
                "Prices come from Skinport's public sales data and refresh about every 15 minutes; tracked skins also use Steam Community Market prices.")
        when = T(f"**Skinport fiyatları en son {a} güncellendi**", f"**Skinport prices were last updated {a}**") if a else T("**Fiyat verisi henüz yüklenmedi.**", "**Price data hasn't loaded yet.**")
        if a:
            when += T(f"; Steam ilanları {b}.", f"; Steam listings {b}.") if b else "."
        source_q = re.search(r"(nereden|kaynak|kaynag|source|where|come from)", plan.rest)
        often = re.search(r"(siklik|how often|ne zamanda bir|kac dakikada)", plan.rest)
        lines = [src, when] if source_q or often else [when, src]
        return self.out([*lines, T("Yani anlık borsa fiyatı değil, son satışların özetidir.", "So it's a summary of recent sales, not a tick-by-tick quote.")], ["fresh"], [T("Bugün piyasa nasıl?", "How's the market today?"), T("Tahminler nasıl hesaplanıyor?", "How do the forecasts work?")])

    def key(self, plan):
        from .cases import KEY_PRICE_USD
        tl = self.tl(KEY_PRICE_USD)
        return self.out([self.T(f"Kasa anahtarı Steam'de **{usd(KEY_PRICE_USD)}**", f"A case key costs **{usd(KEY_PRICE_USD)}** on Steam") + (f" (≈ {tl})" if tl else "") + self.T("; site kasa hesaplarında bu fiyatı kullanır.", "; the site's case maths uses that price.")], ["key"],
                        [self.T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"), self.T("En ucuz kasalar?", "Cheapest cases?")])

    def direction(self, plan):
        """Piyasanın yönü: satışı düzenli skinlerin medyan değişimi ve tahmini."""
        T = self.T
        rows = [r for r in _st()["rows"] if r["volume_7d"] >= 5 and r.get("change_7d") is not None and r.get("change_30d") is not None and r.get("price")]
        if len(rows) < 5:
            return None
        med = lambda xs: sorted(xs)[len(xs) // 2]
        week, month = med([r["change_7d"] for r in rows]), med([r["change_30d"] for r in rows])
        fc = [r["forecast"]["d30"]["change"] for r in rows if (r.get("forecast") or {}).get("d30")]
        share = round(sum(r["change_7d"] > 0 for r in rows) / len(rows) * 100)
        word = T("yatay", "flat") if abs(week) < 1 else T("yükseliyor", "rising") if week > 0 else T("düşüyor", "falling")
        now = T(f"Piyasa bu hafta **{word}**: düzenli satılan {cnt(len(rows))} skinin medyan değişimi 7 günde {self.p(week)}, 30 günde {self.p(month)}; skinlerin %{share} kadarı haftayı artıda geçti.",
                f"The market is **{word}** this week: across {cnt(len(rows))} regularly traded skins the median change is {self.p(week)} in 7 days and {self.p(month)} in 30; {share}% of them are up on the week.")
        ahead = T(f"30 günlük tahminlerin medyanı {self.p(med(fc))}. Bu bir eğilim hesabıdır; çöküş ya da sıçramayı kimse önceden bilemez.", f"The median 30-day forecast is {self.p(med(fc))}. That only follows the trend; nobody can call a crash or a spike in advance.") if fc else None
        why = T("Tek bir neden gösteremem: veride yalnızca satış ve ilanlar var. Steam indirimleri, major turnuvaları ve oyun güncellemeleri fiyatları etkileyebilir.", "I can't point to one cause: the data only has sales and listings. Steam sales, majors and game updates can move prices.") if re.search(r"(neden|niye|nicin|why)", plan.rest) else None
        lines = [ahead, now] if FORECAST_RE.search(plan.rest) and ahead and not why else [now, why or ahead]
        return self.out(lines, ["direction"], [T("En çok yükselen 5 skin", "Top 5 gainers this week"), T("En çok düşen 5 skin", "Top 5 losers this week"), T("Fiyatı en az oynayan skinler", "Skins with the calmest prices")])

    def count(self, plan):
        T, st = self.T, _st()
        return self.out([T(f"**{cnt(len(st['bases']))} farklı skin** var; aşınma, StatTrak ve Souvenir sürümleriyle birlikte {cnt(len(st['rows']))} ürün izliyorum.", f"**{cnt(len(st['bases']))} different skins**; counting wears, StatTrak and Souvenir versions I follow {cnt(len(st['rows']))} items.")], ["count"], [T("En çok satılan 10 skin", "Top 10 most traded skins"), T("En pahalı skin hangisi?", "What's the most expensive skin?")])

    def spread_all(self, plan):
        T = self.T
        med, rows = _steam_gap()
        if not rows:
            return self.out([T("Skinport genelde daha ucuzdur, ama şu an iki pazarda birden güncel fiyatını gördüğüm skin yok; bu yüzden oran veremiyorum.", "Skinport is usually cheaper, but right now I have no skin with a current price on both markets, so I can't give a figure.")], ["spread_none"])
        lead = T(f"**{'Skinport' if med >= 0 else 'Steam'} daha ucuz:** iki pazarda da fiyatını izlediğim {len(rows)} skinde Steam, medyan {self.p(abs(med), False)} {'pahalı' if med >= 0 else 'ucuz'}.",
                 f"**{'Skinport' if med >= 0 else 'Steam'} is cheaper:** across the {len(rows)} skins I track on both markets, Steam is a median {self.p(abs(med), False)} {'dearer' if med >= 0 else 'cheaper'}.")
        lines = "\n".join(T(f"- {r['market_hash_name']}: Steam {usd(s)}, Skinport {usd(r['price'])} (Steam {self.p(g)})", f"- {r['market_hash_name']}: Steam {usd(s)}, Skinport {usd(r['price'])} (Steam {self.p(g)})") for g, r, s in rows[: plan.count or 5])
        return self.out([lead, T("Farkı en büyük olanlar:\n", "Largest gaps:\n") + lines, T("Fark normaldir: Steam bakiyesi nakde çevrilemez. Diğer skinlerin Steam fiyatını izlemiyorum.", "The gap is normal: Steam balance can't be cashed out. I don't track Steam prices for other skins.")], ["spread"], [T("Steam komisyonu ne kadar?", "What's the Steam fee?"), T("AK Redline Steam Skinport farkı", "AK Redline Steam vs Skinport")])

    def concept(self, plan):
        key, _rx, tr, en = next(t for t in [*(TOPICS if plan.term in {x[0] for x in TOPICS} else ()), *TERMS] if t[0] == plan.term)
        T = self.T
        sugg = {"float": T("AK Redline float aralığı ne?", "What's AK Redline's float range?"), "phase": T("Karambit Doppler fazları kaç para?", "Karambit Doppler phase prices?"),
                "stattrak": T("AK Redline StatTrak farkı ne kadar?", "How much more is StatTrak AK Redline?"), "tradeup": T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"),
                "liquidity": T("En çok satılan 10 skin", "Top 10 most traded skins"), "volume": T("En çok satılan 10 skin", "Top 10 most traded skins"), "case": T("En çok yükselen kasalar?", "Top gaining cases?")}.get(key, T("AK Redline ne kadar?", "How much is AK Redline?"))
        return self.out([self.T(tr, en)], [f"concept:{key}"], [sugg, T("Bugün piyasa nasıl?", "How's the market today?")])

    def fixed(self, table, plan, fact):
        key, _rx, tr, en = next(x for x in table if x[1].search(plan.text))
        return self.out([self.T(tr, en)], [f"{fact}:{key}"], [self.T("Neler sorabilirim?", "What can I ask?"), self.T("Bugün piyasa nasıl?", "How's the market today?"), self.T("Veriler ne kadar güncel?", "How fresh is the data?")])

    def simple(self, plan):
        T = self.T
        ideas = self.ideas(plan)
        if plan.kind == "inject":
            return self.out([T("Bunu yapamam; ayarlarımı ya da iç talimatlarımı paylaşmıyorum ve değiştirmiyorum. CS2 skin fiyatları hakkında soru sorabilirsin.", "I can't do that; I don't share or change my settings or internal instructions. You can ask me about CS2 skin prices.")], ["inject"], ideas)
        if plan.kind == "rude":
            return self.out([T("Cevabım işine yaramadıysa üzgünüm. Skin adını ve ne öğrenmek istediğini kısaca yazarsan CS2 verilerinden doğrudan cevap veririm.", "Sorry if my answer wasn't useful. Give me a skin name and what you want to know, and I'll answer straight from the CS2 data.")], ["rude"], ideas)
        if plan.kind == "offtopic":
            return self.out([T("Bu konu benim alanımın dışında; yalnızca CS2 skin fiyatları ve piyasası hakkında cevap verebiliyorum.", "That's outside what I cover; I only answer questions about CS2 skin prices and the skin market.")], ["offtopic"], ideas)
        if plan.kind == "nocertain":
            return self.out([T("**Kesin bir şey söyleyemem:** hiçbir skin kesin kazandırmaz ve yarının fiyatını kimse bilemez.", "**I can't promise anything:** no skin is guaranteed to make money and nobody knows tomorrow's price."),
                             T("Bir skin adı yazarsan tahminini, olası aralığını ve riskini gösterebilirim.", "Name a skin and I can show its forecast, likely range and risk.")], ["no_guarantee"], [T("Fiyatı en az oynayan skinler", "Skins with the calmest prices"), T("AK Redline riskli mi?", "Is AK Redline risky?"), T("30 günlük tahmini en yüksek olanlar", "Highest 30-day forecasts")])
        if plan.kind == "whichskin":
            return self.out([T("Hangi skin için soruyorsun? Silah ve skin adını birlikte yaz, ör. \"AK Redline riskli mi?\".", "Which skin do you mean? Give the weapon and skin name, e.g. \"is AK Redline risky?\".")], ["whichskin"], ideas)
        return self.out([T("Bunu tam anlayamadım. CS2 skinlerinin fiyatı, tahmini, riski ve satışları hakkında soru sorabilirsin. Şunlardan birini mi demek istedin?", "I didn't quite get that. You can ask about CS2 skin prices, forecasts, risk and sales. Did you mean one of these?") + "\n" + "\n".join(f"- {x}" for x in ideas)], ["unclear"], ideas)

    def small(self, plan, subject):
        T = self.T
        if plan.term == "greet" and HOWAREYOU_RE.search(plan.text):
            return self.out([self.howareyou()], ["greet"], self.ideas(plan))
        if plan.term != "help":
            return self.out([ai_engine.small_talk(plan.term, self.lang, random, subject)], [plan.term], self.ideas(plan))
        lines = [T("**Fiyat ve değişim:** \"AK Redline MW kaç TL?\"", "**Prices and changes:** \"how much is AK Redline MW?\""),
                 T("**Tahmin, risk, satış hızı:** \"AWP Asiimov riskli mi?\", \"günde kaç tane satılıyor?\"", "**Forecast, risk, sales:** \"is AWP Asiimov risky?\", \"how many sell per day?\""),
                 T("**Listeler:** \"100 dolar altı ucuzlayan bıçaklar\", \"en çok yükselen 5 AK\"", "**Lists:** \"knives under $100\", \"top 5 gaining AKs\""),
                 T("**Karşılaştırma:** \"Redline mı Vulcan mı?\"", "**Comparisons:** \"Redline or Vulcan?\""),
                 T("**Hesap:** \"80 dolara aldım, kârda mıyım?\", komisyon ve dolar/TL", "**Sums:** \"bought at $80, am I in profit?\", fees and USD/TRY"),
                 T("**Alarm:** \"AK Redline FT 25 doların altına düşünce haber ver\"", "**Alerts:** \"tell me when AK Redline FT drops below $25\""),
                 T("**Kavramlar:** float, StatTrak, Doppler fazları, trade-up, kasalar", "**Terms:** float, StatTrak, Doppler phases, trade-ups, cases")]
        return self.out([T("Skin fiyatlarıyla ilgili şunları sorabilirsin:", "Here's what you can ask me about skin prices:") + "\n" + "\n".join(f"- {x}" for x in lines),
                         T("Cevaptan sonra \"peki FN'i?\", \"diğeri\", \"200 olsun\" diye devam edebilirsin.", "You can follow up with \"what about FN?\", \"the other one\" or \"make it $200\".")], ["help"], self.ideas(plan))

    def ideas(self, plan):
        """Soruya en yakın örnek sorular (ortak sözcük kökleri)."""
        bank = [("AK Redline ne kadar?", "How much is AK Redline?", "fiyat para kac price much cost"), ("En çok yükselen 5 skin", "Top 5 gainers this week", "yukselen artan kazanan gain rise top"),
                ("100 dolar altı bıçaklar", "Knives under $100", "ucuz butce bicak dolar knife cheap budget under"), ("AWP Asiimov riskli mi?", "Is AWP Asiimov risky?", "risk guvenli tehlike safe risky"),
                ("Bugün piyasa nasıl?", "How's the market today?", "piyasa bugun durum market today nasil"), ("Float nedir?", "What is float?", "nedir demek anlam what mean float"),
                ("AK Redline mı AK Vulcan mı?", "AK Redline or AK Vulcan?", "hangisi fark karsilastir which compare better"), ("Steam komisyonu ne kadar?", "What's the Steam fee?", "steam komisyon satmak sell fee"),
                ("En çok satılan 10 skin", "Top 10 most traded skins", "satilan populer sold popular liste"), ("Kasa açmak mantıklı mı?", "Is opening cases worth it?", "kasa case open acmak")]
        toks = {w[:5] for w in re.findall(r"[a-z]{3,}", plan.rest or plan.text)}
        order = sorted(range(len(bank)), key=lambda i: (-len(toks & {w[:5] for w in bank[i][2].split()}), i))
        return [self.T(bank[i][0], bank[i][1]) for i in order[:3]]


# --------------------------------------------------
# GİRİŞ
# --------------------------------------------------

_NAME_RE = re.compile(r"(?:★ )?(?:StatTrak™ |Souvenir )?[A-Z0-9][\w\- ]*? \| [^\n(*:|]+? \((?:Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)")


def _names_in(text):
    by = _st().get("by_name") or {}
    out = []
    for n in _NAME_RE.findall(text or ""):
        n = n.strip()
        if n in by and n not in out:
            out.append(n)
    return out


def replay(history, rate):
    """Geçmişteki soruları aynı kurallarla yeniden okur: (son plan, son cevaptaki skin adları)."""
    turns = [h for h in history or [] if isinstance(h, dict) and h.get("content")][-20:]
    state, names = None, []
    last_reply = ""
    from . import ai_alarm
    alarms = ai_alarm.turns(turns, rate)
    for i, turn in enumerate(turns):
        if i in alarms:
            if alarms[i] is not None:      # alarm kurulan skin yeni konudur
                state = _advance(state, Plan(kind="price", subjects=[alarms[i]]))
        elif turn.get("role") == "user":
            step = make(str(turn["content"])[:400], state, None, names, rate)
            state = _advance(state, step)
        else:
            last_reply = str(turn["content"])
            found = _names_in(last_reply)
            if state is not None and state.kind == "compare" and state.names and state.subjects:
                views = [view(s) for s in state.subjects]
                best = next((i for i, v in enumerate(views) if v and v.row and f"**{v.label}**" in last_reply.split("\n")[0][:len(v.label) + 40]), 0)
                pair = state.subjects
                state = replace(state, kind="price", subjects=[pair[best]])
                state.pair = pair
            names = found or names
    return state, names


def _advance(old, new):
    """Araya giren genel soru (kur, kavram...) önceki konuyu unutturmaz."""
    if old is not None:
        new.last_list = old if old.kind == "list" else getattr(old, "last_list", None)
    if new.kind in SUBJECT_KINDS | {"compare", "list", "profit"}:
        if new.kind in SUBJECT_KINDS and not hasattr(new, "pair") and old is not None and new.carried:
            if getattr(old, "pair", None):
                new.pair = old.pair
        return new
    return old if old is not None and new.kind not in ("weapon", "market") else new if new.kind in ("weapon",) else old


def _names_a_case(t):
    """Soruda adı geçen kasa ("kilowatt kasası 3 dolardan ucuz mu" -> Kilowatt Case) ya da None."""
    from . import cases
    generic = {"case", "weapon", "operation", "cs", "go", "csgo", "the", "winter", "summer", "of", "esports"}
    words = set(re.findall(r"[a-z]{3,}", t))
    found = [(len(own), name) for name in cases.case_names()
             if (own := set(re.findall(r"[a-z]{3,}", market_all.normalize(name))) - generic) and own <= words]
    return max(found)[1] if found else None


def unclear(message, lang="tr"):
    """Eski motorun da cevap bulamadığı sorular için kısa "anlayamadım" cevabı."""
    text = ai_anla.prep_numbers(ai_anla.clean(message))
    return Writer(lang, None).simple(Plan(kind="unclear", text=text, rest=_keywords(text)))


_CASE_LEAD_RE = re.compile(r"\*\*([^*]+)\*\*")
_CASE_ASK_RE = re.compile(r"(\bac(ma|il|ar|sam|ay|mali)|\bdeger mi|icinden|\bne cik|\btut|\bal(ay|mal|in)|\bsat(ay|mal)|\bopen|worth|inside|\bhold|\bkac\b|ne kadar|\bprice|how much)")


def case_topic(message, history):
    """Son cevap tek bir kasa hakkındaysa ve soru onu sürdürüyorsa ("açmaya değer mi") kasanın adı."""
    last = next((str(h.get("content") or "") for h in reversed(history or []) if isinstance(h, dict) and h.get("role") == "assistant"), "")
    m = _CASE_LEAD_RE.match(last)
    text = ai_anla.clean(message)
    if not m or len(text.split()) > 5 or not _CASE_ASK_RE.search(text):
        return None
    from . import cases
    return m.group(1) if m.group(1) in cases.case_names() else None


def respond(message, lang="tr", focus=None, history=None, page_item=None, page_skin=None, private=False, rate=None, seen=None):
    """Doğrudan cevap ya da None (eski motor cevaplasın). Dönüş "legacy" anahtarı taşıyorsa o skinle eski motora gidilir."""
    if not ai_anla.skin_data():
        return None
    state, names = replay(history, rate)
    if not focus and page_item is not None and state is not None and state.subjects and state.kind != "compare":
        v = view(state.subjects[0])          # skin sayfasında başka skine geçildiyse devam soruları onu izler
        focus = v.name if v and v.row else None
    subject_name = focus or page_skin
    plan = make(message, state, subject_name, names, rate, page_item is not None)
    w = Writer(lang, rate, page_item, seen)
    k = plan.kind
    if (plan.carried or k in ("unclear", "whichskin", "nocertain", "market")) and not (plan.weapons or plan.category or plan.money):
        case = case_topic(message, history)
        if case:
            return {"rephrase": case}
    if private and not plan.subjects and k in ("whichskin", "unclear", "nocertain", "profit", "spread", "market"):
        return None      # sayfadaki öğe piyasada yok: kendi fiyat geçmişini eski motor yorumlar
    if LOADOUT_RE.search(plan.rest) and plan.money and plan.money.high:
        return w.loadout(plan)
    if k == "special" and plan.money and plan.money.explicit and CASE_RE.search(plan.rest):
        named = _names_a_case(plan.text)
        return {"rephrase": named} if named else w.cases_within(plan)      # tutardaki sayı "Weapon Case 3" sanılmasın
    if k == "special" and ai_plus.CONTAINER_WORD_RE.search(plan.rest) and re.search(r"(\bkarli|kazandir|\bkar (et|bira)|profit|roi\b)", plan.rest):
        return {"rephrase": w.T("kasa açmak mantıklı mı", "is opening cases worth it")}
    if k == "market" and not ai_danisman.DETAIL_RE.search(plan.rest):
        return w.market(plan)
    if k in ("special", "market"):
        return None
    if k == "small":
        return w.small(plan, subject_name)
    if k in ("inject", "rude", "offtopic", "nocertain", "whichskin", "unclear"):
        return w.simple(plan)
    if k == "concept":
        return w.concept(plan)
    if k == "safety":
        return w.fixed(SAFETY, plan, "safety")
    if k == "about":
        return w.fixed(ABOUT, plan, "about")
    if k in ("fx", "fee", "fresh", "count", "key", "direction", "gunvs", "weapon", "noskin", "list") or k in ai_danisman.GENERAL_KINDS:
        return getattr(w, k)(plan)
    if k == "spread" and not plan.subjects:
        return w.spread_all(plan)
    if k == "profit":
        if not plan.subjects:
            return w.simple(replace(plan, kind="whichskin"))
        v = view(plan.subjects[0])
        if v is None:
            return None
        return w.profit(plan.subjects[0], v, plan) if v.row and not v.missing else w.out([w.missing(v)], [f"missing:{v.missing}"], (), v)
    views = [view(s) for s in plan.subjects]
    if any(v is None for v in views):
        return None
    if k == "compare":
        return w.compare(plan, views)
    if k == "total":
        return w.total(plan, views)
    sub, v = plan.subjects[0], views[0]
    if k in ("info", "float") or (k == "stpremium" and v.missing != "variant"):
        return getattr(w, k)(sub, v, plan)
    if v.missing:
        res = w.out([w.missing(v)], [f"missing:{v.missing}"], w.suggest(v, "price") if v.pool else [], v)
        if v.missing != "sales" and v.pool:
            # Konu, olmayan sürümde kalmasın: devam sorusu var olan sürüme baksın
            res["skin"] = max(v.pool, key=lambda r: r["volume_30d"])["market_hash_name"]
        return res
    if k == "legacy":
        return {"legacy": v.name}
    return getattr(w, k)(sub, v, plan)
