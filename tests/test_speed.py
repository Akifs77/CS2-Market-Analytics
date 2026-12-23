"""Hız: sıkıştırma, sürümlü dosya önbelleği, cevap önbelleği, tek skin kataloğu."""

import re

from server import speed
from server.routes import catalog


def test_text_responses_are_gzipped(client):
    r = client.get("/script.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"
    page = client.get("/market.html", headers={"Accept-Encoding": "gzip"})
    assert page.headers.get("content-encoding") == "gzip"


def test_images_are_not_gzipped(client):
    r = client.get("/images/awp-asiimov.webp", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert "content-encoding" not in r.headers
    assert "max-age=86400" in r.headers["cache-control"]


def test_pages_get_versioned_assets_with_long_cache(client):
    page = client.get("/market.html").text
    match = re.search(r'src="script\.js\?v=([0-9a-f]{10})"', page)
    assert match, "script.js sürümlü adresle gelmeli"
    # Yerel stil dosyaları tek, sürümlü bir pakete toplanır (sıra korunur).
    assert re.search(r'href="/sp-bundle\.css\?v=[0-9a-f]{10}&amp;f=style\.css~theme\.css~', page)
    # Dış adresler (CDN, Google Fonts) değişmez.
    assert "https://cdn.jsdelivr.net/npm/chart.js@" in page
    versioned = client.get(f"/script.js?v={match.group(1)}")
    assert "immutable" in versioned.headers["cache-control"]
    # Yanlış/eski sürüm uzun önbelleğe alınmaz.
    wrong = client.get("/script.js?v=0000000000")
    assert "immutable" not in wrong.headers["cache-control"]
    plain = client.get("/script.js")
    assert "immutable" not in plain.headers["cache-control"]


def test_index_uses_webp_images(client):
    # Tanıtım sayfası artık yerel skin görseli kullanmıyor (canlı tahta Steam görsellerini
    # tembel yükler); yerel görseller config.js'te webp olarak kalır.
    page = client.get("/").text
    assert "awp-asiimov.png" not in page
    config = client.get("/config.js").text
    assert "images/awp-asiimov.webp" in config and "awp-asiimov.png" not in config


def test_response_cache_reuses_until_data_changes(monkeypatch):
    calls = []

    @speed.cached(ttl=60)
    def heavy(days=30):
        calls.append(days)
        return {"days": days, "n": len(calls)}

    speed.clear()
    stamp = ["a"]
    monkeypatch.setattr(speed, "data_stamp", lambda: stamp[0])
    assert heavy(days=30)["n"] == 1
    assert heavy(days=30)["n"] == 1          # önbellekten
    assert heavy(days=7)["n"] == 2           # farklı argüman
    stamp[0] = "b"                            # veri değişti
    assert heavy(days=30)["n"] == 3


def test_data_stamp_changes_on_new_price(client):
    from server.db import get_connection

    before = speed.data_stamp()
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO items (name, wear, price, change) VALUES ('Hız Testi | Skin', 'Field-Tested', 1, '0%')")
        new_id = cur.lastrowid
    try:
        assert speed.data_stamp() != before
        middle = speed.data_stamp()
        with get_connection() as conn:   # yerinde düzenleme (sayı değişmez)
            conn.execute("UPDATE items SET name = 'Hız Testi | Yeni' WHERE id = ?", (new_id,))
        assert speed.data_stamp() != middle
    finally:
        with get_connection() as conn:
            conn.execute("DELETE FROM items WHERE id = ?", (new_id,))


def test_catalog_skin_endpoint(client, monkeypatch):
    monkeypatch.setitem(catalog._state, "skins", {
        "awp | asiimov": catalog._slim({
            "name": "AWP | Asiimov", "min_float": 0.18, "max_float": 1.0,
            "rarity": {"name": "Covert", "color": "#eb4b4b"},
            "collections": [{"name": "The Phoenix Collection", "id": "x"}],
            "crates": [], "wears": [{"name": "Field-Tested"}], "paint_index": "279",
            "description": "çok uzun metin" * 50,
        })
    })
    monkeypatch.setitem(catalog._state, "at", 10**12)
    r = client.get("/catalog/skin", params={"name": "AWP | Asiimov"})
    assert r.status_code == 200
    body = r.json()
    assert body["rarity"]["name"] == "Covert"
    assert body["collections"] == [{"name": "The Phoenix Collection"}]
    assert "description" not in body
    assert client.get("/catalog/skin", params={"name": "Yok | Böyle"}).status_code == 404


def test_css_bundle_keeps_order_and_content(client):
    page = client.get("/market.html").text
    match = re.search(r'href="/(sp-bundle\.css\?v=[0-9a-f]{10}&amp;f=[^"]+)"', page)
    assert match
    url = match.group(1).replace("&amp;", "&")
    names = url.split("f=")[1].split("~")
    assert names[0] == "style.css" and "sp-ui.css" in names and "hesap.css" in names
    assert names.index("theme.css") < names.index("sp-ui.css") < names.index("sp-polish.css")
    assert 'href="style.css' not in page and 'href="sp-ui.css' not in page
    r = client.get("/" + url, headers={"Accept-Encoding": "br, gzip"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")
    assert "immutable" in r.headers["cache-control"]
    assert r.headers.get("content-encoding") == "br"
    body = r.text.replace("\r\n", "\n")
    first = open("style.css", encoding="utf-8").read().strip()[:200]
    last = open("hesap.css", encoding="utf-8").read().strip()[-200:]
    assert first in body and last in body
    assert body.index("---- style.css") < body.index("---- sp-ui.css")


def test_css_bundle_rejects_bad_names(client):
    assert client.get("/sp-bundle.css?f=../main.py").status_code == 404
    assert client.get("/sp-bundle.css?f=style.css~nope.css").status_code == 404
    assert client.get("/sp-bundle.css").status_code == 404
    assert client.get("/sp-bundle.css?f=main.py~style.css").status_code == 404


def test_static_files_brotli_and_etag(client):
    r = client.get("/script.js", headers={"Accept-Encoding": "gzip, deflate, br"})
    assert r.headers.get("content-encoding") == "br"
    assert "Accept-Encoding" in r.headers.get("vary", "")
    etag = r.headers["etag"]
    again = client.get("/script.js", headers={"Accept-Encoding": "br", "If-None-Match": etag})
    assert again.status_code == 304
    plain = client.get("/script.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert plain.content == open("script.js", "rb").read()


def test_css_bundle_can_be_turned_off(client, monkeypatch):
    monkeypatch.setenv("CS2_NO_CSS_BUNDLE", "1")
    page = client.get("/market.html").text
    assert "sp-bundle.css" not in page
    assert re.search(r'href="style\.css\?v=[0-9a-f]{10}"', page)
