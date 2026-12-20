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
    """item.html?id=N için skin adı ve görseli (paylaşım önizlemesi ve SEO)."""
    if not item_id or not item_id.isdigit():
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
        }
    except Exception:
        return None


def _replace_meta(page: str, attr: str, key: str, value: str) -> str:
    pattern = re.compile(
        rf'(<meta\s+{attr}="{re.escape(key)}"\s+content=")[^"]*(")', re.IGNORECASE)
    return pattern.sub(lambda m: m.group(1) + value + m.group(2), page, count=1)


def render_page(page: str, name: str, query: dict | None = None) -> str:
    base = site_url()
    if base != DEFAULT_SITE_URL:
        page = page.replace(DEFAULT_SITE_URL, base)

    if name == "item.html":
        meta = _item_meta((query or {}).get("id"))
        if meta:
            title = html.escape(f"{meta['title']} fiyat analizi ve tahmini | SkinPulse")
            desc = html.escape(
                f"{meta['title']}: Steam fiyat geçmişi, 30 günlük tahmin, al/sat sinyali "
                "ve aşınma karşılaştırması. CS2 skin piyasası analitiği.")
            url = f"{base}/item.html?id={meta['id']}"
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
                page = re.sub(r'\s*<meta property="og:image:(width|height)"[^>]*>', "", page)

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
    urls = [(f"{base}/", "daily", "1.0"), (f"{base}/market.html", "hourly", "0.9")]
    # Her skin için JavaScript'siz sayfa (TR + EN) — server/seo.py
    urls += seo.sitemap_entries()
    try:
        from .db import get_connection

        with get_connection() as conn:
            for row in conn.execute("SELECT id FROM items ORDER BY id"):
                urls.append((f"{base}/item.html?id={int(row['id'])}", "daily", "0.7"))
    except Exception:
        pass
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
                "Disallow: /pros/inventory\n"
                "Disallow: /*?q=\n")


def robots_txt() -> str:
    ai = "".join(f"User-agent: {bot}\n" for bot in AI_BOTS)
    return ("User-agent: *\n" + _ROBOT_RULES + "\n"
            "# Yapay zeka tarayıcıları (AI search) - izinli\n" + ai + _ROBOT_RULES +
            f"\nSitemap: {site_url()}/sitemap.xml\n")


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}


def install(app: FastAPI) -> None:
    """Sitemap, robots.txt ve isteğe bağlı alan adı yönlendirmesi.
    install_static'ten ÖNCE çağrılmalı."""

    @app.middleware("http")
    async def canonical_host(request: Request, call_next):
        if force_site_url() and request.method in ("GET", "HEAD"):
            target = urlsplit(site_url())
            host = (request.headers.get("host") or "").split(":")[0].lower()
            path = request.url.path
            is_page = path == "/" or path.endswith(".html") or path in ("/sitemap.xml", "/robots.txt")
            if (is_page and host and host != (target.hostname or "").lower()
                    and host not in _LOCAL_HOSTS and path != "/healthz"):
                query = ("?" + request.url.query) if request.url.query else ""
                return RedirectResponse(f"{site_url()}{quote(path)}{query}", status_code=301)
        return await call_next(request)

    @app.get("/sitemap.xml", include_in_schema=False)
    def sitemap():
        return Response(sitemap_xml(), media_type="application/xml")

    @app.get("/robots.txt", include_in_schema=False)
    def robots():
        return PlainTextResponse(robots_txt())


# --------------------------------------------------
# HIZ: SÜRÜMLÜ DOSYA ADRESLERİ
# --------------------------------------------------
# Sayfadaki yerel .js/.css/görsel adreslerine içerik özeti eklenir
# (script.js -> script.js?v=1a2b3c4d). Dosya değişince adres de değişir, bu
# yüzden tarayıcı bu dosyaları 1 yıl önbellekte tutabilir (deploy.py) ve
# tekrar gelen ziyaretçi onları hiç indirmez. Yeni sürüm yayınlanınca
# değişen dosyalar kendiliğinden yeniden indirilir.

_ASSET_ATTR = re.compile(
    r'(\s(?:src|href)=")((?:images/)?[A-Za-z0-9_.-]+\.(?:js|css|png|svg|webp|jpg|jpeg|ico))(")')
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
    from .static_cache import bundle_css

    page = bundle_css(page, config.BASE_DIR)

    def repl(match):
        version = asset_version(match.group(2))
        if not version:
            return match.group(0)
        return f"{match.group(1)}{match.group(2)}?v={version}{match.group(3)}"

    return _ASSET_ATTR.sub(repl, page)


def page_response(path, name: str, request: Request, status_code: int = 200) -> HTMLResponse:
    text = path.read_text(encoding="utf-8")
    query = dict(request.query_params) if request is not None else {}
    page = version_assets(render_page(text, name, query))
    # Sayfa kısa tutulur (yeni sürüm hemen görünsün); asıl ağırlık olan
    # .js/.css dosyaları sürümlü adresle uzun süre önbellekte kalır.
    return HTMLResponse(page, status_code=status_code,
                        headers={"Cache-Control": "public, max-age=60"})


__all__ = ["install", "page_response", "render_page", "site_url", "sitemap_xml",
           "robots_txt", "analytics_snippet", "analytics_provider"]
