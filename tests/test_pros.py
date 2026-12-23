"""E-sporcu envanterleri: katalog, SteamID çözümleme, envanter değerleme, hata yolları."""

import json

import pytest

from server import pros, market_all as m
from server.pro_data import PROS, TEAMS


class FakeResponse:
    def __init__(self, status=200, data=None, text=""):
        self.status_code = status
        self._data = data
        self.text = text if text else json.dumps(data) if data is not None else ""
        self.ok = 200 <= status < 300

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


INVENTORY = {
    "success": 1,
    "assets": [
        {"classid": "1", "instanceid": "0", "amount": "1"},
        {"classid": "2", "instanceid": "0", "amount": "1"},
        {"classid": "2", "instanceid": "0", "amount": "1"},
        {"classid": "3", "instanceid": "0", "amount": "1"},
    ],
    "descriptions": [
        {"classid": "1", "instanceid": "0", "market_hash_name": "AK-47 | Redline (Field-Tested)",
         "name": "AK-47 | Redline", "marketable": 1, "tradable": 1, "icon_url": "abc",
         "tags": [{"category": "Type", "localized_tag_name": "Rifle"},
                  {"category": "Rarity", "color": "d32ce6"}]},
        {"classid": "2", "instanceid": "0", "market_hash_name": "Glock-18 | Fade (Factory New)",
         "name": "Glock-18 | Fade", "marketable": 1, "tradable": 1, "icon_url": "def",
         "tags": [{"category": "Type", "localized_tag_name": "Pistol"}]},
        {"classid": "3", "instanceid": "0", "market_hash_name": "Service Medal",
         "name": "Service Medal", "marketable": 0, "tradable": 0,
         "tags": [{"category": "Type", "localized_tag_name": "Collectible"}]},
    ],
    "total_inventory_count": 4,
}


@pytest.fixture
def prices(client, monkeypatch):
    monkeypatch.setattr(pros, "_ensure_prices", lambda: None)
    monkeypatch.setitem(m._state, "by_name", {
        "AK-47 | Redline (Field-Tested)": {"market_hash_name": "AK-47 | Redline (Field-Tested)",
                                           "price": 40.0, "change_7d": 10.0, "signal": {"key": "cheap"}},
        "Glock-18 | Fade (Factory New)": {"market_hash_name": "Glock-18 | Fade (Factory New)",
                                          "price": 1000.0, "change_7d": -2.0, "signal": {"key": "neutral"}},
    })
    monkeypatch.setitem(m._state, "bases", {})
    monkeypatch.setitem(m._state, "catalog", {})
    with pros.get_connection() as conn:
        conn.execute("DELETE FROM pro_inventory_cache")
        conn.execute("DELETE FROM steam_vanity_cache")
    pros._state["blocked_until"] = 0.0
    pros._state["last_call"] = 0.0
    monkeypatch.setattr(pros, "STEAM_GAP_SECONDS", 0)


def test_pro_data_shape():
    assert len(TEAMS) == 10 and len(PROS) == 50
    team_ids = {t["id"] for t in TEAMS}
    assert all(p["team_id"] in team_ids for p in PROS)
    ids = [p["id"] for p in PROS]
    assert len(ids) == len(set(ids))
    for p in PROS:
        assert p["skins"], p["name"]
        for base, wear, _ in p["skins"]:
            assert " | " in base
            assert wear in pros.WEAR_FULL
        assert p["steam_id"] is None or pros._ID64_RE.match(p["steam_id"])


def test_resolve_steam_id_formats(prices, monkeypatch):
    sid = "76561198000000001"
    assert pros.resolve_steam_id(sid) == sid
    assert pros.resolve_steam_id(f"https://steamcommunity.com/profiles/{sid}/inventory") == sid
    calls = []

    def fake_get(url, params=None, timeout=20):
        calls.append(url)
        return FakeResponse(text=f"<profile><steamID64>{sid}</steamID64></profile>")

    monkeypatch.setattr(pros, "_steam_get", fake_get)
    assert pros.resolve_steam_id("https://steamcommunity.com/id/TestUser/") == sid
    assert pros.resolve_steam_id("testuser") == sid   # önbellekten
    assert len(calls) == 1
    with pytest.raises(pros.InventoryError):
        pros.resolve_steam_id("bu bir profil değil!!")


def test_pros_endpoint(client, prices):
    data = client.get("/pros").json()
    assert len(data["pros"]) == len(PROS)
    first = data["pros"][0]
    assert first["skins"][0]["slot"] == "knife"
    assert "loadout_value" in first and data["checked_at"]
    assert any(len(p["pros"]) > 1 for p in data["popular"])
    assert len(data["teams"]) == 10 and data["teams"][0]["rank"] == 1
    assert all(len(t["players"]) == 5 for t in data["teams"])


def test_inventory_valuation(client, prices, monkeypatch):
    sid = "76561198000000002"

    def fake_get(url, params=None, timeout=20):
        if "xml" in url:
            return FakeResponse(text="<profile><steamID><![CDATA[Tester]]></steamID></profile>")
        return FakeResponse(data=INVENTORY)

    monkeypatch.setattr(pros, "_steam_get", fake_get)
    data = client.get("/pros/inventory", params={"profile": sid}).json()
    assert data["profile"]["persona"] == "Tester"
    assert data["total_value"] == 2040.0
    assert data["item_count"] == 4 and data["unpriced_count"] == 1
    assert data["items"][0]["market_hash_name"] == "Glock-18 | Fade (Factory New)"
    assert data["items"][0]["count"] == 2
    assert data["breakdown"][0]["group"] == "pistol"

    # ikinci istek önbellekten (Steam'e gitmez)
    monkeypatch.setattr(pros, "_steam_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call")))
    again = client.get("/pros/inventory", params={"profile": sid}).json()
    assert again["total_value"] == 2040.0


def test_private_inventory(client, prices, monkeypatch):
    def fake_get(url, params=None, timeout=20):
        if "xml" in url:
            return FakeResponse(text="<profile></profile>")
        return FakeResponse(status=403, data=None)

    monkeypatch.setattr(pros, "_steam_get", fake_get)
    r = client.get("/pros/inventory", params={"profile": "76561198000000003"})
    assert r.status_code == 403 and r.json()["code"] == "private"


def test_rate_limit_returns_stale_cache(client, prices, monkeypatch):
    sid = "76561198000000004"
    monkeypatch.setattr(pros, "_steam_get",
                        lambda url, params=None, timeout=20: FakeResponse(text="<p></p>") if "xml" in url
                        else FakeResponse(data=INVENTORY))
    client.get("/pros/inventory", params={"profile": sid})
    with pros.get_connection() as conn:
        conn.execute("UPDATE pro_inventory_cache SET fetched_at = '2000-01-01T00:00:00+00:00'")

    def limited(*a, **k):
        raise pros.InventoryError("rate_limited", "Steam engelledi.", 429)

    monkeypatch.setattr(pros, "_steam_get", limited)
    data = client.get("/pros/inventory", params={"profile": sid}).json()
    assert data["stale"] is True and data["total_value"] == 2040.0

    r = client.get("/pros/inventory", params={"profile": "76561198000000005"})
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"


def test_doppler_phase_prices(client, prices):
    def entry(version, price):
        return {"market_hash_name": "★ Karambit | Doppler (Factory New)", "version": version,
                "last_24_hours": {"avg": price, "median": price, "volume": 3},
                "last_7_days": {"avg": price, "median": price, "volume": 20},
                "last_30_days": {"avg": price, "median": price, "min": price * .9, "max": price * 1.1, "volume": 80},
                "last_90_days": {"avg": price, "median": price, "volume": 240}}

    assert pros.store_versions([entry("Ruby", 5000.0), entry("Phase 2", 1200.0)], "2026-12-11T00:00:00+00:00") == 2
    row, approx = pros._version_row("★ Karambit | Doppler (Factory New)", "Ruby")
    assert row["price"] > 3000 and approx is False
    row, approx = pros._version_row("★ Karambit | Doppler (Factory New)", None)
    assert row["price"] < 2000 and approx is True
    skin = pros._skin_entry("★ Karambit | Doppler", "FN", "Phase 2")
    assert skin["price"] and skin["price"] < 2000 and not skin["price_approx"]
    with pros.get_connection() as conn:
        conn.execute("DELETE FROM skin_versions")


DEEP_INVENTORY = {
    "success": 1,
    "assets": [
        {"assetid": "11", "classid": "1", "instanceid": "0", "amount": "1"},
        {"assetid": "12", "classid": "4", "instanceid": "0", "amount": "1"},
        {"assetid": "13", "classid": "5", "instanceid": "0", "amount": "1"},
    ],
    "descriptions": [
        {"classid": "1", "instanceid": "0", "market_hash_name": "AK-47 | Redline (Field-Tested)",
         "name": "AK-47 | Redline", "marketable": 1, "tradable": 1, "icon_url": "abc",
         "descriptions": [{"type": "html", "value": "<br><div id=\"sticker_info\"><img src=\"x\"><br>Sticker: Crown (Foil), Titan | Katowice 2014</div>"}],
         "fraudwarnings": ["Name Tag: ''Kırmızı''"],
         "tags": [{"category": "Type", "localized_tag_name": "Rifle"},
                  {"category": "Weapon", "localized_tag_name": "AK-47"},
                  {"category": "Exterior", "localized_tag_name": "Field-Tested"},
                  {"category": "ItemSet", "localized_tag_name": "The Phoenix Collection"},
                  {"category": "Rarity", "localized_tag_name": "Classified", "color": "d32ce6"}]},
        {"classid": "4", "instanceid": "0", "market_hash_name": "StatTrak™ M4A4 | Howl (Minimal Wear)",
         "name": "StatTrak™ M4A4 | Howl", "marketable": 1, "tradable": 0, "icon_url": "ghi",
         "owner_descriptions": [{"type": "html", "value": "Tradable/Marketable After Dec 20, 2026 (7:00:00) GMT"}],
         "tags": [{"category": "Type", "localized_tag_name": "Rifle"},
                  {"category": "Weapon", "localized_tag_name": "M4A4"},
                  {"category": "Quality", "localized_tag_name": "StatTrak™"},
                  {"category": "Exterior", "localized_tag_name": "Minimal Wear"},
                  {"category": "Rarity", "localized_tag_name": "Contraband", "color": "e4ae39"}]},
        {"classid": "5", "instanceid": "0", "market_hash_name": "Sticker | Cheap",
         "name": "Sticker | Cheap", "marketable": 1, "tradable": 1,
         "tags": [{"category": "Type", "localized_tag_name": "Sticker"}]},
    ],
    "asset_properties": [
        {"appid": 730, "contextid": "2", "assetid": "11", "asset_properties": [
            {"propertyid": 1, "int_value": "661", "name": "Pattern Template"},
            {"propertyid": 2, "float_value": "0.1512", "name": "Wear Rating"}]},
    ],
}


def _row(name, price, ch7, ch30, signal, liq="high", vol=8.0, f30=0.0):
    return {"market_hash_name": name, "price": price, "change_24h": 0.5, "change_7d": ch7, "change_30d": ch30,
            "signal": {"key": signal}, "liquidity": liq, "volatility": vol, "volume_30d": 300,
            "avg_90d": price * 0.9, "forecast": {"d7": {"change": f30 / 4}, "d30": {"change": f30, "price": price},
                                                "confidence": "medium"}}


def test_deep_inventory_analysis(client, prices, monkeypatch):
    monkeypatch.setitem(m._state, "by_name", {
        "AK-47 | Redline (Field-Tested)": _row("AK-47 | Redline (Field-Tested)", 40.0, 10.0, 25.0, "expensive", f30=-4),
        "StatTrak™ M4A4 | Howl (Minimal Wear)": _row("StatTrak™ M4A4 | Howl (Minimal Wear)", 5000.0, -2.0, -25.0,
                                                    "cheap", liq="low", vol=30.0, f30=5),
        "Sticker | Cheap": _row("Sticker | Cheap", 0.1, 1.0, 1.0, "neutral"),
    })
    sid = "76561198000000009"
    monkeypatch.setattr(pros, "_steam_get",
                        lambda url, params=None, timeout=20: FakeResponse(text="<p></p>") if "xml" in url
                        else FakeResponse(data=DEEP_INVENTORY))
    d = client.get("/pros/inventory", params={"profile": sid}).json()
    by = {i["market_hash_name"]: i for i in d["items"]}
    ak = by["AK-47 | Redline (Field-Tested)"]
    assert ak["float"] == 0.1512 and ak["patterns"] == [661]
    assert 0 <= ak["float_rank"] < 5          # FT aralığının en iyi ucu
    assert ak["stickers"] == ["Crown (Foil)", "Titan | Katowice 2014"]
    assert ak["name_tag"] == "Kırmızı" and ak["collection"] == "The Phoenix Collection"
    assert ak["advice"]["action"] == "sell"
    howl = by["StatTrak™ M4A4 | Howl (Minimal Wear)"]
    assert howl["variant"] == "stattrak" and howl["rarity"] == "Contraband"
    assert howl["trade_lock"] == "2026-12-20"
    assert howl["advice"]["action"] == "hold"
    pf = d["portfolio"]
    assert pf["value"]["now"] == d["total_value"]
    assert pf["value"]["net_steam"] < pf["value"]["now"]
    assert pf["concentration"]["top1"] > 95 and pf["risk"]["level"] in ("medium", "high")
    assert pf["extras"]["locked_count"] == 1 and pf["extras"]["stickers"] == 2
    assert pf["extras"]["stattrak_count"] == 1
    assert pf["sell_ideas"][0]["market_hash_name"].startswith("AK-47")
    assert pf["gainers_7d"][0]["market_hash_name"].startswith("AK-47")
    assert pf["losers_7d"][0]["market_hash_name"].startswith("StatTrak")
    assert any(w["key"] == "M4A4" for w in pf["by_weapon"])
    assert d["has_floats"] is True
    assert len(d["value_history"]) == 1 and d["value_history"][0]["value"] == d["total_value"]


def test_float_rank_and_props():
    from server import inventory_insights as ii
    assert ii.float_rank(0.07, "Minimal Wear") == 0
    assert ii.float_rank(0.0, "Factory New") == 0
    assert ii.asset_props({"asset_properties": [{"assetid": "1", "asset_properties": [
        {"name": "Wear Rating", "float_value": "2"}]}]}) == {}


def test_outlier_change_ignored_in_portfolio():
    from server import inventory_insights as ii
    items = [{"market_hash_name": "A", "total": 30.0, "price": 30.0, "count": 1, "change_7d": 23627.0},
             {"market_hash_name": "B", "total": 70.0, "price": 70.0, "count": 1, "change_7d": 10.0}]
    pf = ii.portfolio(items)
    assert pf["gainers_7d"][0]["market_hash_name"] == "B"
    assert 90 < pf["value"]["d7"] < 100
    assert 0 < pf["value"]["change_7d"] < 10


def test_popular_skin_shows_the_price_range(monkeypatch):
    """Biri Ruby, diğeri Faz 3 kullanıyorsa ilk oyuncunun fiyatı herkesinmiş gibi yazılmaz."""
    from server import pros
    prices = {"Ruby": 7000.0, "Phase 3": 1000.0}
    monkeypatch.setattr(pros, "_ensure_prices", lambda: None)
    monkeypatch.setattr(pros, "PROS", [{"id": n, "name": n, "team": "T", "country": "TR", "role": "awp",
                                        "skins": [("K", "FN", note)]} for n, note in (("a", "Ruby"), ("b", "Phase 3"))])
    monkeypatch.setattr(pros, "_skin_entry", lambda b, w, n: {
        "base_name": b, "image": None, "rarity_color": None, "open_name": b, "slot": "knife", "price": prices[n], "change_7d": None})
    top = pros.pro_list()["popular"][0]
    assert (top["price_min"], top["price_max"]) == (1000.0, 7000.0)
