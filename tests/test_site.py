"""Tanıtım hazırlığı: alan adı, sayaç kodu, sitemap/robots, skin sayfa başlığı."""

from server import site


def test_default_site_has_no_counter_but_track_helper(client, monkeypatch):
    for name in ("CS2_SITE_URL", "CS2_GOATCOUNTER", "CS2_UMAMI_ID", "CS2_CF_BEACON",
                 "CS2_PLAUSIBLE_DOMAIN", "CS2_FORCE_SITE_URL"):
        monkeypatch.delenv(name, raising=False)
    page = client.get("/").text
    assert "window.spTrack" in page
    assert "goatcounter.com" not in page
    assert site.DEFAULT_SITE_URL + "/" in page


def test_custom_domain_rewrites_meta_and_sitemap(client, monkeypatch):
    monkeypatch.setenv("CS2_SITE_URL", "https://skinpulse.example/")
    page = client.get("/market.html").text
    assert '<link rel="canonical" href="https://skinpulse.example/market.html">' in page
    assert "onrender.com" not in page
    robots = client.get("/robots.txt").text
    assert "Sitemap: https://skinpulse.example/sitemap.xml" in robots
    sm = client.get("/sitemap.xml")
    assert sm.headers["content-type"].startswith("application/xml")
    assert "<loc>https://skinpulse.example/market.html</loc>" in sm.text


def test_goatcounter_snippet_and_bad_values_ignored(client, monkeypatch):
    monkeypatch.setenv("CS2_GOATCOUNTER", "skinpulse")
    page = client.get("/").text
    assert 'data-goatcounter="https://skinpulse.goatcounter.com/count"' in page
    monkeypatch.setenv("CS2_GOATCOUNTER", 'x"><script>alert(1)</script>')
    page = client.get("/").text
    assert "alert(1)" not in page


def test_umami_snippet(client, monkeypatch):
    monkeypatch.delenv("CS2_GOATCOUNTER", raising=False)
    monkeypatch.setenv("CS2_UMAMI_ID", "1234abcd-0000-1111-2222-333344445555")
    page = client.get("/item.html").text
    assert 'data-website-id="1234abcd-0000-1111-2222-333344445555"' in page
    assert "cloud.umami.is/script.js" in page


def test_item_page_gets_skin_title(client):
    item = client.post("/items", json={"name": "AK-47 | Test <b>", "price": 10, "change": "+0%"}).json()
    page = client.get(f"/item.html?id={item['id']}").text
    assert "AK-47 | Test &lt;b&gt;" in page
    assert "<b>" not in page.split("</head>")[0].replace("<body", "")
    assert f'item.html?id={item["id"]}"' in page
    # bilinmeyen id: genel başlık kalır
    assert "Skin Detayı" in client.get("/item.html?id=999999").text


def test_force_site_url_redirects_other_hosts(client, monkeypatch):
    monkeypatch.setenv("CS2_SITE_URL", "https://skinpulse.example")
    monkeypatch.setenv("CS2_FORCE_SITE_URL", "1")
    r = client.get("/market.html?x=1", headers={"host": "cs2-market-analytics.onrender.com"},
                   follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["location"] == "https://skinpulse.example/market.html?x=1"
    # API ve sağlık kontrolü yönlendirilmez
    assert client.get("/healthz", headers={"host": "x.onrender.com"}).status_code == 200
    assert client.get("/items", headers={"host": "x.onrender.com"},
                      follow_redirects=False).status_code == 200
    # alan adının kendisi yönlendirilmez
    assert client.get("/", headers={"host": "skinpulse.example"},
                      follow_redirects=False).status_code == 200


def test_tracked_context_cache_reused(client):
    from server import assistant
    assistant.clear_context_cache()
    first = assistant.market_context()["items"]
    calls = []
    original = assistant._compute_tracked_items
    assistant._compute_tracked_items = lambda: calls.append(1) or original()
    try:
        assert assistant.market_context()["items"] == first
        assert calls == []
        client.post("/items", json={"name": "Yeni Skin", "price": 5, "change": "+0%"})
        assistant.market_context()
        assert calls == [1]
    finally:
        assistant._compute_tracked_items = original
