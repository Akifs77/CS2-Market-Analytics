"""Veri çekme: yenilemeden sonra bellek geri verilir, skin sayfası son bilinen fiyatı hemen gösterir."""

import gc
import json
import weakref
from datetime import datetime, timedelta, timezone

from server import market_all, seo, skin_profile, speed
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


class _Row(dict):
    """Zayıf başvuruyla izlenebilen satır."""


def _table(stamp):
    row = _Row(market_hash_name="AK-47 | Redline (Field-Tested)", base_name="AK-47 | Redline", wear="Field-Tested",
               variant="normal", weapon="AK-47", category="Rifles", rarity="Classified", price=10.0)
    base = {"base_name": row["base_name"], "tokens": [], "variants": [row]}
    market_all._state.update(rows=[row], by_name={row["market_hash_name"]: row}, bases={row["base_name"]: base},
                             catalog={}, loaded_at=stamp)
    return weakref.ref(row)


def test_old_price_table_is_not_kept_by_caches(client, monkeypatch):
    for key in ("rows", "by_name", "bases", "catalog", "loaded_at"):
        monkeypatch.setitem(market_all._state, key, market_all._state.get(key))
    monkeypatch.setattr(market_all, "_build_index", _table)
    monkeypatch.setattr(market_all, "_index_stamp", lambda: "1")
    monkeypatch.setitem(market_all._state, "rows", None)
    market_all._load_index()
    old = weakref.ref(market_all._state["rows"][0])

    skin_profile._groups(market_all._state)        # asistan sorusu
    seo.skin_index()                               # /skin sayfası
    market_all._memo("deneme", lambda: list(market_all._state["rows"]))
    assert old() is not None

    monkeypatch.setattr(market_all, "_index_stamp", lambda: "2")
    market_all._load_index()
    gc.collect()
    assert old() is None
    assert seo.skin_index()["by_slug"]             # yeni tabloyla yeniden kurulur
    seo._forget_index()
    skin_profile._forget_groups()


def test_expired_answers_are_dropped():
    speed.remember("deneme", "eski", 1, lambda: "x", ttl=-1)
    speed.remember("deneme", "yeni", 1, lambda: "y", ttl=60)
    speed.drop_expired()
    assert list(speed._store.pop("deneme")) == ["yeni"]


def test_unused_skinport_fields_are_dropped():
    text = '[{"market_hash_name": "A", "item_page": "https://x", "min_price": 2, "last_7_days": {"median": 3}}]'
    assert json.loads(text, object_hook=market_all._drop_unused) == [
        {"market_hash_name": "A", "min_price": 2, "last_7_days": {"median": 3}}]
