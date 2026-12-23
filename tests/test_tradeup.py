"""Trade-up hesaplayıcı: ihtimal, normalleştirilmiş aşınma, kurallar, fikir listesi, uç noktalar."""

import time

import pytest

from server import market_all as ma
from server import tradeup


def _skin(name, rarity, coll, lo=0.0, hi=1.0, crate="Test Case", st=1, category="Rifles"):
    return {"base_name": name, "weapon": name.split(" |")[0], "category": category, "rarity": rarity,
            "rarity_color": "#4b69ff", "image": None, "stattrak": st, "souvenir": 0,
            "min_float": lo, "max_float": hi, "collection": coll, "crate": crate}


SKINS = [
    # Koleksiyon A: 1 Restricted girdi, 2 Classified çıktı
    _skin("AK-47 | Girdi", "Restricted", "Coll A", 0.0, 0.5),
    _skin("M4A4 | Ucuz", "Classified", "Coll A", 0.0, 1.0),
    _skin("AWP | Pahali", "Classified", "Coll A", 0.1, 0.5),
    # Koleksiyon B: 1 Restricted girdi, 1 Classified çıktı
    _skin("P250 | Girdi", "Restricted", "Coll B", 0.0, 1.0, crate="Other Case"),
    _skin("USP-S | Tek", "Classified", "Coll B", 0.0, 0.8, crate="Other Case"),
    # Koleksiyonsuz / en üst nadirlik
    _skin("Glock-18 | Yok", "Restricted", None),
    _skin("AWP | Gizli", "Covert", "Coll A", 0.0, 1.0),
    _skin("★ Karambit | Fade", "Covert", None, 0.0, 0.08, crate=None, category="Knives"),
    _skin("★ Sport Gloves | Vice", "Extraordinary", None, 0.06, 0.8, crate=None, st=0, category="Gloves"),
]
PRICES = {
    "AK-47 | Girdi (Field-Tested)": 1.0, "AK-47 | Girdi (Minimal Wear)": 2.0, "AK-47 | Girdi (Factory New)": 3.0,
    "P250 | Girdi (Field-Tested)": 0.5,
    "M4A4 | Ucuz (Field-Tested)": 2.0, "M4A4 | Ucuz (Minimal Wear)": 2.5,
    "AWP | Pahali (Field-Tested)": 40.0, "AWP | Pahali (Minimal Wear)": 50.0,
    "USP-S | Tek (Field-Tested)": 6.0, "USP-S | Tek (Minimal Wear)": 7.0,
    "AWP | Gizli (Field-Tested)": 10.0,
    "★ Karambit | Fade (Factory New)": 1000.0,
    "★ Sport Gloves | Vice (Field-Tested)": 500.0,
}


@pytest.fixture
def market(monkeypatch):
    skins = {s["base_name"]: dict(s) for s in SKINS}
    pools = {}
    for s in skins.values():
        if s["collection"] and s["rarity"] in tradeup.RARITIES:
            pools.setdefault((s["collection"], s["rarity"]), []).append(s["base_name"])
    rare = {"Test Case": ["★ Karambit | Fade", "★ Sport Gloves | Vice"]}
    monkeypatch.setattr(tradeup, "_state", {"stamp": ("t", "t"), "skins": skins, "pools": pools,
                                            "rare": rare, "checked_at": time.time() + 10_000})
    by_name = {}
    for name, price in PRICES.items():
        by_name[name] = {"market_hash_name": name, "price": price, "volume_30d": 50, "volume_7d": 12, "listings": 40,
                         "price_basis": "sales_7d", "min_price": price, "avg_30d": price}
    monkeypatch.setattr(ma, "_load_index", lambda *a, **k: None)
    monkeypatch.setitem(ma._state, "by_name", by_name)
    monkeypatch.setitem(ma._state, "loaded_at", "test-tradeup")
    tradeup._ideas_cache.clear()
    return by_name


def test_wear_for():
    assert tradeup.wear_for(0.069) == "Factory New"
    assert tradeup.wear_for(0.07) == "Minimal Wear"
    assert tradeup.wear_for(0.38) == "Well-Worn"
    assert tradeup.wear_for(0.99) == "Battle-Scarred"


def test_probabilities_follow_collection_share(market):
    inputs = [{"name": "AK-47 | Girdi", "float": 0.25}] * 7 + [{"name": "P250 | Girdi", "float": 0.5}] * 3
    data = tradeup.calculate(inputs)
    probs = {o["name"]: o["probability"] for o in data["outcomes"]}
    assert probs["M4A4 | Ucuz"] == pytest.approx(0.35)
    assert probs["AWP | Pahali"] == pytest.approx(0.35)
    assert probs["USP-S | Tek"] == pytest.approx(0.30)
    assert sum(probs.values()) == pytest.approx(1.0)
    s = data["summary"]
    assert s["input_rarity"] == "Restricted" and s["output_rarity"] == "Classified"


def test_output_float_is_normalized(market):
    # AK girdi aralığı 0-0.5: 0.25 -> 0.5; P250 aralığı 0-1: 0.5 -> 0.5. Ortalama 0.5.
    inputs = [{"name": "AK-47 | Girdi", "float": 0.25}] * 5 + [{"name": "P250 | Girdi", "float": 0.5}] * 5
    data = tradeup.calculate(inputs)
    assert data["summary"]["avg_normalized_float"] == pytest.approx(0.5)
    out = {o["name"]: o for o in data["outcomes"]}
    assert out["AWP | Pahali"]["float"] == pytest.approx(0.3)      # 0.1 + 0.5 * 0.4
    assert out["AWP | Pahali"]["wear"] == "Field-Tested"
    assert out["USP-S | Tek"]["float"] == pytest.approx(0.4)       # 0 + 0.5 * 0.8
    assert out["USP-S | Tek"]["wear"] == "Well-Worn"


def test_costs_ev_and_profit(market):
    inputs = [{"name": "AK-47 | Girdi", "float": 0.15}] * 10    # FT, $1 each; normalized 0.3
    data = tradeup.calculate(inputs, fee="none")
    s = data["summary"]
    assert s["cost"] == pytest.approx(10.0)
    assert s["priced_probability"] == pytest.approx(1.0)
    # M4A4 0.3 FT $2, AWP 0.1+0.3*0.4=0.22 FT $40 -> EV 21
    assert s["ev_gross"] == pytest.approx(21.0)
    assert s["expected_profit"] == pytest.approx(11.0)
    assert s["profit_probability"] == pytest.approx(0.5)
    steam = tradeup.calculate(inputs, fee="steam")["summary"]
    assert steam["ev_net"] == pytest.approx(21.0 / 1.15, abs=0.01)
    # Kullanıcının girdiği alış fiyatı piyasa fiyatının yerine geçer.
    custom = [{"name": "AK-47 | Girdi", "float": 0.15, "price": 0.5}] * 10
    assert tradeup.calculate(custom, fee="none")["summary"]["cost"] == pytest.approx(5.0)


def test_rules_are_enforced(market):
    ak = {"name": "AK-47 | Girdi", "float": 0.2}
    with pytest.raises(tradeup.TradeupError):
        tradeup.calculate([ak] * 9)                                     # eksik
    with pytest.raises(tradeup.TradeupError):
        tradeup.calculate([ak] * 9 + [{"name": "AWP | Gizli", "float": 0.2}])   # karışık nadirlik / üst nadirlik
    with pytest.raises(tradeup.TradeupError):
        tradeup.calculate([ak] * 9 + [{"name": "Glock-18 | Yok", "float": 0.2}])  # koleksiyonsuz
    with pytest.raises(tradeup.TradeupError):
        tradeup.calculate([{"name": "AK-47 | Girdi", "float": 0.7}] * 10)       # aralık dışı aşınma
    with pytest.raises(tradeup.TradeupError):
        tradeup.calculate([ak] * 10, mode="knife")                       # 5 ister


def test_knife_contract_uses_case_pool(market):
    inputs = [{"name": "AWP | Gizli", "float": 0.5}] * 5
    data = tradeup.calculate(inputs, mode="knife", fee="none")
    probs = {o["name"]: o["probability"] for o in data["outcomes"]}
    assert probs["★ Karambit | Fade"] == pytest.approx(1 / 2)
    assert probs["★ Sport Gloves | Vice"] == pytest.approx(1 / 2)
    out = {o["name"]: o for o in data["outcomes"]}
    assert out["★ Karambit | Fade"]["float"] == pytest.approx(0.04)
    # StatTrak kontratından eldiven çıkmaz.
    market["StatTrak™ AWP | Gizli (Field-Tested)"] = {"market_hash_name": "StatTrak™ AWP | Gizli (Field-Tested)",
                                                     "price": 20.0, "volume_30d": 9}
    st = tradeup.calculate(inputs, mode="knife", stattrak=True)
    assert [o["name"] for o in st["outcomes"]] == ["★ Karambit | Fade"]
    assert st["outcomes"][0]["market_hash_name"].startswith("★ StatTrak™ Karambit")


def test_input_info_reasons(market):
    assert tradeup.input_info("AK-47 | Girdi")["ok"]
    assert not tradeup.input_info("AWP | Gizli")["ok"]
    assert tradeup.input_info("AWP | Gizli", "knife")["ok"]
    assert not tradeup.input_info("AK-47 | Girdi", "knife")["ok"]
    assert tradeup.input_info("Yok | Yok") is None


def test_ideas_rank_by_return(market):
    data = tradeup.ideas(fee="none", min_volume=1, min_input_price=0.1)
    assert data["ideas"], data
    rois = [r["roi_percent"] for r in data["ideas"]]
    assert rois == sorted(rois, reverse=True)
    first = data["ideas"][0]
    assert first["cost"] == pytest.approx(first["input_price"] * 10)
    assert first["min_float"] is not None and first["group"]


def test_endpoints(client, market):
    body = {"inputs": [{"name": "AK-47 | Girdi", "float": 0.2}] * 10, "fee": "none"}
    r = client.post("/tradeup/calc", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["cost"] == pytest.approx(10.0)
    bad = client.post("/tradeup/calc", json={"inputs": [{"name": "AK-47 | Girdi", "float": 0.2}] * 3})
    assert bad.status_code == 422
    assert "tr" in bad.json()["detail"] and "en" in bad.json()["detail"]
    assert client.post("/tradeup/calc", json={"inputs": [{"name": "x", "float": 2}]}).status_code == 422
    assert client.get("/tradeup/search", params={"q": "a"}).json() == {"results": []}
    ideas = client.get("/tradeup/ideas", params={"fee": "none"})
    assert ideas.status_code == 200


def test_missing_outcome_price_is_reported(market):
    # 0.2 -> normalleştirilmiş 0.4 -> M4A4 0.4 (Well-Worn): fiyatı yok
    data = tradeup.calculate([{"name": "AK-47 | Girdi", "float": 0.2}] * 10, fee="none")
    assert data["summary"]["priced_probability"] == pytest.approx(0.5)
    # Eksik fiyat 0 $ sayılıp zarar gösterilmez.
    s = data["summary"]
    assert s["complete"] is False
    assert s["expected_profit"] is None and s["roi_percent"] is None and s["profit_probability"] is None
    assert s["profit_probability_min"] == pytest.approx(0.5)
    m4 = next(o for o in data["outcomes"] if o["name"] == "M4A4 | Ucuz")
    assert m4["price"] is None and m4["profit"] is None


def test_collections(client, market):
    cols = {c["name"]: c for c in tradeup.collections()}
    assert set(cols) == {"Coll A", "Coll B"}
    assert cols["Coll A"]["top_rarity"] == "Covert"
    # set maliyeti: her skinin en ucuz aşınması (AK 1 + M4A4 2 + AWP Pahali 40 + AWP Gizli 10)
    assert cols["Coll A"]["set_cost"] == pytest.approx(53.0)
    d = tradeup.collection_detail("Coll A")
    assert [t["rarity"] for t in d["tiers"]] == ["Covert", "Classified", "Restricted"]
    classified = d["tiers"][1]
    assert classified["odds_each"] == pytest.approx(0.5)
    pahali = next(s for s in classified["skins"] if s["base_name"] == "AWP | Pahali")
    # 0.1-0.5 aralığı: Factory New yok
    assert [w["wear"] for w in pahali["wears"]] == ["Minimal Wear", "Field-Tested", "Well-Worn", "Battle-Scarred"]
    assert d["tiers"][2]["skins"][0]["can_trade_up"] is True
    assert tradeup.collection_detail("Yok") is None
    assert client.get("/tradeup/collection", params={"name": "Yok"}).status_code == 404
    assert client.get("/tradeup/collections").status_code == 200
