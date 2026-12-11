"""Kasalar: katalog, Skinport satırlarının ayrılması, kasa açma analizi, uç noktalar."""

import json
from datetime import datetime, timezone

from server import cases, market_all as m
from server.db import get_connection


def _entry(name, price, vol=300):
    return {
        "market_hash_name": name,
        "last_24_hours": {"avg": price, "median": price, "volume": vol // 30},
        "last_7_days": {"avg": price, "median": price, "volume": vol // 4},
        "last_30_days": {"avg": price * 0.95, "median": price * 0.95, "min": price * 0.8,
                         "max": price * 1.1, "volume": vol},
        "last_90_days": {"avg": price * 0.9, "median": price * 0.9, "volume": vol * 3},
    }


def _seed(client):
    client.get("/market/status")  # tablolar main import'unda kurulur
    contains = [{"name": "AK-47 | Test", "rarity": "Covert", "color": "#eb4b4b"},
                {"name": "P250 | Test", "rarity": "Mil-Spec Grade", "color": "#4b69ff"}]
    with get_connection() as conn:
        conn.execute("DELETE FROM case_catalog")
        conn.execute("INSERT INTO case_catalog VALUES (?, ?, ?, ?, ?, ?, ?)",
                     ("Test Case", "case", "Case", None, "2020-01-01", json.dumps(contains), "[]"))
        conn.execute("INSERT OR REPLACE INTO case_catalog VALUES (?, ?, ?, ?, ?, ?, ?)",
                     ("Test Capsule", "capsule", "Sticker Capsule", None, None, "[]", "[]"))
    cases._state["names"] = None
    now = datetime.now(timezone.utc).isoformat()
    stored = cases.store_market([_entry("Test Case", 1.0), _entry("Test Capsule", 0.3)], {},
                                now, now[:10])
    assert stored == 2


def test_is_container():
    assert cases.is_container("Fever Case", {"Fever Case"})
    assert not cases.is_container("AK-47 | Redline (Field-Tested)", {"Fever Case"})
    assert cases.is_container("Kilowatt Case", set())  # katalog yoksa ada bakılır


def test_wear_weights_sum_to_one():
    w = cases._wear_weights(0.0, 1.0)
    assert abs(sum(w.values()) - 1) < 1e-9
    assert set(cases._wear_weights(0.0, 0.08)) == {"Factory New", "Minimal Wear"}


def test_cases_endpoints(client):
    _seed(client)
    data = client.get("/cases?kind=case").json()
    assert data["total"] == 1
    assert data["kind_counts"]["capsule"] == 1
    row = data["rows"][0]
    assert row["market_hash_name"] == "Test Case" and row["price"] == 1.0
    assert row["forecast"] is not None
    assert data["summary"]["key_price"] == cases.KEY_PRICE_USD

    detail = client.get("/cases/detail", params={"name": "Test Case"}).json()
    op = detail["opening"]
    assert op["cost"] == round(1.0 + cases.KEY_PRICE_USD, 2)
    # içerik skinlerinin fiyatı yok -> beklenen değer eksik
    assert op["expected_value"] is None and op["coverage"] == 0
    assert client.get("/cases/detail", params={"name": "Yok Case"}).status_code == 404
    assert client.get("/cases?kind=all&q=kapsul").json()["total"] == 1
