"""Tanıtım/reklam hazırlığı: alan adı, SEO ve ziyaretçi sayacı.

Hepsi ortam değişkeniyle açılır; hiçbiri ayarlanmazsa site eskisi gibi çalışır.

    CS2_SITE_URL=https://skinpulse.gg
        Sitenin asıl adresi (kendi alan adın). Sayfalardaki og:url, og:image,
        canonical, sitemap.xml ve robots.txt bu adresi kullanır. Boşsa
        Render adresi (cs2-market-analytics.onrender.com) kullanılır.
    CS2_FORCE_SITE_URL=1
        Başka bir adresten (ör. eski onrender.com) gelen sayfa isteklerini
        CS2_SITE_URL'e kalıcı (301) yönlendirir. Alan adı çalışmadan AÇMA.

    Ziyaretçi sayacı (sadece birini doldur, ücretsiz olanlar önce):
    CS2_GOATCOUNTER=skinpulse            goatcounter.com hesabındaki kod
    CS2_UMAMI_ID=xxxxxxxx-xxxx-...       Umami Cloud "Website ID"
    CS2_UMAMI_SRC=https://.../script.js  (isteğe bağlı, kendi Umami sunucun)
    CS2_CF_BEACON=token                  Cloudflare Web Analytics token'ı
    CS2_PLAUSIBLE_DOMAIN=skinpulse.gg    Plausible (ücretli) alan adı
"""

from __future__ import annotations

import functools
import html
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response


DEFAULT_SITE_URL = "https://cs2-market-analytics.onrender.com"

_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_SAFE_URL = re.compile(r"^https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def site_url() -> str:
    url = _env("CS2_SITE_URL").rstrip("/")
    if url and _SAFE_URL.match(url):
        return url
    return DEFAULT_SITE_URL


def force_site_url() -> bool:
    return _env("CS2_FORCE_SITE_URL").lower() in ("1", "true", "yes", "on") and bool(
        _env("CS2_SITE_URL"))


# --------------------------------------------------
# ZİYARETÇİ SAYACI
# --------------------------------------------------

# window.spTrack("olay-adi"): seçili sayaca olay gönderir (sayaç yoksa bir şey yapmaz).
_TRACK_HELPER = """<script>
window.spTrack = function (name) {
    try {
        if (window.goatcounter && window.goatcounter.count) {
            window.goatcounter.count({ path: name, title: name, event: true });
        } else if (window.umami && window.umami.track) {
            window.umami.track(name);
        } else if (window.plausible) {
            window.plausible(name);
        }
    } catch (e) {}
};
</script>"""


def analytics_provider() -> str | None:
    if _SAFE_TOKEN.match(_env("CS2_GOATCOUNTER") or "-!"):
        return "goatcounter"
    if _SAFE_TOKEN.match(_env("CS2_UMAMI_ID") or "-!"):
        return "umami"
    if _SAFE_TOKEN.match(_env("CS2_CF_BEACON") or "-!"):
        return "cloudflare"
    if _SAFE_TOKEN.match(_env("CS2_PLAUSIBLE_DOMAIN") or "-!"):
        return "plausible"
    return None


def analytics_snippet() -> str:
    """<head> sonuna eklenecek sayaç kodu. Çerez kullanmayan servisler seçildi:
    çerez onay penceresi gerekmez."""

    provider = analytics_provider()
    if provider == "goatcounter":
        code = _env("CS2_GOATCOUNTER")
        tag = (f'<script data-goatcounter="https://{code}.goatcounter.com/count" '
               f'async src="https://gc.zgo.at/count.js"></script>')
    elif provider == "umami":
        src = _env("CS2_UMAMI_SRC")
        if not _SAFE_URL.match(src or "-"):
            src = "https://cloud.umami.is/script.js"
        tag = (f'<script defer src="{src}" data-website-id="{_env("CS2_UMAMI_ID")}" '
               f'data-domains="{urlsplit(site_url()).hostname}"></script>')
    elif provider == "cloudflare":
        token = _env("CS2_CF_BEACON")
        tag = ('<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
               f'data-cf-beacon=\'{{"token": "{token}"}}\'></script>')
    elif provider == "plausible":
        tag = (f'<script defer data-domain="{_env("CS2_PLAUSIBLE_DOMAIN")}" '
               'src="https://plausible.io/js/script.js"></script>')
    else:
        return _TRACK_HELPER
    return tag + "\n" + _TRACK_HELPER


# --------------------------------------------------
# SAYFA İŞLEME (alan adı, sayaç, skin başlığı)
# --------------------------------------------------


def _item_meta(item_id: str | None) -> dict | None:
    """item.html?id=N için skin adı ve görseli (paylaşım önizlemesi ve SEO).
    Kayıt yoksa None; veritabanı okunamadıysa {} döner (geçici hata 404 sayılmasın)."""
    if not item_id or not re.fullmatch(r"[0-9]{1,18}", item_id):
        return None
    try:
        from .db import get_connection

        with get_connection() as conn:
            row = conn.execute("SELECT * FROM items WHERE id = ?", (int(item_id),)).fetchone()
        if row is None:
            return None
        row = dict(row)
        name = row.get("name") or ""
        wear = row.get("wear") or ""
        image = row.get("image_url") or ""
        if not image.startswith("https://") and row.get("market_hash_name"):
            from . import market_all   # tüm skinler kataloğundaki Steam görseli
            by_name = market_all._state.get("by_name") or {}
            image = (by_name.get(row["market_hash_name"]) or {}).get("image") or ""
        return {
            "id": int(item_id),
            "title": f"{name} ({wear})" if wear and wear not in name else name,
            "image": image if image.startswith("https://") else "",
            "market_hash_name": row.get("market_hash_name") or "",
        }
    except Exception:
        return {}


def _skin_page_for(meta: dict) -> str | None:
    """Takip edilen skinin arama motoruna açık sayfası (/skin/<ad>); yoksa None."""
    try:
        from . import seo
        slug = seo.slug_for_item(meta.get("market_hash_name") or "")
        return seo.skin_url(slug) if slug else None
    except Exception:
        return None


def _hreflang(tr: str, en: str) -> str:
    return "".join(f'\n    <link rel="alternate" hreflang="{k}" href="{html.escape(v)}">'
                   for k, v in (("tr", tr), ("en", en), ("x-default", en)))


# Gizlilik ve destek sayfaları: dosya varsa sitemap'e ve alt bilgiye girer.
LEGAL_PAGES = {"gizlilik.html": {"tr": "Gizlilik", "en": "Privacy"},
               "destek.html": {"tr": "Destek", "en": "Support"}}


def legal_pages() -> list[str]:
    from . import config
    return [name for name in LEGAL_PAGES if (config.BASE_DIR / name).is_file()]


def _replace_meta(page: str, attr: str, key: str, value: str) -> str:
    pattern = re.compile(
        rf'(<meta\s+{attr}="{re.escape(key)}"\s+content=")[^"]*(")', re.IGNORECASE)
    return pattern.sub(lambda m: m.group(1) + value + m.group(2), page, count=1)


def render_page(page: str, name: str, query: dict | None = None, lang: str = "tr",
                item: dict | None = None) -> str:
    base = site_url()
    if name == "index.html":
        from . import seo, seo_home
        if lang == "en":
            page = seo_home.english_index(page)
        if seo.POPULAR_MARK in page:
            page = page.replace(seo.POPULAR_MARK, seo.popular_section(lang))
        if 'hreflang="x-default"' not in page:
            page = page.replace("</title>", "</title>" + _hreflang(f"{base}/", f"{base}/en/"), 1)
    if base != DEFAULT_SITE_URL:
        page = page.replace(DEFAULT_SITE_URL, base)

    if name == "item.html":
        meta = item if item is not None else _item_meta((query or {}).get("id"))
        if meta is None:
            # Skin seçilmemiş ya da kayıt yok: gösterilecek içerik yok, dizine girmesin.
            page = page.replace("</title>", '</title>\n    <meta name="robots" content="noindex, follow">', 1)
        if meta:
            title = html.escape(f"{meta['title']} fiyat analizi ve tahmini | SkinPulse")
            desc = html.escape(
                f"{meta['title']}: Steam fiyat geçmişi, 30 günlük tahmin, al/sat sinyali "
                "ve aşınma karşılaştırması. CS2 skin piyasası analitiği.")
            url = _skin_page_for(meta) or f"{base}/item.html?id={meta['id']}"
            page = re.sub(r"<title>[^<]*</title>", f"<title>{title}</title>", page, count=1)
            page = _replace_meta(page, "property", "og:title", title)
            page = _replace_meta(page, "property", "og:description", desc)
            page = page.replace("</title>", f'</title>\n    <meta name="description" content="{desc}">'
                                f'\n    <link rel="canonical" href="{url}">'
                                f'\n    <meta property="og:url" content="{url}">', 1)
            if meta["image"]:
                image = html.escape(meta["image"])
                page = _replace_meta(page, "property", "og:image", image)
                page = _replace_meta(page, "name", "twitter:image", image)
                page = _replace_meta(page, "name", "twitter:card", "summary")   # görsel küçük
                page = re.sub(r'\s*<meta property="og:image:(width|height|alt)"[^>]*>', "", page)

    from .seo import verification_meta   # Search Console / Bing doğrulama etiketleri

    head_extra = "\n".join(x for x in (verification_meta(), analytics_snippet()) if x)
    return page.replace("</head>", head_extra + "\n</head>", 1)


# --------------------------------------------------
# SITEMAP / ROBOTS / YÖNLENDİRME
# --------------------------------------------------


def sitemap_xml() -> str:
    from . import seo

    base = site_url()
    today = seo.lastmod()   # gerçek veri güncelleme günü (her gün "bugün" demek yerine)
    urls = [(f"{base}/", "daily", "1.0"), (f"{base}/en/", "daily", "1.0"), (f"{base}/market.html", "hourly", "0.9")]
    urls += [(f"{base}/{name}", "yearly", "0.3") for name in legal_pages()]
    # Her skin için JavaScript'siz sayfa (TR + EN) — server/seo.py
    urls += seo.sitemap_entries()
    # item.html?id=N listelenmez: aynı skinin asıl adresi /skin/<ad>.
    body = "\n".join(
        f"  <url><loc>{html.escape(loc)}</loc><lastmod>{today}</lastmod>"
        f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
        for loc, freq, prio in urls
    )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{body}\n</urlset>\n")


# Yapay zeka arama/alıntı tarayıcıları: açıkça izinli (ChatGPT, Claude,
# Perplexity, Gemini, Apple, Bing Copilot cevaplarında site kaynak gösterilsin).
AI_BOTS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot",
           "Claude-User", "anthropic-ai", "PerplexityBot", "Perplexity-User", "Google-Extended",
           "Applebot", "Applebot-Extended", "Bingbot", "DuckAssistBot", "Meta-ExternalAgent",
           "MistralAI-User", "CCBot"]

_ROBOT_RULES = ("Allow: /\n"
                "Disallow: /assistant/\n"
                "Disallow: /public/\n"
                "Disallow: /pros/inventory\n")
# Arama sonuçları (/skins?q=...) engellenmez: engellenirse sayfadaki noindex okunamaz
# ve ana sayfanın SearchAction hedefi kapalı kalır. Kökteki robots.txt dosyası
# robots_txt() çıktısının kopyasıdır (tests/test_ekip_seo_pages.py eşit olduğunu denetler).


def robots_txt() -> str:
    ai = "".join(f"User-agent: {bot}\n" for bot in AI_BOTS)
    return ("User-agent: *\n" + _ROBOT_RULES + "\n"
            "# Yapay zeka tarayıcıları (AI search) - izinli\n" + ai + _ROBOT_RULES +
            f"\nSitemap: {site_url()}/sitemap.xml\n")


# Arama motorunun gördüğü sayfa adresleri. API yolları (/cases, /pros, /items ...) burada olmamalı.
_PAGE_PATH = re.compile(
    r"^/(?:|en|(?:en/)?skins?|(?:en/)?skins?/[^/]+|kasalar|kasa/[^/]+|en/cases|en/case/[^/]+)$")
_PAGE_FILES = {"/sitemap.xml", "/robots.txt", "/llms.txt"}


def page_path(path: str) -> str | None:
    """Sayfa adresinin tek doğru yazımı (sonda / yok, /en/ hariç); sayfa değilse None."""
    if path in _PAGE_FILES:
        return path
    if re.fullmatch(r"/(?:[^/]+/)*[^/]+\.html", path):
        return re.sub(r"^/en/(?=[^/]+$)", "/", path)    # /en/market.html diye bir dosya yok
    clean = path[:-1] if path.endswith("/") else path
    if clean in ("", "/en"):
        return "/en/" if clean else "/"
    return clean if _PAGE_PATH.match(clean) else None


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}


def install(app: FastAPI) -> None:
    """Sitemap, robots.txt ve isteğe bağlı alan adı yönlendirmesi.
    install_static'ten ÖNCE çağrılmalı."""

    @app.middleware("http")
    async def canonical_host(request: Request, call_next):
        if request.method in ("GET", "HEAD"):
            path = request.url.path
            clean = page_path(path)
            host = (request.headers.get("host") or "").split(":")[0].lower()
            target = (urlsplit(site_url()).hostname or "").lower()
            move = force_site_url() and host and host != target and host not in _LOCAL_HOSTS
            if clean and (move or clean != path):
                # Alan adı ve adres yazımı tek adımda düzelir (zincir yönlendirme olmasın).
                query = ("?" + request.url.query) if request.url.query else ""
                return RedirectResponse(f"{site_url() if move else ''}{quote(clean)}{query}", status_code=301)
        return await call_next(request)

    @app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
    def sitemap():
        return Response(sitemap_xml(), media_type="application/xml")

    @app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
    def robots():
        return PlainTextResponse(robots_txt())

    @app.api_route("/en/", methods=["GET", "HEAD"], include_in_schema=False)
    def english_home(request: Request):
        from . import config
        return page_response(config.BASE_DIR / "index.html", "index.html", request, lang="en")


# --------------------------------------------------
# HIZ: SÜRÜMLÜ DOSYA ADRESLERİ
# --------------------------------------------------
# Sayfadaki yerel .js/.css/görsel adreslerine içerik özeti eklenir
# (script.js -> script.js?v=1a2b3c4d). Dosya değişince adres de değişir, bu
# yüzden tarayıcı bu dosyaları 1 yıl önbellekte tutabilir (deploy.py) ve
# tekrar gelen ziyaretçi onları hiç indirmez. Yeni sürüm yayınlanınca
# değişen dosyalar kendiliğinden yeniden indirilir.

_ASSET_ATTR = re.compile(
    r'(\s(?:src|href)="/?)((?:images/)?[A-Za-z0-9_.-]+\.(?:js|css|png|svg|webp|jpg|jpeg|ico))(")')
_asset_hashes: dict = {}


def asset_version(rel: str) -> str | None:
    import hashlib
    from . import config

    path = config.BASE_DIR / rel
    try:
        st = path.stat()
    except OSError:
        return None
    key = (rel, st.st_mtime_ns, st.st_size)
    if key not in _asset_hashes:
        _asset_hashes[key] = hashlib.sha1(path.read_bytes()).hexdigest()[:10]
    return _asset_hashes[key]


def version_assets(page: str) -> str:
    from . import config
    from .static_cache import bundle_css, bundle_js

    # Kökten yazılan stil adresleri ("/style.css") de birleştirmeye girsin.
    rooted = set(re.findall(r'<link rel="stylesheet" href="/([A-Za-z0-9_.-]+\.css)">', page))
    page = re.sub(r'(<link rel="stylesheet" href=")/([A-Za-z0-9_.-]+\.css">)', r"\1\2", page)
    page = bundle_css(page, config.BASE_DIR)
    page = re.sub(r'(<link rel="stylesheet" href=")([A-Za-z0-9_.-]+\.css)(">)',
                  lambda m: m.group(1) + ("/" if m.group(2) in rooted else "") + m.group(2) + m.group(3), page)

    page = bundle_js(page, config.BASE_DIR)

    def repl(match):
        version = asset_version(match.group(2))
        if not version:
            return match.group(0)
        return f"{match.group(1)}{match.group(2)}?v={version}{match.group(3)}"

    return _ASSET_ATTR.sub(repl, page)


@functools.lru_cache(maxsize=12)
def _versioned_once(page: str, _flags: tuple) -> str:
    return version_assets(page)


def _versioned(page: str) -> str:
    """Yayında dosyalar çalışırken değişmez: aynı sayfa metni bir kez işlenir."""
    from . import deploy, static_cache
    if not deploy.PUBLIC_MODE:
        return version_assets(page)
    return _versioned_once(page, (static_cache.bundle_enabled(), static_cache.js_bundle_enabled()))


def page_response(path, name: str, request: Request, status_code: int = 200, lang: str = "tr") -> HTMLResponse:
    text = path.read_text(encoding="utf-8")
    query = dict(request.query_params) if request is not None else {}
    item = None
    if name == "item.html" and query.get("id"):
        item = _item_meta(query["id"])
        if item is None:
            status_code = 404      # böyle bir kayıt yok; sayfa yine açılır ve bunu söyler
    page = _versioned(render_page(text, name, query, lang, item))
    # Sayfa kısa tutulur (yeni sürüm hemen görünsün); asıl ağırlık olan
    # .js/.css dosyaları sürümlü adresle uzun süre önbellekte kalır.
    return HTMLResponse(page, status_code=status_code,
                        headers={"Cache-Control": "public, max-age=60"})


__all__ = ["install", "page_response", "render_page", "site_url", "sitemap_xml",
           "robots_txt", "analytics_snippet", "analytics_provider"]
