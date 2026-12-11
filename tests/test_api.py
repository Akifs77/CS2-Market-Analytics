"""API uç noktalarının testleri (geçici veritabanı, internet yok)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from server.pricing import parse_price


def test_home(client):
    response = client.get("/")
    assert response.status_code == 200


def test_parse_price_handles_steam_formats():
    assert parse_price("$1,234.56") == 1234.56
    assert parse_price("27.69 USD") == 27.69
    with pytest.raises(HTTPException):
        parse_price("yok")


def test_missing_item_returns_404(client):
    assert client.get("/items/99999").status_code == 404
    assert client.get("/items/99999/history").status_code == 404


def test_item_lifecycle_with_history(client):
    created = client.post(
        "/items", json={"name": "Test Skin", "price": 12.5, "change": "+1%"}
    )
    assert created.status_code in (200, 201)
    item_id = created.json()["id"]

    assert client.get(f"/items/{item_id}").status_code == 200

    now = datetime.now(timezone.utc)
    for day in range(6):
        response = client.post(
            f"/items/{item_id}/history",
            json={
                "recorded_at": (now - timedelta(days=6 - day)).isoformat(),
                "price": 10 + day,
            },
        )
        assert response.status_code in (200, 201)

    history = client.get(f"/items/{item_id}/history")
    assert history.status_code == 200

    prediction = client.get(f"/items/{item_id}/prediction")
    assert prediction.status_code == 200
    assert prediction.json()["success"] is True

    assert client.delete(f"/items/{item_id}").status_code == 200
    assert client.get(f"/items/{item_id}").status_code == 404


def test_invalid_item_is_rejected(client):
    response = client.post("/items", json={"name": "", "price": -1, "change": ""})
    assert response.status_code == 422


def test_alert_create_list_delete(client):
    item_id = client.post(
        "/items", json={"name": "Alarm Skin", "price": 5.0, "change": "0%"}
    ).json()["id"]

    created = client.post(
        "/alerts", json={"item_id": item_id, "condition": "above", "target_price": 100}
    )
    assert created.status_code in (200, 201)

    alerts = client.get("/alerts").json()
    alert_ids = [a["id"] for a in (alerts if isinstance(alerts, list) else alerts.get("alerts", []))]
    assert alert_ids

    assert client.delete(f"/alerts/{alert_ids[-1]}").status_code == 200


def test_inventory_crud(client):
    item_id = client.post(
        "/items", json={"name": "Envanter Skin", "price": 20.0, "change": "0%"}
    ).json()["id"]

    created = client.post(
        "/inventory", json={"item_id": item_id, "quantity": 2, "buy_price": 15.0}
    )
    assert created.status_code in (200, 201), created.text

    inventory = client.get("/inventory")
    assert inventory.status_code == 200


def test_summary_falls_back_to_database_price_without_steam_cache(client):
    """Steam önbelleği boşken (yeni açılmış sunucu) özet $0.00 göstermemeli."""
    created = client.post(
        "/items", json={"name": "Summary Fallback Skin", "price": 4321.0, "change": "+0%"}
    )
    item_id = created.json()["id"]
    try:
        summary = client.get("/analytics/summary").json()
        assert summary["average_price"] > 0
        assert summary["most_expensive"]["name"] == "Summary Fallback Skin"
        assert summary["most_expensive"]["price"] == 4321.0
    finally:
        client.delete(f"/items/{item_id}")


def test_backtest_report_endpoint(client):
    response = client.get("/backtest/report?horizon=7&refresh=true")
    assert response.status_code == 200
    data = response.json()
    assert data["horizon"] == 7
    assert "summary" in data and "items" in data
    assert client.get("/backtest/report?horizon=99").status_code == 400


def test_inventory_history_values_holdings_from_buy_date(client):
    from datetime import date as _date
    from server.routes.inventory import inventory_value_history

    created = client.post(
        "/items", json={"name": "History Value Skin", "price": 10.0, "change": "+0%"}
    )
    item_id = created.json()["id"]
    try:
        today = _date.today()
        for day in range(20):
            client.post(
                f"/items/{item_id}/history",
                json={
                    "recorded_at": (datetime.now(timezone.utc) - timedelta(days=19 - day)).isoformat(),
                    "price": 10 + day,
                },
            )
        buy_day = (today - timedelta(days=5)).isoformat()
        rows = [{"item_id": item_id, "quantity": 2, "buy_price": 12.0, "buy_date": buy_day}]

        result = inventory_value_history(rows, days=30, today=today)
        points = result["points"]

        # Grafik alış gününden başlar; her gün 2 adet x o günün fiyatı.
        assert points[0]["date"] == buy_day
        assert points[0]["cost"] == 24.0
        assert points[-1]["value"] == 2 * 29
        assert result["summary"]["pnl_change"] == round(points[-1]["pnl"] - points[0]["pnl"], 2)

        # Herkese açık uç nokta aynı hesabı tarayıcı kayıtlarıyla yapar.
        response = client.post(
            "/public/inventory/history?days=30",
            json={"entries": [{"id": "x", **rows[0]}]},
        )
        assert response.status_code == 200
        assert response.json()["points"][-1]["value"] == 2 * 29
    finally:
        client.delete(f"/items/{item_id}")


def test_inventory_history_empty_inventory(client):
    data = client.post("/public/inventory/history", json={"entries": []}).json()
    assert data["points"] == [] and data["summary"] is None
