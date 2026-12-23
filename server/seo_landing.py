"""Arama motorları için açılış sayfaları: silah, kategori ve kasa sayfaları.

    /skins/ak-47, /en/skins/ak-47        Bir silahın tüm skinleri, ucuzdan pahalıya
    /skins/knives, /en/skins/knives      Bir kategorinin silahları, en ucuz ve en pahalı skinleri
    /kasalar, /en/cases                  Tüm silah kasaları: fiyat ve açma değeri
    /kasa/kilowatt-case, /en/case/...    Tek kasa: fiyat, düşme oranları, içerik

Sayfalar JavaScript'siz okunur ve server/seo.py'nin iskeletini kullanır.
İnce (içeriği az) sayfa yayınlanmaz: silah için en az MIN_WEAPON_SKINS fiyatlı
skin, kategori için en az iki silah, kasa için fiyat + içerik gerekir.
Kasa açma hesabı burada YAPILMAZ; server/cases.py'nin sonucu gösterilir.
"""

from __future__ import annotations

import statistics

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from . import seo, site
from .seo import _cls, _crumbs, _html, _prefix, _tl, esc, pct, slugify, usd

MIN_WEAPON_SKINS = 6
MIN_WEEKLY_SALES = 5        # haftalık değişim en az bu kadar satışla gösterilir
TOP_N = 15                  # kategori sayfasındaki en ucuz / en pahalı listesi
RARE_N = 12                 # kasa sayfasında gösterilen bıçak / eldiven sayısı

# Tek türden oluşan kategorilerde skin yerine eşyanın kendi adı kullanılır.
NOUN = {
    "tr": {"Knives": "bıçak", "Gloves": "eldiven", "Rifles": "tüfek skini", "Pistols": "tabanca skini",
           "SMGs": "hafif makineli skini", "Heavy": "ağır silah skini"},
    "en": {"Knives": "knife", "Gloves": "glove", "Rifles": "rifle skin", "Pistols": "pistol skin",
           "SMGs": "SMG skin", "Heavy": "heavy weapon skin"},
}

T = {
    "tr": {
        "w_title": ["{w}{s} fiyatları: en ucuz ve en pahalı | SkinPulse", "{w}{s} fiyatları (CS2) | SkinPulse",
                    "{w}{s} fiyatları | SkinPulse"],
        "w_h1": "{w}{s} fiyatları", "skins_word": " skin",
        "w_desc": ["{n} {w}{s} ucuzdan pahalıya sıralı.", "En ucuzu {lo_name}, {lo}.",
                   "Haftalık değişim, satış sayısı ve en pahalılar.", "Güncel CS2 fiyatları."],
        "c_title": ["CS2 {noun} fiyatları: en ucuz ve en pahalı | SkinPulse", "CS2 {noun} fiyatları | SkinPulse"],
        "c_h1": "CS2 {noun} fiyatları",
        "c_desc": ["{n} CS2 {noun}: modele göre başlangıç fiyatları, en ucuz ve en pahalılar.",
                   "En ucuzu {lo_name}, {lo}.", "Haftanın yükselen ve düşenleri."],
        "p_low": "En ucuzu {name} ({wear}): {price}. En pahalısı {hname} ({hwear}): {hprice}.",
        "p_median": "{n} skinin yarısı {median} altında başlıyor. {bands}.",
        "p_week": "Son 7 günde düzenli satılan {total} skinden {up} tanesi yükseldi, {down} tanesi düştü.",
        "p_top": "En çok satılan sürüm {name}: son 30 günde {vol} satış, fiyatı {price}.",
        "band_lt": "{n} skin {a} altında", "band_mid": "{n} skin {a} ile {b} arasında", "band_gt": "{n} skin {a} üstünde",
        "table_h": "Ucuzdan pahalıya tüm {w}{s} fiyatları",
        "skin": "Skin", "rarity": "Nadirlik", "low": "En düşük", "high": "En yüksek", "tl": "TL (en düşük)",
        "ch7": "7 gün", "vol30": "30 gün satış",
        "up_h": "Bu hafta yükselenler", "down_h": "Bu hafta düşenler",
        "note": "Fiyatlar StatTrak ve Souvenir olmayan sürümlere aittir (başka sürümü yoksa o yazılır). "
                "En düşük ve en yüksek, aşınmalar arasındaki farktır. Haftalık değişim yalnızca haftada en az "
                "5 satışı olan sürümler için yazılır.",
        "weapons_h": "Silaha göre fiyatlar", "gloves_h": "Türe göre fiyatlar", "model": "Model", "count": "Skin sayısı",
        "median": "Ortanca", "cheap_h": "En ucuz {n} {noun}", "dear_h": "En pahalı {n} {noun}",
        "others_h": "Diğer modeller", "all_cat": "Tüm {cat}",
        "cases": "Kasalar", "cs_title": ["CS2 kasa fiyatları ve açma değeri ({n} kasa) | SkinPulse"],
        "cs_h1": "CS2 kasa fiyatları ve açma değeri",
        "cs_desc": ["{n} CS2 kasasının güncel fiyatı, anahtarla toplam maliyeti ve ortalama açma değeri.",
                    "En ucuzu {lo_name}, {lo}."],
        "cs_lead": "{n} silah kasası, ucuzdan pahalıya. Açma değeri, kasadan çıkabilecek skinlerin güncel "
                   "fiyatları düşme oranlarıyla çarpılarak bulunan ortalamadır; tek bir açılışın sonucu değildir.",
        "cs_best": "Maliyetine göre ortalama değeri en yüksek kasa {name}: harcanan 1 dolara karşılık ortalama {ratio} dolar.",
        "cs_none": "Şu anki fiyatlarla hiçbir kasanın ortalama değeri kasa ve anahtar maliyetini karşılamıyor.",
        "cs_some": "Şu anki fiyatlarla {n} kasanın ortalama değeri maliyetinin üstünde görünüyor.",
        "case": "Kasa", "price": "Fiyat", "cost": "Kasa + anahtar", "ev": "Ortalama değer", "ratio": "Değer / maliyet",
        "k_title": ["{c} fiyatı, içeriği ve açma değeri | SkinPulse", "{c} fiyatı ve içeriği | SkinPulse",
                    "{c} fiyatı | SkinPulse", "{c} fiyatı"],
        "k_desc": ["{c} fiyatı {price}.", "İçinden çıkan {n} skin, düşme oranları ve açma değeri.",
                   "Bıçak ve eldiven ihtimalleri."],
        "k_price": "{c} şu an {price}. Son 7 günde {ch7}, son 30 günde {ch30} değişti; 30 günde {vol} satış oldu.",
        "k_price_short": "{c} şu an {price}.",
        "k_cost": "Açmak için {key} değerinde anahtar gerekir, toplam maliyet {cost}.",
        "k_ev": "Güncel fiyatlarla bir açılışın ortalama değeri {ev}, yani maliyetin yaklaşık %{ratio} kadarı.",
        "k_win": "Maliyetinden daha değerli bir skin çıkma ihtimali yaklaşık %{win}.",
        "k_warn": "Ortalama çok sayıda açılış içindir. Kasa açmak çoğu zaman zarar ettirir.",
        "k_partial": "İçerikteki bazı skinlerin fiyatı olmadığı için açma değeri hesaplanamadı.",
        "odds_h": "Düşme oranları ve ortalama değerler", "odds": "Oran", "items": "Skin", "avg": "Ortalama değer", "range": "Aralık",
        "contents_h": "{c} içinden çıkan skinler", "rare": "Bıçak / eldiven",
        "rare_h": "Çıkabilecek bıçak ve eldivenler",
        "rare_p": "Nadir özel eşya olarak {n} seçenek var. En değerli {k} tanesi:",
        "avg_note": "Skinlerin yanındaki değer, aşınma ve StatTrak ihtimallerine göre ortalama fiyattır.",
        "other_cases": "Diğer kasalar", "first": "İlk çıkış", "listings": "Satıştaki ilan", "sales30": "30 gün satış",
        "terminal": "Kasa analizini terminalde aç", "all_cases": "Tüm kasalar",
    },
    "en": {
        "w_title": ["{w}{s} prices: cheapest to most expensive | SkinPulse", "{w}{s} prices, cheapest first | SkinPulse",
                    "{w}{s} prices | SkinPulse"],
        "w_h1": "{w}{s} prices", "skins_word": " skin",
        "w_desc": ["{n} {w}{s}s sorted from cheapest to most expensive.", "The cheapest is {lo_name} at {lo}.",
                   "Weekly change, sales and the priciest ones.", "Current CS2 prices."],
        "c_title": ["CS2 {noun} prices: cheapest and most expensive | SkinPulse", "CS2 {noun} prices | SkinPulse"],
        "c_h1": "CS2 {noun} prices",
        "c_desc": ["{n} CS2 {noun}s: starting price per model, the cheapest and the most expensive.",
                   "The cheapest is {lo_name} at {lo}.", "This week's risers and fallers."],
        "p_low": "The cheapest is {name} ({wear}) at {price}. The most expensive is {hname} ({hwear}) at {hprice}.",
        "p_median": "Half of the {n} skins start below {median}. {bands}.",
        "p_week": "Of the {total} skins that sold regularly in the last 7 days, {up} went up and {down} went down.",
        "p_top": "The best-selling version is {name}: {vol} sales in the last 30 days, priced at {price}.",
        "band_lt": "{n} cost less than {a}", "band_mid": "{n} cost {a} to {b}", "band_gt": "{n} cost more than {a}",
        "table_h": "All {w}{s} prices, cheapest first",
        "skin": "Skin", "rarity": "Rarity", "low": "Lowest", "high": "Highest", "tl": "TRY",
        "ch7": "7d", "vol30": "30d sales",
        "up_h": "Risers this week", "down_h": "Fallers this week",
        "note": "Prices are for versions without StatTrak or Souvenir (unless a skin has no other version). Lowest and "
                "highest show the spread between wears. Weekly change is only shown for versions with at least "
                "5 sales a week.",
        "weapons_h": "Prices by weapon", "gloves_h": "Prices by type", "model": "Model", "count": "Skins",
        "median": "Median", "cheap_h": "{n} cheapest {noun}s", "dear_h": "{n} most expensive {noun}s",
        "others_h": "Other models", "all_cat": "All {cat}",
        "cases": "Cases", "cs_title": ["CS2 case prices and opening value ({n} cases) | SkinPulse"],
        "cs_h1": "CS2 case prices and opening value",
        "cs_desc": ["Current price of {n} CS2 cases, total cost with a key and average opening value.",
                    "The cheapest is {lo_name} at {lo}."],
        "cs_lead": "{n} weapon cases, cheapest first. Opening value is the average you get by multiplying the current "
                   "prices of the possible skins by their drop odds; it is not the result of a single opening.",
        "cs_best": "The case with the highest average value for its cost is {name}: about ${ratio} back per $1 spent.",
        "cs_none": "At current prices, no case has an average value that covers the cost of the case and key.",
        "cs_some": "At current prices, the average value of {n} cases appears to be above their cost.",
        "case": "Case", "price": "Price", "cost": "Case + key", "ev": "Average value", "ratio": "Value / cost",
        "k_title": ["{c} price, contents & opening value | SkinPulse", "{c} price and contents | SkinPulse",
                    "{c} price | SkinPulse", "{c} price"],
        "k_desc": ["{c} price: {price}.", "All {n} skins inside, drop odds and average opening value.",
                   "Knife and glove odds."],
        "k_price": "{c} costs {price} right now. It changed {ch7} in 7 days and {ch30} in 30 days, with {vol} sales in 30 days.",
        "k_price_short": "{c} costs {price} right now.",
        "k_cost": "Opening it needs a {key} key, so the total cost is {cost}.",
        "k_ev": "At current prices the average value of one opening is {ev}, about {ratio}% of the cost.",
        "k_win": "The chance of getting a skin worth more than the cost is about {win}%.",
        "k_warn": "The average applies to many openings. Opening cases loses money most of the time.",
        "k_partial": "Some skins inside have no price, so the opening value could not be calculated.",
        "odds_h": "Drop odds and average values", "odds": "Odds", "items": "Skins", "avg": "Average value", "range": "Range",
        "contents_h": "Skins inside the {c}", "rare": "Knife / gloves",
        "rare_h": "Possible knives and gloves",
        "rare_p": "There are {n} possible rare special items. The {k} most valuable:",
        "avg_note": "The value next to each skin is its average price across wear and StatTrak odds.",
        "other_cases": "Other cases", "first": "First released", "listings": "Listings", "sales30": "30d sales",
        "terminal": "Open case analysis in the terminal", "all_cases": "All cases",
    },
}


def _t(lang: str) -> dict:
    return T[lang]


def fit(options: list[str], limit: int = 60, **values) -> str:
    """Sığan ilk (en açıklayıcı) başlığı seçer; hiçbiri sığmazsa en kısasını."""
    texts = [o.format(**values) for o in options]
    return next((x for x in texts if len(x) <= limit), min(texts, key=len))


def join_fit(parts: list[str], limit: int = 158) -> str:
    """Açıklama cümlelerini sınıra kadar ekler (cümle ortasından kesmez)."""
    out = parts[0]
    for part in parts[1:]:
        if len(out) + 1 + len(part) <= limit:
            out += " " + part
    return out


# --------------------------------------------------
# VERİ
# --------------------------------------------------

def _reliable(v: dict) -> bool:
    """Hem son satışların hem önerilen fiyatın çok üstünde kalan fiyat (yüksek tek ilan, şişirilmiş
    satış) "en pahalı" diye gösterilmez."""
    if not v.get("price"):
        return False
    known = [x for x in (v.get("suggested_price"), v.get("avg_90d") if v.get("volume_90d") else None) if x]
    return not known or v["price"] <= 1.5 * min(known) or (v.get("volume_7d") or 0) >= MIN_WEEKLY_SALES


def _row(slug: str, base: dict, info: dict) -> dict | None:
    priced = [v for v in base.get("variants") or [] if v.get("price")]
    normal = [v for v in priced if v.get("variant") == "normal"] or priced
    if not normal:
        return None
    good = [v for v in normal if _reliable(v)] or normal
    lo = min(good, key=lambda v: v["price"])
    hi = max(good, key=lambda v: v["price"])
    top = max(good, key=lambda v: (v.get("volume_30d") or 0, v["price"]))
    ch = top.get("change_7d")
    if (top.get("volume_7d") or 0) < MIN_WEEKLY_SALES or ch is None or abs(ch) > 300:
        ch = None
    name = base["base_name"]
    return {"slug": slug, "name": name, "short": name.split(" | ", 1)[1] if " | " in name else name,
            "rarity": info.get("rarity"), "lo": lo, "hi": hi, "top": top, "ch7": ch,
            "vol30": sum(v.get("volume_30d") or 0 for v in normal)}


def groups() -> dict:
    """slug -> {"kind": "weapon"|"category", "name", "category", "rows"}; yalnızca yayınlananlar."""
    idx = seo.skin_index()
    cached = idx.get("landing")
    if cached and cached[0] == idx["stamp"]:
        return cached[1]
    state = seo._load()
    out: dict = {}
    for cat, weapons in idx["groups"]:
        cat_rows, members = [], []
        for weapon, slugs in weapons:
            rows = [r for s in slugs
                    if (r := _row(s, idx["by_slug"][s], seo._info(state, idx["by_slug"][s])))]
            if not rows:
                continue
            rows.sort(key=lambda r: (r["lo"]["price"], r["name"]))
            cat_rows += rows
            members.append((weapon, rows))
            if len(rows) >= MIN_WEAPON_SKINS:
                out[slugify(weapon)] = {"kind": "weapon", "name": weapon, "category": cat, "rows": rows}
        if cat and len(members) >= 2 and len(cat_rows) >= MIN_WEAPON_SKINS:
            cat_rows.sort(key=lambda r: (r["lo"]["price"], r["name"]))
            out[slugify(cat)] = {"kind": "category", "name": cat, "category": cat,
                                 "rows": cat_rows, "members": members}
    idx["landing"] = (idx["stamp"], out)
    return out


def group_path(name: str | None, lang: str, kind: str = "weapon") -> str:
    """Silah/kategori sayfasının yolu; sayfası yoksa listedeki bölüm."""
    slug = slugify(name or "other")
    if slug in groups():
        return f"{_prefix(lang)}/skins/{slug}"
    return f"{_prefix(lang)}/skins#{'w' if kind == 'weapon' else 'c'}-{slug}"


def _load_cases() -> dict:
    """Kasa satırları (server/cases.py belleği). Veri yoksa boş."""
    from . import cases
    try:
        cases.ensure_data()
    except Exception as error:
        print(f"Kasa sayfaları: veri okunamadı ({type(error).__name__})")
    return {"stamp": cases._state.get("stamp"), "rows": cases._state.get("rows") or []}


def case_index() -> dict:
    """slug -> kasa satırı; fiyatı ve içeriği olan silah kasaları."""
    out = {}
    for row in sorted(_load_cases()["rows"], key=lambda r: (r.get("price") or 0, r["market_hash_name"])):
        if row.get("kind") == "case" and row.get("price") and (row.get("contents_count") or 0) >= 3:
            out.setdefault(slugify(row["market_hash_name"]), row)
    return out


def _case_detail(name: str) -> dict | None:
    from . import cases
    return cases.case_detail(name)


def cases_url(lang: str) -> str:
    return "/en/cases" if lang == "en" else "/kasalar"


def case_url(slug: str, lang: str) -> str:
    return f"/en/case/{slug}" if lang == "en" else f"/kasa/{slug}"


def case_links(names: str | None, lang: str) -> dict:
    """Skin sayfasındaki kasa adı -> kasa sayfası (yayınlanmışsa)."""
    idx = case_index() if names else {}
    return {names: case_url(slugify(names), lang)} if names and slugify(names) in idx else {}


# --------------------------------------------------
# ORTAK PARÇALAR
# --------------------------------------------------

def _money(value, rate) -> str:
    return usd(value) + _tl(value, rate)


def _tl_cell(value, rate) -> str:
    return _tl(value, rate).strip(" ()≈").strip() or "–"


def _n(value, lang: str) -> str:
    return seo._count(int(value or 0), lang)


def _wear(v: dict, lang: str) -> str:
    wear = v.get("wear") or "–"
    if v.get("variant") in ("stattrak", "souvenir"):
        return f"{seo.T[lang]['variant'][v['variant']]}, {wear}"
    return wear


def _skin_table(rows: list[dict], lang: str, rate, full_name: bool = False) -> str:
    t = _t(lang)
    pre = _prefix(lang)
    head = [t["skin"], t["low"]] + ([t["tl"]] if rate else []) + [t["high"], t["ch7"], t["vol30"], t["rarity"]]
    body = []
    for r in rows:
        body.append(
            f'<tr><td><a href="{pre}/skin/{r["slug"]}">{esc(r["name"] if full_name else r["short"])}</a></td>'
            f'<td>{usd(r["lo"]["price"])}</td>'
            + (f'<td>{esc(_tl_cell(r["lo"]["price"], rate))}</td>' if rate else "")
            + f'<td>{usd(r["hi"]["price"])}</td><td class="{_cls(r["ch7"])}">{pct(r["ch7"])}</td>'
            f'<td>{_n(r["vol30"], lang)}</td><td>{esc(r["rarity"] or "–")}</td></tr>')
    return ('<div class="wrap"><table class="tbl num2"><thead><tr>'
            + "".join(f'<th scope="col">{esc(h)}</th>' for h in head)
            + f'</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def _movers(rows: list[dict], lang: str, n: int = 5) -> str:
    t = _t(lang)
    moved = [r for r in rows if r["ch7"] is not None and r["top"]["price"] >= 0.1]
    up = sorted((r for r in moved if r["ch7"] >= 1), key=lambda r: -r["ch7"])[:n]
    down = sorted((r for r in moved if r["ch7"] <= -1), key=lambda r: r["ch7"])[:n]
    cols = []
    for title, items in ((t["up_h"], up), (t["down_h"], down)):
        if not items:
            continue
        lis = "".join(
            f'<li><a href="{_prefix(lang)}/skin/{r["slug"]}">{esc(r["top"]["market_hash_name"])}</a>'
            f'<span>{usd(r["top"]["price"])} <b class="{_cls(r["ch7"])}">{pct(r["ch7"])}</b></span></li>'
            for r in items)
        cols.append(f'<section><h2>{esc(title)}</h2><ul class="rel one">{lis}</ul></section>')
    return f'<div class="two">{"".join(cols)}</div>' if cols else ""


def _intro(rows: list[dict], lang: str, rate) -> list[str]:
    """Verinin kendisinden çıkan kısa özet cümleleri."""
    t = _t(lang)
    lo, hi = rows[0], max(rows, key=lambda r: r["hi"]["price"])
    out = [t["p_low"].format(
        name=lo["name"], wear=_wear(lo["lo"], lang), price=_money(lo["lo"]["price"], rate),
        hname=hi["name"], hwear=_wear(hi["hi"], lang), hprice=_money(hi["hi"]["price"], rate))]
    prices = [r["lo"]["price"] for r in rows]
    median = statistics.median(prices)
    # Fiyat dağılımı: sınırlar silahın kendi fiyat düzeyine göre seçilir.
    a, b = (1, 10) if median < 5 else (10, 100) if median < 50 else (100, 500) if median < 400 else (500, 1000)
    counts = [(sum(p < a for p in prices), t["band_lt"]), (sum(a <= p <= b for p in prices), t["band_mid"]),
              (sum(p > b for p in prices), t["band_gt"])]
    limits = [dict(a=f"${a}"), dict(a=f"${a}", b=f"${b:,}"), dict(a=f"${b:,}")]
    bands = ", ".join(text.format(n=n, **lim) for (n, text), lim in zip(counts, limits) if n)
    out.append(t["p_median"].format(n=len(rows), median=usd(median), bands=bands))
    moved = [r["ch7"] for r in rows if r["ch7"] is not None]
    if len(moved) >= 5:
        out.append(t["p_week"].format(total=len(moved), up=sum(c >= 1 for c in moved), down=sum(c <= -1 for c in moved)))
    top = max(rows, key=lambda r: r["top"].get("volume_30d") or 0)["top"]
    if top.get("volume_30d"):
        out.append(t["p_top"].format(name=top["market_hash_name"], vol=_n(top["volume_30d"], lang),
                                     price=_money(top["price"], rate)))
    return out


def _paras(texts: list[str]) -> str:
    return '<div class="summary lead">' + "".join(f"<p>{esc(x)}</p>" for x in texts) + "</div>"


def _alternates(tr_path: str, en_path: str) -> dict:
    base = site.site_url()
    return {"tr": base + tr_path, "en": base + en_path, "x-default": base + en_path}


def _collection_ld(name: str, url: str, lang: str, links: list[tuple[str, str]]) -> dict:
    base = site.site_url()
    return {"@context": "https://schema.org", "@type": "CollectionPage", "name": name, "url": url, "inLanguage": lang,
            "isPartOf": {"@type": "WebSite", "name": "SkinPulse", "url": base + "/"},
            "mainEntity": {"@type": "ItemList", "numberOfItems": len(links), "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": n, "url": base + path}
                for i, (n, path) in enumerate(links)]}}


def _cached(key, build):
    page = seo._pages.get(key)
    if page is None:
        page = build()
        if page is not None:
            seo.remember(key, page)
    return page


def _rate(lang: str):
    return seo._fx_rate() if lang == "tr" else None


# --------------------------------------------------
# SİLAH VE KATEGORİ SAYFALARI
# --------------------------------------------------

def render_group(slug: str, lang: str = "tr") -> str | None:
    group = groups().get(slug)
    if group is None:
        return None
    rate = _rate(lang)
    build = _weapon_page if group["kind"] == "weapon" else _category_page
    return _cached(("group", slug, lang, seo.rate_key(rate)), lambda: build(slug, group, lang, rate))


def _weapon_page(slug: str, group: dict, lang: str, rate) -> str:
    t, st, pre = _t(lang), seo.T[lang], _prefix(lang)
    weapon, cat, rows = group["name"], group["category"], group["rows"]
    # "Karambit skin" / "Sport Gloves skin" denmez; bıçak ve eldivende model adı yeter.
    word = "" if cat in ("Knives", "Gloves") else t["skins_word"]
    values = {"w": weapon, "s": word}
    h1 = t["w_h1"].format(**values)
    desc_word = ((" skini" if word else " çeşidi") if lang == "tr"
                 else word or (" version" if cat == "Knives" else " design"))
    desc_values = {"w": weapon, "s": desc_word, "n": len(rows), "lo_name": rows[0]["name"],
                   "lo": _money(rows[0]["lo"]["price"], rate)}
    desc = join_fit([p.format(**desc_values) for p in t["w_desc"]])
    title = fit(t["w_title"], **values)
    cat_name = st["cat"].get(cat, st["cat"][None])
    crumbs_html, crumbs_ld = _crumbs([
        ("SkinPulse", seo.home_path(lang)), (st["all"], f"{pre}/skins"),
        (cat_name, group_path(cat, lang, "category")), (weapon, None)])

    peers = [(g["name"], s, g) for s, g in groups().items()
             if g["kind"] == "weapon" and g["category"] == cat and s != slug]
    others = ""
    if peers:
        chips = "".join(f'<a href="{pre}/skins/{s}">{esc(n)}</a>' for n, s, _ in sorted(peers))
        others = f'<h2>{esc(t["others_h"])}</h2><nav class="jump" aria-label="{esc(t["others_h"])}">{chips}</nav>'

    body = (f'{crumbs_html}<h1>{esc(h1)}</h1>{_paras(_intro(rows, lang, rate))}'
            f'<h2>{esc(t["table_h"].format(**values))}</h2>{_skin_table(rows, lang, rate)}'
            f'<p class="muted note">{esc(t["note"])}</p>{_movers(rows, lang)}{others}')
    path = f"/skins/{slug}"
    url = site.site_url() + pre + path
    ld = _collection_ld(h1, url, lang, [(r["name"], f'{pre}/skin/{r["slug"]}') for r in rows])
    return seo._shell(lang, title, desc, url, _alternates(path, "/en" + path), body, [crumbs_ld, ld], page="skins")


def _category_page(slug: str, group: dict, lang: str, rate) -> str:
    t, st, pre = _t(lang), seo.T[lang], _prefix(lang)
    cat, rows = group["category"], group["rows"]
    noun = NOUN[lang].get(cat, cat)
    h1 = t["c_h1"].format(noun=noun)
    desc = join_fit([p.format(n=_n(len(rows), lang), noun=noun, lo_name=rows[0]["name"],
                              lo=_money(rows[0]["lo"]["price"], rate)) for p in t["c_desc"]])
    crumbs_html, crumbs_ld = _crumbs([("SkinPulse", seo.home_path(lang)), (st["all"], f"{pre}/skins"),
                                      (st["cat"].get(cat, cat), None)])
    trs, links = [], []
    for weapon, items in sorted(group["members"], key=lambda m: m[1][0]["lo"]["price"]):
        path = group_path(weapon, lang)
        links.append((weapon, path))
        hi = max(items, key=lambda r: r["hi"]["price"])
        trs.append(f'<tr><td><a href="{esc(path)}">{esc(weapon)}</a></td><td>{len(items)}</td>'
                   f'<td>{usd(items[0]["lo"]["price"])}</td>'
                   + (f'<td>{esc(_tl_cell(items[0]["lo"]["price"], rate))}</td>' if rate else "")
                   + f'<td>{usd(statistics.median(r["lo"]["price"] for r in items))}</td>'
                   f'<td><a href="{pre}/skin/{hi["slug"]}">{usd(hi["hi"]["price"])}</a></td></tr>')
    head = [t["model"], t["count"], t["low"]] + ([t["tl"]] if rate else []) + [t["median"], t["high"]]
    table = ('<div class="wrap"><table class="tbl num2"><thead><tr>' + "".join(f'<th scope="col">{esc(h)}</th>' for h in head)
             + f'</tr></thead><tbody>{"".join(trs)}</tbody></table></div>')
    n = min(TOP_N, len(rows) // 2)
    dear = sorted(rows, key=lambda r: -r["hi"]["price"])[:n]
    body = (f'{crumbs_html}<h1>{esc(h1)}</h1>{_paras(_intro(rows, lang, rate))}'
            f'<h2>{esc(t["gloves_h"] if cat in ("Knives", "Gloves") else t["weapons_h"])}</h2>{table}{_movers(rows, lang)}'
            f'<h2>{esc(t["cheap_h"].format(n=n, noun=noun))}</h2>{_skin_table(rows[:n], lang, rate, True)}'
            f'<h2>{esc(t["dear_h"].format(n=n, noun=noun))}</h2>{_skin_table(dear, lang, rate, True)}'
            f'<p class="muted note">{esc(t["note"])}</p>')
    path = f"/skins/{slug}"
    url = site.site_url() + pre + path
    # Bölüm bağlantısına (#w-...) düşen modeller ayrı sayfa değildir; yapılandırılmış veriye girmez.
    ld = _collection_ld(h1, url, lang, [x for x in links if "#" not in x[1]])
    return seo._shell(lang, fit(t["c_title"], noun=noun), desc, url, _alternates(path, "/en" + path),
                      body, [crumbs_ld, ld], page="skins")


# --------------------------------------------------
# KASA SAYFALARI
# --------------------------------------------------

def render_cases(lang: str = "tr") -> str | None:
    idx = case_index()
    if not idx:
        return None
    rate = _rate(lang)
    return _cached(("cases", lang, _load_cases()["stamp"], seo.rate_key(rate)), lambda: _cases_page(idx, lang, rate))


def _key_price() -> float:
    from . import cases
    return cases.KEY_PRICE_USD


def _cases_page(idx: dict, lang: str, rate) -> str:
    t, st = _t(lang), seo.T[lang]
    rows = list(idx.items())
    lo = rows[0][1]
    n = len(rows)
    valued = [(s, r) for s, r in rows if r.get("ev_ratio") is not None]
    texts = [t["cs_lead"].format(n=n)]
    if valued:
        above = sum(r["ev_ratio"] > 1 for _, r in valued)
        texts.append(t["cs_some"].format(n=above) if above else t["cs_none"])
        best = max(valued, key=lambda x: x[1]["ev_ratio"])[1]
        texts.append(t["cs_best"].format(name=best["market_hash_name"], ratio=f'{best["ev_ratio"]:.2f}'))
    trs = "".join(
        f'<tr><td><a href="{case_url(s, lang)}">{esc(r["market_hash_name"])}</a></td><td>{usd(r["price"])}</td>'
        + (f'<td>{esc(_tl_cell(r["price"], rate))}</td>' if rate else "")
        + f'<td>{usd(r["price"] + _key_price())}</td><td>{usd(r.get("ev"))}</td>'
        f'<td>{_ratio(r.get("ev_ratio"), lang)}</td>'
        f'<td class="{_cls(r.get("change_7d"))}">{pct(r.get("change_7d"))}</td>'
        f'<td>{_n(r.get("volume_30d"), lang)}</td></tr>' for s, r in rows)
    head = [t["case"], t["price"]] + (["TL"] if rate else []) + [t["cost"], t["ev"], t["ratio"], t["ch7"], t["vol30"]]
    crumbs_html, crumbs_ld = _crumbs([("SkinPulse", seo.home_path(lang)), (t["cases"], None)])
    body = (f'{crumbs_html}<h1>{esc(t["cs_h1"])}</h1>{_paras(texts)}'
            '<div class="wrap"><table class="tbl num2"><thead><tr>'
            + "".join(f'<th scope="col">{esc(h)}</th>' for h in head)
            + f'</tr></thead><tbody>{trs}</tbody></table></div>'
            f'<a class="btn" href="/market.html#cases">{esc(t["terminal"])}</a>')
    desc = join_fit([p.format(n=n, lo_name=lo["market_hash_name"], lo=_money(lo["price"], rate)) for p in t["cs_desc"]])
    url = site.site_url() + cases_url(lang)
    ld = _collection_ld(t["cs_h1"], url, lang, [(r["market_hash_name"], case_url(s, lang)) for s, r in rows])
    return seo._shell(lang, fit(t["cs_title"], n=n), desc, url, _alternates(cases_url("tr"), cases_url("en")),
                      body, [crumbs_ld, ld], page="cases", active="cases")


def _ratio(value, lang: str) -> str:
    if value is None:
        return "–"
    return f"%{value * 100:.0f}" if lang == "tr" else f"{value * 100:.0f}%"


def render_case(slug: str, lang: str = "tr") -> str | None:
    idx = case_index()
    if slug not in idx:
        return None
    rate = _rate(lang)
    return _cached(("case", slug, lang, _load_cases()["stamp"], seo.rate_key(rate)),
                   lambda: _case_page(slug, idx, lang, rate))


def _content_list(items: list[dict], lang: str) -> str:
    slug_of = seo.skin_index()["slug_of"]
    lis = []
    for item in items:
        slug = slug_of.get(item["name"])
        label = f'<a href="{_prefix(lang)}/skin/{slug}">{esc(item["name"])}</a>' if slug else esc(item["name"])
        lis.append(f'<li>{label}<span>{usd(item.get("value"))}</span></li>')
    return f'<ul class="rel">{"".join(lis)}</ul>'


def _case_page(slug: str, idx: dict, lang: str, rate) -> str | None:
    t, st = _t(lang), seo.T[lang]
    row = idx[slug]
    name = row["market_hash_name"]
    detail = _case_detail(name)
    opening = (detail or {}).get("opening")
    if not opening or not opening.get("items"):
        return None
    items, rares = opening["items"], opening.get("rare_items") or []

    price = row["price"]
    values = {"c": name, "price": _money(price, rate), "n": len(items)}
    if row.get("change_7d") is not None and row.get("change_30d") is not None:
        texts = [t["k_price"].format(ch7=pct(row["change_7d"]), ch30=pct(row["change_30d"]),
                                     vol=_n(row.get("volume_30d"), lang), **values)]
    else:
        texts = [t["k_price_short"].format(**values)]
    if opening.get("cost") and opening.get("key_price"):
        texts.append(t["k_cost"].format(key=usd(opening["key_price"]), cost=_money(opening["cost"], rate)))
    if opening.get("expected_value") is not None and opening.get("ratio") is not None:
        texts.append(t["k_ev"].format(ev=_money(opening["expected_value"], rate), ratio=f'{opening["ratio"] * 100:.0f}'))
        if opening.get("profit_chance") is not None:
            texts.append(t["k_win"].format(win=f'{opening["profit_chance"]:g}'))
        texts.append(t["k_warn"])
    else:
        texts.append(t["k_partial"])

    odds = ""
    tiers = [b for b in opening.get("breakdown") or [] if b.get("count")]
    if tiers:
        trs = "".join(
            f'<tr><td>{esc(t["rare"] if b["tier"] == "rare" else b["tier"])}</td>'
            f'<td>{_ratio_pct(b["odds"], lang)}</td><td>{b.get("total") or b["count"]}</td><td>{usd(b.get("avg"))}</td>'
            f'<td>{usd(b.get("min"))} – {usd(b.get("max"))}</td></tr>' for b in tiers)
        head = [t["rarity"], t["odds"], t["items"], t["avg"], t["range"]]
        odds = (f'<h2>{esc(t["odds_h"])}</h2><div class="wrap"><table class="tbl num2"><thead><tr>'
                + "".join(f'<th scope="col">{esc(h)}</th>' for h in head) + f'</tr></thead><tbody>{trs}</tbody></table></div>')

    by_tier: dict = {}
    for item in items:
        by_tier.setdefault(item.get("tier") or item.get("rarity") or "–", []).append(item)
    contents = f'<h2>{esc(t["contents_h"].format(c=name))}</h2><p class="muted">{esc(t["avg_note"])}</p>' + "".join(
        f"<h3>{esc(tier)}</h3>{_content_list(group, lang)}" for tier, group in reversed(list(by_tier.items())))
    if rares:
        top = rares[:RARE_N]
        contents += (f'<h2>{esc(t["rare_h"])}</h2><p>{esc(t["rare_p"].format(n=len(rares), k=len(top)))}</p>'
                     + _content_list(top, lang))

    history = seo.history_section([name], lang)
    others = "".join(f'<li><a href="{case_url(s, lang)}">{esc(r["market_hash_name"])}</a><span>{usd(r["price"])}</span></li>'
                     for s, r in idx.items() if s != slug)
    facts = [(t["cost"], _money(opening.get("cost"), rate)), (t["ev"], _money(opening.get("expected_value"), rate)),
             (t["sales30"], _n(row.get("volume_30d"), lang))]
    if row.get("listings") is not None:
        facts.append((t["listings"], _n(row["listings"], lang)))
    first = str(row.get("first_sale_date") or "")[:4]
    if first.isdigit():
        facts.append((t["first"], first))
    image = row.get("image") if str(row.get("image") or "").startswith("https://") else None
    crumbs_html, crumbs_ld = _crumbs([("SkinPulse", seo.home_path(lang)), (t["cases"], cases_url(lang)), (name, None)])
    body = f"""{crumbs_html}
<article>
<div class="hero">
{f'<img src="{esc(image)}" alt="{esc(name)}" width="300" height="225" decoding="async">' if image else '<div></div>'}
<div>
<h1>{esc(name)}</h1>
<p class="big">{usd(price)}<small>USD{esc(_tl(price, rate))}</small></p>
<dl class="facts">{"".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in facts)}</dl>
<a class="btn" href="/market.html#cases">{esc(t["terminal"])}</a>
</div>
</div>
<section class="summary"><h2>{esc(st["summary_h"])}</h2>{"".join(f"<p>{esc(x)}</p>" for x in texts)}</section>
{odds}
{contents}
{history}
</article>
<h2>{esc(t["other_cases"])}</h2><ul class="rel">{others}</ul>"""
    url = site.site_url() + case_url(slug, lang)
    desc = join_fit([p.format(**values) for p in (t["k_desc"] if rares else t["k_desc"][:2])])
    product = seo.product_ld(name, desc, "CS2 case", url, image, price, price, row.get("listings"))
    return seo._shell(lang, fit(t["k_title"], c=name), desc, url, _alternates(case_url(slug, "tr"), case_url(slug, "en")),
                      body, [crumbs_ld, product], image=image, page="cases", active="cases")


def _ratio_pct(value, lang: str) -> str:
    text = f"{value:.2f}"
    return "%" + text.replace(".", ",") if lang == "tr" else text + "%"


# --------------------------------------------------
# SITEMAP ve UÇ NOKTALAR
# --------------------------------------------------

def sitemap_entries() -> list[tuple[str, str, str]]:
    base = site.site_url()
    out = []
    try:
        for slug in groups():
            out += [(f"{base}{p}/skins/{slug}", "daily", "0.8") for p in ("", "/en")]
        idx = case_index()
        if idx:
            out += [(base + cases_url(lang), "daily", "0.8") for lang in ("tr", "en")]
        for slug in idx:
            out += [(base + case_url(slug, lang), "daily", "0.7") for lang in ("tr", "en")]
    except Exception as error:
        print(f"Sitemap: açılış sayfaları eklenemedi ({type(error).__name__})")
    return out


def install(app: FastAPI) -> None:
    def respond(page: str | None, lang: str, have_data: bool):
        if page is not None:
            return _html(page)
        return seo.missing_response(lang, have_data)

    def group_page(slug: str, lang: str):
        clean = slugify(slug)
        if clean != slug:
            return RedirectResponse(f"{_prefix(lang)}/skins/{clean}", status_code=301)
        return respond(render_group(slug, lang), lang, bool(seo.skin_index()["by_slug"]))

    def case_page(slug: str, lang: str):
        clean = slugify(slug)
        if clean != slug:
            return RedirectResponse(case_url(clean, lang), status_code=301)
        return respond(render_case(slug, lang), lang, bool(case_index()))

    get = {"methods": ["GET", "HEAD"], "include_in_schema": False}

    @app.api_route("/skins/{slug}", **get)
    def group_tr(slug: str):
        return group_page(slug, "tr")

    @app.api_route("/en/skins/{slug}", **get)
    def group_en(slug: str):
        return group_page(slug, "en")

    # /cases ve /pros JSON API yollarıdır; sayfalar bu yüzden /kasalar ve /en/cases altında.
    @app.api_route("/kasalar", **get)
    def cases_tr():
        return respond(render_cases("tr"), "tr", False)

    @app.api_route("/en/cases", **get)
    def cases_en():
        return respond(render_cases("en"), "en", False)

    @app.api_route("/kasa/{slug}", **get)
    def case_tr(slug: str):
        return case_page(slug, "tr")

    @app.api_route("/en/case/{slug}", **get)
    def case_en(slug: str):
        return case_page(slug, "en")


__all__ = ["install", "render_group", "render_cases", "render_case", "sitemap_entries",
           "group_path", "case_links", "fit", "join_fit"]
