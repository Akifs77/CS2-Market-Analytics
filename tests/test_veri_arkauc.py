"""Veri çekme hattı: Steam kapalıyken bayat fiyat, eski tablo, bozuk cevaplar."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
import requests
from fastapi import HTTPException

from server import market_all, pricing, skinport_fallback as sf, tasks
from server.db import get_connection, load_item_series
from server.routes import catalog


class Answer:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


def _item(name):
    with get_connection() as conn:
        return conn.execute("INSERT INTO items (name, price, change, market_hash_name) VALUES (?, 10, '', ?)",
                            (name, name + " (Field-Tested)")).lastrowid


def _market(name, price, **age):
    at = (datetime.now(timezone.utc) - timedelta(**age)).isoformat()
    with get_connection() as conn:
        conn.execute("""INSERT OR REPLACE INTO market_items
            (market_hash_name, base_name, wear, variant, h24_avg, h24_med, h24_vol, d7_med, d7_vol, d30_med,
             d30_vol, updated_at) VALUES (?, ?, 'Field-Tested', 'normal', ?, ?, 5, ?, 9, ?, 20, ?)""",
                     (name + " (Field-Tested)", name, price, price, price, price, at))
        market_all._meta_set(conn, "market_fetched_at", at)


def _cached_price(item_id):
    with get_connection() as conn:
        row = conn.execute("SELECT lowest_price FROM steam_cache WHERE item_id = ?", (item_id,)).fetchone()
    return row["lowest_price"] if row else None


@pytest.fixture(autouse=True)
def open_gate(client, monkeypatch):
    monkeypatch.setattr(pricing, "_steam_gate", {"next": 0.0, "blocked_until": 0.0})
    monkeypatch.setattr(pricing, "STEAM_GAP_SECONDS", 0)


def test_steam_down_does_not_leave_the_rest_of_the_list_stale(monkeypatch):
    names = [f"Down | {n}" for n in range(6)]
    ids = [_item(n) for n in names]
    for n in names:
        _market(n, 42.0, minutes=1)
    calls = []

    def refused(url, **kwargs):
        calls.append(url)
        raise requests.HTTPError("403")

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(pricing.requests, "get", refused)
    monkeypatch.setattr(tasks.asyncio, "sleep", no_wait)
    pending = asyncio.run(tasks._update_pass(ids))
    assert [_cached_price(i) for i in ids] == ["$42.00"] * 6
    assert len(calls) == tasks.MAX_FAILS_IN_A_ROW          # kalanlar için Steam'e gidilmez
    assert pending == ids[3:] + ids[:3]                    # sonraki tura denenmeyenlerle başlanır


def test_old_market_table_is_not_a_current_price():
    item_id = _item("Seed | Old")
    _market("Seed | Old", 23.64, days=12)
    assert sf.estimate(item_id, "Seed | Old (Field-Tested)") is None
    _market("Seed | Old", 24.40, minutes=5)
    assert sf.estimate(item_id, "Seed | Old (Field-Tested)")["price"] == 24.40


def test_no_listing_record_ends_when_skinport_price_arrives():
    item_id = _item("Seed | Unlisted")
    with get_connection() as conn:
        conn.execute("INSERT INTO steam_cache (item_id, fetched_at) VALUES (?, ?)",
                     (item_id, datetime.now(timezone.utc).isoformat()))
        market_all._meta_set(conn, "market_fetched_at", "2026-01-01T00:00:00+00:00")
    assert pricing.get_cached_steam_price(item_id)["lowest_price"] is None
    _market("Seed | Unlisted", 3695.51, minutes=1)
    assert pricing.get_cached_steam_price(item_id) is None


def test_ratio_without_daily_records_uses_the_30_day_median():
    item_id = _item("Ratio | Thirty")
    day = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    with get_connection() as conn:
        conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, 120)", (item_id, day))
    row = {"price": 150.0, "avg_30d": 100.0}
    assert sf.ratio_for(item_id, "Ratio | Thirty (Field-Tested)", row) == pytest.approx(1.2)


def test_ratio_does_not_collapse_when_steam_data_gets_old():
    """Steam 21 günden uzun susarsa oran 1'e düşüp fiyatı (ve alarmları) oynatmasın."""
    item_id = _item("Ratio | Stale")
    name = "Ratio | Stale (Field-Tested)"
    today = datetime.now(timezone.utc)
    with get_connection() as conn:
        for back in (30, 31, 32):
            day = today - timedelta(days=back)
            conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, 150)",
                         (item_id, day.isoformat()))
            conn.execute("INSERT INTO market_snap_daily (market_hash_name, date, price, volume) VALUES (?, ?, 100, 5)",
                         (name, day.date().isoformat()))
    # Skinport o günden beri 100 -> 60 düştü; oran yine o günlerin oranıdır.
    assert sf.ratio_for(item_id, name, {"price": 60.0, "avg_30d": 60.0}) == pytest.approx(1.5)


def test_null_steam_answer_is_a_clean_error(monkeypatch):
    monkeypatch.setattr(pricing.requests, "get", lambda *a, **k: Answer(None))
    with pytest.raises(HTTPException) as error:
        pricing.get_steam_price("X")
    assert error.value.status_code == 502


def test_empty_catalog_answer_keeps_the_known_catalog(monkeypatch):
    with get_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO skin_catalog (base_name) VALUES ('AK-47 | Known')")
    monkeypatch.setattr(market_all.requests, "get", lambda *a, **k: Answer([]))
    market_all.refresh_catalog(force=True)
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM skin_catalog").fetchone()[0] >= 1


def test_broken_catalog_answer_keeps_the_old_one(monkeypatch):
    old = {"ak-47 | known": {"name": "AK-47 | Known"}}
    monkeypatch.setattr(catalog, "_state", {"at": 0.0, "skins": old, "failed_at": 0.0})
    monkeypatch.setattr(catalog.requests, "get", lambda *a, **k: Answer(ValueError("bozuk")))
    assert catalog.load_catalog() is old
    assert catalog._state["failed_at"] > 0


# Gerçek veri, 23.12.2026: ad -> (son Steam medyanı, Skinport satırı, o anki gerçek Steam fiyatı)
REAL = {
    "USP-S | Kill Confirmed": (69.50, {"price": 65.76, "avg_7d": 60.99, "avg_30d": 53.22}, 72.72),
    "AWP | Asiimov": (110.76, {"price": 104.47, "avg_7d": 97.02, "avg_30d": 82.87}, 127.36),
    "AK-47 | Redline": (27.72, {"price": 24.40, "avg_7d": 24.16, "avg_30d": 22.13}, 28.47),
}


def test_estimate_stays_near_the_real_steam_price(monkeypatch):
    for name, (steam, row, real) in REAL.items():
        item_id = _item("Oran " + name)
        with get_connection() as conn:
            conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, ?)",
                         (item_id, (datetime.now(timezone.utc) - timedelta(days=12)).isoformat(), steam))
        monkeypatch.setattr(sf, "_market_row", lambda _name, row=row: row)
        assert sf.estimate(item_id, name)["price"] == pytest.approx(real, rel=0.10)


def test_estimate_of_an_unsold_skin_ignores_the_asking_price(monkeypatch):
    item_id = _item("Oran | Az satan")
    row = {"price": 216.61, "avg_7d": None, "avg_30d": 155.77, "avg_90d": 155.77}
    monkeypatch.setattr(sf, "_market_row", lambda name: row)
    assert sf.estimate(item_id, "x")["price"] == 155.77
    sf.learn_ratio(item_id, "x", 186.92)                    # öğrenilen oran aynı tabana göre
    assert sf.estimate(item_id, "x")["price"] == pytest.approx(186.92, abs=0.05)


def _days(item_id, rows):
    today = datetime.now(timezone.utc)
    with get_connection() as conn:
        conn.executemany("INSERT INTO price_history (item_id, recorded_at, price, source) VALUES (?, ?, ?, ?)",
                         [(item_id, (today - timedelta(days=d)).isoformat(), p, s) for d, p, s in rows])


def test_past_estimates_leave_the_series():
    item_id = _item("Seri | Tahmin")
    _days(item_id, [(5, 70.0, None), (3, 93.88, "skinport"), (0, 74.0, "skinport")])
    assert [p["price"] for p in load_item_series(item_id)[1]] == [70.0, 74.0]
    item_id = _item("Seri | Yalnız tahmin")
    _days(item_id, [(60, 50.0, None), (3, 51.0, "skinport"), (0, 52.0, "skinport")])
    assert [p["price"] for p in load_item_series(item_id)[1]] == [50.0, 51.0, 52.0]


def test_table_and_card_show_the_same_price(client):
    item_id = _item("Tek | Fiyat")
    today = datetime.now(timezone.utc)
    with get_connection() as conn:
        conn.execute("UPDATE items SET price = 33.71 WHERE id = ?", (item_id,))
        conn.executemany("INSERT INTO price_daily (item_id, date, price, volume, source, imported_at) "
                         "VALUES (?, ?, ?, 5, 'steam', ?)",
                         [(item_id, (today - timedelta(days=d)).date().isoformat(), p, today.isoformat())
                          for d, p in ((2, 35.3157), (1, 34.6044), (0, 34.3103))])
    _days(item_id, [(0, 33.71, None)])
    card = next(i for i in client.get("/items").json() if i["id"] == item_id)
    row = next(i for i in client.get("/analytics/overview?days=30").json()["items"] if i["item_id"] == item_id)
    assert card["price"] == row["listing_price"] == 33.71
