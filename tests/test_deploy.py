"""Yayın ayarları: herkese açık mod, statik dosya güvenliği, durumsuz uç noktalar."""

import pytest

from server import deploy, skinport_fallback


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    monkeypatch.setattr(deploy, "ADMIN_TOKEN", "test-token")
    yield


def test_static_serves_pages_but_never_secrets(client):
    assert client.get("/").status_code == 200
    assert "text/html" in client.get("/market.html").headers["content-type"]
    for path in ("/main.py", "/market.db", "/.env", "/server/config.py",
                 "/tests/conftest.py", "/requirements.txt", "/seed/seed.db.gz"):
        assert client.get(path).status_code == 404, path


def test_healthz_and_site_info(client):
    assert client.get("/healthz").json() == {"ok": True}
    info = client.get("/site-info").json()
    assert info["public_mode"] is False
    assert client.get("/api").status_code == 200


def test_public_mode_blocks_admin_writes(client, public):
    response = client.post("/watchlist", json={})
    assert response.status_code == 403
    assert client.delete("/items/1").status_code == 403
    # yönetici anahtarıyla engel kalkar (gövde boş olduğu için 422)
    ok = client.post("/watchlist", json={}, headers={"X-Admin-Token": "test-token"})
    assert ok.status_code == 422
    assert client.post("/watchlist", json={}, headers={"X-Admin-Token": "yanlis"}).status_code == 403


def test_public_mode_hides_shared_personal_lists(client, public):
    for path in ("/alerts", "/inventory", "/notification-history"):
        assert client.get(path).status_code == 403
    assert client.get("/items").status_code == 200


def test_public_evaluate_endpoints_are_stateless(client, public):
    from server.db import get_connection

    def counts():
        with get_connection() as conn:
            return [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in ("price_alerts", "inventory", "notification_history")]

    item = client.post(
        "/items", json={"name": "Test Skin", "price": 10, "change": "+0%"},
        headers={"X-Admin-Token": "test-token"},
    ).json()
    item_id = item["id"]
    # Canlıda olduğu gibi: Steam cevap vermeyince Skinport tahmini şimdiki zamanla kaydedilir.
    skinport_fallback.save(item_id, {"price": 10.0})
    before = counts()

    res = client.post("/public/alerts/evaluate", json={"alerts": [
        {"id": 1, "item_id": item_id, "condition": "above", "target_price": 5},
        {"id": 2, "item_id": item_id, "condition": "below", "target_price": 5},
        {"id": 3, "item_id": 999999, "condition": "below", "target_price": 5},
    ]}).json()
    assert res["fired"] == [1]
    assert [a["id"] for a in res["alerts"]] == [1, 2]

    inv = client.post("/public/inventory/evaluate", json={"entries": [
        {"id": 7, "item_id": item_id, "quantity": 2, "buy_price": 4},
    ]}).json()
    assert inv["summary"]["positions"] == 1
    assert inv["entries"][0]["cost"] == 8

    assert counts() == before          # sunucuda hiçbir şey kaydedilmedi


def test_chat_rate_limit(monkeypatch):
    monkeypatch.setattr(deploy, "CHAT_LIMIT", 2)
    deploy._chat_limiter.clear()
    assert deploy.chat_allowed("1.2.3.4")
    assert deploy.chat_allowed("1.2.3.4")
    assert not deploy.chat_allowed("1.2.3.4")
    assert deploy.chat_allowed("5.6.7.8")


def test_chat_global_limit_stops_ip_spoofing(monkeypatch):
    monkeypatch.setattr(deploy, "CHAT_LIMIT", 5)
    monkeypatch.setattr(deploy, "CHAT_GLOBAL_LIMIT", 3)
    deploy._chat_limiter.clear()
    assert all(deploy.chat_allowed(f"10.0.0.{i}") for i in range(3))
    assert not deploy.chat_allowed("10.0.0.99")
    deploy._chat_limiter.clear()


def test_client_ip_ignores_spoofed_forwarded_for():
    class Req:
        def __init__(self, headers):
            self.headers = headers
            self.client = None

    # ziyaretçinin yazdığı ilk değer değil, vekilin eklediği son değer
    assert deploy.client_ip(Req({"x-forwarded-for": "1.1.1.1, 9.9.9.9"})) == "9.9.9.9"
    assert deploy.client_ip(Req({"cf-connecting-ip": "8.8.8.8",
                                 "x-forwarded-for": "1.1.1.1, 9.9.9.9"})) == "8.8.8.8"


def test_security_headers_and_hidden_docs(client, public):
    response = client.get("/market.html")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path
    assert client.get("/openapi.json", headers={"X-Admin-Token": "test-token"}).status_code == 200


def test_steam_lookup_rate_limit(client, public, monkeypatch):
    monkeypatch.setattr(deploy, "STEAM_LOOKUP_LIMIT", 1)
    deploy._steam_limiter.clear()
    from server import pros
    monkeypatch.setattr(pros, "analyze_inventory", lambda profile, refresh=False: {"ok": True})
    assert client.get("/pros/inventory?profile=abc").status_code == 200
    blocked = client.get("/pros/inventory?profile=abc")
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    deploy._steam_limiter.clear()


def test_cors_origins_from_env(monkeypatch):
    monkeypatch.setenv("CS2_CORS_ORIGINS", "https://cs2.netlify.app/, https://x.example")
    origins = deploy.cors_origins()
    assert "https://cs2.netlify.app" in origins
    assert "http://127.0.0.1:5500" in origins
