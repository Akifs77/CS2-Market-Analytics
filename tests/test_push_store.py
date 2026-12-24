"""Bildirim abonelikleri sunucu yeniden başlayınca (disk silinince) kaybolmaz."""

import pytest

from server import accounts, deploy, push, push_store
from server.db import get_connection
from tests.test_push import ENDPOINT, _browser_keys

ALERT = {"id": 1, "item_id": 1, "condition": "below", "target_price": 5, "is_active": 1}


def _wipe():
    """Render yeniden başladı: yerel disk ve bellek boş, kalıcı veritabanı duruyor."""
    with get_connection() as conn:
        conn.execute("DELETE FROM push_subscriptions")
        conn.execute("DELETE FROM push_meta")
    push.reset_key_cache()
    push_store._seen.clear()
    push_store._gone.clear()
    push_store._state.update(restored=False, retry_at=0.0)


@pytest.fixture(autouse=True)
def store(client, monkeypatch, tmp_path):
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    monkeypatch.setenv("CS2_HISTORY_SYNC", "1")
    monkeypatch.setattr(accounts, "ACCOUNTS_DB", tmp_path / "kalici.db")
    push.init_tables()
    _wipe()
    yield
    _wipe()


def _sync(client, endpoint=ENDPOINT, alerts=(ALERT,)):
    _, p256dh, auth, _ = _browser_keys()
    response = client.post("/push/sync", json={
        "subscription": {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
        "alerts": list(alerts)})
    assert response.status_code == 200
    return response.json()


def _break(monkeypatch):
    def broken():
        raise ConnectionError("kapalı")
    monkeypatch.setattr(accounts, "_connect", broken)


def test_subscription_and_key_survive_restart(client):
    key = _sync(client)["public_key"]
    before = push.get_subscription(ENDPOINT)
    _wipe()
    assert push.get_subscription(ENDPOINT) is None
    push_store.sync()
    assert push.get_subscription(ENDPOINT) == before
    assert client.get("/push/config").json()["public_key"] == key


def test_unsubscribed_stays_deleted(client):
    _sync(client)
    client.post("/push/unsubscribe", json={"endpoint": ENDPOINT})
    _wipe()
    push_store.sync()
    assert push.get_subscription(ENDPOINT) is None


def test_unsubscribe_before_restore_is_not_undone(client):
    _sync(client)
    _wipe()
    client.post("/push/unsubscribe", json={"endpoint": ENDPOINT})
    assert push.get_subscription(ENDPOINT) is None
    _wipe()
    push_store.sync()
    assert push.get_subscription(ENDPOINT) is None


def test_new_list_wins_over_stored_one(client):
    _sync(client)
    _wipe()
    _sync(client, alerts=[{**ALERT, "target_price": 9}])
    _wipe()
    push_store.sync()
    assert '"target_price": 9.0' in push.get_subscription(ENDPOINT)["alerts"]


def test_unreachable_database_deletes_nothing_and_recovers(client, monkeypatch):
    key = _sync(client)["public_key"]
    _wipe()
    with monkeypatch.context() as broken:
        _break(broken)
        assert push_store.sync() == 0
        # Geçici anahtarla abone olunmaz.
        assert client.get("/push/config").json() == {"enabled": False}
    push_store._state["retry_at"] = 0.0
    push_store.sync()
    assert push.get_subscription(ENDPOINT) is not None
    assert client.get("/push/config").json()["public_key"] == key


def test_unchanged_rows_do_not_wake_database(client, monkeypatch):
    _sync(client)
    _break(monkeypatch)
    calls = []
    monkeypatch.setattr(push_store, "_remote", lambda: calls.append(1))
    assert push_store.sync() == 0 and calls == []


def test_local_copy_never_touches_live_subscriptions(monkeypatch):
    monkeypatch.setattr(deploy, "PUBLIC_MODE", False)
    assert not push_store.enabled()
