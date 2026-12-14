"""Veri doğruluğu: Steam yokken Skinport yedeği, uç satış temizliği."""

from datetime import date, timedelta

from server import market_all as m
from server import skinport_fallback as sf
from server.db import get_connection


def test_skinport_estimate_scaled_to_steam_level(client, monkeypatch):
    sf.init_tables()
    today = date.today()
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO items (name, price, change) VALUES ('Test | Skin', 1, '0')")
        item_id = cur.lastrowid
        for i in range(7):
            conn.execute(
                "INSERT INTO price_daily (item_id, date, price, volume, source, imported_at) "
                "VALUES (?, ?, 12.0, 5, 'steam_history', ?)",
                (item_id, (today - timedelta(days=i + 1)).isoformat(), today.isoformat()))
    monkeypatch.setattr(sf, "_market_row", lambda name: {"price": 10.0, "volume_24h": 4})

    est = sf.estimate(item_id, "Test | Skin (Field-Tested)")
    assert est["skinport_price"] == 10.0
    assert est["ratio"] == 1.2
    assert est["price"] == 12.0

    sf.save(item_id, est)
    with get_connection() as conn:
        row = conn.execute("SELECT source, lowest_price FROM steam_cache WHERE item_id = ?",
                           (item_id,)).fetchone()
        price = conn.execute("SELECT price FROM items WHERE id = ?", (item_id,)).fetchone()["price"]
    assert row["source"] == "skinport" and row["lowest_price"] == "$12.00"
    assert price == 12.0

    from server.pricing import get_cached_steam_price
    cached = get_cached_steam_price(item_id)
    assert cached["source"] == "skinport_estimate"
    assert cached["skinport_price"] == 10.0


def test_one_off_sale_does_not_blow_up_range_or_change():
    row = {
        "h24_avg": 25.0, "h24_med": 22.5, "h24_vol": 8,
        "d7_avg": 22.4, "d7_med": 22.4, "d7_vol": 60,
        "d30_avg": 40.0, "d30_med": 22.6, "d30_min": 17.25, "d30_max": 2696.25, "d30_vol": 250,
        "d90_avg": 30.0, "d90_med": 24.0, "d90_vol": 800,
        "min_price": 22.0, "quantity": 100,
    }
    r = m.analyze_row(row)
    assert r["range_30d_trimmed"] is True
    assert r["range_30d"][1] <= 3 * 22.6 + 0.01
    assert r["avg_30d"] == 22.6
    assert abs(r["change_30d"]) < 15


def test_overview_ignores_long_data_gap(client):
    """Steam geçmişi aylar önce bitip yalnızca güncel fiyat varsa sahte değişim gösterilmez."""
    today = date.today()
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO items (name, price, change) VALUES ('Gap | Skin', 1, '0')")
        item_id = cur.lastrowid
        for i in range(40):
            conn.execute(
                "INSERT INTO price_daily (item_id, date, price, volume, source, imported_at) "
                "VALUES (?, ?, 100.0, 3, 'steam_history', ?)",
                (item_id, (today - timedelta(days=700 + i)).isoformat(), today.isoformat()))
        for i in range(2):
            conn.execute(
                "INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, 180.0)",
                (item_id, (today - timedelta(days=i)).isoformat() + "T00:00:00+00:00"))

    data = client.get("/analytics/overview?days=30").json()
    row = next(r for r in data["items"] if r["item_id"] == item_id)
    assert row["data_gap"] is True and row["partial"] is True
    assert row["change_percent"] == 0.0
    assert row["period_low"] == 180.0


def test_live_listing_not_called_steam_when_skinport(client):
    """Skinport'tan hesaplanan fiyat AI'ya 'Steam ilanı' diye verilmez."""
    from server import assistant
    sf.init_tables()
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO items (name, price, change) VALUES ('Sp | Skin', 1, '0')")
        item_id = cur.lastrowid
    sf.save(item_id, {"price": 50.0, "skinport_price": 50.0, "ratio": 1.0, "volume": 0})
    live = assistant._live_listing(item_id)
    assert live["skinport_estimate"] is True
    assert live["lowest_listing"] is None


def test_signal_uses_only_data_after_long_gap():
    """İki yıllık boşluktan önceki eski fiyat sinyali (RSI 100, +%74) bozmaz."""
    import analysis
    today = date.today()
    old = [{"date": today - timedelta(days=800 + i), "price": 100.0, "volume": 1, "source": "steam_history"}
           for i in range(60)][::-1]
    new = [{"date": today - timedelta(days=i), "price": 180.0, "volume": None, "source": "live"}
           for i in range(2)][::-1]
    assert analysis.recent_segment(old + new) == new
    assert analysis.signal(old + new)["label_key"] == "unknown"
    assert analysis.recent_segment(old) == old
