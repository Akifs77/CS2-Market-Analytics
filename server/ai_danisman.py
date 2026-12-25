"""Asistanın karar soruları: "kaça düşerse alayım", "hangisini alayım", "nerede satayım", "skinden para kazanılır mı".

ai_cevap.py tek bir bilgiyi (fiyat, tahmin, risk) söyler; buradaki cevaplar o bilgileri sorunun istediği
karara çevirir: seviye, kıyas, gerekçe. Her sayı veriden gelir. Al/sat emri ve kazanç sözü yoktur.

  read()         : belirli bir skin gerektirmeyen soruları tanır (make() içinden çağrılır)
  subject_kind() : skin hakkındaki karar sorularını tanır
  Advice         : cevapları yazan metotlar; ai_cevap.Writer bunu miras alır
"""

import re
from datetime import date, datetime, timedelta, timezone

import market_events

from . import ai_engine, ai_plus, ai_renk, market_all
from .ai_sozluk import TOPICS
from .config import STEAM_SELLER_FEE_DIVISOR, WEAR_SHORT
from .db import get_connection

usd, cnt = ai_engine.usd, ai_engine.cnt
SKINPORT_FEE = 0.08
FLIP_COST = (1 / (1 - SKINPORT_FEE) - 1) * 100       # Skinport'ta alıp satınca başa baş için gereken artış (%)

# --------------------------------------------------
# SORUYU TANIMA (metin fold edilmiş: küçük harf, Türkçe karakter sade)
# --------------------------------------------------

SITES = {"skinport": "Skinport", "csfloat": "CSFloat", "dmarket": "DMarket", "skinbaron": "SkinBaron", "bitskins": "BitSkins",
         "buff": "BUFF", "buff163": "BUFF", "waxpeer": "Waxpeer", "tradeit": "Tradeit", "gamerpay": "GamerPay",
         "shadowpay": "ShadowPay", "bynogame": "ByNoGame"}
_SITE_RE = re.compile(r"\b(" + "|".join(SITES) + r")\w{0,3}\b")
TRUST_RE = re.compile(r"(guvenilir|guvenli|guvenebil|dolandir|\bscam|\blegit|\bsafe\b|trust)")
WITHDRAW_RE = re.compile(r"(steam\w*.*(para|bakiye|cuzdan)\w*.*(cek(ebil|il|er|me|ey)|nakit)|withdraw.*steam|steam.*withdraw)")
WHERE_RE = re.compile(r"(\bnere(de|ye|den)\b|\bnerde\b|hangi (site|pazar|platform|market)\w*|\bwhere\b|(which|what) (site|market|platform|place)\w*)")
SELL_RE = re.compile(r"(\bsat(ay|mal|il|sam|ar|mak|ip|abil)\w*|\bsell\w*)")
BUY_RE = re.compile(r"(\bal(ay|mal|in|sam|mak|ip|abil)\w*|\bbuy\w*)")
BEGIN_RE = re.compile(r"((nereden|nasil) basla|yeni basla(dim|yan|yac)|hic skinim yok|\bilk skin(im|ime|imi)\b|where .*start|first skin|beginner|new to (skins|cs))")
MONEY_RE = re.compile(r"(para kazan|kazanc sagla|gecimini|zengin (ol|eder)|ticaret\w* nasil|make (any )?money|get rich|earn money|(skin|bu is)\w* (ticareti )?(karli|profitable) mi|are skins profitable)")
NEVER_RE = re.compile(r"((asla|hic|hicbir zaman|never)\b.*(deger kaybe|dusme|ucuzlama|lose|drop)|deger kaybetmey|\bdusmeyen\b)")
LONG_RE = re.compile(r"(uzun (vade|sure|donem)|long.?term|\b(yil|sene)(lar)?(ca)? (sonra|tut|sakla)|gelecekte deger|ileride deger|degerlen(ir|ecek)|in \d+ years)")
WEAR_WORD_RE = re.compile(r"\b(fn|mw|ft|ww|bs)\b")
WEAR_Q_RE = re.compile(r"((hangi|which|what) (asinma|kondisyon|wear|condition)\w*.*(\bal|mantikli|sec|iyi|tavsiye|oner|buy|best|better|get|choose))")
ST_WORTH_RE = re.compile(r"((stat ?t?rac?k|\bst\b)\w*.*(\bdeger mi|\bdeger\b|degiyor|mantikli|gerek|worth|almali|fark eder)|worth .*stat ?t?rac?k)")
MOVES_RE = re.compile(r"((fiyat|skin|price)\w*.*(neden|niye|neye gore|nasil|why|how).*(degis|oynu|oynar|belirlen|olus|change|move|set\b|decided)|"
                      r"(neden|niye|neye gore|why|what).*(fiyat|skin|price)\w*.*(degis|oynu|oynar|belirlen|change|move))")
NEWCASE_RE = re.compile(r"(yeni (kasa|operasyon|koleksiyon)\w*.*(gel|cik|ne zaman|var mi)|(ne zaman|when).*(yeni (kasa|operasyon)|new (case|operation))|new (case|operation).*(when|coming|soon|release))")
PATCH_RE = re.compile(r"((son|yeni|bugunku|last|latest|new) (guncelleme|update|yama|patch)\w*.*(getir|neler|ne var|ne degis|ne oldu|notlar|notes|change|bring|add)|what.*(latest|last|new) (update|patch))")
CASE_HOLD_RE = re.compile(r"(yatirim|invest|birik|\bsakla|\bstok|\btut(ay|ul|mal)|\bhold|hangi kasa\w* al|which case.*buy|uzun vade|long.?term|\btopla(y|n|m))")
TOTAL_RE = re.compile(r"(\btopla(m\w*)?\b|ikisi(ni|nin)? (birden|beraber|birlikte)|\btogether\b|in total|combined|altogether|\bsum of)")
SPLIT_RE = re.compile(r"(\bdagit|\bbol(us|ey)|nasil (harca|kullan|degerlendir)|\ballocate|\bsplit\b|how (should|do|would) i spend)")
MATCH_RE = re.compile(r"(\buyan\b|\buyumlu|\byakisan|\buygun renk|\bmatch(es|ing)?\b|go(es)? with)")
MORE_RE = re.compile(r"(baska ne(ler)? (soyle|bil|var)|baska bir sey|anything else|tell me more|daha fazla (bilgi|anlat)|biraz daha anlat)")
LOWBUDGET_RE = re.compile(r"(\baz (bir )?(param|butce)|param az|\bogrenci|\bfakir|(dusuk|kucuk|dar) butce|(low|small|tight) budget|\bbroke\b|\bstudent\b)")
DETAIL_RE = re.compile(r"(detayli|kapsamli|ayrintili|derinlemesine|tam analiz|analiz (et|yap)|\brapor|detailed|in.depth|comprehensive|full (analysis|report)|deep dive)")

# Skine dair karar soruları. "kaça alınır" burada yok: fiyat sorusudur.
_BUYAT_RE = re.compile(r"(kaca (dus|in)\w*.*\bal(ay|ir|mal|in)|\bkac(a|tan|dan) al(ay|mal|sam)|hedef (fiyat|alim)|alim (fiyat|seviye|yer)\w*|giris (fiyat|seviye)\w*|ne zaman al(ay|mal|in|ir)|"
                       r"(what|which|good) price.*\bbuy|target price|buy (target|level)|when .*\bbuy)")
_SELLAT_RE = re.compile(r"(ne zaman sat(ay|mal|il|sam)|\bkac(a|tan|dan) sat(ay|mal|sam)|satis (hedef|seviye)\w*|when .*\bsell|what price.*\bsell|sell (target|level)|\bkar al(ay|mal|ma))")
_HOLD_RE = re.compile(r"(\bsat(ay|mal)\w* m[iu]|\bsat mi\b|\btut(ay|mal)\w* m[iu]|\btut mu\b|zararina sat|elde tut|(sell|keep|hold) or (sell|keep|hold)|should i (sell|keep|hold)|\bbeklemeli)")
_FLIP_RE = re.compile(r"(\bal ?sat\b|\balip sat|\bflip|\bresell|\btradelik|kisa vade|short.?term)")
_WAS_RE = re.compile(r"(\bkacti\b|\bkactaydi|\bne kadardi|\bneydi\b|\bne idi\b|kac (dolar|tl|para)\w*di\b|how much was|what was|\bwas (it|the price)|price .*\bago)")
_AGO_RE = re.compile(r"(\bdun\b|yesterday|(gecen|onceki|last) (hafta|ay|yil|sene|week|month|year)|(\d+|bir|iki|uc|alti|a|one|two|three|six) (gun|hafta|ay|yil|sene|days?|weeks?|months?|years?) (once|ago))")
_WHY_RE = re.compile(r"(\bneden|\bniye|nicin|\bwhy\b|sebep|reason)")
_REL_RE = re.compile(r"(guvenilir|guvenebil|ne kadar dogru|dogruluk|isabet|reliab|accura|\btrust|tutar mi|\bhata pay)")

TIMING_RE = re.compile(r"((simdi|bugun|yarin|\bnow\b|today|tomorrow).*(\bal|\bsat|\bbuy|\bsell)\w*( m[iu]\b| or\b)|(\bal|\bsat)(sam|ayim|mali\w*) .*(bugun|yarin|simdi) m[iu]\b)")
WHEN_RE = re.compile(r"((ne zaman|\bwhen\b).*(\bal(in|ma|ay|ir|sam)|\bsat|ucuzla|duser|\bbuy|\bsell|cheap|drop)|(en iyi|dogru|uygun|best|right|good) (zaman|time)\b.*|(\bal|\bsat)\w* .*(en iyi|dogru|uygun) (zaman|vakit))")
# "20 dolara alınır mı", "150 dolara satılır mı": verilen fiyat skinin gerçek satışlarıyla kıyaslanır
ASK_PRICE_RE = re.compile(r"(\bsat(il|ar|abil|say|mal)\w*|\bal(in|ir|ay|mal|sam)\w*|\beder mi|gider mi|iyi (mi|fiyat)|ucuz mu|pahali mi|mantikli|deger mi|makul|good (price|deal)|fair|worth|\bsell|\bbuy)")
_ASK_NOT_RE = re.compile(r"(\bne\b|\bneler|\bhangi|\bone?r|\bwhat\b|\bwhich\b|\bskin(ler|s)?\b|elime|elin|komisyon|\bfee)")
SMALL_BUDGET, GIFT_BUDGET = 10.0, 25.0
GIFT_RE = re.compile(r"(\bhediye|\bgifts?\b|\bpresent\b)")        # "az param var": tutar yazılmadıysa alınan üst sınır ($)
_GUN_CATEGORIES = {"Rifles", "Pistols", "SMGs"}
GENERAL_KINDS = {"whentrade", "whycategory", "either", "trusted", "newcase", "caseinvest", "patch", "wheresell", "askcolour", "combo", "loadout", "begin", "never",
                 "earn", "longterm", "wearchoice", "stworth", "whatmoves"}
SUBJECT_KINDS = {"buyat", "sellat", "hold", "flip", "past", "why", "reliab", "report", "more", "rsi", "askprice"}


def asks_price(p, r) -> bool:
    m = p.money
    return bool(m and m.high and m.low is None and not m.explicit and not m.no_rate and m.currency != "other" and ASK_PRICE_RE.search(r) and not _ASK_NOT_RE.search(r))


def subject_kind(p, r) -> str | None:
    """Skine dair karar sorusunun türü; tanımadığına None (ai_cevap kendi türlerine bakar)."""
    if WHERE_RE.search(r) and (SELL_RE.search(r) or BUY_RE.search(r)):
        return "spread"
    if asks_price(p, r):
        return "askprice"
    if DETAIL_RE.search(r):
        return "report"
    if len(set(WEAR_WORD_RE.findall(p.text))) in (2, 3) and re.search(r"(\bm[iu]\b|\bor\b|\bvs\b|yoksa)", p.text):
        return "wears"
    if _WHY_RE.search(r) and re.search(r"(steam|skinport)", r) and re.search(r"(fark|ucuz|pahali|differ|cheap|expens)", r):
        return "spread"
    if _WAS_RE.search(r) and _AGO_RE.search(r):
        return "past"
    if _REL_RE.search(r):
        return "reliab"
    if _WHY_RE.search(r):
        return "why"
    if re.search(r"\brsi\b", r):
        return "rsi"
    if _FLIP_RE.search(r) or not p.certain and re.search(r"\bkazan(ir|dir)", r):
        return "flip"
    if _SELLAT_RE.search(r):
        return "sellat"
    if _BUYAT_RE.search(r):
        return "buyat"
    if _HOLD_RE.search(r):
        return "hold"
    if MORE_RE.search(r):
        return "more"
    return None


def read(p, t, r, state, focus) -> str | None:
    """Belirli bir skin istemeyen karar sorularının türü. p.subjects doluysa yalnızca toplam sorusuna bakar."""
    topic = bool(focus or state is not None and state.subjects)
    case = bool(ai_plus.CONTAINER_WORD_RE.search(r))
    topic_key = next((key for key, rx, _tr, _en in TOPICS if rx.search(t)), None)
    if topic_key and not p.weapons and not (p.subjects and topic_key == "pattern"):
        p.term, p.subjects = topic_key, []
        return "concept"
    if p.subjects:
        return None
    if TRUST_RE.search(r) and _SITE_RE.search(r):
        p.term = SITES[_SITE_RE.search(r).group(1)]
        return "trusted"
    if WITHDRAW_RE.search(r):
        p.term = "steam_balance"
        return "concept"
    if case:
        if NEWCASE_RE.search(r) and not re.search(r"(etki|fiyat|\bdus|affect|price|\beski)", r):
            return "newcase"
        return "caseinvest" if CASE_HOLD_RE.search(r) and not ai_plus.OPEN_RE.search(r) and not re.search(r"(kapsul|capsule|paket|package)", r) else None
    if PATCH_RE.search(r):
        return "patch"
    if ai_plus.is_tradeup_question(r):
        return None
    if WHERE_RE.search(r) and not topic and not p.money:
        if SELL_RE.search(r):
            return "wheresell"
    money = bool(p.money and p.money.high and p.money.low is None)
    if p.both and MATCH_RE.search(r) or MATCH_RE.search(r) and p.category in ("Knives", "Gloves"):
        glove_first = re.search(r"(eldiven\w*|gloves?).{0,12}(\buyan|\buyumlu|yakisan)|match(es|ing)? .*gloves?|with .*gloves?", r)
        knife_first = re.search(r"(bicag\w*|bicak\w*|knife).{0,12}(\buyan|\buyumlu|yakisan)|match(es|ing)? .*knife|with .*knife", r)
        p.both = False
        p.category = "Knives" if glove_first else "Gloves" if knife_first else p.category
        return None if p.colour else "askcolour"
    if money and p.both and re.search(r"(\bve\b|\band\b|\bhem\b|\bile\b|\+|\bboth\b|ikisi)", r):
        return "combo"
    if money and len(p.weapons) == 1 and p.category and p.category not in _GUN_CATEGORIES and re.search(r"(\bm[iu]\b.*\bm[iu]\b|\bor\b|yoksa)", t):
        return "either"
    if money and SPLIT_RE.search(r) and not (p.weapons or p.category):
        return "loadout"
    if BEGIN_RE.search(r) and not money:
        return "begin"
    if p.category in ("Knives", "Gloves") and re.search(r"(neden|niye|\bwhy\b).*(pahali|yuksek|expensive|cost)", r):
        return "whycategory"
    if not topic and WHEN_RE.search(r) and not (p.weapons or re.search(r"(indirim|\bsale\b|major|guncelle|update|operasyon)", r)):
        return "whentrade"
    if not topic and TIMING_RE.search(r):
        return "direction"
    if NEVER_RE.search(r):
        return "never"
    if MONEY_RE.search(r):
        return "earn"
    if LONG_RE.search(r) and not topic and not p.money:
        return "longterm"
    if not topic and not re.search(r"(\bnedir\b|ne demek|\bmean)", r):
        if WEAR_Q_RE.search(r) or 2 <= len(set(WEAR_WORD_RE.findall(t))) <= 3 and re.search(r"(\bm[iu]\b|\bor\b|\bvs\b|yoksa|hangisi)", t):
            return "wearchoice"
        if ST_WORTH_RE.search(t) and not (p.weapons or p.category):
            return "stworth"
    if MOVES_RE.search(r) and not topic and not re.search(r"(dus(tu|uyor|mus)|yuksel(di|iyor)|\bart(ti|iyor)|drop|fall|ris)", r):
        return "whatmoves"
    return None


# --------------------------------------------------
# VERİ
# --------------------------------------------------

def _rows():
    return market_all._state.get("rows") or []


def _median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else None


def _regular():
    """Düzenli satılan normal sürümler: piyasa oranları tek tük satışla oynamasın."""
    return [r for r in _rows() if r["variant"] == "normal" and r.get("price") and r["price"] >= 0.5 and r["volume_30d"] >= 20]


def _market_change(key):
    return _median([r[key] for r in _regular() if r.get(key) is not None])


def _ratio(key_a, key_b, field, minimum=5):
    """Aynı skinin iki sürümü arasındaki medyan fiyat oranı: (oran, kaç skin)."""
    out = []
    for base in (market_all._state.get("bases") or {}).values():
        a = b = None
        for v in base["variants"]:
            if v.get("price") and v["volume_30d"] >= minimum:
                a = v if key_a(v) and a is None else a
        if a is None:
            continue
        b = next((v for v in base["variants"] if v.get("price") and v["volume_30d"] >= minimum and key_b(v) and (field is None or v.get(field) == a.get(field))), None)
        if b is not None:
            out.append(a["price"] / b["price"])
    return _median(out), len(out)


def _vs(row, key):
    return (row["price"] / row[key] - 1) * 100 if row.get(key) and row.get("price") else None


def _fc(row):
    return ((row.get("forecast") or {}).get("d30") or {}).get("change")


def _step(row):
    """Bu skinin normal oynaklığına göre anlamlı sayılacak sapma (%): sakin skinde dar, oynakta geniş."""
    return min(12.0, max(4.0, (row.get("volatility") or 12) / 3))


def _round_price(value):
    return round(value, 2) if value < 20 else round(value, 1) if value < 100 else float(round(value))


def _ongoing(kind=None):
    today = datetime.now(timezone.utc).date()
    return next((e for e in market_events.EVENTS if e.get("end") and e["date"] <= today.isoformat() <= e["end"] and kind in (None, e["type"])), None)


AGO_DAYS = {"gun": 1, "day": 1, "days": 1, "hafta": 7, "week": 7, "weeks": 7, "ay": 30, "month": 30, "months": 30,
            "yil": 365, "sene": 365, "year": 365, "years": 365}
_NUM = {"bir": 1, "a": 1, "one": 1, "iki": 2, "two": 2, "uc": 3, "three": 3, "alti": 6, "six": 6}


def ago_days(text) -> int | None:
    m = _AGO_RE.search(text)
    if not m:
        return None
    words = m.group().split()
    if len(words) == 1:
        return 1
    if words[0] in ("gecen", "onceki", "last"):
        return AGO_DAYS[words[1]]
    count = int(words[0]) if words[0].isdigit() else _NUM.get(words[0], 1)
    return min(count * AGO_DAYS[words[1]], 3650)


def past_price(row, days):
    """O günkü (yoksa birkaç gün yakınındaki) kayıt: (fiyat, tarih, kaynak) ya da None."""
    want = datetime.now(timezone.utc).date() - timedelta(days=days)
    slack = 1 if days <= 7 else 5 if days <= 60 else 12
    lo, hi = (want - timedelta(days=slack)).isoformat(), (want + timedelta(days=0 if days == 1 else slack)).isoformat()
    queries = [("Skinport", "SELECT date, price FROM market_snap_daily WHERE market_hash_name = ? AND date BETWEEN ? AND ? AND price > 0", row["market_hash_name"])]
    if row.get("tracked_id"):
        queries.insert(0, ("Steam", "SELECT date, price FROM price_daily WHERE item_id = ? AND date BETWEEN ? AND ? AND price > 0", row["tracked_id"]))
    with get_connection() as conn:
        for source, sql, key in queries:
            found = conn.execute(sql, (key, lo, hi + "~")).fetchall()
            if found:
                best = min(found, key=lambda x: abs((date.fromisoformat(x["date"][:10]) - want).days))
                return best["price"], best["date"][:10], source
    return None


def record_price(row):
    """Takip edilen skinin Steam geçmişindeki en yüksek günlük medyan: (fiyat, tarih) ya da None."""
    if not row.get("tracked_id"):
        return None
    with get_connection() as conn:
        top = conn.execute("SELECT date, price FROM price_daily WHERE item_id = ? AND price > 0 ORDER BY price DESC LIMIT 1", (row["tracked_id"],)).fetchone()
    return (top["price"], top["date"][:10]) if top else None


def pick_better(views):
    """Skinleri dört ölçütte kıyaslar. Dönüş: (kazanan sırası ya da None, {sıra: [(ölçüt, rakip)]})."""
    wins = {i: [] for i in range(len(views))}
    rows = [v.row for v in views]
    enough = [r["volume_30d"] >= 10 for r in rows]
    for i, a in enumerate(rows):
        for j, b in enumerate(rows):
            if i == j:
                continue
            if enough[i] and enough[j]:
                if _fc(a) is not None and _fc(b) is not None and _fc(a) - _fc(b) >= 1.5:
                    wins[i].append(("forecast", j))
                if a.get("volatility") is not None and b.get("volatility") is not None and b["volatility"] - a["volatility"] >= 3:
                    wins[i].append(("calm", j))
                if _vs(a, "avg_90d") is not None and _vs(b, "avg_90d") is not None and _vs(b, "avg_90d") - _vs(a, "avg_90d") >= 5:
                    wins[i].append(("discount", j))
            if a["volume_30d"] >= 1.5 * max(1, b["volume_30d"]):
                wins[i].append(("sales", j))
    order = sorted(wins, key=lambda i: -len(wins[i]))
    clear = len(wins[order[0]]) > len(wins[order[1]])
    return (order[0] if clear else None), wins


# --------------------------------------------------
# CEVAPLAR
# --------------------------------------------------

class Advice:
    """ai_cevap.Writer'ın karar cevapları (self.T, self.p, self.out... oradan gelir)."""

    # ---------- tek skin ----------

    def outlook(self, v):
        """Cevaplarda gösterilen 30 günlük tahmin; skin sayfasında sayfadaki (Steam) tahminin aynısı. Yoksa {}."""
        from . import ai_cevap
        page = self.page_forecast(30) if self.page_item and v.row.get("tracked_id") == self.page_item else None
        if page:
            return {**page[0], "confidence": page[3], "steam": True}
        fc = v.row.get("forecast") or {}
        return {**fc["d30"], "confidence": ai_cevap.CONF.get(fc.get("confidence"), ("belirsiz", "unclear"))[self.en]} if fc.get("d30") else {}

    def buyat(self, sub, v, plan):
        T, row = self.T, v.row
        ref = row.get("avg_30d") or row.get("avg_90d")
        if not ref or row["volume_30d"] < 5:
            return self.out([T(f"**{v.label}** ayda yalnızca {cnt(row['volume_30d'])} kez satılıyor; bu kadar az satıştan alım seviyesi çıkarmak yanıltır. Son fiyat {usd(row['price'])}.",
                               f"**{v.label}** sells only {cnt(row['volume_30d'])} times a month, too few to work out a sensible buy level. The last price is {usd(row['price'])}."), self.notes(sub, v)],
                            ["buy_level_none"], self.suggest(v, "signal"), v)
        target = _round_price(min(ref, row.get("avg_90d") or ref) * (1 - _step(row) / 100))
        low = (row.get("range_30d") or [None])[0]
        gap = (target / row["price"] - 1) * 100
        if row["price"] <= target:
            lead = T(f"**{v.label}** zaten ucuz bölgesinde: {usd(row['price'])}. Kendi satışlarına göre **{usd(target)}** ve altı ucuz sayılıyor.",
                     f"**{v.label}** is already in its cheap zone at {usd(row['price'])}. Judged by its own sales, **{usd(target)}** or less counts as cheap.")
        else:
            lead = T(f"**{v.label}** için veriye göre makul alım seviyesi **{usd(target)}** ve altı; şu an {usd(row['price'])}, yani {self.p(abs(gap), False)} daha düşmesi gerekir.",
                     f"By the data, a sensible buy level for **{v.label}** is **{usd(target)}** or less; it's {usd(row['price'])} now, so it has to fall another {self.p(abs(gap), False)}.")
        why = T("Hesap: ", "How: ") + ", ".join(f"{lab} {usd(row[k])}" for k, lab in (("avg_30d", T("30 günlük medyan", "30-day median")), ("avg_90d", T("90 günlük medyan", "90-day median"))) if row.get(k)) + \
            T(f". Seviye, düşük olanın %{_step(row):.0f} altı; bu skin için sıradan dalgalanmanın dışında kalan ilk indirim.", f". The level is {_step(row):.0f}% below the lower one, the first discount that's outside this skin's normal swings.")
        if low and low < target:
            why += T(f" Son 30 günde {usd(low)} görüldü, yani bu fiyat ulaşılabilir.", f" It traded at {usd(low)} in the last 30 days, so that price is reachable.")
        ahead = self.outlook(v).get("change")
        wait = None
        if ahead is not None and row["price"] > target and abs(ahead) >= 2:
            wait = T(f"30 günlük tahmin {self.p(ahead)}: beklemek {'işine yarayabilir' if ahead < 0 else 'fiyatı kaçırmana da yol açabilir'}.", f"The 30-day forecast is {self.p(ahead)}, so waiting {'could pay off' if ahead < 0 else 'could also mean missing the price'}.")
        facts = ["buy_level"]
        alert = T(f"{ai_engine.tr_numbers(f'{target:.2f}' if target % 1 else f'{target:g}')} doların altına düşünce haber ver", f"Alert me when it drops below {usd(target)}")
        return self.out([lead, why, wait, self.notes(sub, v), self.disclaimer(facts)], facts, [*([alert] if row["price"] > target else []), *self.suggest(v, "signal")], v)

    def askprice(self, sub, v, plan):
        """Verilen fiyat iyi mi: medyanlara göre yeri ve son 30 günün aralığı."""
        T, row, offer = self.T, v.row, plan.money.high
        ref = row.get("avg_30d") or row["price"]
        gap, (lo, hi) = (offer / ref - 1) * 100, row.get("range_30d") or (None, None)
        tl = self.tl(offer) if plan.money.currency == "TRY" else None
        at = usd(offer) + (f" ({tl})" if tl else "")
        step = _step(row)
        selling = bool(SELL_RE.search(plan.rest)) and not re.search(r"\bbuy\b|\bal(in|ir|ay|mal)", plan.rest)
        if selling:
            word = T("**zor**", "**a stretch**") if gap > step else T("**mümkün**", "**realistic**") if gap > -step else T("**kolay, hatta ucuza vermiş olursun**", "**easy, and you'd be selling cheap**")
            lead = T(f"**{v.label}** için {at} fiyata satmak {word}: ", f"Selling **{v.label}** at {at} is {word}: ")
        else:
            word = T("**ucuz**", "**cheap**") if gap < -step else T("**pahalı**", "**expensive**") if gap > step else T("**normal**", "**about right**")
            lead = T(f"**{v.label}** için {at} {word}: ", f"{at} for **{v.label}** is {word}: ")
        side = T("üstünde", "above") if gap > 0 else T("altında", "below")
        lead += T(f"30 günlük satış medyanının ({usd(ref)}) {self.p(abs(gap), False)} {side}. Şu an {usd(row['price'])}.", f"{self.p(abs(gap), False)} {side} the 30-day median sale ({usd(ref)}). It's {usd(row['price'])} now.")
        bits = []
        if lo and hi:
            inside = lo <= offer <= hi
            bits.append(T(f"Son 30 günde {usd(lo)} – {usd(hi)} arasında satıldı" + ("" if inside else ", yani bu fiyat aralığın dışında"), f"It sold between {usd(lo)} and {usd(hi)} in the last 30 days" + ("" if inside else ", so this price is outside that range")))
        if selling:
            bits.append(T(f"{usd(offer)} satıştan Skinport'ta eline {usd(offer * (1 - SKINPORT_FEE))} geçer", f"A {usd(offer)} sale leaves you {usd(offer * (1 - SKINPORT_FEE))} on Skinport"))
        elif gap < -35:
            bits.append(T("Bu kadar ucuz bir teklif dolandırıcılık olabilir; siteyi ve takası iki kez kontrol et", "An offer this cheap can be a scam; double-check the site and the trade"))
        elif row.get("min_price") and offer > row["min_price"]:
            bits.append(T(f"Skinport'ta en ucuz ilan {usd(row['min_price'])}, yani daha ucuzu var", f"The cheapest Skinport listing is {usd(row['min_price'])}, so you can pay less"))
        return self.out([lead, "\n".join(f"- {b}" for b in bits), self.notes(sub, v)], ["ask_price"], self.suggest(v, "signal"), v)

    def sellat(self, sub, v, plan):
        T, row = self.T, v.row
        ref = row.get("avg_30d") or row.get("avg_90d")
        if not ref or row["volume_30d"] < 5:
            return self.hold(sub, v, plan)
        target = _round_price(ref * (1 + _step(row) / 100))
        high = row["price"] >= target
        lead = T(f"**{v.label}** şu an {usd(row['price'])}; kendi satışlarına göre **{usd(target)}** ve üstü iyi bir satış fiyatı" + (", yani zaten o bölgede." if high else "."),
                 f"**{v.label}** is {usd(row['price'])} now; judged by its own sales, **{usd(target)}** or more is a good price to sell at" + (", so it's already there." if high else "."))
        ahead = self.outlook(v).get("change")
        bits = [T(f"30 günlük medyanı {usd(ref)}", f"Its 30-day median is {usd(ref)}")]
        if ahead is not None:
            bits.append(T(f"30 günlük tahmin {self.p(ahead)}: " + ("beklemenin karşılığı veride görünmüyor" if ahead < 1 else "biraz beklemek veriye göre anlamlı"),
                          f"30-day forecast {self.p(ahead)}: " + ("the data shows no reward for waiting" if ahead < 1 else "by the data, waiting a little makes sense")))
        sale = _ongoing("sale")
        if sale:
            end = ai_engine.day_name(sale["end"], self.lang)
            bits.append(T(f"{sale['tr']} {end} tarihine kadar sürüyor; bu dönemde satıcı sayısı artar", f"The {sale['en']} runs until {end}, when more people sell"))
        if row.get("min_price"):
            bits.append(T(f"Hızlı satmak istersen Skinport'taki en ucuz ilan {usd(row['min_price'])}; onun biraz altına koyman gerekir", f"For a quick sale, the cheapest Skinport listing is {usd(row['min_price'])}; you'd have to go slightly below it"))
        facts = ["sell_level"]
        return self.out([lead, "\n".join(f"- {b}" for b in bits), T("Alış fiyatını yazarsan kesintiden sonraki kâr ya da zararını da hesaplarım.", "Tell me what you paid and I'll work out your profit or loss after fees."), self.notes(sub, v), self.disclaimer(facts)],
                        facts, [T("Satınca elime ne geçer?", "What do I get if I sell?"), *self.suggest(v, "signal")], v)

    def hold(self, sub, v, plan):
        T, row = self.T, v.row
        ahead, vs30 = self.outlook(v).get("change"), _vs(row, "avg_30d")
        thin = row["volume_30d"] < 5
        big = max(3.0, (row.get("volatility") or 0) / 5)      # oynak skinde küçük tahmin bir yön göstermez
        if thin or ahead is None:
            side = T("ne tarafa bakarsan bak veri zayıf", "the data is too thin to lean either way")
        elif ahead <= -big or (vs30 or 0) >= 10 and ahead < 1:
            side = T("veri satmaya daha yakın", "the data leans towards selling")
        elif ahead >= big or (vs30 or 0) <= -8:
            side = T("veri beklemeye daha yakın", "the data leans towards holding")
        else:
            side = T("veride belirgin bir taraf yok", "the data doesn't clearly favour either side")
        lead = T(f"**{v.label}** ({usd(row['price'])}) için **{side}**.", f"For **{v.label}** ({usd(row['price'])}), **{side}**.")
        bits = []
        if vs30 is not None:
            word = T("üstünde", "above") if vs30 > 0 else T("altında", "below")
            bits.append(T(f"Fiyat 30 günlük medyanın {self.p(abs(vs30), False)} {word}", f"The price is {self.p(abs(vs30), False)} {word} its 30-day median") if abs(vs30) >= 0.5 else T("Fiyat 30 günlük medyanla aynı", "The price matches its 30-day median"))
        if ahead is not None:
            fc = self.outlook(v)
            bits.append(T(f"30 günlük tahmin {self.p(ahead)}, olası aralık {usd(fc['low'])} – {usd(fc['high'])}", f"30-day forecast {self.p(ahead)}, likely range {usd(fc['low'])} – {usd(fc['high'])}"))
        bits.append(T(f"Ayda {cnt(row['volume_30d'])} satış: " + ("istediğin gün satman zor olabilir" if row["volume_30d"] < 30 else "satmak istediğinde alıcı bulunur"),
                      f"{cnt(row['volume_30d'])} sales a month: " + ("selling on a given day may be hard" if row["volume_30d"] < 30 else "there are buyers when you want to sell")))
        bits.append(T(f"Bugün satarsan eline Skinport'ta {usd(row['price'] * (1 - SKINPORT_FEE))} geçer", f"Selling today leaves you {usd(row['price'] * (1 - SKINPORT_FEE))} on Skinport"))
        loss = T("Kaça aldığın geçmişte kaldı; kararı bundan sonra ne beklediğine göre ver.", "Being at a loss shouldn't decide it: what matters is what you expect from here, not what you paid.") if re.search(r"(zarar|\bloss\b)", plan.rest) else None
        facts = ["hold_or_sell"]
        return self.out([lead, "\n".join(f"- {b}" for b in bits), loss, self.notes(sub, v), self.disclaimer(facts)], facts,
                        [T("Kaça satmalıyım?", "What price should I sell at?"), *self.suggest(v, "signal")], v)

    def flip(self, sub, v, plan):
        T, row = self.T, v.row
        ahead, vol = self.outlook(v).get("change"), row.get("volatility")
        need = row["price"] * (1 + FLIP_COST / 100)
        lead = T(f"**{v.label}** alıp satmanın başa baş noktası {self.p(FLIP_COST)}: {usd(row['price'])} fiyata alırsan Skinport kesintisi yüzünden **{usd(need)}** fiyata satman gerekir. Steam'de bu oran +%15.",
                 f"Flipping **{v.label}** breaks even at {self.p(FLIP_COST)}: buy at {usd(row['price'])} and Skinport's fee means selling at **{usd(need)}**. On Steam it takes +15%.")
        if ahead is None:
            view = T("Tahmin çıkaracak kadar satış yok; al-sat için fazla riskli.", "There aren't enough sales for a forecast, which makes it too risky to flip.")
        elif ahead >= FLIP_COST:
            view = T(f"30 günlük tahmin {self.p(ahead)}, kesintiyi az farkla karşılıyor. Tahmin tutmazsa zarar edersin.", f"The 30-day forecast is {self.p(ahead)}, which just covers the fee. If it's wrong you lose money.")
        else:
            view = T(f"30 günlük tahmin {self.p(ahead)}, yani **kesintiyi karşılamıyor**. Kâr ancak fiyat beklenenden iyi giderse çıkar.", f"The 30-day forecast is {self.p(ahead)}, so it **doesn't cover the fee**. You'd only profit if the price beats the forecast.")
        swing = T(f"Fiyat 30 günde kabaca ±%{vol:.0f} oynuyor ve ayda {cnt(row['volume_30d'])} adet satılıyor. Takas kilidi de 7 gün sürer.", f"The price swings roughly ±{vol:.0f}% in 30 days and {cnt(row['volume_30d'])} sell per month. The trade lock also takes 7 days.") if vol is not None else None
        facts = ["flip"]
        return self.out([lead, view, swing, self.notes(sub, v), self.disclaimer(facts)], facts, [T("Kaça düşerse alayım?", "What price should I buy at?"), *self.suggest(v, "signal")], v)

    def past(self, sub, v, plan):
        T, row = self.T, v.row
        days = ago_days(plan.text) or 30
        hit = past_price(row, days) if not v.phase else None
        if hit:
            price, day, source = hit
            when = f"{int(day[8:])} {ai_engine.month_name(day, 'tr')}" if not self.en else f"{ai_engine.dshort(day, 'en')}, {day[:4]}"
            now = row["price"]
            if source == "Steam":
                latest = past_price(row, 0)
                now = latest[0] if latest and latest[2] == "Steam" else None
            lead = T(f"**{v.label}** {when} tarihinde {source}'{'de' if source == 'Steam' else 'ta'} **{usd(price)}** idi", f"**{v.label}** was **{usd(price)}** on {source} on {when}")
            lead += (T(f"; şu an {usd(now)} ({self.p((now / price - 1) * 100)}).", f"; it's {usd(now)} now ({self.p((now / price - 1) * 100)}).") if now else
                     T(f". Şu anki Skinport fiyatı {usd(row['price'])}; iki pazarın fiyatları farklı olduğu için bu ikisi birebir kıyaslanamaz.", f". The Skinport price now is {usd(row['price'])}; the two markets differ, so don't compare them directly."))
            return self.out([lead, self.notes(sub, v)], ["past_price"], self.suggest(v, "price"), v)
        meds = [f"{lab} {usd(row[k])}" for k, lab in (("avg_7d", T("7 gün", "7 days")), ("avg_30d", T("30 gün", "30 days")), ("avg_90d", T("90 gün", "90 days"))) if row.get(k)]
        lead = T(f"**{v.label}** için o günün kaydı elimde yok; şu an {usd(row['price'])}.", f"I have no record for **{v.label}** on that day; it's {usd(row['price'])} now.")
        return self.out([lead, T("En yakın bilgi, dönemlerin satış medyanı: ", "The closest I have is the median sale by period: ") + ", ".join(meds) + "." if meds else None, self.notes(sub, v)], ["past_price_none"], self.suggest(v, "price"), v)

    def why(self, sub, v, plan):
        """Hareketin veride görülebilen nedenleri: piyasa, satış hızı, takvim."""
        T, row, r = self.T, v.row, plan.rest
        c7, c30 = row.get("change_7d"), row.get("change_30d")
        asked = -1 if re.search(r"(\bdus|\bcak|ucuzla|\bdrop|\bfall|\bfell|\bdown\b|crash|\bin(di|iyor))", r) else 1 if re.search(r"(\byuksel|\bart|\bcik|pahalan|\bzam|\bris|\brose|\bup\b|gain)", r) else 0
        key, value, span = "change_7d", c7, T("7 günde", "in 7 days")
        if value is None or asked and value * asked < 1.5 and c30 is not None and c30 * asked >= 1.5 or not asked and abs(value) < 1.5 and abs(c30 or 0) >= 5:
            key, value, span = "change_30d", c30, T("30 günde", "in 30 days")
        if value is None:
            return self.change(sub, v, plan)
        market = _market_change(key)
        both = ", ".join(f"{lab} {self.p(x)}" for lab, x in ((T("7 günde", "7 days"), c7), (T("30 günde", "30 days"), c30)) if x is not None)
        if asked and value * asked < 1.5:
            word = T("düşmedi", "hasn't dropped") if asked < 0 else T("yükselmedi", "hasn't risen")
            lead = T(f"**{v.label}** aslında {word}: {both}.", f"**{v.label}** {word}: {both}.")
        elif abs(value) < 1.5:
            lead = T(f"**{v.label}** neredeyse yerinde sayıyor: {both}.", f"**{v.label}** has barely moved: {both}.")
        elif market is None:
            lead = T(f"**{v.label}** {span} {self.p(value)} değişti.", f"**{v.label}** moved {self.p(value)} {span}.")
        elif value * market > 0 and abs(market) >= abs(value) * 0.6:
            lead = T(f"Asıl neden piyasanın kendisi görünüyor: **{v.label}** {span} {self.p(value)}, düzenli satılan skinlerin medyanı da {self.p(market)}.",
                     f"The market itself looks like the main driver: **{v.label}** is {self.p(value)} {span}, and the median regularly traded skin is {self.p(market)}.")
        else:
            lead = T(f"Hareket daha çok bu skine özgü: **{v.label}** {span} {self.p(value)}, piyasa medyanı ise {self.p(market)}.",
                     f"The move is mostly specific to this skin: **{v.label}** is {self.p(value)} {span} while the market median is {self.p(market)}.")
        bits = []
        if row["volume_30d"] >= 12:
            pace = row["volume_7d"] / 7 / (row["volume_30d"] / 30)
            word = T("hızlandı", "picked up") if pace >= 1.25 else T("yavaşladı", "slowed down") if pace <= 0.75 else T("değişmedi", "is unchanged")
            bits.append(T(f"Satış hızı {word}: bu hafta {cnt(row['volume_7d'])} adet, normalde haftada ~{row['volume_30d'] * 7 / 30:.0f}", f"Sales pace {word}: {cnt(row['volume_7d'])} this week against a usual ~{row['volume_30d'] * 7 / 30:.0f}"))
        else:
            bits.append(T(f"Ayda yalnızca {cnt(row['volume_30d'])} satış var; tek bir satış bile fiyatı oynatır", f"There are only {cnt(row['volume_30d'])} sales a month, so a single sale can move the price"))
        event = _ongoing()
        if event:
            bits.append(T(f"{event['tr']} sürüyor ({ai_engine.day_name(event['end'], 'tr')} tarihine kadar)", f"The {event['en']} is on (until {ai_engine.day_name(event['end'], 'en')})"))
        if key == "change_7d" and c30 is not None and abs(value) >= 1.5:
            bits.append(T(f"30 günlük değişim {self.p(c30)}" + (", yani bu hafta önceki hareketin tersi" if c30 * value < 0 and abs(c30) >= 5 else ""), f"The 30-day change is {self.p(c30)}" + (", so this week runs against the earlier move" if c30 * value < 0 and abs(c30) >= 5 else "")))
        return self.out([lead, "\n".join(f"- {b}" for b in bits), T("Satış verisi hareketi gösterir ama nedenini kesin söylemez.", "Sales data shows the move, not the definite cause."), self.notes(sub, v)], ["why_move"], self.suggest(v, "source"), v)

    def _model(self, v):
        """Günlük geçmişi olan skinde geri testli tahminin özeti ya da None."""
        from . import assistant
        if v.phase or not v.row.get("tracked_id"):
            return None
        try:
            ctx = assistant.item_context(v.row["tracked_id"])
        except Exception:
            return None
        fc = ctx.get("forecast_30d") or {}
        return (ctx, fc) if fc.get("success") else None

    def reliab(self, sub, v, plan):
        """Tahminin güveni: cevaplarda gösterilen tahminin aralığı, varsa Steam geçmişindeki deneme sonucu."""
        T, row = self.T, v.row
        d = self.outlook(v)
        if not d:
            return self.forecast(sub, v, plan)
        conf = d["confidence"]
        width = (d["high"] - d["low"]) / 2 / (d.get("now") or row["price"]) * 100
        lead = T(f"**{v.label}** tahmininin güveni **{conf}**: 30 gün sonrası için {'Steam fiyatını ' if d.get('steam') else ''}{usd(d['price'])} gösteriyor ama olası aralık {usd(d['low'])} – {usd(d['high'])}.",
                 f"Confidence in the **{v.label}** forecast is **{conf}**: it says {usd(d['price'])}{' on Steam' if d.get('steam') else ''} in 30 days, but the likely range is {usd(d['low'])} – {usd(d['high'])}.")
        tip = T("Aralık bu kadar genişken tek sayıya güvenme.", "With a range that wide, don't lean on the single number.") if width >= 25 else T("Ani haberleri hiçbir tahmin bilemez.", "No forecast can foresee sudden news.")
        test = (self._model(v) or (None, {}))[1].get("backtest") or {}
        used = (test.get("models") or {}).get(test.get("best_model")) or {}
        bits = []
        if used.get("mape_percent") is not None:
            bits.append(T(f"ortalama %{used['mape_percent']:.0f} yanıldı", f"was off by {used['mape_percent']:.0f}% on average"))
        hit = used.get("directional_accuracy_percent")
        if hit is not None:
            bits.append(T(f"yönü %{hit:.0f} oranında doğru bildi", f"got the direction right {hit:.0f}% of the time") + (T(" (yazı tura kadar)", " (about a coin toss)") if 45 <= hit <= 55 else ""))
        past = T("Bu skinin Steam geçmişinde denendiğinde ", "Tested on this skin's Steam history it ") + T(" ve ", " and ").join(bits) + "." if bits else None
        if past and test.get("beats_naive") is False:
            past += T(" \"Fiyat aynı kalır\" demekten daha isabetli çıkmadı.", " It did no better than simply saying \"the price won't change\".")
        return self.out([lead + " " + tip, past, self.notes(sub, v)], ["fc_rel"], self.suggest(v, "risk"), v)

    def rsi(self, sub, v, plan):
        T, model = self.T, self._model(v)
        value = ((model[0].get("indicators") or {}) if model else {}).get("rsi_14")
        if value is None:
            return self.out([T(f"**{v.label}** için RSI hesaplayamıyorum: günlük fiyat geçmişi gerekiyor, o da yalnızca takip edilen skinlerde var.", f"I can't work out an RSI for **{v.label}**: it needs daily price history, which only tracked skins have."),
                             T(f"Onun yerine: fiyat 30 günlük medyana göre {self.p(_vs(v.row, 'avg_30d'))}.", f"Instead: the price is {self.p(_vs(v.row, 'avg_30d'))} against its 30-day median.") if _vs(v.row, "avg_30d") is not None else None], ["rsi"], self.suggest(v, "signal"), v)
        word = T("aşırı satılmış, tepki yükselişi görülebilir", "oversold, a bounce is possible") if value < 30 else T("aşırı alınmış, geri çekilme görülebilir", "overbought, a pullback is possible") if value > 70 else T("dengeli", "balanced")
        num = f"{value:.0f}"
        return self.out([T(f"**{v.label}** RSI değeri **{num}**: {word}.", f"**{v.label}** has an RSI of **{num}**: {word}."), T("30 altı aşırı satım, 70 üstü aşırı alım sayılır. Steam günlük fiyatlarından hesaplandı.", "Below 30 counts as oversold, above 70 as overbought. Worked out from daily Steam prices.")], ["rsi"], self.suggest(v, "signal"), v)

    def report(self, sub, v, plan):
        """"Detaylı analiz": her başlıkta yalnızca karara etki eden sayılar."""
        from . import ai_cevap
        T, row, lines = self.T, v.row, []
        fc = self.outlook(v)
        steam = ai_cevap._steam(row) if not v.phase else None
        sig = ai_cevap.SIG[row["signal"]["key"]][self.en]
        lines.append(f"**{v.label}**: " + T(f"{usd(row['price'])}, fiyatı kendi geçmişine göre **{sig}**", f"{usd(row['price'])}, **{sig}** against its own history") + (T(f", 30 günlük tahmin **{self.p(fc['change'])}**.", f", 30-day forecast **{self.p(fc['change'])}**.") if fc else "."))
        price = [x for x in (self.moves(row), T(f"90 günlük medyan {usd(row['avg_90d'])}", f"90-day median {usd(row['avg_90d'])}") if row.get("avg_90d") else None) if x]
        if steam:
            price.append(T(f"Steam ilanı {usd(steam['lowest_listing'])}", f"Steam listing {usd(steam['lowest_listing'])}") + (self.seen_at(steam) if steam.get("outdated") else ""))
        past = past_price(row, 365) if not v.phase else None
        peak = record_price(row)
        if past and past[2] == "Steam":
            price.append(T(f"bir yıl önce Steam'de {usd(past[0])}", f"{usd(past[0])} on Steam a year ago"))
        if peak:
            price.append(T(f"Steam rekoru {usd(peak[0])} ({ai_engine.month_name(peak[1], 'tr')})", f"Steam record {usd(peak[0])} ({ai_engine.month_name(peak[1], 'en')})"))
        lines.append(f"**{T('Fiyat', 'Price')}:** " + "; ".join(price) + ".")
        if fc:
            conf = T("güven ", "confidence ") + fc["confidence"]
            lines.append(f"**{T('Tahmin', 'Forecast')}:** " + T(f"30 günde {usd(fc['price'])}{' (Steam fiyatı)' if fc.get('steam') else ''}, olası aralık {usd(fc['low'])} – {usd(fc['high'])}, {conf}.", f"{usd(fc['price'])}{' (Steam price)' if fc.get('steam') else ''} in 30 days, likely range {usd(fc['low'])} – {usd(fc['high'])}, {conf}."))
        risk = [T(f"30 günde kabaca ±%{row['volatility']:.0f} oynuyor", f"swings roughly ±{row['volatility']:.0f}% in 30 days")] if row.get("volatility") is not None else []
        risk.append(T(f"ayda {cnt(row['volume_30d'])} satış, likidite {ai_cevap.LIQ[row['liquidity']][0]}", f"{cnt(row['volume_30d'])} sales a month, {ai_cevap.LIQ[row['liquidity']][1]} liquidity"))
        if row.get("listings"):
            risk.append(T(f"{cnt(row['listings'])} ilan var", f"{cnt(row['listings'])} listings"))
        lines.append(f"**{T('Risk ve satış', 'Risk and sales')}:** " + "; ".join(risk) + ".")
        others = [f"{WEAR_SHORT.get(x['wear'], x['wear'])} {usd(x['price'])}" for x in v.pool if x.get("wear")]
        if len(others) > 1:
            lines.append(f"**{T('Aşınmalar', 'Wears')}:** " + ", ".join(others) + ".")
        info = v.info
        origin = info.get("crate") or info.get("collection")
        if info.get("rarity"):
            lines.append(f"**{T('Kaynak', 'Origin')}:** {info['rarity']}" + (f", {origin}" if origin else "") + ".")
        lines.append(f"**{T('Kesinti', 'Fees')}:** " + T(f"bugün alıp satsan Skinport'ta {usd(row['price'] * (1 - SKINPORT_FEE))}, Steam'de {usd(row['price'] / STEAM_SELLER_FEE_DIVISOR)} kalır.",
                                                        f"buy and resell today and you keep {usd(row['price'] * (1 - SKINPORT_FEE))} on Skinport or {usd(row['price'] / STEAM_SELLER_FEE_DIVISOR)} on Steam."))
        facts = ["report", "price_now", "momentum", "sp_fc", "signal_verdict", "vol", "liq", "wear_table", "identity"]
        return self.out(["\n".join([lines[0], *(f"- {x}" for x in lines[1:])]), self.notes(sub, v) if not v.picked else None, self.stale(), self.disclaimer(facts)], facts,
                        [T("Kaça düşerse alayım?", "What price should I buy at?"), T("Tahmin ne kadar güvenilir?", "How reliable is the forecast?"), T("Benzer skinler neler?", "What are similar skins?")], v)

    def more(self, sub, v, plan):
        """"Başka ne söylersin": bu skin için henüz konuşulmamış ilk konu."""
        for fact, name in (("sp_fc", "forecast"), ("vol", "risk"), ("wear_table", "wears"), ("peers", "similar"), ("sp_range30", "range"), ("identity", "info")):
            if not self.seen.get(fact):
                return getattr(self, name)(sub, v, plan)
        return self.report(sub, v, plan)

    # ---------- kıyas ----------

    def invest_lead(self, views):
        """"Hangisini alayım": ölçüt ölçüt kıyas ve sonuç."""
        T = self.T
        best, wins = pick_better(views)

        def reason(kind, a, b):
            x, y = a.row, b.row
            return {"forecast": T(f"30 günlük tahmini daha iyi ({self.p(_fc(x))}, diğeri {self.p(_fc(y))})", f"a better 30-day forecast ({self.p(_fc(x))} against {self.p(_fc(y))})"),
                    "calm": T(f"fiyatı daha az oynuyor (±%{x.get('volatility') or 0:.0f}, diğeri ±%{y.get('volatility') or 0:.0f})", f"a calmer price (±{x.get('volatility') or 0:.0f}% against ±{y.get('volatility') or 0:.0f}%)"),
                    "discount": T(f"90 günlük medyanına göre daha ucuz ({self.p(_vs(x, 'avg_90d') or 0)}, diğeri {self.p(_vs(y, 'avg_90d') or 0)})", f"cheaper against its own 90-day median ({self.p(_vs(x, 'avg_90d') or 0)} against {self.p(_vs(y, 'avg_90d') or 0)})"),
                    "sales": T(f"daha kolay satılıyor (ayda {cnt(x['volume_30d'])}, diğeri {cnt(y['volume_30d'])})", f"easier to sell ({cnt(x['volume_30d'])} a month against {cnt(y['volume_30d'])})")}[kind]
        thin = [v for v in views if v.row["volume_30d"] < 10]
        warn = T(f"{', '.join(v.label for v in thin)} ayda {' ve '.join(cnt(v.row['volume_30d']) for v in thin)} kez satılıyor; tahmini ve oynaklığı bu kadar az satıştan güvenilir çıkmaz.",
                 f"{', '.join(v.label for v in thin)} sells {' and '.join(cnt(v.row['volume_30d']) for v in thin)} times a month, too few for a trustworthy forecast or risk figure.") if thin else None
        if best is None and len(views) == 2 and all(wins.values()):
            a, b = views
            return a, T("Veriye göre **ikisi başa baş**. ", "By the data they're **too close to call**. ") + " ".join(
                T(f"{x.label} artısı: ", f"In favour of {x.label}: ") + "; ".join(reason(k, x, y) for k, _ in wins[i]) + "." for i, (x, y) in enumerate(((a, b), (b, a)))), warn
        if best is None:
            return views[0], T("Veriye göre **ikisi başa baş**; seçimi görünüşe ve bütçene göre yapabilirsin." if len(views) == 2 else "Veriye göre **aralarında net bir fark yok**; seçimi görünüşe ve bütçene göre yapabilirsin.",
                               "By the data they're **too close to call**; pick on looks and budget."), warn
        a = views[best]
        if len(views) == 2:
            b = views[1 - best]
            lead = T(f"Veriye göre **{a.label}** önde: ", f"By the data **{a.label}** comes out ahead: ") + "; ".join(reason(k, a, b) for k, _ in wins[best]) + "."
            rest = wins[1 - best]
            if rest:
                lead += T(f" {b.label} tarafının artısı: ", f" In favour of {b.label}: ") + "; ".join(reason(k, b, a) for k, _ in rest) + "."
        else:
            lead = T(f"Bu listede veriye göre öne çıkan **{a.label}**: 30 günlük tahmini {self.p(_fc(a.row) or 0)}, ayda {cnt(a.row['volume_30d'])} satış, fiyatı {usd(a.row['price'])}.",
                     f"By the data **{a.label}** stands out in that list: 30-day forecast {self.p(_fc(a.row) or 0)}, {cnt(a.row['volume_30d'])} sales a month, {usd(a.row['price'])}.")
        return a, lead, warn

    def total(self, plan, views):
        T = self.T
        gone = [self.missing(v) for v in views if not v.row]
        have = [v for v in views if v.row]
        amount = sum(v.row["price"] for v in have)
        tl = self.tl(amount)
        lead = T(f"{'İkisi' if len(have) == 2 else 'Hepsi'} toplam **{usd(amount)}**", f"Together they cost **{usd(amount)}**") + (f" (≈ {tl})" if tl else "") + ":"
        body = "\n".join(f"- {v.label}: {usd(v.row['price'])}" for v in have)
        picked = [WEAR_SHORT.get(v.wear, "") for v in have if v.picked]
        note = T(f"Aşınma yazmadığın için en çok satılan sürümleri aldım ({', '.join(dict.fromkeys(picked))}).", f"You didn't name a wear, so I used the most traded ones ({', '.join(dict.fromkeys(picked))}).") if picked else None
        return self.out([*gone, lead + "\n" + body, note], ["total"], [T("Hangisini alayım?", "Which one should I buy?"), T("Hangisi daha riskli?", "Which one is riskier?")])

    # ---------- skin istemeyen sorular ----------

    def trusted(self, plan):
        T, site = self.T, plan.term
        own = T("Skinport bilinen bir dış pazar ve buradaki fiyatlar onun herkese açık satış verisinden geliyor. Yine de SkinPulse'ın Skinport'la bir ortaklığı yok; ona kefil olamam.",
                "Skinport is a well-known outside market, and the prices here come from its public sales data. SkinPulse has no partnership with it, though, so I can't vouch for it.") if site == "Skinport" else \
            T(f"**{site}** hakkında elimde veri yok, bu yüzden güvenilir ya da değil diyemem.", f"I have no data on **{site}**, so I can't call it safe or unsafe.")
        checks = [T("Adresi kendin yaz; reklamdan ya da mesajdaki linkten girme", "Type the address yourself; don't follow an ad or a link in a message"),
                  T("Steam girişinde adres çubuğunda steamcommunity.com yazmalı", "The Steam sign-in must show steamcommunity.com in the address bar"),
                  T("Takas teklifinde karşı hesabın adını ve seviyesini telefondan kontrol et", "Check the other account's name and level on your phone before accepting a trade"),
                  T("İlk seferde ucuz bir skinle dene, para çekme koşullarını önce oku", "Try a cheap skin first, and read the withdrawal terms beforehand")]
        return self.out([own, T("Hangi site olursa olsun:", "Whichever site it is:") + "\n" + "\n".join(f"- {c}" for c in checks)], ["safety:market"], [T("Steam mi Skinport mu daha ucuz?", "Is Steam or Skinport cheaper?"), T("Steam komisyonu ne kadar?", "What's the Steam fee?")])

    def wheresell(self, plan):
        from . import ai_cevap
        T = self.T
        gap, rows = ai_cevap._steam_gap()
        lead = T("**Nakit istiyorsan Skinport gibi bir dış pazar, parayı Steam'de harcayacaksan Steam pazarı.**", "**For cash, an outside market such as Skinport; if you'll spend it on Steam, the Steam market.**")
        steam_price = 100 * (1 + gap / 100) if gap is not None else 100
        sums = T(f"Skinport'ta $100 olan bir skinden orada **$92** nakit kalır. Aynı skin Steam'de ortalama {usd(steam_price)}; satınca **{usd(steam_price / STEAM_SELLER_FEE_DIVISOR)}** Steam bakiyesi kalır, bu bakiye nakde çevrilemez.",
                 f"A $100 skin on Skinport leaves **$92** in cash. The same skin averages {usd(steam_price)} on Steam, where a sale leaves **{usd(steam_price / STEAM_SELLER_FEE_DIVISOR)}** in Steam balance that can't be cashed out.") if gap is not None else \
            T("$100'lık satıştan Skinport'ta $92 nakit, Steam'de $86.96 Steam bakiyesi kalır; Steam bakiyesi nakde çevrilemez.", "A $100 sale leaves $92 in cash on Skinport or $86.96 in Steam balance, which can't be cashed out.")
        return self.out([lead, sums, T("Skinin adını yazarsan ikisinde eline geçecek tutarı hesaplarım.", "Name the skin and I'll work out what you'd get on each.")], ["spread", "fee"],
                        [T("AK Redline'ı nerede satmalıyım?", "Where should I sell AK Redline?"), T("Skinport güvenilir mi?", "Is Skinport safe?")])

    def begin(self, plan):
        """İlk skin: her gün elde tutulan silahlardan, ucuz ve kolay satılan örnekler."""
        T = self.T
        picks = []
        for guns in (("AK-47",), ("M4A1-S", "M4A4"), ("AWP",)):
            pool = [r for r in _rows() if r.get("weapon") in guns and r["variant"] == "normal" and r.get("price") and 1 <= r["price"] <= 12 and r["volume_30d"] >= 60 and r["signal"]["key"] != "expensive"]
            if pool:
                picks.append(max(pool, key=lambda r: r["importance"]))
        lead = T("**En çok kullandığın silahla başla:** çoğu oyuncu için bu AK-47, M4 ve AWP. $12 altında, kolay satılan örnekler:", "**Start with the gun you use most:** for most players that's the AK-47, M4 and AWP. Easy-to-sell examples under $12:")
        tips = [T("FT aşınma genelde yeterli; aynı skinin FN'i çoğu zaman kat kat pahalı", "FT wear is usually fine; the FN version of the same skin often costs far more"),
                T("Ayda en az 50 kez satılan skin al ki vazgeçersen elinde kalmasın", "Buy skins with at least 50 sales a month so you can resell if you change your mind"),
                T("Aldığın skini 7 gün takas edemezsin; satarken %8 ile %13 arası kesinti var", "You can't trade a new skin for 7 days, and selling costs 8% to 13%")]
        return self.out([lead + "\n" + "\n".join(self.line(r) for r in picks) if picks else lead.split(":**")[0] + ".**", "\n".join(f"- {x}" for x in tips)], ["begin"],
                        [T("20 dolara set kur", "Build a set for $20"), T("Float nedir?", "What is float?"), T("5 dolar altı AK", "AKs under $5")])

    def earn(self, plan):
        T = self.T
        rows = [r for r in _regular() if r.get("change_30d") is not None]
        lead = T("**Çoğu kişi için hayır.** Her alım satımda kesinti ödersin: Skinport'ta başa baş için fiyatın %8,7, Steam'de %15 artması gerekir.", "**For most people, no.** Every round trip costs a fee: the price has to rise 8.7% on Skinport or 15% on Steam just to break even.")
        proof = None
        if len(rows) >= 30:
            share = sum(r["change_30d"] > FLIP_COST for r in rows) / len(rows) * 100
            down = sum(r["change_30d"] < 0 for r in rows) / len(rows) * 100
            proof = T(f"Son 30 günde düzenli satılan {cnt(len(rows))} skinin yalnızca **%{share:.0f}** kadarı bu kesintiyi çıkaracak kadar yükseldi; %{down:.0f} kadarı düştü.", f"Over the last 30 days only **{share:.0f}%** of {cnt(len(rows))} regularly traded skins rose enough to cover that; {down:.0f}% fell.")
        if re.search(r"(ticaret|\bnasil)", plan.rest):
            lead = T("**Ucuza al, 7 günlük takas kilidini bekle, daha pahalıya sat; ama kesinti yüzünden çoğu işlem zararda kapanır.** Başa baş için fiyatın Skinport'ta %8,7, Steam'de %15 artması gerekir.",
                     "**Buy low, wait out the 7-day trade lock and sell higher; but fees turn most of those trades into a loss.** Breaking even takes a rise of 8.7% on Skinport or 15% on Steam.")
        return self.out([lead, proof, T("Skini oynamak için al; kaybetmeyi göze alamayacağın parayı bağlama.", "Buy skins to play with, and don't tie up money you can't afford to lose.")], ["earn"],
                        [T("Hangi skinler ucuz görünüyor?", "Which skins look cheap?"), T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"), T("Fiyatı en az oynayan skinler", "Skins with the calmest prices")])

    def whycategory(self, plan):
        """"Bıçaklar neden pahalı": kasadan çıkma ihtimali ve bunun maliyeti."""
        from . import cases
        T, odds, key = self.T, cases.TIER_ODDS["rare"], cases.KEY_PRICE_USD
        names = {"Knives": ("Bıçaklar", "Knives"), "Gloves": ("Eldivenler", "Gloves")}[plan.category]
        rows = sorted(r["price"] for r in _rows() if r.get("category") == plan.category and r["variant"] == "normal" and r.get("price") and r["volume_30d"] >= 5)
        lead = T(f"**{names[0]} çok nadir çıktığı için pahalı:** bir kasadan gelme ihtimali yaklaşık %0,26, yani ortalama {1 / odds:.0f} kasada bir. Yalnızca anahtarları bile ~${key / odds:,.0f} tutar.",
                 f"**{names[1]} are expensive because they're so rare:** a case gives one about 0.26% of the time, roughly once in {1 / odds:.0f} openings. The keys alone would cost ~${key / odds:,.0f}.")
        body = T(f"Yine de hepsi pahalı değil: düzenli satılanlar {usd(rows[0])} fiyatından başlıyor, medyanı {usd(rows[len(rows) // 2])}.", f"Not all of them are pricey: regularly traded ones start at {usd(rows[0])}, with a median of {usd(rows[len(rows) // 2])}.") if rows else None
        cat = T(names[0].lower().replace("lar", "").replace("ler", ""), names[1].lower())
        return self.out([lead, body], ["why_category"], [T(f"En ucuz {cat} hangisi?", f"What are the cheapest {cat}?"), T(f"100 dolar altı {cat}", f"{names[1]} under $100")])

    def never(self, plan):
        T = self.T
        rows = [r for r in _regular() if r.get("change_30d") is not None]
        down = sum(r["change_30d"] < 0 for r in rows) / len(rows) * 100 if rows else None
        lead = T("**Öyle bir skin yok.**", "**There's no such skin.**") + (T(f" Son 30 günde düzenli satılan skinlerin %{down:.0f} kadarı değer kaybetti.", f" In the last 30 days {down:.0f}% of regularly traded skins lost value.") if down is not None else "")
        calm = sorted([r for r in _regular() if r["liquidity"] == "high" and r.get("volatility") and r["price"] >= 1], key=lambda r: r["volatility"])[:4]
        body = T("Fiyatı en az oynayanlar:", "The calmest prices right now:") + "\n" + "\n".join(self.line(r) + T(f", 30 günde ±%{r['volatility']:.0f}", f", ±{r['volatility']:.0f}% in 30 days") for r in calm) if calm else None
        return self.out([lead, body], ["no_guarantee", "m_calm:0"], [T("İlkinin riski ne?", "How risky is the first one?"), T("Skinden para kazanılır mı?", "Can you make money with skins?")])

    def longterm(self, plan):
        T = self.T
        guns = {w for g in plan.weapons for w in g}
        rows = [r for r in _regular() if r["price"] >= 5 and r["volume_30d"] >= 50 and (r.get("volatility") or 99) <= 20 and _vs(r, "avg_90d") is not None and r["signal"]["key"] != "expensive"
                and (not guns or r.get("weapon") in guns) and (not plan.category or r.get("category") == plan.category)]
        rows.sort(key=lambda r: _vs(r, "avg_90d"))
        seen, top = set(), []
        for r in rows:
            if r["base_name"] not in seen and len(top) < 5:
                seen.add(r["base_name"])
                top.append(r)
        lead = T("**Yıllar sonrasını kimse bilemez;** benim tahminim de 30 günle sınırlı.", "**Nobody can call prices years ahead;** my own forecast stops at 30 days.")
        body = None
        if top:
            lead_in = T("Veriyle bakabileceğim şey şu: kolay satılan, fiyatı sakin ve şu an 90 günlük medyanının altında olanlar. Düşüş sürebilir, bu bir al listesi değil.", "What the data can show is which skins sell easily, move calmly and sit below their 90-day median. The fall may continue, so this isn't a buy list.")
            body = lead_in + "\n" + "\n".join(f"- {r['market_hash_name']}: **{usd(r['price'])}** (" + T(f"90 günlük medyana göre {self.p(_vs(r, 'avg_90d'))}, ayda {cnt(r['volume_30d'])} satış)", f"{self.p(_vs(r, 'avg_90d'))} against its 90-day median, {cnt(r['volume_30d'])} sales/month)") for r in top)
        why = T("Uzun vadede fiyatı en çok arz belirler: kasası artık düşmeyen skinden yeni gelmez. Oyun güncellemesi ise bunu bir günde bozabilir; Ekim 2025'teki trade-up güncellemesi bıçak ve eldivenleri çökertti.",
                "Over the long run supply matters most: once a skin's case stops dropping, no new ones arrive. A game update can undo that overnight; the October 2025 trade-up update crashed knives and gloves.")
        facts = ["longterm"]
        return self.out([lead, body, why, self.disclaimer(facts)], facts, [T("İlkinin tahmini ne?", "What's the forecast for the first one?"), T("Hangi kasa yatırımlık?", "Which case is worth holding?")])

    def wearchoice(self, plan):
        T = self.T
        wear = lambda w: (lambda v: v["variant"] == "normal" and v.get("wear") == w)
        steps = []
        for a, b in (("Factory New", "Minimal Wear"), ("Minimal Wear", "Field-Tested"), ("Field-Tested", "Battle-Scarred")):
            ratio, n = _ratio(wear(a), wear(b), None)
            if ratio and n >= 10:
                steps.append((a, b, (ratio - 1) * 100, n))
        lead = T("**Çoğu skinde fiyatına göre en mantıklısı MW ya da düşük float'lı FT.**", "**For most skins the best value is MW or a low-float FT.**")
        body = T("Aynı skinin iki aşınması arasındaki tipik fark (medyan, Skinport):", "The typical gap between two wears of the same skin (median, Skinport):") + "\n" + \
            "\n".join(T(f"- {WEAR_SHORT[a]}, {WEAR_SHORT[b]} sürümünün x{1 + x / 100:.1f} katı ({cnt(n)} skin)", f"- {WEAR_SHORT[a]} costs {1 + x / 100:.1f}x as much as {WEAR_SHORT[b]} ({cnt(n)} skins)") for a, b, x, n in steps) if steps else None
        tip = T("FT aralığı 0,15 ile 0,38 arası olduğu için 0,15'e yakın bir FT, MW'ye çok benzer. Koyu ya da düz renkli skinlerde aşınma az görünür; açık renklilerde FN'e yaklaşmak fark eder.",
                "FT covers 0.15 to 0.38, so an FT near 0.15 looks a lot like MW. Wear barely shows on dark or plain skins; on light ones a cleaner wear is noticeable.")
        return self.out([lead, body, tip], ["wearchoice"], [T("AK Redline aşınma fiyatları", "AK Redline wear prices"), T("Float nedir?", "What is float?"), T("StatTrak almaya değer mi?", "Is StatTrak worth it?")])

    def stworth(self, plan):
        T = self.T
        ratio, n = _ratio(lambda v: v["variant"] == "normal", lambda v: v["variant"] == "stattrak", "wear")
        lead = T("**Öldürme sayacını istiyorsan değer, yeniden satmak için pek değil.**", "**Worth it if you want the kill counter, less so for resale.**")
        body = T(f"Aynı skin ve aşınmada StatTrak'ın medyan fiyatı normalin **x{1 / ratio:.1f}** katı ({cnt(n)} skin, Skinport).", f"For the same skin and wear, StatTrak's median price is **{1 / ratio:.1f}x** the normal one ({cnt(n)} skins, Skinport).") if ratio and n >= 10 else None
        sold = [(b, s) for base in (market_all._state.get("bases") or {}).values()
                for b, s in [(sum(x["volume_30d"] for x in base["variants"] if x["variant"] == "normal"), sum(x["volume_30d"] for x in base["variants"] if x["variant"] == "stattrak"))] if b >= 30 and s]
        pace = _median([b / s for b, s in sold])
        slow = T(f"Alıcısı da daha az: StatTrak'lı bir skinin normali ayda ortalama {pace:.0f} kat fazla satılıyor. Sayaç, skin el değiştirince sıfırlanır.", f"Buyers are fewer too: the normal version typically sells {pace:.0f} times as often. The counter resets when the skin changes hands.") if pace and len(sold) >= 10 else \
            T("Sayaç, skin el değiştirince sıfırlanır.", "The counter resets when the skin changes hands.")
        return self.out([lead, body, slow], ["stworth"], [T("AK Redline StatTrak farkı ne kadar?", "How much more is StatTrak AK Redline?"), T("Hangi aşınmayı almalıyım?", "Which wear should I buy?")])

    def whentrade(self, plan):
        """"Ne zaman alınır/satılır": takvim, haftanın günleri ve piyasanın bugünkü yeri."""
        T = self.T
        selling = bool(SELL_RE.search(plan.rest)) and not re.search(r"(\bbuy\b|\bal(in|ir|ay|mal))", plan.rest)
        month = _market_change("change_30d")
        lead = T("**Takvimde doğru bir gün yok; önemli olan skinin o anki fiyatı.** " + ("Son 30 ve 90 günlük medyanının üstündeyken satmak" if selling else "Son 30 ve 90 günlük medyanının altındayken almak") + " daha mantıklı.",
                 "**There's no right day on the calendar; what matters is the skin's own price.** " + ("Selling above" if selling else "Buying below") + " its 30- and 90-day median makes more sense.")
        bits = []
        sale = next((e for e in market_events.next_events(datetime.now(timezone.utc).date(), self.lang, limit=12) if e["type"] == "sale"), None)
        if sale:
            on = sale["ongoing"] and sale.get("end")
            day = ai_engine.day_name(sale["end"] if on else sale["date"], self.lang)
            bits.append(T(f"**{sale['title']}** şu an sürüyor, {day} tarihinde bitiyor; indirimlerin fiyata etkisi genelde küçük", f"The **{sale['title']}** is on now and ends on {day}; sales usually move prices only a little") if on else
                        T(f"Sıradaki indirim: **{sale['title']}**, {day}", f"Next sale: **{sale['title']}**, {day}"))
        if month is not None:
            bits.append(T(f"Düzenli satılan skinlerin medyanı 30 günde {self.p(month)}" + (", yani fiyatlar bir ay öncesinden ucuz" if month < -2 else ", yani fiyatlar bir ay öncesinden pahalı" if month > 2 else ""),
                          f"The median regularly traded skin is {self.p(month)} over 30 days" + (", so prices are lower than a month ago" if month < -2 else ", so prices are higher than a month ago" if month > 2 else "")))
        bits.append(T("Haftanın gününü beklemek işe yaramaz; günler arasındaki fark satış kesintisinden küçük", "Waiting for a weekday doesn't help; the gap between days is smaller than the selling fee"))
        return self.out([lead, "\n".join(f"- {b}" for b in bits), T("Skinin adını yaz, medyanına göre nerede olduğunu söyleyeyim.", "Name a skin and I'll tell you where it stands against its median.")], ["when_trade"],
                        [T("AK Redline alınır mı?", "Should I buy AK Redline?"), T("Hangi skinler ucuz görünüyor?", "Which skins look cheap?")])

    def whatmoves(self, plan):
        T = self.T
        week, month = _market_change("change_7d"), _market_change("change_30d")
        bits = [T("**Arz:** kasası düşmeye devam eden skin bollaşır, düşmeyen azalır", "**Supply:** skins whose case still drops keep multiplying; the rest get scarcer"),
                T("**Güncellemeler:** en sert hareketler buradan gelir; Ekim 2025'teki trade-up değişikliği bıçak ve eldivenleri çökertti", "**Updates:** these cause the sharpest moves; the October 2025 trade-up change crashed knives and gloves"),
                T("**Takvim:** Steam indiriminde satıcı artar, Major döneminde ilgi artar", "**Calendar:** Steam sales bring sellers, Majors bring attention"),
                T("**Satış sayısı:** ayda birkaç kez satılan skinde tek satış bile fiyatı değiştirir", "**Volume:** when a skin sells a few times a month, a single sale moves the price")]
        now = T(f"Şu an düzenli satılan skinlerin medyan değişimi 7 günde {self.p(week)}, 30 günde {self.p(month)}.", f"Right now the median regularly traded skin is {self.p(week)} over 7 days and {self.p(month)} over 30.") if week is not None and month is not None else None
        return self.out([T("Skin fiyatını dört şey oynatır:", "Four things move skin prices:") + "\n" + "\n".join(f"- {b}" for b in bits), now], ["whatmoves"], [T("Bugün piyasa nasıl?", "How's the market today?"), T("Kış indirimi fiyatları etkiler mi?", "Does the winter sale affect prices?")])

    def newcase(self, plan):
        T = self.T
        today = datetime.now(timezone.utc).date().isoformat()
        past = [e for e in market_events.EVENTS if e["type"] == "case" and e["date"] <= today][-3:]
        soon = [e for e in market_events.EVENTS if e["type"] == "case" and e["date"] > today]
        lead = T(f"Takvimdeki sıradaki kasa: **{soon[0]['tr']}** ({ai_engine.month_name(soon[0]['date'], 'tr')}).", f"Next case on the calendar: **{soon[0]['en']}** ({ai_engine.month_name(soon[0]['date'], 'en')}).") if soon else \
            T("**Açıklanmış bir tarih yok;** Valve yeni kasaları önceden duyurmaz.", "**There's no announced date;** Valve doesn't pre-announce new cases.")
        body = T("Kayıtlarımdaki son çıkanlar: ", "The latest ones on record: ") + ", ".join(f"{e['en']} ({ai_engine.month_name(e['date'], self.lang)})" for e in reversed(past)) + "."
        return self.out([lead, body, T("Yeni kasanın skinleri ilk günlerde pahalı olur, arz arttıkça ucuzlar; ilk hafta almak genelde en pahalı seçenektir.", "Skins from a new case start expensive and get cheaper as supply builds, so buying in the first week is usually the costliest choice.")], ["newcase"],
                        [T("Yeni kasa eski skinleri etkiler mi?", "Does a new case affect older skins?"), T("En çok yükselen kasalar?", "Top gaining cases?")])

    def patch(self, plan):
        T = self.T
        today = datetime.now(timezone.utc).date().isoformat()
        last = [e for e in market_events.EVENTS if e["type"] in ("update", "market", "case") and e["date"] <= today][-1]
        week = _market_change("change_7d")
        lead = T("**Yama notlarını takip etmiyorum;** en doğru kaynak counter-strike.net'teki güncelleme sayfası.", "**I don't follow patch notes;** the updates page on counter-strike.net is the right source.")
        body = T(f"Piyasa takvimimdeki son büyük değişiklik: {last['tr']} ({ai_engine.month_name(last['date'], 'tr')}).", f"The last big change on my market calendar: {last['en']} ({ai_engine.month_name(last['date'], 'en')}).") + \
            (T(f" Bu hafta düzenli satılan skinlerin medyan değişimi {self.p(week)}.", f" This week the median regularly traded skin moved {self.p(week)}.") if week is not None else "")
        return self.out([lead, body], ["patch"], [T("Bugün piyasa nasıl?", "How's the market today?"), T("En çok yükselen 5 skin", "Top 5 gainers this week")])

    def caseinvest(self, plan):
        """Tutmak için kasa: eski, çok satılan ve 90 günlük medyanına göre pahalı olmayanlar."""
        T = self.T
        rows, _by = ai_plus._containers()
        pool = [r for r in rows if r.get("kind") == "case" and r.get("price") and (r.get("volume_30d") or 0) >= 200 and (r.get("age_years") or 0) >= 4 and _vs(r, "avg_90d") is not None and _vs(r, "avg_90d") <= 10]
        if len(pool) < 3:
            return None
        pool.sort(key=lambda r: (r.get("volatility") or 50) / 10 + _vs(r, "avg_90d") / 5 - min(r["age_years"], 10) / 2)
        lead = T("**Tutmak için eski ve çok satılan kasalar daha mantıklı:** yenileri hâlâ bol bulunuyor. Bu ölçüte uyup 90 günlük medyanına göre pahalı olmayanlar:",
                 "**For holding, older and heavily traded cases make more sense:** newer ones are still plentiful. These fit and aren't expensive against their 90-day median:")
        body = "\n".join(f"- {r['market_hash_name']}: **{usd(r['price'])}** (" + T(f"{int(r['age_years'])} yıllık, 90 günlük medyana göre {self.p(_vs(r, 'avg_90d'))}, ayda {cnt(r['volume_30d'])} satış)", f"{int(r['age_years'])} years old, {self.p(_vs(r, 'avg_90d'))} against its 90-day median, {cnt(r['volume_30d'])} sales/month)") for r in pool[: plan.count or 5])
        from . import cases
        summ = cases.summary([r for r in rows if r.get("kind") == "case" and r.get("price")])
        now = T(f"Kasalar şu an oynak: 7 günde {self.p(summ['index_7d'])}, 30 günde {self.p(summ['index_30d'])}. Ucuz kasada kesinti kârı kolayca yer; tek kasa yerine birkaçına bölmek riski azaltır.",
                f"Cases are volatile right now: {self.p(summ['index_7d'])} in 7 days, {self.p(summ['index_30d'])} in 30. Fees eat profits on cheap cases easily, and spreading over a few lowers the risk.") if summ.get("index_7d") is not None and summ.get("index_30d") is not None else None
        facts = ["cases_hold"]
        return self.out([lead + "\n" + body, now, self.disclaimer(facts)], facts, [T("Kasa açmak mantıklı mı?", "Is opening cases worth it?"), T("En çok yükselen kasalar?", "Top gaining cases?")])

    def askcolour(self, plan):
        T, knife = self.T, plan.category == "Knives"
        other = T("Eldivenin", "Are your gloves") if knife else T("Bıçağın", "Is your knife")
        names = [("kırmızı", "red"), ("mavi", "blue"), ("siyah", "black")]
        return self.out([T(f"{other} hangi renk? Rengi yazarsan ona uyan {'bıçakları' if knife else 'eldivenleri'} fiyatıyla listelerim. Emin değilsen siyah her setle uyar.",
                           f"{other} which colour? Tell me and I'll list matching {'knives' if knife else 'gloves'} with prices. If you're unsure, black goes with everything.")], ["askcolour"],
                        [T(f"{tr.capitalize()} {'bıçak' if knife else 'eldiven'} öner", f"Suggest {en} {'knives' if knife else 'gloves'}") for tr, en in names])

    def combo(self, plan):
        """"200 dolara bıçak ve eldiven": ikisinin toplamı bütçeyi aşmayan çiftler."""
        T, budget = self.T, plan.money.high
        side = lambda cat: sorted([r for r in _rows() if r.get("category") == cat and r["variant"] == "normal" and r.get("price") and r["volume_30d"] >= 10 and (not plan.colour or ai_renk.matches(r["base_name"], plan.colour))], key=lambda r: r["price"])
        knives, gloves = side("Knives"), side("Gloves")
        low = knives[0]["price"] + gloves[0]["price"] if knives and gloves else None
        if low is None or low > budget:
            return self.out([T(f"{usd(budget)} bir bıçak ve bir eldivene birlikte **yetmiyor**", f"{usd(budget)} **isn't enough** for a knife and gloves together") + (T(f"; düzenli satılanlarda en ucuz çift {usd(low)}.", f"; the cheapest regularly traded pair is {usd(low)}.") if low else "."),
                             T("Yalnızca birini alırsan seçenek çıkar.", "Buying just one of them would work.")], ["combo_low"], [T(f"{budget:.0f} dolara bıçak", f"Knives under ${budget:.0f}"), T(f"{budget:.0f} dolara eldiven", f"Gloves under ${budget:.0f}")])
        pairs, used = [], set()
        for share, name in ((0.5, T("Dengeli", "Balanced")), (0.65, T("Bıçak ağırlıklı", "More on the knife")), (0.35, T("Eldiven ağırlıklı", "More on the gloves"))):
            for k in sorted((r for r in knives if r["price"] <= min(budget * share, budget - gloves[0]["price"]) and r["base_name"] not in used), key=lambda r: -(r["importance"] + 3 * r["price"] / budget))[:1]:
                fit = [r for r in gloves if r["price"] <= budget - k["price"] and r["base_name"] not in used]
                if fit:
                    g = max(fit, key=lambda r: r["importance"] + 3 * r["price"] / budget)
                    used |= {k["base_name"], g["base_name"]}
                    pairs.append((name, k, g))
        if not pairs:
            pairs = [(T("En ucuz çift", "Cheapest pair"), knives[0], gloves[0])]
        lines = "\n".join(f"- **{n}, {usd(k['price'] + g['price'])}:** {k['market_hash_name']} ({usd(k['price'])}) + {g['market_hash_name']} ({usd(g['price'])})" for n, k, g in pairs)
        return self.out([T(f"Evet, {usd(budget)} ikisine yetiyor. Toplamı bütçeyi aşmayan çiftler:", f"Yes, {usd(budget)} covers both. Pairs that stay within the total:") + "\n" + lines, T("Hepsi ayda en az 10 kez satılıyor.", "All of them sell at least 10 times a month.")], ["combo"],
                        [T(f"{budget:.0f} dolara set kur", f"Build a set for ${budget:.0f}"), T("Siyah bıçak öner", "Suggest black knives")])

    def either(self, plan):
        """"100 dolara awp mi bıçak mı": aynı bütçeyle iki taraftan en iyi seçenekler."""
        T, budget, guns = self.T, plan.money.high, plan.weapons[0]
        kinds = {"Knives": ("Bıçak", "Knives"), "Gloves": ("Eldiven", "Gloves")}[plan.category]
        blocks = []
        for name, keep in ((" / ".join(guns), lambda r: r.get("weapon") in guns), (T(*kinds), lambda r: r.get("category") == plan.category)):
            pool = sorted((r for r in _rows() if keep(r) and r["variant"] == "normal" and r.get("price") and 0.4 * budget <= r["price"] <= budget and r["volume_30d"] >= 10), key=lambda r: -r["importance"])
            top = list({r["base_name"]: r for r in reversed(pool)}.values())[::-1][:3]
            blocks.append((name, top, _median([r["volume_30d"] for r in top])))
        if not any(top for _n, top, _v in blocks):
            return None
        a, b = blocks
        if a[1] and b[1]:
            fast, slow = (a, b) if a[2] >= b[2] else (b, a)
            lead = T(f"{usd(budget)} ikisine de yetiyor. Sonradan satması kolay olan **{fast[0]}** (listedekiler ayda ~{cnt(fast[2])} satış, diğeri ~{cnt(slow[2])}); gerisi zevk işi.",
                     f"{usd(budget)} covers either. **{fast[0]}** is easier to resell (~{cnt(fast[2])} sales a month against ~{cnt(slow[2])}); the rest is taste.")
        else:
            have, gone = (a, b) if a[1] else (b, a)
            lead = T(f"{usd(budget)} ile düzenli satılan {gone[0]} seçeneği yok; **{have[0]}** tarafına bak.", f"{usd(budget)} doesn't get a regularly traded option in {gone[0]}; look at **{have[0]}**.")
        return self.out([lead, *(f"**{n}**\n" + "\n".join(self.line(r) for r in top) for n, top, _v in blocks if top)], ["either"], [T("İlkinin riski ne?", "How risky is the first one?"), T(f"{budget:.0f} dolara set kur", f"Build a set for ${budget:.0f}")])

    # ---------- piyasa ----------

    def market(self, plan):
        """Skin adı geçmeyen piyasa sorusu: günün gözdesi ya da genel durum. None: eski motor cevaplar."""
        from . import ai_cevap
        if ai_cevap.TREND_RE.search(plan.rest):
            return self.trending(plan)
        if ai_cevap.MARKET_RE.search(plan.rest) or ai_plus.is_summary_request(plan.text) or plan.period and len(plan.rest.split()) <= 5:
            return self.pulse(plan)
        return None

    def pick_hint(self, rows):
        """Listeye tek cümlelik yorum: en kolay satılan ve tahmini en iyi olan."""
        T = self.T
        sold = max(rows, key=lambda r: r["volume_30d"])
        ahead = [r for r in rows if _fc(r) is not None and r["volume_30d"] >= 15]
        best = max(ahead, key=_fc) if ahead else None
        name = lambda r: r["base_name"].replace("★ ", "")
        text = T(f"Vazgeçersen en kolay satılacak olan {name(sold)} (ayda {cnt(sold['volume_30d'])} satış)", f"{name(sold)} is the easiest to resell ({cnt(sold['volume_30d'])} sales a month)")
        if best and _fc(best) >= 1:
            text += T(f"; 30 günlük tahmini en iyi olan {'da o' if best is sold else name(best)} ({self.p(_fc(best))})", f"; {'it also' if best is sold else name(best)} has the best 30-day forecast ({self.p(_fc(best))})")
        return text + "."

    def pulse(self, plan):
        """"Piyasa nasıl", "bugün ne oldu": yön, hız, öne çıkanlar, takvim."""
        from . import assistant
        T, rows = self.T, _rows()
        day = plan.period == "24h"
        d = assistant.daily_market(rows)
        week = [r["change_7d"] for r in rows if r["volume_7d"] >= 5 and r.get("change_7d") is not None and r.get("price")]
        month = [r["change_30d"] for r in rows if r["volume_7d"] >= 5 and r.get("change_30d") is not None and r.get("price")]
        if not week and not d["active_skins"]:
            return None
        word = lambda x: T("yatay", "flat") if abs(x) < 1 else T("yükselişte", "up") if x > 0 else T("düşüşte", "down")
        lines = []
        w = _median(week)
        if d["active_skins"] and d["median_change_24h"] is not None:
            m = d["median_change_24h"]
            today = T(f"Son 24 saatte piyasa **{word(m)}**: fiyatı ölçülebilen {cnt(d['active_skins'])} skinin {cnt(d['up'])} tanesi arttı, {cnt(d['down'])} tanesi düştü, medyan {self.p(m)}.",
                      f"Last 24 hours: the market is **{word(m)}**. Of {cnt(d['active_skins'])} skins with enough sales, {cnt(d['up'])} rose and {cnt(d['down'])} fell; the median is {self.p(m)}.")
            lines.append(today)
        if w is not None:
            share = sum(x > 0 for x in week) / len(week) * 100
            lines.insert(0 if not day else len(lines), T(f"Bu hafta piyasa **{word(w)}**: medyan {self.p(w)}, düzenli satılan {cnt(len(week))} skinin %{share:.0f} kadarı artıda. 30 günde medyan {self.p(_median(month))}.",
                                                         f"This week the market is **{word(w)}**: median {self.p(w)}, with {share:.0f}% of {cnt(len(week))} regularly traded skins up. Over 30 days the median is {self.p(_median(month))}."))
        bits = []
        if d["sales_24h"] and d.get("sales_per_day_7d"):
            gap = (d["sales_24h"] / d["sales_per_day_7d"] - 1) * 100
            bits.append(T(f"Satış: 24 saatte {cnt(d['sales_24h'])} adet, haftanın günlük ortalamasının {self.p(abs(gap), False)} {'üstünde' if gap > 0 else 'altında'}", f"Sales: {cnt(d['sales_24h'])} in 24 hours, {self.p(abs(gap), False)} {'above' if gap > 0 else 'below'} the week's daily average"))
        for key, tr, en in (("gainers", "Günün en çok artanı", "Today's top gainer"), ("losers", "Günün en çok düşeni", "Today's biggest drop")):
            if d[key]:
                x = d[key][0]
                bits.append(T(f"{tr}: {x['market_hash_name']}, {usd(x['price'])} ({self.p(x['change_24h'])})", f"{en}: {x['market_hash_name']}, {usd(x['price'])} ({self.p(x['change_24h'])})"))
        event = _ongoing()
        if event:
            bits.append(T(f"Takvim: {event['tr']} {ai_engine.day_name(event['end'], 'tr')} tarihine kadar sürüyor", f"Calendar: the {event['en']} runs until {ai_engine.day_name(event['end'], 'en')}"))
        return self.out([*lines, "\n".join(f"- {b}" for b in bits), self.stale()], ["m_daily_head", "m_breadth"], [T("En çok yükselen 5 skin", "Top 5 gainers this week"), T("Hangi skinler ucuz görünüyor?", "Which skins look cheap?"), T("Günün revaçta skini ne?", "What's trending today?")])

    def trending(self, plan):
        T = self.T
        pool = sorted([r for r in _rows() if r["volume_24h"] >= 2 and (r.get("price") or 0) >= 0.5], key=lambda r: (-r["volume_24h"], -r["importance"]))
        if not pool:
            return None
        first = pool[0]
        lead = T(f"Bugün en revaçta skin **{first['market_hash_name']}**: son 24 saatte {cnt(first['volume_24h'])} satış, fiyatı **{usd(first['price'])}**.", f"The most traded skin today is **{first['market_hash_name']}**: {cnt(first['volume_24h'])} sales in 24 hours at **{usd(first['price'])}**.")
        body = "\n".join(f"- {r['market_hash_name']}: **{usd(r['price'])}** (" + T(f"24 saatte {cnt(r['volume_24h'])} satış", f"{cnt(r['volume_24h'])} sales in 24h") + (f", {self.p(r['change_24h'])}" if r.get("change_24h") is not None else "") + ")" for r in pool[1:5])
        hot = max((r for r in _regular() if r["volume_7d"] >= 15), key=lambda r: r["volume_7d"] / 7 / (r["volume_30d"] / 30), default=None)
        speed = hot["volume_7d"] / 7 / (hot["volume_30d"] / 30) if hot else 0
        extra = T(f"İlgisi en hızlı artan: {hot['market_hash_name']}; bu hafta aylık hızının x{speed:.1f} katı satılıyor.", f"Fastest-growing interest: {hot['market_hash_name']}, selling at {speed:.1f}x its monthly pace this week.") if speed >= 1.5 else None
        return self.out([lead, T("Ardından gelenler:", "Next in line:") + "\n" + body if body else None, extra], ["m_trend_top:0"], [T("İlkinin riski ne?", "How risky is the first one?"), T("En çok yükselen 5 skin", "Top 5 gainers this week")])

    def howareyou(self):
        T, week = self.T, _market_change("change_7d")
        mood = T("yatay", "flat") if week is None or abs(week) < 1 else T("yükseliyor", "rising") if week > 0 else T("düşüyor", "falling")
        return T(f"İyiyim, sağ ol. Piyasa bu hafta {mood}" + (f" (medyan {self.p(week)})" if week is not None else "") + ". Hangi skine bakalım?", f"Doing well, thanks. The market is {mood} this week" + (f" (median {self.p(week)})" if week is not None else "") + ". Which skin shall we look at?")
