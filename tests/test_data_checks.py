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


def _row(**kw):
    base = {"h24_avg": None, "h24_med": None, "h24_vol": 0,
            "d7_avg": 0.3, "d7_med": 0.3, "d7_vol": 22,
            "d30_avg": 0.31, "d30_med": 0.31, "d30_min": 0.21, "d30_max": 0.6, "d30_vol": 95,
            "d90_avg": 0.33, "d90_med": 0.33, "d90_vol": 300,
            "min_price": 0.3, "suggested_price": 0.35, "quantity": 615}
    return {**base, **kw}


def test_single_inflated_sale_is_not_the_price():
    """M4A1-S | Nitro (FT): 615 ilan $0.30'dan başlarken tek $149.65'lik satış fiyat sayılmaz."""
    r = m.analyze_row(_row(h24_avg=149.65, h24_med=149.65, h24_vol=1, d7_avg=7.1, d30_avg=1.9))
    assert r["price"] == 0.3
    assert r["price_outlier"] is True
    assert r["change_24h"] is None
    assert abs(r["change_7d"]) < 15
    assert r["volume_24h"] == 1 and r["volume_7d"] == 22      # satış sayısı olduğu gibi kalır


def test_inflated_week_falls_back_to_cheapest_listing():
    r = m.analyze_row(_row(d7_avg=5.49, d7_med=5.49, d7_vol=3))
    assert r["price"] == 0.3
    assert r["change_7d"] is None


def test_normal_premium_over_listing_is_kept():
    r = m.analyze_row(_row(h24_avg=0.4, h24_med=0.4, h24_vol=5))
    assert r["price"] == 0.4 and r["price_outlier"] is False


def test_breadth_is_the_same_everywhere(client, monkeypatch):
    """Ana sayfa, haftanın skinleri, ısı haritası ve ruh hali aynı sayıları gösterir."""
    from server import vitrin
    rows = []
    for i in range(80):
        a = m.analyze_row(_row(d7_avg=10 + i % 5, d7_med=10 + i % 5, d30_avg=12, d30_med=12,
                               d30_min=9, d30_max=15, d90_avg=12, d90_med=12, min_price=10, suggested_price=12))
        rows.append({"market_hash_name": f"X | {i} (Field-Tested)", "base_name": f"X | {i}", "wear": "Field-Tested",
                     "wear_short": "FT", "variant": "normal", "category": "Rifles", "weapon": "X", "rarity": None,
                     "rarity_color": None, "image": None, "tracked_id": None, **a})
    monkeypatch.setitem(m._state, "rows", rows)
    monkeypatch.setitem(m._state, "loaded_at", "test-breadth")
    monkeypatch.setattr(m, "_load_index", lambda force=False: None)
    seen = set()
    for d in (m.movers(limit=6, min_volume=30, min_price=3), m.movers(limit=5), m.weekly()["pulse"],
              vitrin.heatmap("7d"), next(c for c in vitrin.mood()["components"] if c["key"] == "breadth")["detail"]):
        seen.add((d["up"], d["down"]))
    assert len(seen) == 1


def test_index_marks_days_without_records(client):
    """Kayıt olmayan günler endekste 'taşınmış' diye işaretlenir; grafik düz çizgi göstermez."""
    today = date.today()
    with get_connection() as conn:
        cur = conn.execute("INSERT INTO items (name, price, change) VALUES ('Hole | Skin', 1, '0')")
        item_id = cur.lastrowid
        for i in [0, 1, *range(12, 60)]:
            conn.execute(
                "INSERT INTO price_daily (item_id, date, price, volume, source, imported_at) "
                "VALUES (?, ?, 100.0, 3, 'steam_history', ?)",
                (item_id, (today - timedelta(days=i)).isoformat(), today.isoformat()))
    data = client.get("/analytics/overview?days=30").json()
    by_day = {p["d"]: p for p in data["index"]}
    assert by_day[(today - timedelta(days=6)).isoformat()].get("carried") is True
    assert "carried" not in by_day[today.isoformat()]
    assert "carried" not in by_day[(today - timedelta(days=20)).isoformat()]
    assert data["stats"]["index_missing_days"] == 10


def _sale(days_ago, price, volume):
    return {"date": date.today() - timedelta(days=days_ago), "price": price,
            "volume": volume, "source": "steam_history"}


def _live(days_ago, price):
    return {"date": date.today() - timedelta(days=days_ago), "price": price, "volume": None, "source": "live"}


def test_change_needs_enough_sales_behind_the_old_price():
    """Hand Wraps | Giraffe: ayda bir iki satış, ucuza giden tek satışa göre '+%121' yazmaz."""
    import analysis
    rare = [_sale(56, 176.64, 1), _sale(35, 178.0, 1), _live(2, 394.87), _live(1, 394.75), _live(0, 394.75)]
    assert analysis.thin_anchor(rare, date.today() - timedelta(days=30)) is True
    result = analysis.compute_metrics(rare, 30)
    assert result["indicators"]["change_30d_percent"] is None
    # Bol satılan skinde değişim görünmeye devam eder.
    busy = [_sale(i, 100.0, 40) for i in range(60, 2, -1)] + [_live(0, 120.0)]
    assert analysis.thin_anchor(busy, date.today() - timedelta(days=30)) is False
    assert analysis.compute_metrics(busy, 30)["indicators"]["change_30d_percent"] == 20.0
    # Satış adedi bilinmeyen kayıt (canlı fiyat) az satış sayılmaz.
    assert analysis.thin_anchor([_live(31, 10.0), _live(0, 12.0)], date.today() - timedelta(days=30)) is False
    # Geçmişi yeni başlayan ama çok satılan skin de elenmez.
    fresh = [_sale(i, 10.0, 4) for i in range(20, -1, -1)]
    assert analysis.thin_anchor(fresh, fresh[0]["date"]) is False


def test_overview_hides_change_based_on_a_single_old_sale(client):
    today = date.today()
    before = client.get("/analytics/overview?days=30").json()["stats"].get("index_members", 0)
    with get_connection() as conn:
        item_id = conn.execute("INSERT INTO items (name, price, change) VALUES ('Rare | Glove', 1, '0')").lastrowid
        for ago, price in ((56, 176.64), (35, 178.0)):
            conn.execute(
                "INSERT INTO price_daily (item_id, date, price, volume, source, imported_at) "
                "VALUES (?, ?, ?, 1, 'steam_history', ?)",
                (item_id, (today - timedelta(days=ago)).isoformat(), price, today.isoformat()))
        conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, 394.75)",
                     (item_id, today.isoformat() + "T00:00:00+00:00"))
    data = client.get("/analytics/overview?days=30").json()
    row = next(r for r in data["items"] if r["item_id"] == item_id)
    assert row["few_sales"] is True and row["change_percent"] is None
    assert row["price"] == 394.75
    assert data["stats"]["index_members"] == before
