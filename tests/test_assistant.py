"""Yapay zeka asistanı testleri (Claude çağrılmaz, kural motoru test edilir)."""

from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture(autouse=True)
def no_claude(monkeypatch):
    # Gerçek .env'deki anahtar testlerde kullanılmasın.
    from server import assistant
    monkeypatch.setattr(assistant, "_api_key", lambda: None)


def _make_item(client, name="AI Test Skin", days=60):
    item_id = client.post(
        "/items", json={"name": name, "price": 10.0, "change": "+0%"}
    ).json()["id"]
    now = datetime.now(timezone.utc)
    for day in range(days):
        client.post(
            f"/items/{item_id}/history",
            json={
                "recorded_at": (now - timedelta(days=days - day)).isoformat(),
                "price": 10 + day * 0.1,
            },
        )
    return item_id


def test_status_without_key(client):
    data = client.get("/assistant/status").json()
    assert data["claude_enabled"] is False
    assert "ANTHROPIC_API_KEY" in data["reason"]


def test_item_explain_and_chat_use_rules(client):
    item_id = _make_item(client)

    intro = client.get(f"/assistant/explain?item_id={item_id}").json()
    assert intro["source"] == "rules"
    assert "AI Test Skin" in intro["reply"]

    reply = client.post(
        "/assistant/chat",
        json={"message": "Bu tahmin ne kadar güvenilir?", "item_id": item_id},
    ).json()
    assert reply["source"] == "rules"
    assert "Güvenilirlik" in reply["reply"]

    risk = client.post(
        "/assistant/chat", json={"message": "riskleri neler", "item_id": item_id}
    ).json()
    assert "Risk" in risk["reply"]


def test_market_chat(client):
    _make_item(client, name="AI Market Skin")
    data = client.post("/assistant/chat", json={"message": "hangisi ucuz?"}).json()
    assert data["source"] == "rules"
    assert "Sinyal sıralaması" in data["reply"]


def test_chat_missing_item_404(client):
    assert client.post(
        "/assistant/chat", json={"message": "x", "item_id": 999999}
    ).status_code == 404


def test_history_cleaning():
    from server.assistant import _clean_history

    cleaned = _clean_history([
        {"role": "assistant", "content": "giriş"},
        {"role": "user", "content": "a"},
        {"role": "user", "content": "b"},
        {"role": "assistant", "content": "c"},
        {"role": "user", "content": "son"},
    ])
    assert [t["role"] for t in cleaned] == ["user", "assistant"]
    assert cleaned[0]["content"] == "a\n\nb"


def test_events_parsed_from_events_js():
    from server.assistant import load_events

    events = load_events()
    assert events and all(e["title"] for e in events)
