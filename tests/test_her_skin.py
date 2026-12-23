"""Alarm ve envanter takip listesinde olmayan skinlerle de çalışır."""

import pytest

from server import market_all, push, skin_prices

NAME = "Test Gun | Untracked (Field-Tested)"


@pytest.fixture()
def table(monkeypatch):
    """Skinport tablosunda tek skin: fiyatı değiştirilebilir."""
    row = {"market_hash_name": NAME, "price": 50.0, "image": "x.png"}
    monkeypatch.setattr(market_all, "_load_index", lambda force=False: None)
    monkeypatch.setitem(market_all._state, "by_name", {NAME: row})
    monkeypatch.setattr(skin_prices, "fresh", lambda: True)
    return row


def alert(id_, condition, target, **extra):
    return {"id": id_, "market_hash_name": NAME, "condition": condition, "target_price": target, **extra}


def test_alert_for_untracked_skin(client, table):
    data = client.post("/public/alerts/evaluate", json={"alerts": [
        alert(1, "below", 60), alert(2, "above", 60),
        {**alert(3, "below", 60), "market_hash_name": "Yok | Skin"},
    ]}).json()
    assert data["fired"] == [1]
    assert [a["id"] for a in data["alerts"]] == [1, 2]       # olmayan skin dönmez
    assert data["alerts"][0]["triggered_price"] == 50 and data["alerts"][0]["item_name"] == NAME
    assert data["alerts"][1]["is_active"] == 1 and data["alerts"][1]["current_price"] == 50


def test_stale_table_does_not_fire(client, table, monkeypatch):
    monkeypatch.setattr(skin_prices, "fresh", lambda: False)
    data = client.post("/public/alerts/evaluate", json={"alerts": [alert(1, "below", 60)]}).json()
    assert data["fired"] == [] and data["alerts"][0]["is_active"] == 1


def test_alert_kept_while_table_loads(client, table, monkeypatch):
    monkeypatch.setitem(market_all._state, "by_name", None)
    data = client.post("/public/alerts/evaluate", json={"alerts": [alert(1, "below", 60)]}).json()
    assert data["fired"] == [] and data["alerts"][0]["current_price"] is None


def test_record_needs_a_skin(client):
    bad = {"id": 1, "condition": "below", "target_price": 5}
    assert client.post("/public/alerts/evaluate", json={"alerts": [bad]}).status_code == 422
    assert client.post("/public/alerts/evaluate",
                       json={"alerts": [{**bad, "market_hash_name": "x" * 500}]}).status_code == 422


def test_inventory_uses_skinport_price_and_fee(client, table):
    data = client.post("/public/inventory/evaluate", json={"entries": [
        {"id": 1, "market_hash_name": NAME, "quantity": 2, "buy_price": 40},
        {"id": 2, "market_hash_name": "Yok | Skin", "quantity": 1, "buy_price": 5},
    ]}).json()
    first, second = data["entries"]
    assert (first["value"], first["pnl"], first["net_value_after_fee"]) == (100, 20, 92)
    assert first["price_source"] == "skinport" and "skinport_price" not in first
    assert second["value"] is None and second["item_name"] == "Yok | Skin"      # kayıt kaybolmaz
    summary = data["summary"]
    assert summary["total_value"] == 100 and summary["missing_prices"] == 1
    assert summary["net_value_after_fee"] == 92 and summary["net_pnl_after_fee"] == 12


def test_inventory_mixes_both_fees(client, table):
    from server.db import get_connection
    with get_connection() as conn:
        item_id = conn.execute("INSERT INTO items (name, price, change) VALUES ('Karisik', 115, '0%')").lastrowid
    data = client.post("/public/inventory/evaluate", json={"entries": [
        {"id": 1, "market_hash_name": NAME, "buy_price": 40},
        {"id": 2, "item_id": item_id, "buy_price": 100},
    ]}).json()
    assert data["summary"]["total_value"] == 165
    assert data["summary"]["net_value_after_fee"] == 146       # 50 × 0,92 + 115 ÷ 1,15


def test_push_alert_for_untracked_skin(table, monkeypatch):
    from tests.test_push import ENDPOINT, _browser_keys
    _, p256dh, auth, _ = _browser_keys()
    result = push.subscribe(ENDPOINT, p256dh, auth, alerts=[
        alert("n1", "below", 60, is_active=1), alert("n2", "below", 10, is_active=1),
        {**alert("n3", "below", 60, is_active=1), "market_hash_name": "Yok | Skin"}])
    assert result["active"] == 2                               # uydurma ad saklanmaz
    messages = []
    monkeypatch.setattr(push, "send", lambda sub, message, **kw: messages.append(message) or 201)

    monkeypatch.setattr(skin_prices, "fresh", lambda: False)
    assert push.check_browser_alerts() == 0
    monkeypatch.setattr(skin_prices, "fresh", lambda: True)
    assert push.check_browser_alerts() == 1
    assert NAME in messages[0]["title"]
    assert messages[0]["url"] == "/market.html#skin=Test%20Gun%20%7C%20Untracked%20%28Field-Tested%29"
    assert push.check_browser_alerts() == 0
    push.unsubscribe(ENDPOINT)
