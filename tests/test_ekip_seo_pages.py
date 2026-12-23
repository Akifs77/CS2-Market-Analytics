"""Yeni arama motoru sayfaları: /en/, silah/kategori, kasalar, yönlendirme, item.html, fiyat geçmişi."""

import html
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from server import seo, seo_home, seo_landing, site
from server.db import get_connection

BASE = "https://cs2-market-analytics.onrender.com"
ROOT = Path(__file__).resolve().parent.parent


def _variant(name, wear, price, vol=50, ch7=2.5, variant="normal", **extra):
    prefix = "StatTrak™ " if variant == "stattrak" else ""
    return {"market_hash_name": f"{prefix}{name} ({wear})", "base_name": name, "wear": wear, "variant": variant,
            "price": price, "change_7d": ch7, "change_30d": -4.0, "volume_7d": 9, "volume_30d": vol, "volume_90d": vol * 3,
            "listings": 12, "importance": 1.0, "suggested_price": price, "avg_90d": price,
            "forecast": {"d30": {"change": 3.1, "low": 8.0, "high": 12.0}, "confidence": "medium"}, **extra}


@pytest.fixture()
def market(monkeypatch):
    catalog, bases = {}, {}
    for weapon, count in (("AK-47", 8), ("AWP", 7), ("AUG", 2)):
        for i in range(count):
            name = f"{weapon} | Test {i}"
            catalog[name] = {"weapon": weapon, "category": "Rifles", "rarity": "Covert", "min_float": 0.0, "max_float": 1.0,
                             "crate": "Deneme Case", "image": "https://example.com/a.png"}
            bases[name] = {"base_name": name, "importance": 10 - i, "variants": [
                _variant(name, "Field-Tested", 5.0 * (i + 1), ch7=3.0 - i),
                _variant(name, "Factory New", 20.0 * (i + 1))]}
    # Satışı olmayan, önerilen fiyatın 6 katına konmuş tek ilan "en pahalı" sayılmamalı.
    bases["AK-47 | Test 7"]["variants"].append(
        _variant("AK-47 | Test 7", "Minimal Wear", 9000.0, vol=0, volume_7d=0, volume_90d=0, suggested_price=1500.0))
    state = {"bases": bases, "catalog": catalog, "loaded_at": object()}
    case = {"market_hash_name": "Deneme Case", "kind": "case", "price": 1.5, "contents_count": 3, "ev": 2.0, "ev_ratio": 0.5,
            "change_7d": 1.0, "change_30d": 2.0, "volume_30d": 1200, "listings": 40, "image": "https://example.com/k.png",
            "first_sale_date": "2024/01/16"}
    empty = {**case, "market_hash_name": "Boş Case", "contents_count": 0}
    opening = {"key_price": 2.49, "cost": 3.99, "expected_value": 2.0, "ratio": 0.5, "profit_chance": 4.1,
               "breakdown": [{"tier": "Covert", "odds": 0.64, "count": 3, "avg": 9.0, "min": 5.0, "max": 12.0}],
               "items": [{"name": f"AK-47 | Test {i}", "tier": "Covert", "value": 5.0} for i in range(3)],
               "rare_items": [{"name": "★ Karambit", "tier": "rare", "value": 800.0}]}
    monkeypatch.setattr(seo, "_load", lambda: state)
    monkeypatch.setattr(seo, "_fx_rate", lambda: 40.0)
    monkeypatch.setattr(seo_landing, "_load_cases", lambda: {"stamp": "x", "rows": [case, empty]})
    monkeypatch.setattr(seo_landing, "_case_detail", lambda name: {"opening": opening})
    for name in ("CS2_SITE_URL", "CS2_FORCE_SITE_URL"):
        monkeypatch.delenv(name, raising=False)
    seo._index["stamp"] = None
    seo._pages.clear()
    yield state
    seo._index["stamp"] = None
    seo._pages.clear()


def _head(page):
    head = page.split("</head>")[0]
    return {"title": html.unescape(re.search("<title>(.*?)</title>", head)[1]),
            "desc": html.unescape(re.search(r'name="description" content="([^"]*)', head)[1]),
            "canonical": (re.search(r'rel="canonical" href="([^"]*)', head) or [None, None])[1],
            "alt": dict(re.findall(r'hreflang="([^"]+)" href="([^"]+)"', head)),
            "ld": [json.loads(x) for x in re.findall(r'ld\+json">(.*?)</script>', head, re.S)]}


@pytest.mark.parametrize("tr,en", [("/", "/en/"), ("/skins", "/en/skins"), ("/skins/ak-47", "/en/skins/ak-47"),
                                   ("/skins/rifles", "/en/skins/rifles"), ("/kasalar", "/en/cases"),
                                   ("/kasa/deneme-case", "/en/case/deneme-case"),
                                   ("/skin/ak-47-test-1", "/en/skin/ak-47-test-1")])
def test_page_pairs(client, market, tr, en):
    want = {"tr": BASE + tr, "en": BASE + en, "x-default": BASE + en}
    sitemap = client.get("/sitemap.xml").text
    for lang, path in (("tr", tr), ("en", en)):
        r = client.get(path)
        assert r.status_code == 200
        head = _head(r.text)
        assert head["canonical"] == BASE + path and head["alt"] == want
        assert f'<html lang="{lang}"' in r.text and "noindex" not in r.text.split("</head>")[0]
        assert len(head["title"]) <= 60 and 50 <= len(head["desc"]) <= 160
        assert r.text.count("<h1") == 1 and head["ld"]
        assert f"<loc>{BASE}{path}</loc>" in sitemap


def test_weapon_page_sorted_and_ignores_fantasy_listing(client, market):
    page = client.get("/skins/ak-47").text
    order = re.findall(r'<tr><td><a href="/skin/(ak-47-test-\d)"', page)
    assert order == [f"ak-47-test-{i}" for i in range(8)]
    assert "$9,000" not in page and "$160.00" in page
    assert "≈ ₺200" in page                                     # en ucuzu 5 $ × 40
    assert 'href="/skins/awp"' in page and "Bu hafta yükselenler" in page
    items = _head(page)["ld"][1]["mainEntity"]
    assert items["numberOfItems"] == 8 and items["itemListElement"][0]["url"] == f"{BASE}/skin/ak-47-test-0"


def test_thin_and_unknown_pages_are_not_published(client, market):
    sitemap = client.get("/sitemap.xml").text
    for path in ("/skins/aug", "/kasa/bos-case", "/skins/yok", "/en/case/yok"):
        r = client.get(path)
        assert r.status_code == 404 and "noindex" in r.text
        assert path + "<" not in sitemap
    # Sayfası olmayan silah listedeki bölümüne bağlanır.
    assert 'href="/skins#w-aug"' in client.get("/skin/aug-test-0").text
    assert 'href="/skins/ak-47"' in client.get("/skin/ak-47-test-0").text


def test_missing_data_is_503_not_404(client, monkeypatch):
    monkeypatch.setattr(seo, "_load", lambda: {"bases": {}, "catalog": {}, "loaded_at": object()})
    monkeypatch.setattr(seo_landing, "_load_cases", lambda: {"stamp": None, "rows": []})
    seo._index.update(stamp=None, by_slug={}, slug_of={}, groups=[])
    for path in ("/skin/ak-47-redline", "/skins/ak-47", "/kasalar", "/kasa/kilowatt-case"):
        r = client.get(path)
        assert r.status_code == 503 and r.headers["retry-after"]
    assert seo.popular_section("tr") == ""
    seo._index["stamp"] = None


def test_case_page_links_skins_and_api_routes_stay_json(client, market):
    page = client.get("/kasa/deneme-case").text
    assert 'href="/skin/ak-47-test-0"' in page and "$3.99" in page and "%50" in page and "%0,64" in page
    assert 'href="/kasa/deneme-case"' in client.get("/skin/ak-47-test-0").text
    assert client.get("/cases").headers["content-type"].startswith("application/json")
    assert client.get("/pros").headers["content-type"].startswith("application/json")


def test_address_spelling_redirects(client, market):
    for path, target in (("/en", "/en/"), ("/skins/", "/skins"), ("/en/skins/", "/en/skins"), ("/kasalar/", "/kasalar"),
                         ("/skin/ak-47-test-0/", "/skin/ak-47-test-0"), ("/en/market.html?a=1", "/market.html?a=1"),
                         ("/skins/AK-47", "/skins/ak-47")):
        r = client.get(path, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (301, target)
    assert site.page_path("//evil.example/") is None and site.page_path("//evil.example/a.html") is None


def test_force_site_url_covers_all_pages_but_not_api(client, market, monkeypatch):
    monkeypatch.setenv("CS2_SITE_URL", "https://skinpulse.example")
    monkeypatch.setenv("CS2_FORCE_SITE_URL", "1")
    old = {"host": "cs2-market-analytics.onrender.com"}
    for path in ("/", "/en/", "/skins", "/skins/", "/en/skins", "/skin/ak-47-test-0", "/en/skin/ak-47-test-0", "/skins/ak-47",
                 "/kasalar", "/kasa/deneme-case", "/en/cases", "/en/case/deneme-case", "/llms.txt", "/sitemap.xml"):
        r = client.get(path, headers=old, follow_redirects=False)
        want = path if path == "/en/" else path.rstrip("/") or "/"
        assert (r.status_code, r.headers["location"]) == (301, "https://skinpulse.example" + want)
    for path in ("/healthz", "/cases", "/pros", "/items", "/market/status"):
        assert client.get(path, headers=old, follow_redirects=False).status_code == 200


def test_english_home_is_really_english(client, market):
    raw = (ROOT / "index.html").read_text(encoding="utf-8")
    page = client.get("/en/").text
    assert "/en/skins?q=" in page and 'href="/en/skins"' in page
    assert not re.search(r'(?:href|src)="(?!https?:|/|#|data:|mailto:)', page)      # göreli adres /en/ altında kırılır
    turkish = [x for x in seo_home.missing_texts(raw) if re.search("[çğıöşüÇĞİÖŞÜ]", x)]
    assert not turkish, "i18n-dict.js'de karşılığı olmayan ana sayfa metinleri: " + repr(turkish)


def test_popular_block_replaces_mark(client, market):
    page = site.render_page(f"<title>x</title><body>{seo.POPULAR_MARK}</body>", "index.html")
    assert '<section class="sp-popular"' in page and seo.POPULAR_MARK not in page
    assert 'class="sp-popular-name"' in page and 'class="sp-popular-price">$5.00' in page
    assert 'href="/en/skin/' in seo.popular_section("en")


def test_item_page_status_and_canonical(client, market):
    with get_connection() as conn:
        good = conn.execute("INSERT INTO items (name, price, change, market_hash_name) VALUES (?, 1, '0', ?)",
                            ("AK-47 | Test 0", "AK-47 | Test 0 (Field-Tested)")).lastrowid
    try:
        r = client.get(f"/item.html?id={good}")
        assert r.status_code == 200 and f'rel="canonical" href="{BASE}/skin/ak-47-test-0"' in r.text
        for query, status in (("", 200), ("?id=99999999", 404), ("?id=abc", 404), ("?id=²", 404)):
            r = client.get("/item.html" + query)
            assert r.status_code == status and 'content="noindex, follow"' in r.text
        assert "item.html" not in client.get("/sitemap.xml").text
    finally:
        with get_connection() as conn:
            conn.execute("DELETE FROM items WHERE id = ?", (good,))


def test_price_history_only_claimed_when_shown(client, market):
    plain = client.get("/skin/ak-47-test-2").text
    assert "geçmişi" not in _head(plain)["title"] and "<svg" not in plain
    name = "AK-47 | Test 2 (Field-Tested)"
    today = date.today()
    with get_connection() as conn:
        conn.executemany("INSERT INTO market_snap_daily (market_hash_name, date, price, volume) VALUES (?, ?, ?, ?)",
                         [(name, (today - timedelta(days=i)).isoformat(), 10 + i, 3) for i in range(9)])
    seo._pages.clear()
    try:
        page = client.get("/skin/ak-47-test-2").text
        assert "geçmişi" in _head(page)["title"] and page.count("<svg") == 1
        assert today.strftime("%d.%m.%Y") in page and "Skinport" in page.split('id="history"')[1]
        assert "price history" in _head(client.get("/en/skin/ak-47-test-2").text)["title"]
    finally:
        with get_connection() as conn:
            conn.execute("DELETE FROM market_snap_daily WHERE market_hash_name = ?", (name,))


def test_descriptions_have_tl_and_small_images_use_small_card(client, market):
    page = client.get("/skin/ak-47-test-0").text
    assert "₺200" in _head(page)["desc"]
    assert 'name="twitter:card" content="summary"' in page
    assert 'content="summary_large_image"' in client.get("/skins").text


def test_robots_file_matches_server_and_search_is_crawlable(market):
    assert (ROOT / "robots.txt").read_text(encoding="utf-8") == site.robots_txt()
    assert "?q=" not in site.robots_txt()


def test_legal_pages_listed_only_when_present(client, market, monkeypatch):
    monkeypatch.setattr(site, "legal_pages", lambda: [])
    assert "gizlilik.html" not in client.get("/sitemap.xml").text
    seo._pages.clear()
    monkeypatch.setattr(site, "legal_pages", lambda: ["gizlilik.html", "destek.html"])
    assert f"<loc>{BASE}/gizlilik.html</loc>" in client.get("/sitemap.xml").text
    footer = client.get("/en/skins").text.split("<footer>")[1]
    assert '<a href="/gizlilik.html">Privacy</a>' in footer and '<a href="/destek.html">Support</a>' in footer
