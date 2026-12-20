"""Bütçeye göre loadout: bütçe sınırı, taraf yuvaları, aşınma filtresi, yetersiz bütçe."""

import pytest

from server import loadout
from server import market_all as ma


def _row(name, price, weapon=None, category="Rifles", wear="Field-Tested", variant="normal", vol=50, imp=None):
    return {"market_hash_name": f"{name} ({wear})" if wear else name, "base_name": name, "wear": wear,
            "wear_short": "", "variant": variant, "weapon": weapon, "category": category,
            "price": price, "volume_30d": vol, "importance": imp if imp is not None else 1.0 + price / 100,
            "image": None, "rarity": "Covert", "rarity_color": "#eb4b4b", "change_7d": 1.0}


ROWS = [
    _row("★ Karambit | Fade", 900, category="Knives", wear="Factory New"),
    _row("★ Gut Knife | Safari Mesh", 60, category="Knives"),
    _row("★ Sport Gloves | Vice", 500, category="Gloves"),
    _row("★ Hand Wraps | Duct Tape", 40, category="Gloves"),
    _row("AK-47 | Redline", 25, "AK-47"),
    _row("AK-47 | Slate", 3, "AK-47"),
    _row("AK-47 | Fire Serpent", 400, "AK-47", wear="Minimal Wear"),
    _row("M4A4 | Temukau", 20, "M4A4"),
    _row("M4A1-S | Fade", 140, "M4A1-S", wear="Factory New"),
    _row("AWP | Asiimov", 90, "AWP"),
    _row("AWP | Atheris", 5, "AWP"),
    _row("Desert Eagle | Printstream", 27, "Desert Eagle"),
    _row("Glock-18 | Vogue", 2, "Glock-18"),
    _row("USP-S | Jawbreaker", 3, "USP-S"),
    _row("USP-S | Kill Confirmed", 60, "USP-S", variant="souvenir"),
    _row("AK-47 | Rare", 10, "AK-47", vol=1),
]


@pytest.fixture
def market(monkeypatch):
    monkeypatch.setattr(ma, "_load_index", lambda *a, **k: None)
    monkeypatch.setitem(ma._state, "rows", [dict(r) for r in ROWS])


def test_fits_budget_and_uses_it(market):
    d = loadout.build(1200)
    assert d["ok"]
    assert d["total"] <= 1200
    slots = [p["slot"] for p in d["picks"]]
    assert slots == ["knife", "gloves", "ak", "m4", "awp", "deagle", "glock", "usp"]
    names = {p["base_name"] for p in d["picks"]}
    assert "★ Karambit | Fade" not in names or d["total"] <= 1200
    # Az satılan ve hatıra skinler seçilmez.
    assert "AK-47 | Rare" not in names and "USP-S | Kill Confirmed" not in names
    small = loadout.build(160)
    assert small["ok"] and small["total"] <= 160
    assert d["total"] > small["total"]


def test_budget_too_low(market):
    d = loadout.build(20)
    assert not d["ok"] and d["reason"] == "budget_low"
    assert d["minimum"] == pytest.approx(60 + 40 + 3 + 20 + 5 + 27 + 2 + 3)


def test_side_and_toggles(market):
    t = loadout.build(500, side="t", knife=False, gloves=False)
    assert [p["slot"] for p in t["picks"]] == ["ak", "awp", "deagle", "glock"]
    ct = loadout.build(500, side="ct", knife=False, gloves=False)
    assert [p["slot"] for p in ct["picks"]] == ["m4", "awp", "deagle", "usp"]


def test_wear_filter(market):
    d = loadout.build(3000, wear="fn", knife=True, gloves=False, side="ct")
    picked = {p["slot"]: p for p in d["picks"]}
    assert set(picked) == {"knife", "m4"}       # FN yalnız bu ikisinde var
    assert d["missing"] == ["awp", "deagle", "usp"]


def test_endpoint(client, market):
    r = client.get("/loadout", params={"budget": 300, "side": "t"})
    assert r.status_code == 200 and r.json()["ok"]
    assert client.get("/loadout", params={"budget": 0}).status_code == 422
    assert client.get("/loadout", params={"budget": 10, "side": "x"}).status_code == 422
