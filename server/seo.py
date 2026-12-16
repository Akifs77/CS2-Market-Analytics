"""Arama motorları ve yapay zekalar için görünürlük (SEO + AI arama).

Sitenin asıl sayfaları (market.html, item.html) içeriği JavaScript ile çizer.
Google bunu çoğu zaman okur ama ChatGPT, Claude, Perplexity gibi yapay zeka
tarayıcıları JavaScript çalıştırmaz; sayfayı boş görür. Ayrıca tek tek skinler
market.html#skin=... adresinde açıldığı için Google'da ayrı sayfa olarak çıkmaz.

Bu modül her skin için sunucuda hazırlanmış, JavaScript'siz okunabilen
sayfalar üretir:

    /skins                 Tüm CS2 skinlerinin fiyat listesi (silaha göre)
    /skin/ak-47-redline    Tek skin: aşınma/StatTrak fiyatları, değişim, tahmin
    /en/skins, /en/skin/.. Aynı sayfaların İngilizcesi (hreflang ile bağlı)
    /llms.txt              Yapay zekalar için site özeti (llmstxt.org biçimi)

Ortam değişkenleri (hepsi isteğe bağlı):

    CS2_GOOGLE_VERIFY=xxxx   Google Search Console "HTML etiketi" doğrulama kodu
    CS2_BING_VERIFY=xxxx     Bing Webmaster Tools doğrulama kodu (msvalidate.01)
    CS2_YANDEX_VERIFY=xxxx   Yandex Webmaster doğrulama kodu
    CS2_INDEXNOW_KEY=xxxx    IndexNow anahtarı (8-128 harf/rakam). Ayarlanırsa
                             /<anahtar>.txt sunulur ve sunucu açılınca sayfa
                             listesi Bing/Yandex'e (IndexNow) bildirilir.
"""

from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from . import site

WEARS = ["Factory New", "Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred"]
VARIANT_ORDER = {"normal": 0, "stattrak": 1, "souvenir": 2}
CATEGORY_ORDER = ["Knives", "Gloves", "Rifles", "Pistols", "SMGs", "Heavy", "Equipment"]

_SAFE_CODE = re.compile(r"^[A-Za-z0-9_-]{4,120}$")
_INDEXNOW_KEY = re.compile(r"^[A-Za-z0-9-]{8,128}$")

T = {
    "tr": {
        "cat": {"Knives": "Bıçaklar", "Gloves": "Eldivenler", "Rifles": "Tüfekler",
                "Pistols": "Tabancalar", "SMGs": "Hafif makineliler", "Heavy": "Ağır silahlar",
                "Equipment": "Ekipman", None: "Diğer"},
        "variant": {"normal": "Normal", "stattrak": "StatTrak™", "souvenir": "Souvenir"},
        "home": "Ana sayfa", "all": "Tüm skinler", "market": "Piyasa terminali",
        "skin_title": "{name} fiyatı, fiyat geçmişi ve tahmini (CS2) | SkinPulse",
        "skin_desc": "{name} güncel CS2 fiyatı: {lo} ile {hi} arası. Aşınmaya göre fiyatlar, "
                     "7 ve 30 günlük değişim, satış hacmi ve 30 günlük fiyat tahmini.",
        "skin_desc_none": "{name} CS2 skin bilgileri: nadirlik, koleksiyon, float aralığı. "
                          "Şu an pazarda satışta değil.",
        "hub_title": "Tüm CS2 skin fiyatları ({n} skin) | SkinPulse",
        "hub_desc": "{n} CS2 skininin güncel fiyatı tek listede: bıçaklar, eldivenler, tüfekler, "
                    "tabancalar. Her skin için aşınmaya göre fiyat, değişim ve tahmin.",
        "hub_h1": "Tüm CS2 skin fiyatları",
        "hub_lead": "{n} skin, silaha göre sıralı. Fiyatlar en ucuz aşınmanın güncel "
                    "Skinport fiyatıdır (USD). Bir skine tıklayınca aşınma, StatTrak ve "
                    "Souvenir fiyatlarını, son 30 günü ve tahmini görürsün.",
        "search": "Skin ara", "search_ph": "ör. ak redline, kelebek fade",
        "search_go": "Ara", "results": "\"{q}\" için sonuçlar", "no_results": "Sonuç bulunamadı.",
        "from": "en düşük", "weapon": "Silah", "type": "Tür", "rarity": "Nadirlik",
        "collection": "Koleksiyon", "case": "Kasa", "float": "Float aralığı",
        "wear": "Aşınma", "variant_h": "Çeşit", "price": "Fiyat", "ch7": "7 gün",
        "ch30": "30 gün", "vol30": "30 gün satış", "fc30": "30 gün tahmin",
        "chart": "Grafik", "open": "Aç",
        "prices_h": "Aşınmaya göre fiyatlar", "summary_h": "Kısa özet",
        "faq_h": "Sık sorulan sorular", "related_h": "Diğer {weapon} skinleri",
        "cta": "Grafik, fiyat geçmişi ve yapay zeka analizi",
        "cta_btn": "Piyasa terminalinde aç",
        "not_listed": "Bu skin için şu an fiyat verisi yok.",
        "updated": "Veriler güncellendi: {t} (UTC)",
        "source": "Fiyatlar Skinport ve Steam Topluluk Pazarı verisinden hesaplanır. "
                  "Tahminler geçmiş fiyat hareketine dayanır, yatırım tavsiyesi değildir. "
                  "SkinPulse, Valve ile bağlantılı değildir.",
        "s_cheapest": "{name} şu an en ucuz {price} ({wear}{variant}).",
        "s_range": "Normal sürümün fiyatı aşınmaya göre {lo} ile {hi} arasında.",
        "s_popular": "En çok işlem gören sürüm {top}: son 30 günde {vol} satış, "
                     "7 günlük değişim {ch7}.",
        "s_forecast": "SkinPulse'ın 30 günlük tahmini bu sürüm için {fc} ({lo} – {hi}, güven: {conf}).",
        "s_quiet": "Son 30 günde satış az olduğu için fiyat daha oynak olabilir.",
        "conf": {"high": "yüksek", "medium": "orta", "low": "düşük"},
        "q_price": "{name} kaç dolar / kaç TL?",
        "a_price": "En ucuz sürümü şu an {price}{tl}. Fiyat aşınmaya ve StatTrak olup "
                   "olmamasına göre değişir; tablo tüm sürümleri gösterir.",
        "q_trend": "{name} fiyatı yükseliyor mu?",
        "a_trend": "En çok satan sürümün ({top}) son 7 gündeki değişimi {ch7}, son 30 gündeki "
                   "değişimi {ch30}.",
        "q_fc": "{name} için fiyat tahmini nedir?",
        "a_fc": "Geçmiş satış trendine ve yaklaşan etkinliklere göre 30 gün sonrası için "
                "beklenen değişim {fc}. Tahmin aralığı {lo} – {hi}. Kesin değildir.",
        "q_float": "{name} hangi aşınmalarda çıkıyor?",
        "a_float": "Float aralığı {lo} – {hi}. Bu yüzden şu aşınmalarda bulunur: {wears}.",
        "q_where": "{name} nereden çıkar?",
        "a_where": "{src}",
        "lang_other": "English",
        "nf_title": "Skin bulunamadı | SkinPulse",
        "nf_text": "Bu skin bulunamadı. Tüm skinler listesinden arayabilirsin.",
        "variants_avail": "StatTrak var", "souvenir_avail": "Souvenir var",
        "skins_count": "{n} skin",
    },
    "en": {
        "cat": {"Knives": "Knives", "Gloves": "Gloves", "Rifles": "Rifles", "Pistols": "Pistols",
                "SMGs": "SMGs", "Heavy": "Heavy", "Equipment": "Equipment", None: "Other"},
        "variant": {"normal": "Normal", "stattrak": "StatTrak™", "souvenir": "Souvenir"},
        "home": "Home", "all": "All skins", "market": "Market terminal",
        "skin_title": "{name} price, price history & forecast (CS2) | SkinPulse",
        "skin_desc": "{name} current CS2 price: {lo} to {hi}. Prices by wear, 7 and 30 day "
                     "change, sales volume and a 30 day price forecast.",
        "skin_desc_none": "{name} CS2 skin info: rarity, collection, float range. "
                          "Not currently listed on the market.",
        "hub_title": "All CS2 skin prices ({n} skins) | SkinPulse",
        "hub_desc": "Current prices of {n} CS2 skins in one list: knives, gloves, rifles, "
                    "pistols. Prices by wear, change and forecast for every skin.",
        "hub_h1": "All CS2 skin prices",
        "hub_lead": "{n} skins grouped by weapon. Prices are the current Skinport price of the "
                    "cheapest wear (USD). Open a skin to see wear, StatTrak and Souvenir prices, "
                    "the last 30 days and a forecast.",
        "search": "Search skins", "search_ph": "e.g. ak redline, butterfly fade",
        "search_go": "Search", "results": "Results for \"{q}\"", "no_results": "No results.",
        "from": "from", "weapon": "Weapon", "type": "Type", "rarity": "Rarity",
        "collection": "Collection", "case": "Case", "float": "Float range",
        "wear": "Wear", "variant_h": "Variant", "price": "Price", "ch7": "7d",
        "ch30": "30d", "vol30": "30d sales", "fc30": "30d forecast",
        "chart": "Chart", "open": "Open",
        "prices_h": "Prices by wear", "summary_h": "Summary",
        "faq_h": "Frequently asked questions", "related_h": "More {weapon} skins",
        "cta": "Charts, price history and AI analysis",
        "cta_btn": "Open in the market terminal",
        "not_listed": "There is no price data for this skin right now.",
        "updated": "Data updated: {t} (UTC)",
        "source": "Prices are calculated from Skinport and Steam Community Market data. "
                  "Forecasts are based on past price movement and are not investment advice. "
                  "SkinPulse is not affiliated with Valve.",
        "s_cheapest": "The cheapest {name} right now is {price} ({wear}{variant}).",
        "s_range": "The normal version costs {lo} to {hi} depending on wear.",
        "s_popular": "The most traded version is {top}: {vol} sales in the last 30 days, "
                     "7 day change {ch7}.",
        "s_forecast": "SkinPulse's 30 day forecast for it is {fc} ({lo} – {hi}, confidence: {conf}).",
        "s_quiet": "Few sales in the last 30 days, so the price can be more volatile.",
        "conf": {"high": "high", "medium": "medium", "low": "low"},
        "q_price": "How much is {name}?",
        "a_price": "The cheapest version is {price}{tl} right now. The price depends on wear and "
                   "on StatTrak; the table lists every version.",
        "q_trend": "Is the {name} price going up?",
        "a_trend": "The most traded version ({top}) changed {ch7} in the last 7 days and "
                   "{ch30} in the last 30 days.",
        "q_fc": "What is the {name} price forecast?",
        "a_fc": "Based on the sales trend and upcoming events, the expected change over the next "
                "30 days is {fc}, with a range of {lo} – {hi}. It is not certain.",
        "q_float": "Which wears does {name} come in?",
        "a_float": "Its float range is {lo} – {hi}, so it exists in: {wears}.",
        "q_where": "Where does {name} drop from?",
        "a_where": "{src}",
        "lang_other": "Türkçe",
        "nf_title": "Skin not found | SkinPulse",
        "nf_text": "This skin was not found. Try searching the full skin list.",
        "variants_avail": "StatTrak available", "souvenir_avail": "Souvenir available",
        "skins_count": "{n} skins",
    },
}

WEAR_FLOAT = [("Factory New", 0.0, 0.07), ("Minimal Wear", 0.07, 0.15),
              ("Field-Tested", 0.15, 0.38), ("Well-Worn", 0.38, 0.45),
              ("Battle-Scarred", 0.45, 1.0)]


# --------------------------------------------------
# YARDIMCILAR
# --------------------------------------------------

def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def slugify(text: str) -> str:
    text = (text or "").replace("★", " ").replace("™", " ").replace("|", " ")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text or "skin"


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def usd(value) -> str:
    if value is None:
        return "–"
    return f"${value:,.2f}" if value < 1000 else f"${value:,.0f}"


def _count(n: int, lang: str) -> str:
    text = f"{n:,}"
    return text.replace(",", ".") if lang == "tr" else text


def pct(value) -> str:
    if value is None:
        return "–"
    return f"{value:+.1f}%"


def _cls(value) -> str:
    if value is None or abs(value) < 0.05:
        return ""
    return "up" if value > 0 else "down"


def verification_meta() -> str:
    tags = []
    for env, name in (("CS2_GOOGLE_VERIFY", "google-site-verification"),
                      ("CS2_BING_VERIFY", "msvalidate.01"),
                      ("CS2_YANDEX_VERIFY", "yandex-verification")):
        code = _env(env)
        if code and _SAFE_CODE.match(code):
            tags.append(f'<meta name="{name}" content="{code}">')
    return "\n".join(tags)


def indexnow_key() -> str | None:
    key = _env("CS2_INDEXNOW_KEY")
    return key if _INDEXNOW_KEY.match(key or "") else None


# --------------------------------------------------
# VERİ: skin dizini (market_all belleğinden) ve kısa adresler
# --------------------------------------------------

_index: dict = {"stamp": None, "by_slug": {}, "slug_of": {}, "groups": []}
_pages: dict = {}
_lock = threading.Lock()


def _load() -> dict:
    """market_all bellek dizinini döndürür (veri yoksa arka planda çekmeyi başlatır)."""
    from . import market_all

    try:
        market_all.ensure_data(allow_fetch=True)
    except Exception:
        pass
    return market_all._state


def _fx_rate() -> float | None:
    """Kayıtlı USD/TRY kuru (ağa çıkmaz)."""
    try:
        from .routes import fx
        cached = fx._fx_memory.get("USDTRY")
        if cached:
            return float(cached["rate"])
        from .db import get_connection
        with get_connection() as conn:
            row = conn.execute("SELECT rate FROM fx_cache WHERE pair = 'USDTRY'").fetchone()
        return float(row["rate"]) if row else None
    except Exception:
        return None


def _updated_at() -> str | None:
    try:
        from .db import get_connection
        from .market_all import _meta_get
        with get_connection() as conn:
            return _meta_get(conn, "market_fetched_at")
    except Exception:
        return None


def _info(state: dict, base: dict) -> dict:
    return base.get("info") or (state.get("catalog") or {}).get(base["base_name"]) or {}


def skin_index() -> dict:
    """slug -> base kaydı. market_all verisi değişince yeniden kurulur."""
    state = _load()
    stamp = state.get("loaded_at")
    if _index["stamp"] == stamp and _index["by_slug"]:
        return _index
    with _lock:
        if _index["stamp"] == stamp and _index["by_slug"]:
            return _index
        bases = state.get("bases") or {}
        by_slug, slug_of = {}, {}
        for name in sorted(bases):
            slug = base_slug = slugify(name)
            n = 2
            while slug in by_slug:
                slug = f"{base_slug}-{n}"
                n += 1
            by_slug[slug] = bases[name]
            slug_of[name] = slug
        groups: dict = {}
        for slug, base in by_slug.items():
            info = _info(state, base)
            cat = info.get("category")
            weapon = info.get("weapon") or base["base_name"].split(" | ")[0].replace("★ ", "")
            groups.setdefault(cat, {}).setdefault(weapon, []).append(slug)
        ordered = []
        for cat in sorted(groups, key=lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99):
            weapons = [(w, sorted(groups[cat][w], key=lambda s: by_slug[s]["base_name"]))
                       for w in sorted(groups[cat])]
            ordered.append((cat, weapons))
        _index.update(stamp=stamp, by_slug=by_slug, slug_of=slug_of, groups=ordered)
        _pages.clear()
        return _index


def _variants(base: dict) -> list[dict]:
    rows = [v for v in base.get("variants") or []]
    return sorted(rows, key=lambda v: (VARIANT_ORDER.get(v.get("variant"), 9),
                                       WEARS.index(v["wear"]) if v.get("wear") in WEARS else 9))


def _min_price(base: dict, variant: str | None = "normal"):
    prices = [v["price"] for v in base.get("variants") or []
              if v.get("price") and (variant is None or v.get("variant") == variant)]
    if not prices and variant:
        return _min_price(base, None)
    return min(prices) if prices else None


def _top(base: dict):
    rows = [v for v in base.get("variants") or [] if v.get("price")]
    if not rows:
        return None
    return max(rows, key=lambda v: (v.get("volume_30d") or 0, v.get("importance") or 0))


def _market_link(row: dict | None, base: dict) -> str:
    if row and row.get("tracked_id"):
        return f"/item.html?id={int(row['tracked_id'])}"
    name = (row or {}).get("market_hash_name") or base["base_name"]
    from urllib.parse import quote
    return "/market.html#skin=" + quote(name, safe="")


def _prefix(lang: str) -> str:
    return "/en" if lang == "en" else ""


def skin_url(slug: str, lang: str = "tr", absolute: bool = True) -> str:
    path = f"{_prefix(lang)}/skin/{slug}"
    return site.site_url() + path if absolute else path


def hub_url(lang: str = "tr", absolute: bool = True) -> str:
    path = f"{_prefix(lang)}/skins"
    return site.site_url() + path if absolute else path


# --------------------------------------------------
# SAYFA İSKELETİ
# --------------------------------------------------

CSS = """
:root{--bg:#141619;--panel:#1a1d21;--panel2:#1f2328;--line:#2a2f36;--text:#e9e7e2;--muted:#8f949c;
--y:#f4c20d;--up:#3fb67a;--down:#e5564d;--disp:"Saira Semi Condensed","Arial Narrow","Segoe UI",sans-serif;
--body:"IBM Plex Sans","Segoe UI",system-ui,sans-serif}
html[data-theme=light]{--bg:#e9ebee;--panel:#fff;--panel2:#f6f7f8;--line:#d6dadf;--text:#16181b;--muted:#5a6069;--y:#8a6a00;--up:#1d8a52;--down:#c23b33}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 var(--body)}
a{color:inherit}a:focus-visible,button:focus-visible,input:focus-visible{outline:2px solid var(--y);outline-offset:2px}
.top{display:flex;align-items:center;gap:20px;padding:12px max(16px,calc((100% - 1120px)/2));border-bottom:1px solid var(--line);background:var(--bg);position:sticky;top:0;z-index:5}
.brand{display:flex;align-items:center;gap:10px;text-decoration:none;font:700 19px var(--disp);letter-spacing:.06em}
.brand img{width:32px;height:32px}.brand b{font-weight:700}.brand b span{color:var(--y)}
.top nav{display:flex;gap:18px;margin-left:auto;font:600 15px var(--disp)}
.top nav a{text-decoration:none;color:var(--muted);padding:4px 0;white-space:nowrap}.top nav a:hover,.top nav a[aria-current]{color:var(--text)}
.top nav a.cta{color:#17140a;background:#f4c20d;padding:4px 12px;border-radius:4px}
main{max-width:1120px;margin:0 auto;padding:20px 16px 48px}
.crumbs{font-size:13px;color:var(--muted);margin:0 0 14px;padding:0;list-style:none;display:flex;flex-wrap:wrap;gap:6px}
.crumbs li+li:before{content:"/";margin-right:6px;opacity:.6}.crumbs a{text-decoration:none}.crumbs a:hover{text-decoration:underline}
h1{font:700 clamp(26px,4vw,38px)/1.15 var(--disp);margin:0 0 8px}
h2{position:relative;font:600 21px/1.2 var(--disp);margin:34px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h2:after{content:"";position:absolute;left:0;bottom:-1px;width:36px;height:2px;background:#f4c20d}
h3{font:600 16px var(--disp);margin:18px 0 6px;color:var(--muted)}
.hero{display:grid;grid-template-columns:minmax(0,320px) 1fr;gap:28px;align-items:center;padding:20px;background:var(--panel);border:1px solid var(--line);border-top:3px solid var(--rc,#f4c20d);border-radius:4px}
.hero img{width:100%;height:auto;aspect-ratio:4/3;object-fit:contain;background:var(--panel2);border:1px solid var(--line);border-radius:4px}
.rar{display:inline-block;font-size:13px;padding:1px 8px;border-left:3px solid var(--rc,#888);background:var(--panel2);margin-bottom:10px}
.big{font:700 34px var(--disp);margin:6px 0 2px}.big small{font:500 15px var(--body);color:var(--muted);margin-left:6px}
dl.facts{display:grid;grid-template-columns:auto 1fr;gap:4px 16px;margin:14px 0 0;font-size:14px}
dl.facts dt{color:var(--muted)}dl.facts dd{margin:0}
.btn{display:inline-block;margin-top:16px;padding:9px 16px;border-radius:4px;background:#f4c20d;color:#17140a;font:600 15px var(--disp);text-decoration:none}
.btn:hover{background:#ffd43b}
.tbl{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;background:var(--panel);border:1px solid var(--line)}
.tbl th,.tbl td{padding:8px 10px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap}
.tbl th:first-child,.tbl td:first-child,.tbl th:nth-child(2),.tbl td:nth-child(2){text-align:left}
.tbl th{font:600 13px var(--disp);color:var(--muted);background:var(--panel2)}
.tbl tr:hover td{background:rgba(255,255,255,.03)}
.wrap{overflow-x:auto}.up{color:var(--up)}.down{color:var(--down)}.muted{color:var(--muted)}
.summary p{margin:0 0 8px;max-width:75ch}
.summary .box{background:var(--panel);border:1px solid var(--line);border-left:3px solid #f4c20d;border-radius:4px;padding:14px 18px 6px}
.faq{background:var(--panel);border:1px solid var(--line);border-radius:4px;margin:0;padding:2px 18px}
.faq dt{font-weight:600;padding-top:12px}.faq dt:not(:first-child){border-top:1px solid var(--line);margin-top:12px}
.faq dd{margin:4px 0 0;padding-bottom:2px;color:var(--muted);max-width:75ch}
.grid{columns:3 260px;column-gap:28px;background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:6px 18px 12px}
.rel{background:var(--panel);border:1px solid var(--line);border-radius:4px;padding:8px 18px!important}
.jump a{background:var(--panel)}.jump a:hover{border-color:var(--muted)}.grid section{break-inside:avoid;margin-bottom:6px}
.grid ul,.rel{list-style:none;margin:0;padding:0}
.grid h3{margin:0;padding-top:12px}
.grid li,.rel li{display:flex;justify-content:space-between;gap:10px;padding:3px 0;border-bottom:1px dashed var(--line);font-size:14px}
.grid li a,.rel li a{text-decoration:none}.grid li a:hover,.rel li a:hover{text-decoration:underline;color:var(--y)}
.grid li span,.rel li span{color:var(--muted);font-variant-numeric:tabular-nums}
.rel{columns:2 240px;column-gap:28px}
.lead{max-width:75ch}main>h1+form.s,main>p+form.s{margin-top:12px}
.jump{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}.jump a{padding:3px 10px;border:1px solid var(--line);border-radius:4px;text-decoration:none;font-size:14px}
form.s{display:flex;gap:8px;margin:16px 0;max-width:520px}
form.s input{flex:1;padding:9px 12px;background:var(--panel);border:1px solid var(--line);border-radius:4px;color:var(--text);font:inherit}
form.s button{padding:9px 16px;border:0;border-radius:4px;background:#f4c20d;color:#17140a;font:600 15px var(--disp);cursor:pointer}
footer{max-width:1120px;margin:0 auto;padding:18px 16px 40px;border-top:1px solid var(--line);color:var(--muted);font-size:13px}
@media (max-width:720px){.hero{grid-template-columns:1fr;padding:14px}.grid,.rel,.faq{padding-left:12px!important;padding-right:12px!important}.hero img{max-width:320px}.top{gap:10px}.top nav{gap:12px;font-size:14px}.top nav .hide-sm{display:none}.brand{font-size:17px}}
"""

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">\n'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:'
         'wght@400;600&family=Saira+Semi+Condensed:wght@600;700&display=swap">')


def _ld(obj) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/ld+json">{text}</script>'


def _shell(lang: str, title: str, desc: str, canonical: str, alternates: dict | None,
           body: str, ld: list, image: str | None = None, robots: str | None = None,
           active: str = "", page: str = "") -> str:
    t = T[lang]
    bgv = site.asset_version("bg-pattern.css")
    bg_link = f'<link rel="stylesheet" href="/bg-pattern.css{f"?v={bgv}" if bgv else ""}">' if bgv else ""
    alt = ""
    if alternates:
        alt = "".join(f'\n<link rel="alternate" hreflang="{k}" href="{esc(v)}">'
                      for k, v in alternates.items())
    img = image or f"{site.site_url()}/images/og-image.png"
    other_lang = "tr" if lang == "en" else "en"
    other_href = (alternates or {}).get(other_lang)
    lang_link = (f'<a href="{esc(other_href)}" hreflang="{other_lang}" lang="{other_lang}">'
                 f'{t["lang_other"]}</a>') if other_href else ""
    pre = _prefix(lang)
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
{f'<meta name="robots" content="{robots}">' if robots else '<meta name="robots" content="index, follow, max-image-preview:large">'}
<link rel="canonical" href="{esc(canonical)}">{alt}
<meta name="theme-color" content="#141619">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/images/skinpulse-180.png">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="stylesheet" href="/pwa.css">
<script src="/pwa.js" defer></script>
<meta property="og:type" content="website">
<meta property="og:site_name" content="SkinPulse">
<meta property="og:locale" content="{'en_US' if lang == 'en' else 'tr_TR'}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:image" content="{esc(img)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="{esc(img)}">
{verification_meta()}
{FONTS}
<style>{CSS}</style>
{bg_link}
<script>try{{if(localStorage.getItem("cs2Theme")==="light")document.documentElement.dataset.theme="light"}}catch(e){{}}</script>
{"".join(_ld(x) for x in ld)}
</head>
<body{f' data-bg-page="{page}"' if page else ''}>
<header class="top">
<a class="brand" href="/" aria-label="SkinPulse"><img src="/images/skinpulse-mark.svg" alt="" width="32" height="32"><b>SKIN<span>PULSE</span></b></a>
<nav aria-label="{esc(t['all'])}">
<a href="{pre}/skins"{' aria-current="page"' if active == 'hub' else ''}>{t['all']}</a>
{lang_link}
<a class="cta" href="/market.html">{t['market'].split()[0]}<span class="hide-sm"> {' '.join(t['market'].split()[1:])}</span></a>
</nav>
</header>
<main>
{body}
</main>
<footer>
<p>{esc(t['source'])}</p>
<p>{_updated_line(lang)}</p>
<p><a href="/">SkinPulse</a> · <a href="{pre}/skins">{t['all']}</a> · <a href="/market.html">{t['market']}</a> · <a href="/llms.txt">llms.txt</a></p>
</footer>
</body>
</html>
"""


def _updated_line(lang: str) -> str:
    stamp = _updated_at()
    if not stamp:
        return ""
    return esc(T[lang]["updated"].format(t=stamp[:16].replace("T", " ")))


def _crumbs(items: list[tuple[str, str | None]]) -> tuple[str, dict]:
    lis = "".join(f'<li><a href="{esc(href)}">{esc(name)}</a></li>' if href
                  else f'<li aria-current="page">{esc(name)}</li>' for name, href in items)
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": name,
         **({"item": site.site_url() + href if href.startswith("/") else href} if href else {})}
        for i, (name, href) in enumerate(items)]}
    return f'<ol class="crumbs">{lis}</ol>', ld


# --------------------------------------------------
# TEK SKİN SAYFASI
# --------------------------------------------------

def _tl(price, rate) -> str:
    if price is None or not rate:
        return ""
    value = price * rate
    text = f"{value:,.0f}".replace(",", ".") if value >= 100 else f"{value:,.2f}".replace(".", ",")
    return f" (≈ ₺{text})"


def render_skin(slug: str, lang: str = "tr") -> str | None:
    idx = skin_index()
    base = idx["by_slug"].get(slug)
    if base is None:
        return None
    key = ("skin", slug, lang)
    if key in _pages:
        return _pages[key]

    state = _load()
    t = T[lang]
    info = _info(state, base)
    name = base["base_name"]
    weapon = info.get("weapon") or name.split(" | ")[0].replace("★ ", "")
    category = info.get("category")
    rows = _variants(base)
    priced = [v for v in rows if v.get("price")]
    top = _top(base)
    rate = _fx_rate() if lang == "tr" else None
    image = info.get("image") or (rows[0].get("image") if rows else None)
    image = image if image and image.startswith("https://") else None
    pre = _prefix(lang)

    lo_all = min((v["price"] for v in priced), default=None)
    hi_all = max((v["price"] for v in priced), default=None)
    cheapest = min(priced, key=lambda v: v["price"]) if priced else None
    normal = [v["price"] for v in priced if v.get("variant") == "normal"]

    title = t["skin_title"].format(name=name)
    desc = (t["skin_desc"].format(name=name, lo=usd(lo_all), hi=usd(hi_all)) if priced
            else t["skin_desc_none"].format(name=name))

    crumbs_html, crumbs_ld = _crumbs([
        ("SkinPulse", "/"), (t["all"], f"{pre}/skins"),
        (t["cat"].get(category, t["cat"][None]), f"{pre}/skins#c-{slugify(category or 'other')}"),
        (weapon, f"{pre}/skins#w-{slugify(weapon)}"), (name.split(" | ")[-1] if " | " in name else name, None),
    ])

    # Özet cümleleri: arama motoru ve yapay zekaların doğrudan alıntılayabileceği düz metin.
    summary = []
    if cheapest:
        var = "" if cheapest.get("variant") == "normal" else ", " + t["variant"].get(cheapest["variant"], "")
        summary.append(t["s_cheapest"].format(name=name, price=usd(cheapest["price"]) + _tl(cheapest["price"], rate),
                                              wear=cheapest.get("wear") or "–", variant=var))
    if len(normal) >= 2:
        summary.append(t["s_range"].format(lo=usd(min(normal)), hi=usd(max(normal))))
    top_label = ""
    if top:
        top_label = top["market_hash_name"]
        summary.append(t["s_popular"].format(top=top_label, vol=top.get("volume_30d") or 0,
                                             ch7=pct(top.get("change_7d"))))
        fc = (top.get("forecast") or {}).get("d30")
        if fc:
            summary.append(t["s_forecast"].format(
                fc=pct(fc.get("change")), lo=usd(fc.get("low")), hi=usd(fc.get("high")),
                conf=t["conf"].get((top.get("forecast") or {}).get("confidence"), "–")))
        if (top.get("volume_30d") or 0) < 10:
            summary.append(t["s_quiet"])
    if not priced:
        summary.append(t["not_listed"])

    # Tablo
    trs = []
    for v in rows:
        fc = (v.get("forecast") or {}).get("d30") or {}
        trs.append(
            "<tr>"
            f"<td>{esc(v.get('wear') or '–')}</td>"
            f"<td>{esc(t['variant'].get(v.get('variant'), v.get('variant') or ''))}</td>"
            f"<td>{usd(v.get('price'))}</td>"
            f"<td class=\"{_cls(v.get('change_7d'))}\">{pct(v.get('change_7d'))}</td>"
            f"<td class=\"{_cls(v.get('change_30d'))}\">{pct(v.get('change_30d'))}</td>"
            f"<td>{int(v.get('volume_30d') or 0):,}</td>"
            f"<td class=\"{_cls(fc.get('change'))}\">{pct(fc.get('change'))}</td>"
            + (f"<td><a href=\"{esc(_market_link(v, base))}\" aria-label=\"{esc(t['chart'])}: {esc(v['market_hash_name'])}\">{t['chart']}</a></td>"
               if v.get("price") else "<td></td>")
            + 
            "</tr>")
    table = ""
    if trs:
        table = (f'<h2>{t["prices_h"]}</h2><div class="wrap"><table class="tbl"><thead><tr>'
                 f'<th scope="col">{t["wear"]}</th><th scope="col">{t["variant_h"]}</th>'
                 f'<th scope="col">{t["price"]}</th><th scope="col">{t["ch7"]}</th>'
                 f'<th scope="col">{t["ch30"]}</th><th scope="col">{t["vol30"]}</th>'
                 f'<th scope="col">{t["fc30"]}</th><th scope="col"><span class="muted">{t["chart"]}</span></th>'
                 f'</tr></thead><tbody>{"".join(trs)}</tbody></table></div>')

    # Bilgi kutusu
    facts = [(t["weapon"], weapon), (t["type"], t["cat"].get(category, t["cat"][None]))]
    if info.get("rarity"):
        facts.append((t["rarity"], info["rarity"]))
    if info.get("collection"):
        facts.append((t["collection"], info["collection"]))
    if info.get("crate"):
        facts.append((t["case"], info["crate"]))
    fmin, fmax = info.get("min_float"), info.get("max_float")
    if fmin is not None and fmax is not None:
        facts.append((t["float"], f"{fmin:.2f} – {fmax:.2f}"))
    extras = []
    if info.get("stattrak") or any(v.get("variant") == "stattrak" for v in rows):
        extras.append(t["variants_avail"])
    if info.get("souvenir") or any(v.get("variant") == "souvenir" for v in rows):
        extras.append(t["souvenir_avail"])
    if extras:
        facts.append(("", " · ".join(extras)))
    facts_html = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in facts)

    # SSS (görünür metin + FAQPage verisi)
    faq = []
    if cheapest:
        faq.append((t["q_price"].format(name=name),
                    t["a_price"].format(price=usd(cheapest["price"]), tl=_tl(cheapest["price"], rate))))
    if top and (top.get("change_7d") is not None or top.get("change_30d") is not None):
        faq.append((t["q_trend"].format(name=name),
                    t["a_trend"].format(top=top_label, ch7=pct(top.get("change_7d")), ch30=pct(top.get("change_30d")))))
        fc = (top.get("forecast") or {}).get("d30")
        if fc:
            faq.append((t["q_fc"].format(name=name),
                        t["a_fc"].format(fc=pct(fc.get("change")), lo=usd(fc.get("low")), hi=usd(fc.get("high")))))
    if fmin is not None and fmax is not None and category not in ("Equipment",):
        wears = [w for w, a, b in WEAR_FLOAT if fmin < b and fmax > a]
        if wears:
            faq.append((t["q_float"].format(name=name),
                        t["a_float"].format(lo=f"{fmin:.2f}", hi=f"{fmax:.2f}", wears=", ".join(wears))))
    src = " · ".join(x for x in (info.get("crate"), info.get("collection")) if x)
    if src:
        faq.append((t["q_where"].format(name=name), t["a_where"].format(src=src)))
    faq_html = ""
    if faq:
        faq_html = (f'<h2>{t["faq_h"]}</h2><dl class="faq">'
                    + "".join(f"<dt>{esc(q)}</dt><dd>{esc(a)}</dd>" for q, a in faq) + "</dl>")

    # Aynı silahın diğer skinleri (iç bağlantı)
    related = []
    for cat, weapons in idx["groups"]:
        for w, slugs in weapons:
            if w == weapon:
                for s in slugs:
                    if s != slug:
                        related.append(s)
    related.sort(key=lambda s: -(idx["by_slug"][s].get("importance") or 0))
    rel_html = ""
    if related:
        lis = "".join(
            f'<li><a href="{pre}/skin/{s}">{esc(idx["by_slug"][s]["base_name"])}</a>'
            f'<span>{usd(_min_price(idx["by_slug"][s]))}</span></li>' for s in related[:16])
        rel_html = f'<h2>{esc(t["related_h"].format(weapon=weapon))}</h2><ul class="rel">{lis}</ul>'

    price_line = ""
    if cheapest:
        price_line = (f'<p class="big">{usd(lo_all)}'
                      + (f' – {usd(hi_all)}' if hi_all and hi_all != lo_all else "")
                      + f'<small>USD{esc(_tl(lo_all, rate))}</small></p>')

    body = f"""{crumbs_html}
<article>
<div class="hero" style="--rc:{esc(info.get('rarity_color') or '#f4c20d')}">
{f'<img src="{esc(image)}" alt="{esc(name)}" width="300" height="225" loading="eager" decoding="async">' if image else '<div></div>'}
<div>
<span class="rar" style="--rc:{esc(info.get('rarity_color') or '#888')}">{esc(info.get('rarity') or t['cat'].get(category, ''))}</span>
<h1>{esc(name)}</h1>
{price_line}
<dl class="facts">{facts_html}</dl>
<a class="btn" href="{esc(_market_link(top, base))}">{t['cta_btn']}</a>
<p class="muted" style="margin:6px 0 0;font-size:13px">{t['cta']}</p>
</div>
</div>
<section class="summary"><h2>{t['summary_h']}</h2><div class="box">{''.join(f'<p>{esc(s)}</p>' for s in summary)}</div></section>
{table}
{faq_html}
</article>
{rel_html}"""

    url = skin_url(slug, lang)
    alternates = {"tr": skin_url(slug, "tr"), "en": skin_url(slug, "en"), "x-default": skin_url(slug, "en")}
    product = {"@context": "https://schema.org", "@type": "Product", "name": name,
               "description": desc, "category": f"CS2 skin / {weapon}", "url": url}
    if image:
        product["image"] = image
    if priced:
        listings = sum(int(v.get("listings") or 0) for v in rows)
        product["offers"] = {"@type": "AggregateOffer", "priceCurrency": "USD",
                             "lowPrice": round(lo_all, 2), "highPrice": round(hi_all, 2),
                             "offerCount": max(listings, len(priced)),
                             "availability": "https://schema.org/InStock"}
    ld = [crumbs_ld, product]
    if faq:
        ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in faq]})

    page = _shell(lang, title, desc, url, alternates, body, ld, image=image,
                  robots=None if rows else "noindex, follow", page="skin")
    if len(_pages) > 400:
        _pages.clear()
    _pages[key] = page
    return page


# --------------------------------------------------
# TÜM SKİNLER (HUB) VE ARAMA
# --------------------------------------------------

def render_hub(lang: str = "tr", query: str = "") -> str:
    idx = skin_index()
    t = T[lang]
    pre = _prefix(lang)
    query = (query or "").strip()[:80]
    key = ("hub", lang)
    if not query and key in _pages:
        return _pages[key]

    n = _count(len(idx["by_slug"]), lang)
    crumbs_html, crumbs_ld = _crumbs([("SkinPulse", "/"), (t["all"], None)])
    form = (f'<form class="s" action="{pre}/skins" method="get" role="search">'
            f'<label for="q" class="muted" style="position:absolute;left:-9999px">{t["search"]}</label>'
            f'<input id="q" name="q" type="search" value="{esc(query)}" placeholder="{esc(t["search_ph"])}" autocomplete="off">'
            f'<button type="submit">{t["search_go"]}</button></form>')

    if query:
        from . import market_all
        try:
            found = market_all.search(query, limit=40).get("results") or []
        except Exception:
            found = []
        lis = []
        for r in found:
            slug = idx["slug_of"].get(r["base_name"])
            if slug:
                lis.append(f'<li><a href="{pre}/skin/{slug}">{esc(r["base_name"])}</a>'
                           f'<span>{usd(r.get("price_min") or r.get("price"))}</span></li>')
        body = (f'{crumbs_html}<h1>{esc(t["results"].format(q=query))}</h1>{form}'
                + (f'<ul class="rel">{"".join(lis)}</ul>' if lis else f'<p>{t["no_results"]}</p>'))
        return _shell(lang, f'{t["results"].format(q=query)} | SkinPulse', t["hub_desc"].format(n=n),
                      hub_url(lang), None, body, [], robots="noindex, follow", active="hub", page="skins")

    jump = "".join(f'<a href="#c-{slugify(cat or "other")}">{esc(t["cat"].get(cat, t["cat"][None]))}</a>'
                   for cat, _ in idx["groups"])
    sections = []
    item_list = []
    for cat, weapons in idx["groups"]:
        blocks = []
        for weapon, slugs in weapons:
            lis = []
            for s in slugs:
                b = idx["by_slug"][s]
                label = b["base_name"].split(" | ", 1)[1] if " | " in b["base_name"] else b["base_name"]
                lis.append(f'<li><a href="{pre}/skin/{s}" title="{esc(b["base_name"])}">{esc(label)}</a>'
                           f'<span>{usd(_min_price(b))}</span></li>')
                item_list.append(s)
            blocks.append(f'<section id="w-{slugify(weapon)}"><h3>{esc(weapon)}</h3><ul>{"".join(lis)}</ul></section>')
        sections.append(f'<h2 id="c-{slugify(cat or "other")}">{esc(t["cat"].get(cat, t["cat"][None]))}</h2>'
                        f'<div class="grid">{"".join(blocks)}</div>')

    body = (f'{crumbs_html}<h1>{t["hub_h1"]}</h1><p class="muted" style="max-width:75ch">'
            f'{esc(t["hub_lead"].format(n=n))}</p>{form}<nav class="jump" aria-label="{esc(t["type"])}">{jump}</nav>'
            + "".join(sections))
    site_ld = {"@context": "https://schema.org", "@type": "CollectionPage",
               "name": t["hub_h1"], "url": hub_url(lang), "inLanguage": lang,
               "isPartOf": {"@type": "WebSite", "name": "SkinPulse", "url": site.site_url() + "/"}}
    page = _shell(lang, t["hub_title"].format(n=n), t["hub_desc"].format(n=n), hub_url(lang),
                  {"tr": hub_url("tr"), "en": hub_url("en"), "x-default": hub_url("en")},
                  body, [crumbs_ld, site_ld], active="hub", page="skins")
    _pages[key] = page
    return page


def render_not_found(lang: str) -> str:
    t = T[lang]
    pre = _prefix(lang)
    body = (f'<h1>{t["nf_title"].split(" |")[0]}</h1><p>{t["nf_text"]}</p>'
            f'<form class="s" action="{pre}/skins" method="get" role="search">'
            f'<input name="q" type="search" aria-label="{esc(t["search"])}" placeholder="{esc(t["search_ph"])}">'
            f'<button type="submit">{t["search_go"]}</button></form>'
            f'<p><a href="{pre}/skins">{t["all"]}</a></p>')
    return _shell(lang, t["nf_title"], t["nf_text"], hub_url(lang), None, body, [],
                  robots="noindex, follow", page="404")


# --------------------------------------------------
# YAPAY ZEKALAR İÇİN: llms.txt
# --------------------------------------------------

def llms_txt() -> str:
    base = site.site_url()
    idx = skin_index()
    n = len(idx["by_slug"])
    popular = sorted(idx["by_slug"].items(), key=lambda kv: -(kv[1].get("importance") or 0))[:40]
    lines = [
        "# SkinPulse",
        "",
        "> SkinPulse is a free CS2 (Counter-Strike 2) skin market analytics site. It shows current "
        f"prices for {n:,} skins (all wears, StatTrak and Souvenir), 7/30 day price change, "
        "30 day sales volume, price history and backtested 30 day price forecasts. "
        "Prices are in USD (Turkish pages also show TRY). The site is available in Turkish and English.",
        "",
        "Data comes from the Skinport public API (sales summary for every item, refreshed about every "
        "30 minutes) and Steam Community Market price history. Forecasts combine a damped log-linear "
        "trend over 24h/7d/30d/90d sale averages with a calendar of market events (Majors, new cases, "
        "updates, Steam sales). Forecasts are estimates, not investment advice. SkinPulse is not "
        "affiliated with Valve.",
        "",
        "Every skin has a plain HTML page (no JavaScript needed) with a price table by wear and variant, "
        "a short summary and an FAQ. English pages live under /en/.",
        "",
        "## Main pages",
        f"- [All CS2 skin prices (English)]({base}/en/skins): every skin grouped by weapon with its lowest price",
        f"- [Tüm CS2 skin fiyatları (Türkçe)]({base}/skins): the same list in Turkish",
        f"- [Market terminal]({base}/market.html): interactive dashboard (JavaScript app): top movers, "
        "all-skins table, cases and case-opening EV, pro player skins, alerts, AI assistant",
        f"- [Home]({base}/): what SkinPulse does",
        "",
        "## Skin page URLs",
        f"- English: {base}/en/skin/<slug>, Turkish: {base}/skin/<slug>",
        "- slug = skin name lowercased, '★', '™' and '|' removed, other characters replaced with '-'. "
        f"Example: AK-47 | Redline -> {base}/en/skin/ak-47-redline",
        f"- Search: {base}/en/skins?q=<query>",
        "",
        "## Popular skins",
    ]
    for slug, b in popular:
        lines.append(f"- [{b['base_name']}]({base}/en/skin/{slug}): from {usd(_min_price(b))}")
    lines += ["", "## Optional",
              f"- [Sitemap]({base}/sitemap.xml)",
              "- [Source code](https://github.com/Akifs77/CS2-Market-Analytics)", ""]
    return "\n".join(lines)


# --------------------------------------------------
# SITEMAP SATIRLARI ve INDEXNOW
# --------------------------------------------------

def sitemap_entries() -> list[tuple[str, str, str]]:
    """(adres, changefreq, priority) — site.sitemap_xml() ekler."""
    try:
        idx = skin_index()
    except Exception:
        return []
    out = [(hub_url("tr"), "daily", "0.9"), (hub_url("en"), "daily", "0.9")]
    for slug, base in idx["by_slug"].items():
        if not base.get("variants"):
            continue
        prio = "0.8" if (base.get("importance") or 0) > 0 else "0.6"
        out.append((skin_url(slug, "tr"), "daily", prio))
        out.append((skin_url(slug, "en"), "daily", prio))
    return out


def lastmod() -> str:
    stamp = _updated_at()
    if stamp and re.match(r"^\d{4}-\d{2}-\d{2}", stamp):
        return stamp[:10]
    return datetime.now(timezone.utc).date().isoformat()


def submit_indexnow(delay: float = 90.0) -> None:
    """Sayfa listesini IndexNow'a (Bing, Yandex, Seznam...) bir kez bildirir."""
    key = indexnow_key()
    if not key:
        return
    time.sleep(delay)
    try:
        import requests
        from urllib.parse import urlsplit

        urls = [site.site_url() + "/", site.site_url() + "/market.html"] + [u for u, _, _ in sitemap_entries()]
        host = urlsplit(site.site_url()).hostname
        for start in range(0, len(urls), 9000):
            r = requests.post("https://api.indexnow.org/indexnow", timeout=20, json={
                "host": host, "key": key, "keyLocation": f"{site.site_url()}/{key}.txt",
                "urlList": urls[start:start + 9000]})
            print(f"IndexNow: {len(urls[start:start + 9000])} adres bildirildi ({r.status_code}).")
    except Exception as error:  # pragma: no cover - sadece günlük
        print(f"IndexNow bildirimi atlandı: {error}")


# --------------------------------------------------
# UÇ NOKTALAR
# --------------------------------------------------

def _html(page: str, status: int = 200) -> HTMLResponse:
    page = page.replace("</head>", site.analytics_snippet() + "\n</head>", 1)
    return HTMLResponse(page, status_code=status, headers={"Cache-Control": "public, max-age=600"})


def install(app: FastAPI) -> None:
    """install_static'ten ÖNCE çağrılmalı (genel /{name} yolu bunları gölgelemesin)."""

    def skins_page(request: Request, lang: str):
        return _html(render_hub(lang, request.query_params.get("q", "")))

    def skin_page(slug: str, lang: str):
        clean = slugify(slug)
        if clean != slug:
            return RedirectResponse(skin_url(clean, lang, absolute=False), status_code=301)
        page = render_skin(slug, lang)
        if page is None:
            return _html(render_not_found(lang), 404)
        return _html(page)

    @app.get("/skins", include_in_schema=False)
    def skins_tr(request: Request):
        return skins_page(request, "tr")

    @app.get("/en/skins", include_in_schema=False)
    def skins_en(request: Request):
        return skins_page(request, "en")

    @app.get("/skin/{slug}", include_in_schema=False)
    def skin_tr(slug: str):
        return skin_page(slug, "tr")

    @app.get("/en/skin/{slug}", include_in_schema=False)
    def skin_en(slug: str):
        return skin_page(slug, "en")

    @app.get("/llms.txt", include_in_schema=False)
    def llms():
        return PlainTextResponse(llms_txt(), headers={"Cache-Control": "public, max-age=3600"})

    key = indexnow_key()
    if key:
        @app.get(f"/{key}.txt", include_in_schema=False)
        def indexnow_keyfile():
            return PlainTextResponse(key)


__all__ = ["install", "render_skin", "render_hub", "llms_txt", "sitemap_entries",
           "verification_meta", "slugify", "submit_indexnow"]
