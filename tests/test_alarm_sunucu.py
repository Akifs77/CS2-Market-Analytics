"""Alarm uçları (yerel kip): oluşturma, düzenleme, duraklatma, yeniden kurma, göç, bayat fiyat."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from server import alert_store, db, deploy, market_all, pricing, push, skin_prices, skinport_fallback
from server.db import get_connection

NAME = "Test Gun | Untracked (Field-Tested)"
FIELDS = {"id", "item_id", "market_hash_name", "item_name", "condition", "target_price", "note", "is_active",
          "created_at", "triggered_at", "triggered_price", "current_price", "start_price"}


def set_price(item_id, price, hours_old=0.0):
    skinport_fallback.save(item_id, {"price": price})
    with get_connection() as conn:
        moment = datetime.now(timezone.utc) - timedelta(hours=hours_old)
        conn.execute("UPDATE steam_cache SET fetched_at = ? WHERE item_id = ?", (moment.isoformat(), item_id))


@pytest.fixture()
def item(client):
    with get_connection() as conn:
        for table in ("price_alerts", "skin_alerts", "notification_history", "push_subscriptions"):
            conn.execute(f"DELETE FROM {table}")
        item_id = conn.execute("INSERT INTO items (name, price, change) VALUES ('Alarm Skin', 0, '0%')").lastrowid
    set_price(item_id, 10.0)
    return item_id


@pytest.fixture()
def table(monkeypatch):
    row = {"market_hash_name": NAME, "price": 50.0}
    monkeypatch.setattr(market_all, "_load_index", lambda force=False: None)
    monkeypatch.setitem(market_all._state, "by_name", {NAME: row})
    monkeypatch.setattr(skin_prices, "fresh", lambda: True)
    return row


def make(client, item_id, condition="below", target=8.0, **extra):
    return client.post("/alerts", json={"item_id": item_id, "condition": condition, "target_price": target, **extra})


def history():
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM notification_history ORDER BY id")]


def test_create_and_list_have_every_field(client, item):
    made = make(client, item, note="  hediye \n için ").json()
    assert FIELDS <= set(made) and made["triggered_now"] is False
    assert (made["note"], made["start_price"], made["current_price"]) == ("hediye için", 10.0, 10.0)
    assert (made["item_id"], made["market_hash_name"], made["is_active"]) == (item, None, 1)
    listed = client.get("/alerts").json()
    assert len(listed) == 1 and FIELDS <= set(listed[0]) and listed[0]["current_price"] == 10.0


def test_create_fires_at_once_when_target_met(client, item):
    made = make(client, item, "above", 9).json()
    assert made["triggered_now"] is True and made["is_active"] == 0
    assert made["triggered_price"] == 10.0 and made["triggered_at"]
    assert [h["alert_id"] for h in history()] == [made["id"]]


def test_duplicate_active_alert_is_refused(client, item):
    first = make(client, item).json()
    again = make(client, item)
    assert again.status_code == 409 and "zaten kurulu" in again.json()["detail"]
    assert make(client, item, target=7).status_code == 200
    assert make(client, item, "above", 80).status_code == 200
    client.patch(f"/alerts/{first['id']}", json={"is_active": 0})
    assert make(client, item).status_code == 200                       # yalnız AKTİF eşi engeller
    assert client.patch(f"/alerts/{first['id']}", json={"is_active": 1}).status_code == 409


@pytest.mark.parametrize("body", [
    '{"target_price": NaN}', '{"target_price": 1e999}', '{"target_price": -1}', '{"target_price": 0}',
    '{"target_price": true}', '{"target_price": "abc"}', '{"target_price": 99999999999}',
    '{"condition": "equal"}', '{"is_active": 2}', '{"is_active": "x"}', '{"note": 5}', '{}', '[]',
    '{"note": "%s"}' % ("x" * 81), '{"note": "%s"}' % ("x" * 6000)])
def test_bad_values_are_refused(client, item, body):
    alert = make(client, item, note="eski").json()
    res = client.patch(f"/alerts/{alert['id']}", content=body, headers={"Content-Type": "application/json"})
    assert res.status_code in (400, 422), res.text
    kept = client.get("/alerts").json()[0]
    assert (kept["target_price"], kept["note"], kept["is_active"]) == (8.0, "eski", 1)


@pytest.mark.parametrize("extra", [
    {"target_price": 1e8}, {"target_price": False}, {"note": "x" * 81}, {"condition": "x"},
    {"item_id": None}, {"item_id": 0}, {"item_id": 10 ** 30}])
def test_bad_create_is_refused(client, item, extra):
    body = {"item_id": item, "condition": "below", "target_price": 8, **extra}
    assert client.post("/alerts", json=body).status_code in (400, 422)
    assert client.get("/alerts").json() == []


def test_unknown_ids_are_404(client, item, table):
    assert make(client, 987654).status_code == 404
    assert client.post("/alerts", json={"market_hash_name": "Yok | Skin", "condition": "below",
                                        "target_price": 5}).status_code == 404
    for alert_id in (987654, alert_store.NAMED_START + 987654, -1):
        assert client.patch(f"/alerts/{alert_id}", json={"is_active": 0}).status_code == 404
        assert client.post(f"/alerts/{alert_id}/rearm", json={}).status_code == 404
        assert client.delete(f"/alerts/{alert_id}").status_code == 404


def test_note_is_plain_text_data(client, item):
    text = '<img src=x onerror="alert(1)">'
    alert = make(client, item, note=text).json()
    assert alert["note"] == text                 # sayfa kaçırır; sunucu veriyi bozmaz
    assert client.patch(f"/alerts/{alert['id']}", json={"note": "a\u0000b\u202ec"}).json()["note"] == "a b c"
    assert client.patch(f"/alerts/{alert['id']}", json={"note": "ş" * 80}).status_code == 200
    assert client.patch(f"/alerts/{alert['id']}", json={"note": None}).json()["note"] is None


def test_edit_keeps_other_fields_and_can_fire(client, item):
    alert = make(client, item, note="n").json()
    edited = client.patch(f"/alerts/{alert['id']}", json={"target_price": 9}).json()
    assert (edited["id"], edited["target_price"], edited["note"], edited["start_price"]) == (alert["id"], 9, "n", 10.0)
    assert edited["triggered_now"] is False
    fired = client.patch(f"/alerts/{alert['id']}", json={"condition": "above"}).json()
    assert fired["triggered_now"] is True and fired["is_active"] == 0
    for body in ({"target_price": 5}, {"is_active": 1}, {"note": "x"}):
        assert client.patch(f"/alerts/{alert['id']}", json=body).status_code == 409


def test_paused_alert_never_fires(client, item):
    alert = make(client, item).json()
    paused = client.patch(f"/alerts/{alert['id']}", json={"is_active": 0}).json()
    assert paused["is_active"] == 0 and paused["triggered_at"] is None
    set_price(item, 5.0)
    assert pricing.check_price_alerts(item, 5.0) == []
    still = client.patch(f"/alerts/{alert['id']}", json={"target_price": 7}).json()     # duraklatılmış düzenlenir
    assert still["triggered_now"] is False and still["is_active"] == 0 and history() == []
    resumed = client.patch(f"/alerts/{alert['id']}", json={"is_active": 1}).json()
    assert resumed["triggered_now"] is True                      # sürdürülünce fiyat hedefte
    assert len(history()) == 1


def test_rearm_makes_a_new_alert(client, item):
    old = make(client, item, "above", 9, note="n").json()
    refused = client.post(f"/alerts/{old['id']}/rearm", json={})
    assert refused.status_code == 409 and "zaten ulaşmış" in refused.json()["detail"]
    assert [a["id"] for a in client.get("/alerts").json()] == [old["id"]]       # eski kaldı
    new = client.post(f"/alerts/{old['id']}/rearm", json={"target_price": 12}).json()
    assert new["id"] != old["id"] and new["triggered_now"] is False and new["is_active"] == 1
    assert (new["target_price"], new["note"], new["start_price"], new["triggered_at"]) == (12, "n", 10.0, None)
    assert [a["id"] for a in client.get("/alerts").json()] == [new["id"]]
    assert client.post(f"/alerts/{new['id']}/rearm").status_code == 409         # tetiklenmemiş
    set_price(item, 13.0)
    assert pricing.check_price_alerts(item, 13.0) == [new["id"]]
    assert [h["alert_id"] for h in history()] == [old["id"], new["id"]]         # ikinci bildirim de var
    set_price(item, 10.0)
    assert client.post(f"/alerts/{new['id']}/rearm").json()["target_price"] == 12          # gövdesiz


def test_rearm_refuses_duplicate(client, item):
    old = make(client, item, "above", 9).json()
    make(client, item, "above", 12)
    assert client.post(f"/alerts/{old['id']}/rearm", json={"target_price": 12}).status_code == 409
    assert len(client.get("/alerts").json()) == 2


def test_bulk_delete_only_triggered(client, item, table):
    make(client, item, "above", 9)
    client.post("/alerts", json={"market_hash_name": NAME, "condition": "below", "target_price": 60})
    keep = make(client, item).json()
    paused = make(client, item, target=3).json()
    client.patch(f"/alerts/{paused['id']}", json={"is_active": 0})
    assert client.delete("/alerts").status_code == 422
    assert client.delete("/alerts?state=active").status_code == 422
    assert client.delete("/alerts?state=triggered").json() == {"success": True, "deleted_count": 2}
    assert {a["id"] for a in client.get("/alerts").json()} == {keep["id"], paused["id"]}


def test_untracked_skin(client, item, table):
    body = {"market_hash_name": NAME, "condition": "below", "target_price": 40}
    alert = client.post("/alerts", json=body).json()
    assert alert["id"] >= alert_store.NAMED_START and alert["item_id"] is None
    assert alert["market_hash_name"] == NAME == alert["item_name"] and alert["current_price"] == 50
    assert client.post("/alerts", json=body).status_code == 409
    assert alert_store.check_named() == 0
    table["price"] = 39.0
    assert alert_store.check_named() == 1 and alert_store.check_named() == 0
    record = client.get("/notification-history").json()["history"][0]
    assert (record["alert_id"], record["item_id"], record["market_hash_name"]) == (alert["id"], None, NAME)
    assert client.delete(f"/alerts/{alert['id']}").status_code == 200


def test_untracked_skin_waits_for_a_fresh_table(client, item, table, monkeypatch):
    client.post("/alerts", json={"market_hash_name": NAME, "condition": "below", "target_price": 40})
    table["price"] = 1.0
    monkeypatch.setattr(skin_prices, "fresh", lambda: False)
    assert alert_store.check_named() == 0 and history() == []


# ---------- bayat fiyat ----------


def test_stale_price_is_shown_but_does_not_fire(client, item):
    set_price(item, 10.0, hours_old=30)
    made = make(client, item, "above", 9).json()
    assert made["triggered_now"] is False and made["is_active"] == 1
    assert made["current_price"] == 10.0 and made["price_stale"] is True
    body = {"alerts": [{"id": 1, "item_id": item, "condition": "above", "target_price": 9}]}
    res = client.post("/public/alerts/evaluate", json=body).json()
    assert res["fired"] == [] and res["alerts"][0]["price_stale"] is True
    set_price(item, 10.0)
    assert client.post("/public/alerts/evaluate", json=body).json()["fired"] == [1]


def test_skinport_estimate_fires_when_steam_does_not_answer(client, item, monkeypatch):
    """Canlı sunucunun hali: Steam kapalı, fiyat Skinport tahmininden gelir."""
    alert = make(client, item).json()
    with get_connection() as conn:
        conn.execute("DELETE FROM steam_cache")
    monkeypatch.setattr(skinport_fallback, "estimate",
                        lambda *a: {"price": 7.0, "skinport_price": 6.0, "ratio": 1.1, "volume": 3})
    assert client.get(f"/items/{item}/steam-price").json()["source"] == "skinport_estimate"
    assert client.get("/alerts").json()[0]["triggered_price"] == 7.0
    assert pricing.item_price_info(item) == (7.0, True)
    assert [h["alert_id"] for h in history()] == [alert["id"]]


def test_price_without_a_time_is_not_fresh(client, item):
    with get_connection() as conn:
        conn.execute("DELETE FROM steam_cache")
        conn.execute("DELETE FROM price_history WHERE item_id = ?", (item,))
        conn.execute("UPDATE items SET price = 4 WHERE id = ?", (item,))
    assert pricing.item_price_info(item) == (4.0, False)


def test_fresh_history_beats_stale_cache(item):
    set_price(item, 10.0, hours_old=30)
    pricing.save_daily_price(item, 11.0, datetime.now(timezone.utc).isoformat())
    assert pricing.item_price_info(item) == (11.0, True)


# ---------- yarış ve göç ----------


def test_change_between_read_and_write_wins(client, item, monkeypatch):
    """Fiyat kontrolü alarmı okuduktan sonra kullanıcı duraklatırsa tetiklenmez."""
    alert = make(client, item).json()
    real = alert_store.is_hit

    def slow(condition, target, price):
        with get_connection() as other:
            other.execute("UPDATE price_alerts SET is_active = 0 WHERE id = ?", (alert["id"],))
        return real(condition, target, price)

    monkeypatch.setattr(alert_store, "is_hit", slow)
    assert pricing.check_price_alerts(item, 5.0) == [] and history() == []


def test_old_database_is_upgraded_in_place(tmp_path, monkeypatch):
    path = tmp_path / "eski.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price REAL NOT NULL,
                            change TEXT NOT NULL);
        INSERT INTO items VALUES (1, 'Eski Skin', 5, '0%');
        CREATE TABLE price_alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL,
            condition TEXT NOT NULL, target_price REAL NOT NULL, is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, triggered_at TEXT, triggered_price REAL,
            FOREIGN KEY (item_id) REFERENCES items(id));
        INSERT INTO price_alerts VALUES (7, 1, 'below', 4, 1, '2026-01-01T00:00:00+00:00', NULL, NULL);
        INSERT INTO price_alerts VALUES (8, 1, 'above', 4, 0, '2026-01-01T00:00:00+00:00', 'x', 5);
        CREATE TABLE push_subscriptions (endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'browser', alerts TEXT NOT NULL DEFAULT '[]',
            fired TEXT NOT NULL DEFAULT '{}', lang TEXT NOT NULL DEFAULT 'tr', created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, last_sent_at TEXT, fail_count INTEGER NOT NULL DEFAULT 0);
        INSERT INTO push_subscriptions (endpoint, p256dh, auth, created_at, updated_at) VALUES ('e','p','a','x','x');
    """)
    old.commit()
    old.close()
    monkeypatch.setattr(db.config, "DB_PATH", path)
    for _ in range(2):                    # ikinci açılış da sorunsuz
        db.init_db()
        db.ensure_history_table()
        push.init_tables()
    skinport_fallback.init_tables()
    alerts = {a["id"]: a for a in alert_store.list_all()}
    assert set(alerts) == {7, 8} and alerts[7]["note"] is None and alerts[7]["start_price"] is None
    assert alerts[7]["is_active"] == 1 and alerts[8]["triggered_price"] == 5
    assert push.get_subscription("e")["pending"] == "[]"


# ---------- herkese açık kip ----------


def test_public_mode_closes_every_alert_route(client, item, monkeypatch):
    alert = make(client, item).json()
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    monkeypatch.setattr(deploy, "ADMIN_TOKEN", "test-token")
    path = f"/alerts/{alert['id']}"
    calls = [("GET", "/alerts", None), ("POST", "/alerts", {}), ("PATCH", path, {"is_active": 0}),
             ("POST", path + "/rearm", {}), ("DELETE", path, None), ("DELETE", "/alerts?state=triggered", None)]
    for method, url, body in calls:
        assert client.request(method, url, json=body).status_code == 403, (method, url)
    admin = {"X-Admin-Token": "test-token"}
    assert client.patch(path, json={"is_active": 0}, headers=admin).json()["is_active"] == 0
    assert client.request("DELETE", path, headers=admin).status_code == 200
