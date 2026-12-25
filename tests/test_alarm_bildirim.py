"""Alarm bildirimleri: yeniden deneme, sınır, özet, çift gönderim, tarayıcıyla eşitleme yarışları."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from server import bots, market_all, pricing, push, skinport_fallback
from server.db import get_connection
from tests.test_bots import TOKEN
from tests.test_push import ENDPOINT, _browser_keys

_, P256DH, AUTH, _ = _browser_keys()


@pytest.fixture()
def item(client):
    push.init_tables()
    with get_connection() as conn:
        for table in ("price_alerts", "notification_history", "push_subscriptions"):
            conn.execute(f"DELETE FROM {table}")
        return conn.execute("INSERT INTO items (name, price, change) VALUES ('Bildirim Skin', 0, '0%')").lastrowid


@pytest.fixture()
def box(monkeypatch):
    """Gönderilen mesajlar; box.status değiştirilerek hata taklit edilir."""
    class Box(list):
        status = 201
    out = Box()

    def send(sub, message, **kw):
        out.append(message)
        return out.status
    monkeypatch.setattr(push, "send", send)
    return out


def alert(item, id_="a", condition="below", target=20, **extra):
    return {"id": id_, "item_id": item, "condition": condition, "target_price": target, "is_active": 1, **extra}


def sync(*alerts, **kw):
    return push.subscribe(ENDPOINT, P256DH, AUTH, alerts=list(alerts), **kw)


def check(price=10.0):
    return push.check_browser_alerts(price_of=lambda _id: price)


def due():
    """Bekleme süresi doldu."""
    with get_connection() as conn:
        conn.execute("UPDATE push_subscriptions SET retry_at = 0")


def pending():
    return json.loads(push.get_subscription(ENDPOINT)["pending"])


@pytest.mark.parametrize("status", [0, 429, 500, 503])
def test_failed_send_is_retried_then_sent_once(item, box, status):
    sync(alert(item))
    box.status = status
    assert check() == 0 and len(box) == 1 and len(pending()) == 1
    assert check() == 0 and len(box) == 1                # bekleme dolmadan yeniden denenmez
    due()
    box.status = 201
    assert check(price=99) == 1 and len(box) == 2        # fiyat geri dönse de tetiklenen bildirilir
    due()
    assert check() == 0 and len(box) == 2 and pending() == []


def test_retries_are_bounded_and_spread_out(item, box):
    sync(alert(item))
    box.status = 503
    waits = []
    for _ in range(push.MAX_TRIES + 5):
        check()
        waits.append(push.get_subscription(ENDPOINT)["retry_at"] - time.time())
        due()
    assert len(box) == push.MAX_TRIES and pending() == []
    assert waits[0] < waits[1] < waits[2] and max(waits) <= 3600


def test_old_trigger_is_not_delivered(item, box):
    sync(alert(item))
    box.status = 0
    check()
    queue = pending()
    queue[0]["triggered_at"] = (datetime.now(timezone.utc) - timedelta(hours=push.EXPIRE_HOURS + 1)).isoformat()
    with get_connection() as conn:
        conn.execute("UPDATE push_subscriptions SET retry_at = 0, pending = ?", (json.dumps(queue),))
    box.status = 201
    assert check() == 0 and pending() == []


def test_overflow_is_one_summary(item, box):
    sync(*(alert(item, f"a{i}") for i in range(12)))
    assert check() == push.MAX_SINGLES + 1
    assert [m["kind"] for m in box] == ["alert"] * push.MAX_SINGLES + ["alerts"]
    assert box[-1]["title"].startswith("7 ") and box[-1]["url"] == "/market.html#alerts"
    assert pending() == [] and check() == 0
    assert "7 more" in push.summary_message(json.loads(json.dumps([{"alert_id": 1}] * 7)), "en")["title"]


def test_six_alerts_need_no_summary(item, box):
    sync(*(alert(item, f"a{i}") for i in range(6)))
    assert check() == 6 and {m["kind"] for m in box} == {"alert"}


def test_failure_in_the_middle_keeps_the_rest(item, monkeypatch):
    sync(*(alert(item, f"a{i}") for i in range(4)))
    sent, answers = [], iter([201, 500, 201, 201, 201])
    monkeypatch.setattr(push, "send", lambda s, m, **k: sent.append(m["tag"]) or next(answers))
    assert check() == 1
    due()
    assert check() == 3
    assert sent == ["cs2-alert-a0", "cs2-alert-a1", "cs2-alert-a1", "cs2-alert-a2", "cs2-alert-a3"]


def test_two_workers_never_send_twice(item, monkeypatch):
    sync(alert(item))
    sent = []

    def slow(sub, message, **kw):
        sent.append(message)
        time.sleep(0.2)
        return 201
    monkeypatch.setattr(push, "send", slow)
    threads = [threading.Thread(target=check) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(sent) == 1


def test_repeated_send_replaces_the_first_copy(item, monkeypatch):
    seen = []

    class Resp:
        status_code = 503
    monkeypatch.setattr("requests.post", lambda url, data=None, headers=None, **k: seen.append(headers) or Resp())
    sync(alert(item))
    check(), due(), check()
    assert len(seen) == 2 and seen[0]["Topic"] == seen[1]["Topic"] and len(seen[0]["Topic"]) == 32


def test_our_own_network_error_does_not_drop_subscribers(item):
    sync(alert(item, target=1))
    for _ in range(25):
        push._after_send(ENDPOINT, 0)
    assert push.get_subscription(ENDPOINT)
    for _ in range(20):
        push._after_send(ENDPOINT, 500)
    assert push.get_subscription(ENDPOINT) is None


# ---------- tarayıcı eşitlemesi ----------


def test_paused_alert_never_fires(item, box):
    sync(alert(item, is_active=0, paused=True))
    assert check() == 0 and box == []


def test_edit_during_check_wins(item, box):
    """Sunucu fiyatlara bakarken tarayıcı hedefi değiştirirse yeni hedef geçerlidir."""
    sync(alert(item))

    def price_of(_id):
        sync(alert(item, target=5))
        return 10.0
    assert push.check_browser_alerts(price_of) == 0 and box == []
    stored = json.loads(push.get_subscription(ENDPOINT)["alerts"])
    assert stored[0]["target_price"] == 5 and stored[0]["is_active"] == 1


def test_delete_during_check_wins(item, box):
    sync(alert(item))
    assert push.check_browser_alerts(lambda _id: sync() and 10.0) == 0 and box == []


def test_edited_alert_watches_the_new_target(item, box):
    sync(alert(item))
    assert check() == 1
    result = sync(alert(item, target=5))             # tetiklendiğini bilmeden düzenlendi
    assert result["fired"] == [] and result["active"] == 1
    assert check(10.0) == 0 and check(4.0) == 1


def test_pause_or_delete_drops_the_waiting_push(item, box):
    for last in ([alert(item, is_active=0, paused=True)], [], [alert(item, target=5)]):
        with get_connection() as conn:
            conn.execute("DELETE FROM push_subscriptions")
        box.clear()
        box.status = 0
        sync(alert(item))
        check()
        assert len(pending()) == 1
        sync(*last)
        assert pending() == []


def test_known_trigger_is_not_reported_or_refired(item, box):
    sync(alert(item))
    check()
    assert [f["alert_id"] for f in sync(alert(item))["fired"]] == ["a"]
    done = alert(item, is_active=0, paused=False)
    assert sync(done)["fired"] == []                 # temizlenen geçmiş geri dolmaz
    sync(alert(item))                                # geç kalmış eski istek
    assert check() == 0 and len(box) == 1


def test_resumed_alert_can_fire_again(item, box):
    sync(alert(item))
    check()
    sync(alert(item, is_active=0, paused=True))
    assert sync(alert(item))["active"] == 1
    assert check() == 1


def test_sent_flag_tells_the_page(item, box):
    sync(alert(item))
    check()
    assert sync(alert(item))["fired"][0]["sent"] == 1


def test_service_worker_renewal_keeps_language_and_mode(client, item):
    sync(mode="server", lang="en")
    keys = {"p256dh": P256DH, "auth": AUTH}
    res = client.post("/push/sync", json={"subscription": {"endpoint": ENDPOINT + "-2", "keys": keys},
                                          "old_endpoint": ENDPOINT})
    assert res.status_code == 200, res.text
    sub = push.get_subscription(ENDPOINT + "-2")
    assert (sub["mode"], sub["lang"]) == ("server", "en")


def test_waiting_push_survives_endpoint_change(item, box):
    sync(alert(item))
    box.status = 0
    check()
    push.subscribe(ENDPOINT + "-3", P256DH, AUTH, old_endpoint=ENDPOINT)
    box.status = 201
    assert check(99) == 1


def test_stale_tracked_price_does_not_push(item, box):
    skinport_fallback.save(item, {"price": 10.0})
    with get_connection() as conn:
        conn.execute("UPDATE steam_cache SET fetched_at = '2026-01-01T00:00:00+00:00' WHERE item_id = ?", (item,))
        conn.execute("DELETE FROM price_history WHERE item_id = ?", (item,))
    sync(alert(item))
    assert push.check_browser_alerts() == 0 and box == []
    skinport_fallback.save(item, {"price": 10.0})
    assert push.check_browser_alerts() == 1


# ---------- yerel kip ----------


def test_server_alert_push_is_queued_with_the_trigger(client, item, box, monkeypatch):
    monkeypatch.setattr(push, "deliver_in_background", lambda: None)      # sunucu tam burada kapandı
    skinport_fallback.save(item, {"price": 10.0})
    sync(mode="server")
    made = [client.post("/alerts", json={"item_id": item, "condition": "below", "target_price": t}).json()["id"]
            for t in (8, 7)]
    assert pricing.check_price_alerts(item, 6.0) == made
    assert box == [] and len(pending()) == 2
    client.delete(f"/alerts/{made[0]}")                  # beklerken silindi: bildirilmez
    assert push.check_browser_alerts() == 1
    assert box[0]["alert"]["alert_id"] == made[1] and pending() == []


# ---------- bot ----------


def test_bot_does_not_repeat_or_use_old_prices(client, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setattr(market_all, "_load_index", lambda force=False: None)
    row = {"market_hash_name": "X", "price": 5.0}
    monkeypatch.setitem(market_all._state, "rows", [row])
    monkeypatch.setitem(market_all._state, "by_name", {"X": row})
    bots.init_tables()
    with get_connection() as conn:
        conn.execute("DELETE FROM bot_alerts")
        market_all._meta_set(conn, "market_fetched_at", "2026-01-01T00:00:00+00:00")
    monkeypatch.setitem(market_all._state, "loaded_at", "2026-01-01T00:00:00+00:00" + "|")
    for chat in ("1", "2"):
        bots.alert_add("telegram", chat, chat, "X", "below", 6, "en")
    sent = []

    def crash_on_second(chat_id, text, **kw):
        if len(sent) == 1 and chat_id == "2":
            raise RuntimeError("yarıda kaldı")
        sent.append(chat_id)
        return True
    monkeypatch.setattr(bots, "tg_send", crash_on_second)
    assert bots.check_alerts() == 0 and sent == []       # tablo bayat
    with get_connection() as conn:
        market_all._meta_set(conn, "market_fetched_at", datetime.now(timezone.utc).isoformat())
    monkeypatch.setitem(market_all._state, "loaded_at", datetime.now(timezone.utc).isoformat() + "|")
    with pytest.raises(RuntimeError):
        bots.check_alerts()
    sent.append("-")
    assert bots.check_alerts() == 1 and sent == ["1", "-", "2"]
