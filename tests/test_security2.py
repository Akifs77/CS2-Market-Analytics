"""13 Ara güvenlik testi: aşınma karşılaştırması Steam yükü, katalog geri çekilmesi."""

import importlib

import pytest
from fastapi import HTTPException


@pytest.fixture()
def wear_env(client, monkeypatch):
    from server.routes import wear
    from server.db import get_connection
    with get_connection() as conn:
        conn.execute("DELETE FROM wear_meta")
        item_id = conn.execute(
            "INSERT INTO items (name, wear, price, change) VALUES ('Test | Guvenlik (Field-Tested)', 'Field-Tested', 10, '0')"
        ).lastrowid
    calls = []

    def fail(name):
        calls.append(name)
        raise HTTPException(status_code=502, detail="Steam hatası")

    monkeypatch.setattr(wear, "get_steam_price", fail)
    monkeypatch.setattr(wear.steam_history, "load_cookie", lambda: None)
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)
    yield wear, item_id, calls
    with get_connection() as conn:
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.execute("DELETE FROM wear_meta")


def test_wear_compare_stops_after_first_steam_error(wear_env, client):
    wear, item_id, calls = wear_env
    r = client.get(f"/items/{item_id}/wear-compare")
    assert r.status_code == 200
    assert len(calls) == 1                    # 5 değil, ilk hatada durur
    r = client.get(f"/items/{item_id}/wear-compare")
    assert r.status_code == 200
    assert len(calls) == 1                    # hata önbellekte: tekrar Steam'e gitmez


def test_wear_compare_refresh_ignored_in_public_mode(wear_env, client, monkeypatch):
    wear, item_id, calls = wear_env
    client.get(f"/items/{item_id}/wear-compare")
    monkeypatch.setattr(wear.deploy, "PUBLIC_MODE", True)
    client.get(f"/items/{item_id}/wear-compare?refresh=1")
    assert len(calls) == 1


def test_wear_error_keeps_old_price(wear_env, client):
    wear, item_id, calls = wear_env
    from server.db import get_connection
    with get_connection() as conn:
        conn.execute("""INSERT INTO wear_meta (base_name, wear, fetched_at, status, current_price, volume, has_history)
                        VALUES ('Test | Guvenlik', 'Factory New', '2000-01-01T00:00:00+00:00', 'ok', 99.5, 3, 0)""")
    client.get(f"/items/{item_id}/wear-compare")
    with get_connection() as conn:
        row = conn.execute("SELECT status, current_price FROM wear_meta WHERE base_name='Test | Guvenlik' AND wear='Factory New'").fetchone()
    assert row["status"] == "error" and row["current_price"] == 99.5


def test_catalog_failure_backoff_and_no_error_leak(client, monkeypatch):
    from server.routes import catalog
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("secret-internal-url http://10.0.0.1")

    monkeypatch.setattr(catalog, "_state", {"at": 0.0, "skins": None, "failed_at": 0.0})
    monkeypatch.setattr(catalog.requests, "get", boom)
    r1 = client.get("/catalog/skin?name=AK-47 | Redline")
    r2 = client.get("/catalog/skin?name=AK-47 | Redline")
    assert r1.status_code == r2.status_code == 503
    assert "10.0.0.1" not in r1.text
    assert len(calls) == 1
