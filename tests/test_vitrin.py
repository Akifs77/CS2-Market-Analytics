"""Vitrin: ısı haritası, piyasa ruh hali, paylaşım kartı görsel adresi kontrolü."""

import random

import pytest

from server import market_all, vitrin


def _row(i, cat, price, ch7, vol7, signal="neutral"):
    return {
        "market_hash_name": f"{cat} Skin {i} (Field-Tested)", "base_name": f"{cat} | Skin {i}",
        "wear_short": "FT", "variant": "normal", "category": cat, "image": "", "rarity_color": "#fff",
        "tracked_id": None, "price": price,
        "change_24h": ch7 / 3, "change_7d": ch7, "change_30d": ch7 * 2,
        "volume_24h": max(3, vol7 // 5), "volume_7d": vol7, "volume_30d": vol7 * 3, "volume_90d": vol7 * 9,
        "signal": {"key": signal},
    }


@pytest.fixture
def fake_market(monkeypatch):
    rnd = random.Random(7)
    rows = []
    for i in range(60):
        rows.append(_row(i, "Rifles", 5 + i, rnd.uniform(-6, 10), 20 + i, "expensive" if i % 3 else "cheap"))
    for i in range(25):
        rows.append(_row(100 + i, "Knives", 300 + 10 * i, rnd.uniform(-8, 4), 6 + i % 5))
    # dışarıda kalmalı: StatTrak, fiyatsız, az satışlı, uç değişim
    st = _row(900, "Rifles", 10, 5, 50)
    st["variant"] = "stattrak"
    rows += [st, _row(901, "Rifles", None, 5, 50), _row(902, "Rifles", 10, 5, 1), _row(903, "Rifles", 10, 900, 50)]
    monkeypatch.setitem(market_all._state, "rows", rows)
    monkeypatch.setitem(market_all._state, "loaded_at", f"test-{id(rows)}")
    monkeypatch.setattr(market_all, "_load_index", lambda force=False: None)
    monkeypatch.setattr(market_all, "status", lambda: {"fetched_at": "2026-12-16T00:00:00+00:00"})
    return rows


def test_heatmap_groups_and_filters(fake_market):
    d = vitrin.heatmap("7d")
    names = {c["name"] for c in d["categories"]}
    assert names == {"Rifles", "Knives"}
    assert d["count"] == 85                      # 4 hatalı satır elendi
    total_share = sum(c["share"] for c in d["categories"])
    assert 99.5 < total_share < 100.5
    knives = next(c for c in d["categories"] if c["name"] == "Knives")
    values = [it["v"] for it in knives["items"]]
    assert values == sorted(values, reverse=True)
    assert all(not it["n"].startswith("StatTrak") for c in d["categories"] for it in c["items"])
    # kategori filtresi
    only = vitrin.heatmap("30d", "Knives")
    assert [c["name"] for c in only["categories"]] == ["Knives"]
    assert only["period"] == "30d"
    # bilinmeyen dönem 7 güne düşer
    assert vitrin.heatmap("1y")["period"] == "7d"


def test_mood_score_range_and_readings(fake_market):
    d = vitrin.mood()
    assert 0 <= d["score"] <= 100
    assert d["level"] in {"extreme_fear", "fear", "neutral", "greed", "extreme_greed"}
    keys = {c["key"] for c in d["components"]}
    assert {"breadth", "momentum", "volume", "high_end", "valuation"} <= keys
    assert set(d["readings"]) == {"24h", "7d", "30d"}
    assert all(r is None or 0 <= r["score"] <= 100 for r in d["readings"].values())


def test_mood_levels():
    assert vitrin._level(5) == "extreme_fear"
    assert vitrin._level(50) == "neutral"
    assert vitrin._level(99) == "extreme_greed"


def test_card_image_url_allowlist():
    ok = "https://community.akamai.steamstatic.com/economy/image/abc/512fx384f"
    assert vitrin.allowed_image_url(ok)
    for bad in (
        "http://community.akamai.steamstatic.com/economy/image/abc",
        "https://evil.com/economy/image/abc",
        "https://steamstatic.com.evil.com/economy/image/abc",
        "https://community.akamai.steamstatic.com/other/abc",
        "https://user@community.akamai.steamstatic.com/economy/image/abc",
        "https://community.akamai.steamstatic.com:8443/economy/image/abc",
    ):
        assert not vitrin.allowed_image_url(bad), bad


def test_routes(client, fake_market):
    r = client.get("/market/heatmap?period=24h")
    assert r.status_code == 200 and r.json()["period"] == "24h"
    assert client.get("/market/heatmap?period=bad").status_code == 422
    r = client.get("/market/mood")
    assert r.status_code == 200 and "score" in r.json()
    assert client.get("/market/card-image?url=https://evil.com/economy/image/abcdefghij").status_code == 400
