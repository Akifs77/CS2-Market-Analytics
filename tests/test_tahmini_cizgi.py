"""Skinport tahmini günler grafikte gerçek Steam fiyatından ayrı durur."""

from server import pricing
from server.db import get_connection, load_item_series


def _item(client):
    return client.get("/items").json()[0]["id"]


def test_history_marks_estimates_and_keeps_calculations(client):
    item_id = _item(client)
    with get_connection() as conn:
        for table in ("price_history", "price_daily"):
            conn.execute(f"DELETE FROM {table} WHERE item_id = ?", (item_id,))
    for day, price, source in (("2026-12-10", 28.0, None), ("2026-12-11", 28.5, None), ("2026-12-12", 30.0, "skinport"),
                               ("2026-12-13", 31.0, "skinport"), ("2026-12-14", 32.0, "skinport")):
        pricing.save_daily_price(item_id, price, f"{day}T10:00:00+00:00", source)

    points = client.get(f"/items/{item_id}/history").json()
    assert [(p["recorded_at"][8:10], p["price"], p["source"] == "estimate", p["in_series"]) for p in points] == [
        ("10", 28.0, False, True), ("11", 28.5, False, True), ("12", 30.0, True, False),
        ("13", 31.0, True, False), ("14", 32.0, True, True)]
    assert [p["date"].day for p in load_item_series(item_id)[1]] == [10, 11, 14]      # hesaplar değişmedi


def test_real_price_replaces_the_estimate_of_that_day(client):
    item_id = _item(client)
    with get_connection() as conn:
        for table in ("price_history", "price_daily"):
            conn.execute(f"DELETE FROM {table} WHERE item_id = ?", (item_id,))
    pricing.save_daily_price(item_id, 30.0, "2026-12-12T10:00:00+00:00", "skinport")
    pricing.save_daily_price(item_id, 28.0, "2026-12-12T11:00:00+00:00")
    point, = client.get(f"/items/{item_id}/history").json()
    assert (point["price"], point["source"] == "estimate") == (28.0, False)
