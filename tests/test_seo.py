"""Arama motoru / yapay zeka görünürlüğü: skin sayfaları, llms.txt, robots, sitemap."""

import json
import re

import pytest

from server import seo, site


def _row(name, wear, variant="normal", price=10.0, vol=50, tracked=None):
    return {"market_hash_name": f"{name} ({wear})", "base_name": name, "wear": wear,
            "variant": variant, "price": price, "change_7d": 2.5, "change_30d": -4.0,
            "volume_30d": vol, "listings": 12, "importance": 1.0, "tracked_id": tracked,
            "forecast": {"d30": {"change": 3.1, "low": 8.0, "high": 12.0}, "confidence": "medium"}}


@pytest.fixture()
def fake_market(monkeypatch):
    catalog = {
        "AK-47 | Redline": {"weapon": "AK-47", "category": "Rifles", "rarity": "Classified",
                            "rarity_color": "#d32ce6", "image": "https://example.com/redline.png",
                            "min_float": 0.1, "max_float": 0.7, "collection": "The Phoenix Collection",
                            "crate": "Operation Phoenix Weapon Case", "stattrak": 1, "souvenir": 0},
        "AK-47 | Fire <Serpent>": {"weapon": "AK-47", "category": "Rifles", "rarity": "Covert",
                                   "min_float": 0.06, "max_float": 0.76},
        "★ Karambit | Doppler": {"weapon": "Karambit", "category": "Knives", "rarity": "Covert",
                                 "min_float": 0.0, "max_float": 0.08},
    }
    bases = {
        "AK-47 | Redline": {"base_name": "AK-47 | Redline", "importance": 5, "variants": [
            _row("AK-47 | Redline", "Field-Tested", price=23.64, vol=264),
            _row("AK-47 | Redline", "Minimal Wear", price=94.02, vol=45, tracked=7),
            _row("AK-47 | Redline", "Field-Tested", variant="stattrak", price=52.81, vol=48),
        ]},
        "AK-47 | Fire <Serpent>": {"base_name": "AK-47 | Fire <Serpent>", "importance": 3, "variants": [
            _row("AK-47 | Fire <Serpent>", "Field-Tested", price=700.0, vol=20)]},
        "★ Karambit | Doppler": {"base_name": "★ Karambit | Doppler", "variants": [],
                                 "info": catalog["★ Karambit | Doppler"]},
    }
    state = {"bases": bases, "catalog": catalog, "loaded_at": object()}
    monkeypatch.setattr(seo, "_load", lambda: state)
    monkeypatch.setattr(seo, "_updated_at", lambda: "2026-12-12T10:00:00+00:00")
    monkeypatch.setattr(seo, "_fx_rate", lambda: 36.0)
    seo._index["stamp"] = None
    seo._pages.clear()
    for name in ("CS2_SITE_URL", "CS2_GOOGLE_VERIFY", "CS2_BING_VERIFY"):
        monkeypatch.delenv(name, raising=False)
    yield state
    seo._index["stamp"] = None
    seo._pages.clear()


def _ld_blocks(page):
    return [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page)]


def test_slugify():
    assert seo.slugify("AK-47 | Redline") == "ak-47-redline"
    assert seo.slugify("★ StatTrak™ Karambit | Doppler") == "stattrak-karambit-doppler"
    assert seo.slugify("M4A4 | 龍王 (Dragon King)") == "m4a4-dragon-king"
    assert seo.slugify("") == "skin"


def test_skin_page_is_readable_without_js(client, fake_market):
    r = client.get("/skin/ak-47-redline")
    assert r.status_code == 200
    page = r.text
    assert "<h1>AK-47 | Redline</h1>" in page
    assert "$23.64" in page and "$94.02" in page and "StatTrak™" in page
    assert "≈ ₺" in page                                  # TR sayfada TL karşılığı
    assert '<link rel="canonical" href="https://cs2-market-analytics.onrender.com/skin/ak-47-redline">' in page
    assert 'hreflang="en" href="https://cs2-market-analytics.onrender.com/en/skin/ak-47-redline"' in page
    assert "/item.html?id=7" in page                      # takip edilen sürüm detay sayfasına gider
    assert "/en/skin/ak-47-fire-serpent" not in page and "/skin/ak-47-fire-serpent" in page  # iç bağlantı
    types = {b["@type"] for b in _ld_blocks(page)}
    assert {"BreadcrumbList", "Product", "FAQPage"} <= types
    product = next(b for b in _ld_blocks(page) if b["@type"] == "Product")
    assert product["offers"]["lowPrice"] == 23.64 and product["offers"]["priceCurrency"] == "USD"


def test_english_page_and_escaping(client, fake_market):
    page = client.get("/en/skin/ak-47-fire-serpent").text
    assert '<html lang="en">' in page
    assert "Fire &lt;Serpent&gt;" in page and "<Serpent>" not in page
    assert "How much is" in page


def test_skin_page_redirect_404_and_noindex(client, fake_market):
    r = client.get("/skin/AK-47-Redline", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/skin/ak-47-redline"
    assert client.get("/skin/yok-boyle-skin").status_code == 404
    doppler = client.get("/skin/karambit-doppler").text      # fiyat verisi yok
    assert 'content="noindex, follow"' in doppler


def test_hub_and_search(client, fake_market):
    page = client.get("/skins").text
    assert "Tüm CS2 skin fiyatları" in page
    assert 'href="/skin/ak-47-redline"' in page and 'id="w-ak-47"' in page
    en = client.get("/en/skins").text
    assert 'href="/en/skin/ak-47-redline"' in en
    search = client.get("/skins", params={"q": "redline"}).text
    assert 'content="noindex, follow"' in search


def test_llms_txt(client, fake_market):
    text = client.get("/llms.txt").text
    assert text.startswith("# SkinPulse\n\n> ")
    assert "/en/skin/ak-47-redline" in text and "/sitemap.xml" in text


def test_robots_allows_ai_bots_and_sitemap_lists_skins(client, fake_market):
    robots = client.get("/robots.txt").text
    for bot in ("GPTBot", "OAI-SearchBot", "ClaudeBot", "PerplexityBot", "Google-Extended"):
        assert f"User-agent: {bot}" in robots
    assert "Disallow: /assistant/" in robots.split("# Yapay zeka")[1]
    sm = client.get("/sitemap.xml").text
    assert "<loc>https://cs2-market-analytics.onrender.com/en/skin/ak-47-redline</loc>" in sm
    assert "<lastmod>2026-12-12</lastmod>" in sm
    assert "karambit-doppler" not in sm                     # fiyatı olmayan sayfa listelenmez


def test_verification_meta_on_pages(client, fake_market, monkeypatch):
    monkeypatch.setenv("CS2_GOOGLE_VERIFY", "abcDEF123_-x")
    monkeypatch.setenv("CS2_BING_VERIFY", 'bad"><script>')
    page = client.get("/").text
    assert '<meta name="google-site-verification" content="abcDEF123_-x">' in page
    assert "msvalidate.01" not in page
    seo._pages.clear()
    assert "google-site-verification" in client.get("/skin/ak-47-redline").text


def test_custom_domain_on_skin_pages(client, fake_market, monkeypatch):
    monkeypatch.setenv("CS2_SITE_URL", "https://skinpulse.example")
    page = client.get("/en/skin/ak-47-redline").text
    assert '<link rel="canonical" href="https://skinpulse.example/en/skin/ak-47-redline">' in page


def test_landing_has_structured_data_and_skins_link(client):
    page = client.get("/").text
    types = {b["@type"] for b in _ld_blocks(page)}
    assert {"WebSite", "Organization", "FAQPage"} <= types
    assert 'href="/skins"' in page and 'id="sss"' in page


def test_indexnow_key(monkeypatch):
    monkeypatch.setenv("CS2_INDEXNOW_KEY", "short")
    assert seo.indexnow_key() is None
    monkeypatch.setenv("CS2_INDEXNOW_KEY", "a1b2c3d4e5f6a7b8")
    assert seo.indexnow_key() == "a1b2c3d4e5f6a7b8"
