"""Takip edilen skinlerin fiyat doğruluğu: Steam hatası, tahmin, günlük değişim."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from server import pricing, skinport_fallback as sf, tasks
from server.db import get_connection
from server.routes import items as items_route


def _utc(**delta):
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _new_item(name, price=100.0, change="+41.62%"):
    with get_connection() as conn:
        return conn.execute(
            "INSERT INTO items (name, price, change, market_hash_name) VALUES (?, ?, ?, ?)",
            (name, price, change, name + " (Field-Tested)")).lastrowid


def _cache(item_id, price, source=None, **age):
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO steam_cache (item_id, fetched_at, lowest_price, median_price, volume, source) "
            "VALUES (?, ?, ?, ?, '1', ?)", (item_id, _utc(**age), price, price, source))


def _listed(client, item_id):
    return next(i for i in client.get("/items").json() if i["id"] == item_id)


@pytest.fixture
def steam_down(client, monkeypatch):
    def fail(name):
        raise HTTPException(status_code=503, detail="sınır")
    monkeypatch.setattr(items_route, "get_steam_price", fail)
    monkeypatch.setattr(sf, "_market_row", lambda name: {"price": 50.0, "volume_24h": 2})


def test_recent_real_price_beats_estimate(client, steam_down):
    item_id = _new_item("Acc | Recent")
    _cache(item_id, "$72.00", hours=2)
    data = client.get(f"/items/{item_id}/steam-price").json()
    assert data["source"] == "old_cache" and data["lowest_price"] == "$72.00"


def test_old_real_price_is_replaced_by_estimate(client, steam_down):
    item_id = _new_item("Acc | Old")
    _cache(item_id, "$72.00", hours=30)
    assert client.get(f"/items/{item_id}/steam-price").json()["source"] == "skinport_estimate"


def test_estimate_expires_sooner_than_real_price(client):
    est, real = _new_item("Acc | Est"), _new_item("Acc | Real")
    _cache(est, "$50.00", "skinport", minutes=8)
    _cache(real, "$50.00", minutes=8)
    assert pricing.get_cached_steam_price(est) is None
    assert pricing.get_cached_steam_price(real) is not None


def test_estimate_does_not_overwrite_real_daily_price(client):
    item_id = _new_item("Acc | Daily")
    pricing.save_daily_price(item_id, 72.0)
    pricing.save_daily_price(item_id, 87.0, source="skinport")
    with get_connection() as conn:
        rows = [tuple(r) for r in conn.execute(
            "SELECT price, source FROM price_history WHERE item_id = ?", (item_id,))]
    assert rows == [(72.0, None)]


def test_real_price_replaces_estimate_and_ratio_is_learned(client, monkeypatch):
    item_id = _new_item("Acc | Learn")
    pricing.save_daily_price(item_id, 87.0, source="skinport")
    monkeypatch.setattr(sf, "_market_row", lambda name: {"price": 60.0, "volume_24h": 2})
    monkeypatch.setattr(items_route, "get_steam_price",
                        lambda name: {"success": True, "lowest_price": "$72.00"})
    assert client.get(f"/items/{item_id}/steam-price").json()["source"] == "steam_live"
    assert sf.estimate(item_id, "Acc | Learn (Field-Tested)")["price"] == 72.0
    with get_connection() as conn:
        row = conn.execute("SELECT price, source FROM price_history WHERE item_id = ?", (item_id,)).fetchone()
    assert tuple(row) == (72.0, None)


def test_change_is_hidden_without_yesterday(client):
    item_id = _new_item("Acc | NoYesterday")
    _cache(item_id, "$120.00", minutes=1)
    pricing.save_daily_price(item_id, 100.0, _utc(days=5))
    assert _listed(client, item_id)["change"] is None
    assert client.get(f"/items/{item_id}").json()["change"] is None


def test_change_uses_yesterday_and_skips_estimates(client):
    item_id = _new_item("Acc | Yesterday")
    pricing.save_daily_price(item_id, 100.0, _utc(days=1))
    _cache(item_id, "$110.00", minutes=1)
    assert _listed(client, item_id)["change"] == "+10.00%"
    _cache(item_id, "$110.00", "skinport", minutes=1)
    assert _listed(client, item_id)["change"] is None


def test_estimate_keeps_its_label_when_it_ages(client):
    item_id = _new_item("Acc | Label")
    _cache(item_id, "$50.00", "skinport", minutes=50)
    assert _listed(client, item_id)["price_status"] == "skinport"


def test_unlisted_on_steam_uses_skinport_price(client, monkeypatch):
    item_id = _new_item("Acc | Howl", price=1200.0)
    monkeypatch.setattr(items_route, "get_steam_price", lambda name: {"success": True})
    monkeypatch.setattr(sf, "_market_row", lambda name: {"price": 3782.11, "volume_24h": 0})
    data = client.get(f"/items/{item_id}/steam-price").json()
    assert data["source"] == "skinport_estimate" and data["reason"] == "no_listing"
    assert data["lowest_price"] == "$3,782.11"


def test_rate_limit_starts_cooldown(client, monkeypatch):
    calls = []

    class Limited:
        status_code, text = 429, ""

    monkeypatch.setattr(pricing.requests, "get", lambda *a, **k: calls.append(1) or Limited())
    monkeypatch.setattr(pricing, "_steam_gate", {"next": 0.0, "blocked_until": 0.0})
    for _ in range(3):
        with pytest.raises(HTTPException):
            pricing.get_steam_price("X")
    assert len(calls) == 1


def test_updater_retries_only_failed_skins(monkeypatch):
    seen, waits = [], []

    def fake(item_id):
        seen.append(item_id)
        ok = item_id != 2 or seen.count(2) > 1
        return {"source": "steam_live" if ok else "skinport_estimate", "cached": False}

    async def no_wait(seconds):
        waits.append(seconds)

    monkeypatch.setattr(tasks, "steam_price", fake)
    monkeypatch.setattr(tasks.asyncio, "sleep", no_wait)
    asyncio.run(tasks.update_prices([1, 2, 3]))
    assert seen == [1, 2, 3, 2]
    # Başarısız istekten sonra da beklenir.
    assert waits.count(tasks.ITEM_GAP_SECONDS) == 2
