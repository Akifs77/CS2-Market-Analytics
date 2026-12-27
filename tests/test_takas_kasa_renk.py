"""Takas hesabı, kasa açma simülatörünün zar tablosu ve renge göre skin."""

import json
import re
from pathlib import Path

import pytest

from server import cases, loadout, renk, takas
from server import market_all as ma

ROOT = Path(__file__).resolve().parent.parent


def _row(base, price, wear="Field-Tested", variant="normal", vol=50, **extra):
    return {"market_hash_name": ma.build_market_name(base, wear, variant), "base_name": base, "wear": wear,
            "wear_short": ma.WEAR_SHORT.get(wear or "", ""), "variant": variant, "price": price,
            "volume_30d": vol, "importance": 1.0, "image": None, "rarity_color": "#eb4b4b",
            "change_7d": 0.0, "change_30d": 0.0, "category": "Rifles", "weapon": base.split(" | ")[0],
            "tracked_id": None, "rarity": "Covert", "forecast": {"d30": {"change": 0.0}}, **extra}


@pytest.fixture
def market(monkeypatch):
    rows = [
        _row("AK-47 | Redline", 25, change_7d=25.0), _row("AK-47 | Redline", 60, wear="Minimal Wear"),
        _row("AWP | Asiimov", 100), _row("AWP | Atheris", 20, change_30d=None),
        _row("M4A4 | Temukau", 24, wear="Minimal Wear"), _row("AWP | Rare", 40, vol=1),
        _row("M4A4 | Unsold", None),
        _row("★ Karambit | Doppler", 900, wear="Factory New", category="Knives",
             phases=[{"version": "Phase 1", "price": 850, "volume_90d": 9}, {"version": "Ruby", "price": 5000, "volume_90d": 1}]),
        _row("★ Sport Gloves | Vice", 500, category="Gloves"),
    ]
    bases = {}
    for r in rows:
        tokens = sorted(set(ma.normalize(r["base_name"]).split()))
        bases.setdefault(r["base_name"], {"base_name": r["base_name"], "tokens": tokens, "variants": [],
                                          "joined": ma.normalize(r["base_name"]).replace(" ", ""),
                                          "importance": 1.0, "volume": 50})["variants"].append(r)
    monkeypatch.setattr(ma, "_load_index", lambda *a, **k: None)
    for key, value in {"rows": rows, "by_name": {r["market_hash_name"]: r for r in rows}, "bases": bases,
                       "catalog": {}, "loaded_at": "takas-testi"}.items():
        monkeypatch.setitem(ma._state, key, value)
    ma._search_cache.clear()
    yield rows
    ma._search_cache.clear()


# ---------- takas ----------

@pytest.mark.parametrize("line, expected", [
    ("2x ak redline ft", ("ak redline ft", 2)),
    ("ak redline ft x3", ("ak redline ft", 3)),
    ("- 4 adet AWP | Asiimov (Field-Tested) $95.50", ("AWP | Asiimov (Field-Tested)", 4)),
    ("ak redline ft 1.250,00 TL", ("ak redline ft", 1)),
    ("M4A1-S | Printstream (Field-Tested)", ("M4A1-S | Printstream (Field-Tested)", 1)),
    ("https://steamcommunity.com/market/listings/730/AWP%20%7C%20Asiimov%20%28Field-Tested%29?l=turkish",
     ("AWP | Asiimov (Field-Tested)", 1)),
])
def test_line_reading(line, expected):
    assert takas.read_line(line) == expected


def test_pasted_list(market):
    out = takas.parse("AK-47 | Redline (Minimal Wear)\n2x awp asiimov ft, ak redline mw 12,50 TL\nqwerty zzz\n"
                      "Karambit | Doppler (Factory New)")
    assert {i["name"]: i["qty"] for i in out["items"]} == {
        "AK-47 | Redline (Minimal Wear)": 2, "AWP | Asiimov (Field-Tested)": 2, "★ Karambit | Doppler (Factory New)": 1}
    assert out["unmatched"] == ["qwerty zzz"]


def _check(give, get):
    entry = lambda x: x if isinstance(x, dict) else {"name": x}      # noqa: E731
    return takas.check([entry(x) for x in give], [entry(x) for x in get])


def test_trade_verdict_and_fillers(market):
    d = _check(["AWP | Asiimov (Field-Tested)"], [{"name": "AK-47 | Redline (Field-Tested)", "qty": 3}])
    assert (d["verdict"], d["diff"], d["diff_percent"]) == ("bad", -25, -25.0)
    # Redline bir haftada %25 arttı: o zaman üç tanesi 60$ idi
    assert d["diff_7d_ago"] == -40
    assert d["fill_side"] == "get"
    assert "M4A4 | Temukau (Minimal Wear)" in [f["name"] for f in d["fillers"]]
    assert all(f["price"] <= 25 * 1.01 for f in d["fillers"])


def test_even_trade_and_past_unknown(market):
    d = _check(["AK-47 | Redline (Field-Tested)"], [{"name": "AWP | Atheris (Field-Tested)", "price": 25.5}])
    assert d["verdict"] == "fair" and d["fillers"] == []
    assert d["diff_30d_ago"] is None        # Atheris'in 30 günlük değişimi bilinmiyor


def test_no_verdict_without_price_or_side(market):
    assert _check(["AK-47 | Redline (Field-Tested)"], [])["verdict"] is None
    d = _check(["AK-47 | Redline (Field-Tested)"], ["M4A4 | Unsold (Field-Tested)"])
    assert d["verdict"] is None and d["get"]["unpriced"] == ["M4A4 | Unsold (Field-Tested)"]
    assert _check(["AK-47 | Redline (Field-Tested)"], [{"name": "M4A4 | Unsold (Field-Tested)", "price": 25}])["verdict"] == "fair"


def test_warnings_phase_and_too_good(market):
    d = _check(["AWP | Rare (Field-Tested)"], ["★ Karambit | Doppler (Factory New)"])
    assert [w["key"] for w in d["warnings"]] == ["too_good", "thin", "phase"]
    d = _check(["AWP | Asiimov (Field-Tested)"], [{"name": "★ Karambit | Doppler (Factory New)", "phase": "Ruby"}])
    assert d["get"]["total"] == 5000 and "phase" not in [w["key"] for w in d["warnings"]]


def test_trade_routes_are_open_to_visitors(client, monkeypatch):
    from server import deploy
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    assert client.post("/trade/check", json={"give": [], "get": []}).status_code == 200
    assert client.post("/trade/parse", json={"text": "ak"}).status_code == 200
    assert client.post("/trade/check", json={"give": [{"name": "AWP | X", "qty": 0}]}).status_code == 422


# ---------- kasa ----------

def test_drop_table_matches_expected_value(monkeypatch):
    tiers = ["Mil-Spec Grade", "Restricted", "Classified", "Covert"]
    names = {t: [f"AK-47 | {t[:3]}{i}" for i in range(2)] for t in tiers}
    rare = ["★ Karambit | Fade", "★ Karambit | Night"]
    variants, catalog = {}, {}
    for n, base in enumerate([x for t in tiers for x in names[t]] + rare):
        catalog[base] = {"min_float": 0.0, "max_float": 0.6}
        variants[base] = {"variants": [_row(base, 1.0 + n * k, wear=w, variant=v) for k, w in enumerate(ma.WEARS, 1)
                                       for v in ("normal", "stattrak") if not (n == 3 and v == "stattrak")]}
    monkeypatch.setattr(ma, "_load_index", lambda *a, **k: None)
    monkeypatch.setitem(ma._state, "bases", variants)
    monkeypatch.setitem(ma._state, "catalog", catalog)
    contains = [{"name": x, "rarity": t} for t in tiers for x in names[t]]
    monkeypatch.setattr(cases, "_load", lambda *a, **k: None)
    monkeypatch.setitem(cases._state, "catalog", {"Test Case": {
        "kind": "case", "contains": json.dumps(contains), "rare": json.dumps([{"name": x} for x in rare])}})
    monkeypatch.setitem(cases._state, "by_name", {"Test Case": {"price": 1.0}})

    d = cases.drop_table("Test Case")
    assert d["ready"] and d["cost"] == pytest.approx(1 + cases.KEY_PRICE_USD)
    total = value = 0.0
    for tier in d["tiers"]:
        for item in tier["items"]:
            assert sum(o[0] for o in item["options"]) == pytest.approx(1, abs=1e-4)
            total += tier["odds"] / len(tier["items"])
            value += tier["odds"] / len(tier["items"]) * sum(o[0] * o[1] for o in item["options"])
    assert total == pytest.approx(1)
    assert value == pytest.approx(d["expected_value"], abs=0.02)
    assert cases.drop_table("Yok Case") is None


# ---------- renk ----------

@pytest.fixture
def colours(monkeypatch):
    raw = {"AK-47 | Redline": [["#1b1c1f", .7], ["#b01c26", .3]], "AWP | Asiimov": [["#ececec", .6], ["#e8731c", .3]],
           "★ Sport Gloves | Vice": [["#2f66c9", .5], ["#e06aa6", .5]], "★ Karambit | Doppler": [["#7a1020", .8], ["#1b1c1f", .2]]}
    monkeypatch.setitem(renk._state, "palettes",
                        {n: [(h, s, renk.oklab(h)) for h, s in c] for n, c in raw.items()})


def _found(*hexes, **kw):
    return [r["base_name"] for r in renk.find(list(hexes), **kw)["rows"]]


def test_colour_search(market, colours):
    red = _found("#c8202b")
    assert red[0] == "★ Karambit | Doppler" and "AWP | Asiimov" not in red and "★ Sport Gloves | Vice" not in red
    assert _found("#2f66c9", "#e06aa6") == ["★ Sport Gloves | Vice"]
    assert _found("#c8202b", max_price=100) == ["AK-47 | Redline"]
    assert _found("#c8202b", category="Gloves") == []


def test_main_colours_skip_grey_parts(market, colours):
    assert renk.main_colours("AK-47 | Redline") == ["#b01c26"]
    assert renk.like("AK-47 | Redline (Field-Tested)")["colours"] == ["#b01c26"]
    assert renk.like("AK-47 | Yok") is None


def test_coloured_loadout_prefers_the_colour(market, colours):
    pick = lambda **kw: {p["slot"]: p for p in loadout.build(2000, side="t", **kw)["picks"]}     # noqa: E731
    d = pick(colours=["#c8202b"])
    assert d["ak"]["base_name"] == "AK-47 | Redline" and d["ak"]["match"] > 34
    assert d["gloves"]["base_name"] == "★ Sport Gloves | Vice"      # kırmızı eldiven yok: yuva boş kalmaz
    assert pick()["ak"]["match"] is None


def test_colour_route_rejects_bad_input(client):
    assert client.get("/colours/skins", params={"hex": "kirmizi"}).status_code == 400
    assert client.get("/colours/skins").status_code == 400


def test_palette_file_is_sound():
    data = json.loads(renk.PALETTE_PATH.read_text(encoding="utf-8"))
    assert len(data) > 1900
    for name, palette in data.items():
        assert 1 <= len(palette) <= 5 and sum(s for _, s in palette) <= 1.03, name
        assert all(re.fullmatch(r"#[0-9a-f]{6}", h) for h, _ in palette), name


def test_new_tabs_have_both_languages():
    page = (ROOT / "market.html").read_text(encoding="utf-8")
    for panel in ("tradePanel", "caseOpenPanel", "colourPanel"):
        block = page.split(f'id="{panel}"', 1)[1].split("</section>", 1)[0]
        for text in re.findall(r"<(?:h2|h3|button)([^>]*)>[^<]*[a-zçğıöşü]{3}", block):
            assert "data-en" in text, text
