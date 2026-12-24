"""Tüm skinler modülü: isim çözümleme, satış özeti analizi, akıllı arama."""

from server import market_all as m


def test_parse_market_name():
    assert m.parse_market_name("★ StatTrak™ Karambit | Fade (Factory New)") == (
        "★ Karambit | Fade", "Factory New", "stattrak")
    assert m.parse_market_name("Souvenir AWP | Dragon Lore (Field-Tested)") == (
        "AWP | Dragon Lore", "Field-Tested", "souvenir")
    assert m.parse_market_name("AK-47 | Redline (Well-Worn)") == ("AK-47 | Redline", "Well-Worn", "normal")
    assert m.build_market_name("★ Karambit | Fade", "Factory New", "stattrak") == \
        "★ StatTrak™ Karambit | Fade (Factory New)"


def test_analyze_row_trend_and_forecast():
    row = {
        "h24_avg": 11.0, "h24_med": 11.0, "h24_vol": 10,
        "d7_avg": 10.8, "d7_med": 10.8, "d7_vol": 70,
        "d30_avg": 10.2, "d30_med": 10.1, "d30_min": 9.0, "d30_max": 11.5, "d30_vol": 300,
        "d90_avg": 9.5, "d90_med": 9.4, "d90_vol": 900,
        "min_price": 10.9, "quantity": 40,
    }
    result = m.analyze_row(row)
    assert result["price"] == 11.0
    assert result["change_7d"] > 0 and result["trend"] == "up"
    assert result["liquidity"] == "high"
    fc = result["forecast"]
    assert fc["confidence"] == "high"
    assert fc["d30"]["low"] < fc["d30"]["price"] < fc["d30"]["high"]
    assert fc["d30"]["trend_change"] < 0      # fiyat 30 günlük medyanın üstünde: yarı yol geri dönüş


def test_analyze_row_without_sales():
    result = m.analyze_row({"min_price": 3.0})
    assert result["price"] == 3.0
    assert result["forecast"] is None
    assert result["signal"]["key"] == "unknown"


def test_query_parsing_and_fuzzy():
    words, wear, variant = m.parse_query("st ak redline ft")
    assert wear == "Field-Tested" and variant == "stattrak"
    assert "ak47" in words and "redline" in words
    assert m.normalize("★ M4A1-S | Hyper Beast") == "m4a1s hyper beast"
    tokens = m.normalize("AWP | Asiimov").split()
    assert m._token_score("asimov", tokens, "awpasiimov") > 0      # yazım hatası
    assert m._token_score("asi", tokens, "awpasiimov") > 0         # ön ek
    assert m._token_score("dragon", tokens, "awpasiimov") == 0


def test_market_endpoints_empty(client):
    # İnternet kapalı: veri yok ama uç noktalar çökmeden boş döner.
    assert client.get("/market/status").json()["count"] == 0
    data = client.get("/market/all").json()
    assert data["total"] == 0 and data["rows"] == []
    assert client.get("/market/search", params={"q": "ak"}).json()["results"] == []
    assert client.get("/market/movers").json()["total"] == 0
    assert client.get("/market/skin", params={"name": "Yok | Yok (Field-Tested)"}).status_code == 404


def test_movers_price_range(monkeypatch):
    from server import market_all

    def row(name, price, change):
        return {"market_hash_name": name, "base_name": name, "wear": "Factory New", "wear_short": "FN",
                "variant": "normal", "image": None, "price": price, "change_7d": change, "change_30d": 0,
                "volume_30d": 100, "volume_7d": 20, "rarity_color": None, "tracked_id": None,
                "signal": {"key": "neutral"}}

    rows = [row("Ucuz", 0.6, 90), row("Orta", 25, 40), row("Pahalı", 900, -20)]
    monkeypatch.setattr(market_all, "_load_index", lambda: None)
    monkeypatch.setitem(market_all._state, "rows", rows)

    everything = market_all.movers(limit=5)
    assert everything["gainers"][0]["market_hash_name"] == "Orta"     # 3$ altı öne çıkarılmaz
    cheap = market_all.movers(limit=5, list_max=1)                     # kullanıcı isterse görünür
    assert [r["market_hash_name"] for r in cheap["gainers"]] == ["Ucuz"]

    ranged = market_all.movers(limit=5, list_min=10, list_max=100)
    names = {r["market_hash_name"] for r in ranged["gainers"] + ranged["losers"] + ranged["most_traded"]}
    assert names == {"Orta"}
    assert ranged["total"] == 3          # genel sayılar değişmez


def test_history_and_compare_for_any_skin(client):
    # Takip edilmeyen bir skin: Steam çerezi yok -> Skinport dönem ortalamalarıyla grafik.
    from server.db import get_connection
    names = ["AK-47 | Slate (Field-Tested)", "AWP | Atheris (Field-Tested)"]
    with get_connection() as conn:
        for i, name in enumerate(names):
            base, wear, variant = m.parse_market_name(name)
            conn.execute("""
                INSERT OR REPLACE INTO market_items (market_hash_name, base_name, wear, variant,
                    min_price, quantity, h24_avg, h24_med, h24_vol, d7_avg, d7_med, d7_vol,
                    d30_avg, d30_med, d30_min, d30_max, d30_vol, d90_avg, d90_med, d90_vol, updated_at)
                VALUES (?, ?, ?, ?, ?, 10, ?, ?, 5, ?, ?, 40, ?, ?, ?, ?, 150, ?, ?, 400, '2026-01-01')
            """, (name, base, wear, variant, 3.0 + i, 3.2 + i, 3.2 + i, 3.1 + i, 3.1 + i,
                  3.0 + i, 3.0 + i, 2.5 + i, 3.4 + i, 2.6 + i, 2.6 + i))
        m._meta_set(conn, "market_fetched_at", "test-history")
    try:
        data = client.get("/market/history", params={"ref": names[0], "days": 90}).json()
        assert data["source"] == "skinport_avg"
        assert data["data_points"] >= 3
        assert data["first_price"] < data["last_price"]
        assert len(data["daily_prices"]) == data["data_points"]

        short = client.get("/market/history", params={"ref": names[0], "days": 7}).json()
        assert short["data_points"] == 2

        cmp = client.get("/market/compare", params={"ref": names, "days": 90}).json()
        assert [i["name"] for i in cmp["items"]] == names
        assert cmp["best_performer"] in names
        assert cmp["items"][0]["daily_prices"][0]["change_percent"] == 0

        assert client.get("/market/history", params={"ref": "Yok | Yok (Field-Tested)"}).status_code == 404
        assert client.get("/market/compare", params={"ref": [names[0], names[0]]}).status_code == 400
    finally:
        with get_connection() as conn:
            conn.execute("DELETE FROM market_items")
            m._meta_set(conn, "market_fetched_at", "test-history-done")
        m._load_index(True)


def test_market_prices_batch(client):
    # Birden çok skinin fiyatı tek istekte; bilinmeyen isimler atlanır.
    from server.db import get_connection
    names = ["AK-47 | Slate (Minimal Wear)", "AWP | Atheris (Minimal Wear)"]
    with get_connection() as conn:
        for i, name in enumerate(names):
            base, wear, variant = m.parse_market_name(name)
            conn.execute("""
                INSERT OR REPLACE INTO market_items (market_hash_name, base_name, wear, variant,
                    min_price, quantity, h24_avg, h24_med, h24_vol, d7_avg, d7_med, d7_vol,
                    d30_avg, d30_med, d30_min, d30_max, d30_vol, d90_avg, d90_med, d90_vol, updated_at)
                VALUES (?, ?, ?, ?, ?, 10, ?, ?, 5, ?, ?, 40, ?, ?, ?, ?, 150, ?, ?, 400, '2026-01-01')
            """, (name, base, wear, variant, 5.0 + i, 5.2 + i, 5.2 + i, 5.0 + i, 5.0 + i,
                  4.8 + i, 4.8 + i, 4.5 + i, 5.4 + i, 4.6 + i, 4.6 + i))
        m._meta_set(conn, "market_fetched_at", "test-prices")
    try:
        data = client.get("/market/prices", params={"name": names + ["Yok | Yok (Field-Tested)"]}).json()
        assert set(data["prices"]) == set(names)
        assert data["prices"][names[0]]["price"] == 5.2
        assert "change_7d" in data["prices"][names[1]]
        assert client.get("/market/prices").status_code == 422
        too_many = client.get("/market/prices", params={"name": [f"x{i}" for i in range(61)]})
        assert too_many.status_code == 422
    finally:
        with get_connection() as conn:
            conn.execute("DELETE FROM market_items")
            m._meta_set(conn, "market_fetched_at", "test-prices-done")
        m._load_index(True)
