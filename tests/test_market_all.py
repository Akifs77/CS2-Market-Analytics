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
    assert fc["d30"]["change"] > 0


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

    rows = [row("Ucuz", 0.6, 110), row("Orta", 25, 40), row("Pahalı", 900, -20)]
    monkeypatch.setattr(market_all, "_load_index", lambda: None)
    monkeypatch.setitem(market_all._state, "rows", rows)

    everything = market_all.movers(limit=5)
    assert everything["gainers"][0]["market_hash_name"] == "Ucuz"

    ranged = market_all.movers(limit=5, list_min=10, list_max=100)
    names = {r["market_hash_name"] for r in ranged["gainers"] + ranged["losers"] + ranged["most_traded"]}
    assert names == {"Orta"}
    assert ranged["total"] == 3          # genel sayılar değişmez
