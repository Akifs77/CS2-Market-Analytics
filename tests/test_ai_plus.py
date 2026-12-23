"""AI asistanının ek cevap türleri: kasa/kapsül, Doppler fazları, olaylar, hafta günü,
özet, bütçe sayfalama, olmayan aşınma (Claude çağrılmaz, kural motoru)."""

import json
from datetime import datetime, timezone

import pytest

from server import ai_plus, cases, market_all
from server.db import get_connection

from tests.test_assistant import _ask, market_data  # noqa: F401  (fikstür)


@pytest.fixture(autouse=True)
def no_claude(monkeypatch):
    from server import assistant
    monkeypatch.setattr(assistant, "_api_key", lambda: None)


def _entry(name, price, vol=300, ch7=1.0, version=None):
    e = {
        "market_hash_name": name,
        "last_24_hours": {"avg": price, "median": price, "volume": vol // 30},
        "last_7_days": {"avg": price, "median": price / ch7, "volume": vol // 4},
        "last_30_days": {"avg": price * 0.95, "median": price * 0.95, "min": price * 0.8,
                         "max": price * 1.1, "volume": vol},
        "last_90_days": {"avg": price * 0.9, "median": price * 0.9, "volume": vol * 3},
    }
    if version:
        e["version"] = version
    return e


@pytest.fixture
def case_data(client, market_data):  # noqa: F811
    client.get("/market/status")
    contains = [{"name": "AK-47 | Redline", "rarity": "Classified", "color": "#d32ce6"},
                {"name": "AWP | Asiimov", "rarity": "Covert", "color": "#eb4b4b"}]
    with get_connection() as conn:
        conn.execute("DELETE FROM case_catalog")
        conn.execute("INSERT INTO case_catalog VALUES (?, ?, ?, ?, ?, ?, ?)",
                     ("Phoenix Test Case", "case", "Case", None, "2020-01-01", json.dumps(contains), "[]"))
        conn.execute("INSERT INTO case_catalog VALUES (?, ?, ?, ?, ?, ?, ?)",
                     ("Kilowatt Case", "case", "Case", None, "2024-02-06", "[]", "[]"))
        conn.execute("INSERT INTO case_catalog VALUES (?, ?, ?, ?, ?, ?, ?)",
                     ("Paris 2023 Legends Sticker Capsule", "capsule", "Sticker Capsule", None, None, "[]", "[]"))
    cases._state["names"] = None
    now = datetime.now(timezone.utc).isoformat()
    cases.store_market([_entry("Phoenix Test Case", 2.0, ch7=1.08), _entry("Kilowatt Case", 0.4, 900, 0.95),
                        _entry("Paris 2023 Legends Sticker Capsule", 0.12, 200)], {}, now, now[:10])
    cases._state["rows"] = None
    cases._state["stamp"] = None
    yield
    with get_connection() as conn:
        conn.execute("DELETE FROM case_catalog")
        conn.execute("DELETE FROM case_items")
    cases._state["rows"] = None
    cases._state["stamp"] = None


def test_single_case_question(client, case_data):
    r = _ask(client, "kilowatt kasası fiyatı ne")
    assert r["facts"][0] == "cont:Kilowatt Case"
    assert "Kilowatt Case" in r["reply"] and "$0,40" in r["reply"]
    r = _ask(client, "phoenix test kasasından ne çıkar, açılır mı?")
    assert r["facts"][0] == "cont:Phoenix Test Case"
    assert "cont_top" in r["facts"] and "AWP | Asiimov" in r["reply"]


def test_case_word_without_name_is_not_a_specific_case(client, case_data):
    r = _ask(client, "kasa açmak mantıklı mı")
    assert not any(k.startswith("cont:") for k in r["facts"])
    assert ai_plus.find_container("bu skin hangi kasadan çıkar") is None
    assert ai_plus.find_container("kilowatt") is None      # kasa kelimesi yoksa skin araması sürsün


def test_case_lists(client, case_data):
    r = _ask(client, "en çok yükselen kasalar hangileri")
    assert r["facts"] == ["cont_list_case_gainers"]
    assert r["reply"].index("Phoenix Test Case") < r["reply"].index("Kilowatt Case")
    r = _ask(client, "en ucuz kapsül")
    assert r["facts"] == ["cont_list_capsule_cheapest"]
    assert "Paris 2023 Legends Sticker Capsule" in r["reply"]


@pytest.fixture
def doppler_data(client, market_data):  # noqa: F811
    from server import pros
    with get_connection() as conn:
        conn.execute("""INSERT OR REPLACE INTO skin_catalog
            (base_name, weapon, category, rarity, stattrak, souvenir, min_float, max_float, collection, crate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     ("★ Karambit | Doppler", "Karambit", "Knives", "Covert", 1, 0, 0.0, 0.08, None, "Chroma Case"))
    market_all._state["rows"] = None
    now = datetime.now(timezone.utc).isoformat()
    name = "★ Karambit | Doppler (Factory New)"
    pros.store_versions([_entry(name, 900.0, 40, version="Phase 3"), _entry(name, 1300.0, 35, version="Phase 2"),
                         _entry(name, 6200.0, 6, version="Ruby")], now)
    yield
    with get_connection() as conn:
        conn.execute("DELETE FROM skin_versions")
    pros._versions["stamp"] = None


def test_doppler_phase_prices(client, doppler_data):
    r = _ask(client, "karambit doppler kaç para")
    assert r["facts"] == ["phases:all"]
    for word in ("Phase 2", "Phase 3", "Ruby", "$6.200"):
        assert word in r["reply"]
    assert "veri yok" not in r["reply"]
    r = _ask(client, "peki ruby ne kadar", focus=r["skin"])
    assert r["facts"] == ["phases:ruby"]
    assert "Ruby** özelinde" in r["reply"]


def test_event_questions_do_not_match_skins(client, market_data):  # noqa: F811
    r = _ask(client, "kış indirimi fiyatları etkiler mi")
    assert r["facts"] == ["event_sale"]
    assert "Kiss" not in r["reply"] and "indirim" in r["reply"].lower()
    r = _ask(client, "major yaklaşırken ne alınır")
    assert r["facts"] == ["event_major"]
    r = _ask(client, "awp asiimov steam indiriminde düşer mi")
    assert r["facts"] == ["event_sale"] and r["skin"] and "Asiimov" in r["skin"]
    assert ai_plus.event_kind("ak redline ne kadar") is None


def test_weekday_question(client):
    assert ai_plus.is_weekday_question("hafta sonu fiyatlar düşer mi")
    assert ai_plus.is_weekday_question("hangi gün skin almak mantıklı")
    assert not ai_plus.is_weekday_question("bugün piyasa nasıl")
    r = _ask(client, "hafta sonu fiyatlar düşer mi?")
    assert r["facts"][0].startswith("weekday")


def test_budget_pages_are_per_budget(client, market_data):  # noqa: F811
    first = _ask(client, "100 dolara ne alınır?")
    second = _ask(client, "60 dolara ne alınır?", seen=first["facts"])
    assert any(k.startswith("m_budget_60") for k in second["facts"])
    assert "devamı" not in second["reply"]


def test_weapon_budget(client, market_data):  # noqa: F811
    r = _ask(client, "100 dolarlık awp")
    assert "w_budget_100" in r["facts"]
    assert "AWP | Asiimov" in r["reply"]


def test_missing_wear_is_answered_first(client, market_data):  # noqa: F811
    r = _ask(client, "fn si kaç", skin="AK-47 | Redline (Field-Tested)")
    assert "sürümü **yok**" in r["reply"]


def test_summary_request_ignores_seen(client, market_data):  # noqa: F811
    skin = "AWP | Asiimov (Field-Tested)"
    first = _ask(client, "fiyatı ne", skin=skin)
    again = _ask(client, "özetle", skin=skin, seen=first["facts"] * 3)
    assert "Bunu konuşmuştuk" not in again["reply"]
    assert len(again["facts"]) >= 2
    assert ai_plus.is_summary_request("kısaca özetle")
    assert not ai_plus.is_summary_request("özetle bu skinin geçen yılki tüm fiyat hareketlerini ve riskleri")


def test_fuzzy_search_cache_and_ranking():
    assert market_all._fuzzy_hit("asimov", "asiimov")
    assert not market_all._fuzzy_hit("redline", "asiimov")
    assert market_all._fuzzy_hit.cache_info().currsize >= 1


def test_container_market_question(client, case_data):
    r = _ask(client, "kasalar düşer mi")
    assert r["facts"] == ["cont_market_case"]
    r = _ask(client, "kapsüller ne zaman yükselir")
    assert r["facts"] == ["cont_market_capsule"] and "Major" in r["reply"]
    r = _ask(client, "kasa açmak mantıklı mı")
    assert not r["facts"][0].startswith("cont_market")
