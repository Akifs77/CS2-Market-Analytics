"""Discord / Telegram bildirimleri (ağ isteği taklit edilir)."""

import pytest

from server import notify

DISCORD = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 68
TG_TOKEN = "123456789:" + "B" * 35


class FakeResponse:
    def __init__(self, status=204, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def fake_post(url, json=None, timeout=None, allow_redirects=True):
        calls.append({"url": url, "json": json})
        return FakeResponse(204 if "discord" in url else 200)

    monkeypatch.setattr(notify.requests, "post", fake_post)
    return calls


def test_clean_settings_rejects_foreign_urls():
    for bad in ("https://evil.example/api/webhooks/1/abc", "http://discord.com/api/webhooks/123456/" + "a" * 30,
                "https://discord.com.evil.io/api/webhooks/123456/" + "a" * 30):
        with pytest.raises(notify.ChannelError):
            notify.clean_settings({"discord_webhook": bad})
    with pytest.raises(notify.ChannelError):
        notify.clean_settings({"telegram_token": TG_TOKEN, "telegram_chat_id": "not a chat"})
    ok = notify.clean_settings({"discord_webhook": DISCORD, "telegram_token": TG_TOKEN, "telegram_chat_id": "-100123"})
    assert notify.active_channels(ok) == ["discord", "telegram"]


def test_alert_message_languages():
    tr = notify.alert_message("AK-47 | Redline", "below", 25, 24.5, "tr")
    en = notify.alert_message("AK-47 | Redline", "above", 25, 26, "en")
    assert "altına düştü" in tr and "$24.50" in tr
    assert "rose above" in en and "$26.00" in en


def test_local_settings_are_masked_and_kept(client, sent):
    saved = client.put("/notify/settings", json={
        "discord_webhook": DISCORD, "telegram_token": TG_TOKEN, "telegram_chat_id": "12345", "lang": "en",
    })
    assert saved.status_code == 200
    view = saved.json()
    assert view["channels"] == ["discord", "telegram"]
    assert DISCORD not in str(view) and TG_TOKEN not in str(view)

    # Maskeli değerlerle tekrar kaydetmek gerçek değerleri silmez.
    again = client.put("/notify/settings", json={**view, "telegram_chat_id": "67890"}).json()
    assert again["channels"] == ["discord", "telegram"]
    assert notify.load_settings()["discord_webhook"] == DISCORD

    result = client.post("/notify/test").json()
    assert result["ok"] is True
    urls = [c["url"] for c in sent]
    assert DISCORD in urls and any("api.telegram.org/bot" in u for u in urls)
    assert any(c["json"].get("chat_id") == "67890" for c in sent)

    assert client.put("/notify/settings", json={"discord_webhook": "https://x.io/hook"}).status_code == 400
    client.put("/notify/settings", json={"discord_webhook": "", "telegram_token": "", "telegram_chat_id": ""})
    assert client.post("/notify/test").status_code == 400


def test_triggered_alert_sends_notification(client, sent):
    from server.pricing import check_price_alerts

    client.put("/notify/settings", json={"discord_webhook": DISCORD, "telegram_token": "", "telegram_chat_id": ""})
    item_id = client.post("/items", json={"name": "Notify Skin", "price": 10.0, "change": "+0%"}).json()["id"]
    try:
        from server.db import get_connection
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO price_alerts (item_id, condition, target_price, is_active, created_at) "
                "VALUES (?, 'below', 12, 1, '2026-01-01T00:00:00+00:00')", (item_id,))
        fired = check_price_alerts(item_id, 11.0)
        assert len(fired) == 1
        import time
        for _ in range(50):
            if sent:
                break
            time.sleep(0.02)
        assert sent and sent[0]["url"] == DISCORD
        assert "Notify Skin" in sent[0]["json"]["content"]
    finally:
        client.put("/notify/settings", json={"discord_webhook": ""})
        client.delete(f"/items/{item_id}")


def test_public_alert_requires_real_trigger(client, sent):
    item_id = client.post("/items", json={"name": "Public Notify Skin", "price": 50.0, "change": "+0%"}).json()["id"]
    try:
        settings = {"discord_webhook": DISCORD}
        not_hit = client.post("/public/notify/alert", json={
            "settings": settings, "alert": {"item_id": item_id, "condition": "below", "target_price": 10}})
        assert not_hit.status_code == 409
        assert not sent

        hit = client.post("/public/notify/alert", json={
            "settings": settings, "alert": {"item_id": item_id, "condition": "above", "target_price": 40}})
        assert hit.status_code == 200 and hit.json()["ok"] is True
        assert "Public Notify Skin" in sent[-1]["json"]["content"]

        bad = client.post("/public/notify/test", json={"settings": {"discord_webhook": "https://x.io/a"}})
        assert bad.status_code == 400
    finally:
        client.delete(f"/items/{item_id}")


def test_send_hides_secrets_on_network_error(monkeypatch):
    def boom(url, **kwargs):
        raise notify.requests.ConnectionError(f"failed for {url}")

    monkeypatch.setattr(notify.requests, "post", boom)
    results = notify.send({"discord_webhook": DISCORD, "telegram_token": TG_TOKEN, "telegram_chat_id": "1234"}, "hi")
    assert results["discord"] == {"ok": False, "error": "bağlantı kurulamadı"}
    assert TG_TOKEN not in str(results) and DISCORD not in str(results)
