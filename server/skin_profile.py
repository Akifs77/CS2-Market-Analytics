"""Bir skin hakkında asistanın kullandığı "profil" verisi (tüm skinler).

Kaynaklar:
  - skin_catalog  : nadirlik, koleksiyon, kasa, float aralığı, StatTrak/Souvenir
  - market_items  : Skinport satış özeti (market_all.analyze_row ile analizli)
  - wear_daily / market_snap_daily : günlük fiyat serisi (varsa)

Ayrıca mesajın içinde adı geçen skini bulur (find_skin_in_text), böylece
asistan piyasa sayfasında da "AWP Asiimov ne olur?" gibi sorulara o skin
hakkında cevap verebilir.
"""

import math
import re

from . import market_all, nlu
from .config import WEAR_ORDER, WEAR_SHORT

# CS2'de aşınma sınıflarının float aralıkları
FLOAT_RANGES = {
    "Factory New": (0.00, 0.07),
    "Minimal Wear": (0.07, 0.15),
    "Field-Tested": (0.15, 0.38),
    "Well-Worn": (0.38, 0.45),
    "Battle-Scarred": (0.45, 1.00),
}

VARIANT_PREFIX = {"normal": "", "stattrak": "StatTrak™ ", "souvenir": "Souvenir "}


def _state():
    market_all._load_index()
    return market_all._state


def has_market_data() -> bool:
    try:
        return bool(_state().get("rows"))
    except Exception:
        return False


def display_name(base: str, wear: str | None, variant: str) -> str:
    return market_all.build_market_name(base, wear, variant)


def _slim(row: dict) -> dict:
    return {
        "market_hash_name": row["market_hash_name"],
        "wear": row.get("wear"),
        "variant": row.get("variant"),
        "price": row.get("price"),
        "change_7d": row.get("change_7d"),
        "change_30d": row.get("change_30d"),
        "volume_30d": row.get("volume_30d"),
        "listings": row.get("listings"),
        "liquidity": row.get("liquidity"),
    }


def _float_info(info: dict):
    lo, hi = info.get("min_float"), info.get("max_float")
    if lo is None or hi is None:
        return None
    wears = []
    for wear in WEAR_ORDER:
        a, b = FLOAT_RANGES[wear]
        start, end = max(a, lo), min(b, hi)
        if end > start:
            share = (end - start) / (hi - lo) if hi > lo else 0
            wears.append({"wear": wear, "from": round(start, 2), "to": round(end, 2),
                          "share_percent": round(share * 100)})
    missing = [w for w in WEAR_ORDER if w not in {x["wear"] for x in wears}]
    return {"min": lo, "max": hi, "wears": wears, "missing_wears": missing}


_groups_cache = {"key": None, "weapon": {}, "rarity": {}, "peer": {}, "coll": {}}


def _groups(st):
    """Sıralama / benzer skin / koleksiyon havuzları: veri yüklendiğinde bir kez
    gruplanır. Önceden her profil çağrısında 16 bin satır 3 kez taranıyordu."""
    global _groups_cache
    key = (id(st.get("rows")), st.get("loaded_at"))
    groups = _groups_cache
    if groups["key"] == key:
        return groups
    weapon, rarity, peer, coll = {}, {}, {}, {}
    for r in st.get("rows") or []:
        if not r.get("price"):
            continue
        weapon.setdefault((r.get("weapon"), r["variant"], r.get("wear")), []).append(r["price"])
        rarity.setdefault((r.get("rarity"), r.get("category"), r["variant"], r.get("wear")), []).append(r["price"])
        peer.setdefault((r.get("category"), r.get("rarity"), r["variant"]), []).append(r)
    catalog = st.get("catalog") or {}
    for name, cinfo in catalog.items():
        if cinfo.get("collection"):
            coll.setdefault(cinfo["collection"], []).append(name)
    # Yeni sözlük: o an eskisini okuyan istek yarım kalmasın.
    groups = _groups_cache = {"key": key, "weapon": weapon, "rarity": rarity, "peer": peer, "coll": coll}
    return groups


def _forget_groups() -> None:
    """Fiyat tablosu yenilendi: gruplar eski satırları tutmasın."""
    global _groups_cache
    _groups_cache = {"key": None, "weapon": {}, "rarity": {}, "peer": {}, "coll": {}}


market_all.on_new_index.append(_forget_groups)


def _percentile(values, value):
    if not values or value is None:
        return None
    below = sum(1 for v in values if v < value)
    return round(below / len(values) * 100)


def profile(market_hash_name: str, steam_price: float | None = None) -> dict | None:
    """Skin profili: katalog bilgisi, Skinport analizi, aşınma/varyant fiyatları,
    benzer skinler ve sıralamalar. Veri yoksa None."""
    try:
        st = _state()
    except Exception:
        return None
    base, wear, variant = market_all.parse_market_name(market_hash_name)
    catalog = st.get("catalog") or {}
    info = catalog.get(base) or {}
    row = (st.get("by_name") or {}).get(market_hash_name)
    base_entry = (st.get("bases") or {}).get(base) or {}
    variants = base_entry.get("variants") or []
    if row is None and not info and not variants:
        return None

    same_variant = sorted(
        [v for v in variants if v["variant"] == variant and v.get("wear")],
        key=lambda v: WEAR_ORDER.index(v["wear"]) if v["wear"] in WEAR_ORDER else 9,
    )
    wear_rows = [_slim(v) for v in same_variant]

    by_variant = {}
    for v in variants:
        if v.get("wear") == wear or (not wear and not v.get("wear")):
            by_variant[v["variant"]] = _slim(v)

    market = None
    # Doppler satırı fazların ortalamasıdır; asistan tek fiyat yerine faz tablosunu versin.
    if row and not row.get("phases"):
        market = {k: row.get(k) for k in (
            "price", "change_24h", "change_7d", "change_30d", "volume_24h", "volume_7d",
            "volume_30d", "volume_90d", "liquidity", "volatility", "forecast", "signal",
            "trend", "listings", "listings_at", "min_price", "suggested_price", "range_30d", "avg_30d", "avg_90d")}
        vol30 = row.get("volume_30d") or 0
        if vol30 and row.get("listings"):
            market["supply_days"] = round(row["listings"] / (vol30 / 30), 1)
        lo, hi = (row.get("range_30d") or [None, None])
        med = row.get("avg_30d")
        if hi and row.get("price") and hi > 2.2 * row["price"] and vol30 >= 5:
            market["outlier_high_30d"] = hi
        if lo and row.get("price") and lo < 0.55 * row["price"] and vol30 >= 5:
            market["outlier_low_30d"] = lo
        if row.get("price") and med:
            market["vs_avg30_percent"] = round((row["price"] / med - 1) * 100, 1)
        if steam_price and row.get("price"):
            market["steam_price"] = round(steam_price, 2)
            market["steam_vs_skinport_percent"] = round((steam_price / row["price"] - 1) * 100, 1)

    rows = st.get("rows") or []
    price = (row or {}).get("price")

    # Sıralamalar: aynı silah ve aynı nadirlik+kategori (normal varyant, aynı aşınma)
    ranks = {}
    if price and info:
        groups = _groups(st)
        pool_weapon = groups["weapon"].get((info.get("weapon"), variant, wear)) or []
        if len(pool_weapon) >= 5:
            ranks["weapon"] = {"weapon": info.get("weapon"), "wear": wear, "count": len(pool_weapon),
                               "percentile": _percentile(pool_weapon, price),
                               "position": sum(1 for p in pool_weapon if p > price) + 1}
        pool_rarity = groups["rarity"].get((info.get("rarity"), info.get("category"), variant, wear)) or []
        if len(pool_rarity) >= 5:
            ranks["rarity"] = {"rarity": info.get("rarity"), "category": info.get("category"),
                               "count": len(pool_rarity), "percentile": _percentile(pool_rarity, price),
                               "position": sum(1 for p in pool_rarity if p > price) + 1}

    # Benzer fiyatlı alternatifler: aynı kategori + nadirlik, aynı aşınma, likit
    peers = []
    if price and info:
        pool_peer = _groups(st)["peer"].get((info.get("category"), info.get("rarity"), variant)) or []
        cands = [r for r in pool_peer if r["base_name"] != base and r.get("price")
                 and (r.get("wear") == wear or not wear)
                 and 0.65 * price <= r["price"] <= 1.5 * price and r.get("volume_30d", 0) >= 10]
        cands.sort(key=lambda r: (abs(math.log(r["price"] / price)), -r["volume_30d"]))
        peers = [{**_slim(r), "signal": r["signal"]["key"], "trend": r.get("trend")} for r in cands[:4]]

    # Koleksiyon kardeşleri (aynı koleksiyondaki en değerli skinler)
    collection_top = []
    coll = info.get("collection")
    if coll:
        best = {}
        for name in _groups(st)["coll"].get(coll) or []:
            if name == base:
                continue
            entry = (st.get("bases") or {}).get(name) or {}
            prices = [v["price"] for v in entry.get("variants", []) if v["variant"] == "normal" and v.get("price")]
            if prices:
                best[name] = min(prices)
        collection_top = [{"base_name": n, "from_price": round(p, 2)}
                          for n, p in sorted(best.items(), key=lambda kv: -kv[1])[:3]]

    return {
        "market_hash_name": market_hash_name,
        "base_name": base,
        "wear": wear,
        "variant": variant,
        "weapon": info.get("weapon"),
        "category": info.get("category"),
        "rarity": info.get("rarity"),
        "collection": info.get("collection"),
        "crate": info.get("crate"),
        "has_stattrak": bool(info.get("stattrak")),
        "has_souvenir": bool(info.get("souvenir")),
        "float": _float_info(info),
        "skinport": market,
        "phases": (row or {}).get("phases"),
        "wears": wear_rows,
        "variants_same_wear": by_variant,
        "ranks": ranks,
        "peers": peers,
        "collection_top": collection_top,
        "source": "Skinport (USD, son 24s/7g/30g/90g satış özeti)",
    }


# --------------------------------------------------
# MESAJDA ADI GEÇEN SKİNİ BULMA
# --------------------------------------------------

STOPWORDS = set("""
dun dün dunku dünkü dunden dünden bugun bugün bugunku bugünkü bugunun bugünün gunluk günlük today yesterday daily
sabah aksam akşam gece saat saatte saatlik detayli detaylı kapsamli kapsamlı ayrintili ayrıntılı derin incele
oldu olmus olmuş yapti yaptı neler hepsi her sey şey detailed comprehensive
bu su o bunun sunun onun buna ona bunu onu bi bir iki uc ve veya ile ama fakat ki de da mi mu mı mü
ne neden niye nasil nasıl hangi hangisi hangisini kac kaç kadar icin için gibi daha en cok çok az
mi midir misin musun peki simdi şimdi sence bence acaba lutfen lütfen hakkinda hakkında
skin skini skinin skinler skinleri silah silahi fiyat fiyati fiyatı fiyatlar ucret para dolar
usd tl lira market piyasa steam skinport al alayim alayım alsam almali almalı alinir alınır sat satayim
satsam satmali tut tutayim tahmin tahmini analiz analizi yorum yorumla anlat acikla açıkla soyle
söyle ozet ozetle özet özetle durum durumu nedir ne olur olacak olur artar duser düşer yukselir
yükselir dusus düşüş yukselis yükseliş risk riski riskli riskler riskleri ucuz pahali pahalı mantikli
mantıklı yatirim yatırım iyi kotu kötü guzel güzel var yok mu mi gore göre karsilastir karşılaştır
kiyasla kıyasla fark farki farkı ile arasinda arasında hangisi benim bana beni sana ben sen
kasa kasasi kasası koleksiyon koleksiyonu nadirlik float wear asinma aşınma sinyal sinyali hacim
likidite gecmis geçmiş gelecek ay hafta gun gün yil yıl son ilk yeni eski zaman zamani ne zaman
aldim aldım sattim sattım kar kâr zarar kazanir kazanır kazanc kazanç kaybeder kac para kaça
the a an is are was be it its this that these those what which who how why when where whats
of for to in on at by with about from into than then and or but not no yes do does did can could
should would will shall may might must price prices worth value buy sell hold skin skins weapon
market forecast predict prediction analysis analyze explain tell me my i you your we our us
cheap expensive risk risky good bad better best vs versus compare comparison between
go up down rise fall drop next week month year today now ever history case collection rarity
float wear condition signal volume liquidity bought sold paid profit loss much many
summary summarize overview market's
olan olanlar olani gunun bugun bugunku günün bugün revacta revaçta revasta revaşta revac revaç trend trendi
trendler populer popüler moda gozde gözde hype hot oner öner onerir önerir oneri öneri onerin önerin tavsiye
tavsiyen alabilirim alayim alayım almaliyim almalıyım alsam alirim alırım alinacak alınacak almak alacak
yatirimlik yatırımlık uzun vade vadeli vadede getiri kazandirir kazandırır deger değer degerli değerli
uygun ekonomik pahalisi pahalısı ucuzu ucuzlar ucuzlari ucuzları en iyisi iyileri hangileri neler sey şey
lazim lazım istiyorum isterim bul bulur goster göster listele cikar çıkar oneririn kanka abi hocam
trending popular recommend suggest suggestion pick picks cheapest priciest invest investment term long
day daily hottest demand get could
ver verir versene verin site sitede siteye sitenin para param paran dusuk düşük forecasts accurate
ruby safir sapphire pearl faz fazi fazı phase p1 p2 p3 p4
kis kış yaz indirim indirimi indirimde indirimleri sale major majoru majör turnuva etkiler etkiler etkisi etkiledi
hafta sonu haftasonu pazartesi sali salı carsamba çarşamba persembe perşembe cuma cumartesi pazar weekend
""".split())


def _token_universe():
    st = _state()
    cache = st.get("_ai_tokens")
    if cache is not None and cache[0] == st.get("loaded_at"):
        return cache[1]
    tokens = set()
    for base in (st.get("bases") or {}).values():
        tokens.update(base["tokens"])
    st["_ai_tokens"] = (st.get("loaded_at"), tokens)
    return tokens


def _word_known(word: str, tokens: set) -> bool:
    if word in tokens:
        return True
    if len(word) < 3:
        return False
    # Önek eşleşmesi (ör. "asii" -> asiimov). Kelime içinde geçme yalnızca uzun kelimelerde:
    # "olan" -> "coolant", "oner" -> "executioner" gibi yanlış eşleşmeleri önler.
    return any(t.startswith(word) for t in tokens) or (len(word) >= 6 and any(word in t for t in tokens))


def _weapon_tokens():
    st = _state()
    cache = st.get("_ai_weapons")
    if cache is not None and cache[0] == st.get("loaded_at"):
        return cache[1]
    weapons = set()
    for base in (st.get("bases") or {}).values():
        name = base["base_name"]
        if "|" in name:
            weapons.update(market_all.normalize(name.split("|", 1)[0]).split())
    weapons.update(k for k in market_all.ALIASES if len(k) >= 2)
    st["_ai_weapons"] = (st.get("loaded_at"), weapons)
    return weapons


def _fixed_word(word: str, weapon_hint: bool):
    """Bilinmeyen kelimeyi düzeltir (önbellekli). Bulamazsa []."""
    st = _state()
    cache = st.get("_ai_fix")
    if cache is None or cache[0] != st.get("loaded_at"):
        cache = st["_ai_fix"] = (st.get("loaded_at"), {})
    key = (word, weapon_hint)
    if key not in cache[1]:
        if len(cache[1]) > 5000:
            cache[1].clear()
        fixed = nlu.fix_skin_word(word, _token_universe(), None, weapon_hint)
        cache[1][key] = [w for w in fixed if w not in STOPWORDS and w not in nlu.COMMON]
    return cache[1][key]


def _skin_part_tokens(base_name: str):
    part = base_name.split("|", 1)[1] if "|" in base_name else ""
    return market_all.normalize(part).split()


def _parsed_skin(text, default_wear):
    """Asistanın soru okuyucusu (ai_anla) skini kesin bulduysa onu kullan: yazım ve okunuş hatalarını daha iyi çözer."""
    from . import ai_anla
    sub = ai_anla.parse_segment(ai_anla.prep_numbers(ai_anla.clean(text))).subject
    if sub is None or sub.score < 8:
        return None
    variants = ((_state().get("bases") or {}).get(sub.base) or {}).get("variants") or []
    variant, wear = sub.variant or "normal", sub.wear or default_wear
    pool = [v for v in variants if v["variant"] == variant]
    if not pool:
        return None
    exact = next((v for v in pool if v.get("wear") == wear), None) if wear else None
    row = exact or max(pool, key=lambda v: (v["volume_30d"], v["price"] or 0))
    return {"base_name": sub.base, "market_hash_name": row["market_hash_name"], "wear": row.get("wear"), "variant": row["variant"],
            "weapon_only": False, "tracked_id": row.get("tracked_id"), "explicit_wear": bool(sub.wear)}


def find_skin_in_text(text: str, default_wear: str | None = None):
    """Mesajda bir skin adı geçiyorsa onu döndürür.

    Dönüş: {"base_name", "market_hash_name", "wear", "variant", "weapon_only"} ya da None.
    weapon_only=True ise yalnızca silah/kategori adı geçmiştir (ör. "AWP'ler").
    """
    if not text or not has_market_data():
        return None
    hit = _parsed_skin(text, default_wear)
    if hit is not None:
        return hit
    words, wear, variant = market_all.parse_query(nlu.skin_phrases(text))
    tokens = _token_universe()
    weapon_hint = any(w in _weapon_tokens() for w in words)
    kept = []
    for w in words:
        if w in STOPWORDS or w in nlu.COMMON or w.isdigit():
            continue
        # Türkçe ekleri at: "asiimov'un" -> normalize "asiimov un" zaten ayrılır
        if _word_known(w, tokens):
            kept.append(w)
            continue
        # Yazım hatası / Türkçe ek / bitişik yazım: "asimov", "asiimovun", "hiperbeast"
        kept.extend(_fixed_word(w, weapon_hint))
    if not kept:
        return None

    query = " ".join(kept)
    found = market_all.search(query, limit=3, variant=variant)
    results = found.get("results") or []
    if not results and len(kept) > 1:
        # Bir kelime fazlaysa (ör. yanlışlıkla eşleşen) uzun olanları dene
        for drop in sorted(kept, key=len):
            rest = [w for w in kept if w != drop]
            results = market_all.search(" ".join(rest), limit=3, variant=variant).get("results") or []
            if results:
                kept = rest
                break
    if not results:
        return None

    top = results[0]
    skin_tokens = _skin_part_tokens(top["base_name"])
    named_skin = any(
        market_all._token_score(w, skin_tokens, "".join(skin_tokens)) >= 1.3 for w in kept
    ) if skin_tokens else False
    if not named_skin:
        # Yalnızca silah adı geçti (ör. "awp", "karambit"). Bıçak/eldivenlerde
        # skin parçası olmayan "vanilla" adı da olabilir.
        if "|" in top["base_name"]:
            return {"weapon_only": True, "weapon": top.get("weapon"), "query": query}

    variants = ((_state().get("bases") or {}).get(top["base_name"]) or {}).get("variants") or []
    want_variant = variant or "normal"
    want_wear = wear or default_wear
    pool = [v for v in variants if v["variant"] == want_variant] or variants
    chosen = None
    if want_wear:
        chosen = next((v for v in pool if v.get("wear") == want_wear), None)
    if chosen is None and pool:
        chosen = max(pool, key=lambda v: (v["volume_30d"], v["price"] or 0))
    if chosen is None:
        mhn = market_all.build_market_name(top["base_name"], want_wear, want_variant)
        return {"base_name": top["base_name"], "market_hash_name": mhn, "wear": want_wear,
                "variant": want_variant, "weapon_only": False}
    return {
        "base_name": top["base_name"],
        "market_hash_name": chosen["market_hash_name"],
        "wear": chosen.get("wear"),
        "variant": chosen["variant"],
        "weapon_only": False,
        "tracked_id": chosen.get("tracked_id"),
        "explicit_wear": bool(wear),
    }


def split_compare(text: str):
    """"AK Redline mı AWP Asiimov mu" -> iki parça. Bulamazsa None."""
    t = f" {text.lower()} "
    parts = re.split(r"\s(?:mı|mi|mu|mü|vs\.?|versus|veya|yoksa|or|ya da|ile)\s", t)
    parts = [p.strip(" ?!.,") for p in parts if p.strip(" ?!.,")]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return None


def wear_rows_for(market_hash_name: str):
    p = profile(market_hash_name)
    return (p or {}).get("wears") or []
