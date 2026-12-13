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
    assert re.search(r'href="style\.css\?v=[0-9a-f]{10}"', page)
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
    page = client.get("/").text
    assert "images/awp-asiimov.webp?v=" in page
    assert "awp-asiimov.png" not in page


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
