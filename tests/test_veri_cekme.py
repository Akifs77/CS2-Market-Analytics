"""Veri çekme: yenilemeden sonra bellek geri verilir, skin sayfası son bilinen fiyatı hemen gösterir."""

import json
from datetime import datetime, timedelta, timezone

from server import market_all
from tests.test_son_akislar import ROOT, needs_node, run_node


def test_memory_is_released_only_after_a_rebuild(client, monkeypatch):
    calls = []
    monkeypatch.setattr(market_all, "_build_index",
                        lambda stamp: market_all._state.update(rows=[], loaded_at=stamp))
    monkeypatch.setattr(market_all, "release_memory", lambda: calls.append(1))
    monkeypatch.setitem(market_all._state, "rows", None)
    monkeypatch.setitem(market_all._state, "loaded_at", None)

    market_all._load_index()
    market_all._load_index()          # veri değişmedi: yeniden kurulmaz

    assert calls == [1]


def test_release_memory_survives_other_systems(monkeypatch):
    def missing(name):
        raise OSError(name)
    monkeypatch.setattr(market_all.ctypes, "CDLL", missing)
    market_all.release_memory()


def _show(item):
    source = (ROOT / "item.js").read_text(encoding="utf-8")
    part = source[source.index("function itemPriceOf"):source.index("async function loadItemDetails")]
    return run_node("""
const seen = {}, status = {};
const toNumber = v => Number(String(v ?? "").replace(/[^0-9.]/g, "")) || 0;
const setText = (id, value) => { seen[id] = value; };
const getElement = () => status;
const formatPrice = v => "$" + v;
const ipText = tr => tr;
const ageText = () => "3 saat önce";
const updatePriceStatus = () => { seen.priceMessage = "normal"; status.textContent = "normal"; };
""" + part + f"showLastKnownPrice({json.dumps(item)});"
        "console.log(JSON.stringify({ ...seen, status: status.textContent }));")


@needs_node
def test_last_known_price_is_shown_with_its_age():
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    out = _show({"price": 30.45, "price_is_stale": True, "price_updated_at": old})
    assert out["itemPrice"] == "$30.45"
    assert out["status"] == "Güncelleniyor"
    assert "3 saat önce" in out["priceMessage"]


@needs_node
def test_fresh_and_missing_prices_are_not_marked_old():
    assert _show({"steam_price": "$12.50", "price": 9, "price_is_stale": False}) == {
        "itemPrice": "$12.5", "priceMessage": "normal", "status": "normal"}
    assert _show({"price": 0, "price_is_stale": True}) == {}
