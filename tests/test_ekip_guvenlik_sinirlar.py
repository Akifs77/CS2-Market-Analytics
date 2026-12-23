"""Gövde sınırı, 422 cevabı, yönetici anahtarı, IP anahtarı, bildirim adresi ve metin temizliği."""

import json
import re
import uuid
from pathlib import Path

import pytest

from server import accounts, bots, deploy, push
from server.routes import account as account_routes
from server.routes import push as push_routes

ROOT = Path(__file__).resolve().parent.parent
JSON = {"Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def _reset_limits():
    for limiter in (account_routes._login_limiter, account_routes._register_limiter,
                    account_routes._sync_limiter, push_routes._sync_limiter, deploy._chat_limiter):
        limiter.clear()


def _chunks(total, seen=None):
    for _ in range(total // 65536 + 1):
        if seen is not None:
            seen.append(1)
        yield b" " * 65536


def _user(client):
    r = client.post("/account/register", json={"username": "g" + uuid.uuid4().hex[:10], "password": "guclu-sifre-1"})
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.mark.parametrize("path", ["/assistant/chat", "/push/sync", "/bot/telegram", "/account/login"])
def test_write_body_limit(client, path):
    big = b'{"x":"' + b"a" * deploy.MAX_BODY + b'"}'
    assert client.post(path, content=big, headers=JSON).status_code == 413
    # Boyutunu söylemeyen (chunked) istek okunurken sayılır.
    r = client.post(path, content=_chunks(4 * deploy.MAX_BODY), headers=JSON)
    assert r.status_code == 413
    assert r.headers["x-content-type-options"] == "nosniff"


def test_account_data_has_larger_limit(client):
    auth = _user(client)
    body = json.dumps({"data": {"cs2X": {"v": "a" * 400_000, "t": 1}}, "base_version": 0}).encode()
    assert len(body) > deploy.MAX_BODY
    assert client.put("/account/data", content=body, headers={**auth, **JSON}).status_code == 200
    # Parça parça gönderilen küçük gövde de eksiksiz ulaşır.
    body = json.dumps({"data": {"cs2X": {"v": "b" * 100_000, "t": 1}}, "base_version": 1}).encode()
    r = client.put("/account/data", content=(body[i:i + 7000] for i in range(0, len(body), 7000)),
                   headers={**auth, **JSON})
    assert r.status_code == 200
    assert client.get("/account/data", headers=auth).json()["data"]["cs2X"]["v"] == "b" * 100_000
    r = client.put("/account/data", content=_chunks(deploy.ACCOUNT_MAX_BODY + 65536), headers={**auth, **JSON})
    assert r.status_code == 413


def test_validation_error_does_not_echo_input(client):
    r = client.post("/account/login", json={"username": "x", "password": ["gizli-deger-123"]})
    assert r.status_code == 422
    assert "gizli-deger-123" not in r.text and "input" not in r.json()["detail"][0]
    assert r.json()["detail"][0]["loc"] == ["body", "password"]
    r = client.post("/account/login", content=b'{"username":"x","password":"\\ud83d"}', headers=JSON)
    assert r.status_code == 422


def test_non_ascii_secrets_are_rejected_not_500(client, monkeypatch):
    monkeypatch.setattr(deploy, "ADMIN_TOKEN", "test-token")
    r = client.get("/site-info", headers={"X-Admin-Token": "ş".encode()})
    assert r.status_code == 200 and r.json()["admin"] is False
    monkeypatch.setattr(deploy, "ADMIN_TOKEN", "anahtar-ş")
    assert client.get("/site-info", headers={"X-Admin-Token": "anahtar-ş".encode()}).json()["admin"] is True
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:" + "a" * 30)
    assert bots.verify_telegram("\u00fc") is False
    assert bots.verify_telegram(bots.tg_secret()) is True


class _Req:
    client = None

    def __init__(self, **headers):
        self.headers = {k.replace("_", "-"): v for k, v in headers.items()}


def test_client_ip_ipv6_network_and_true_client_ip():
    a = deploy.client_ip(_Req(cf_connecting_ip="2001:db8:1:2::1"))
    assert a == deploy.client_ip(_Req(cf_connecting_ip="2001:db8:1:2:ffff::9"))
    assert a != deploy.client_ip(_Req(cf_connecting_ip="2001:db8:1:3::1"))
    # Ziyaretçinin yazabildiği başlık kullanılmaz.
    assert deploy.client_ip(_Req(true_client_ip="1.1.1.1", x_forwarded_for="2.2.2.2, 9.9.9.9")) == "9.9.9.9"


def test_rate_limiter_memory_is_bounded():
    limiter = deploy.RateLimiter(per_ip=1, window=600, total=3)
    assert [limiter.allow(str(i)) for i in range(5)] == [True, True, True, False, False]
    assert len(limiter.hits) == 3              # reddedilen IP'ler yer tutmaz
    limiter = deploy.RateLimiter(per_ip=1, window=600)
    for i in range(6000):
        limiter.allow(str(i))
    assert len(limiter.hits) <= 5001
    assert not limiter.allow("5999")           # yeni kayıtlar silinmedi


def test_lone_surrogate_in_account_data(client):
    auth = _user(client)
    body = b'{"base_version":0,"data":{"cs2SkinNotes":{"v":"not \\ud83d \\ud83d\\ude00","t":1}}}'
    assert client.put("/account/data", content=body, headers={**auth, **JSON}).status_code == 200
    assert client.get("/account/data", headers=auth).json()["data"]["cs2SkinNotes"]["v"] == "not \ufffd \U0001F600"


def test_device_push_keys_are_not_synced():
    data = {k: {"v": "x", "t": 1} for k in ("cs2PushEndpoint", "cs2PushKey", "cs2PushOff", "cs2Lang")}
    assert list(accounts.clean_data(data)) == ["cs2Lang"]
    js = (ROOT / "hesap.js").read_text(encoding="utf-8")
    never = set(re.findall(r'"(cs2\w+)"', js.split("const NEVER = new Set([")[1].split("]);")[0]))
    assert never == accounts.NEVER_SYNC


@pytest.mark.parametrize("url", [
    "https://evil.com\\.fcm.googleapis.com/x",
    "https://127.0.0.1\\.push.apple.com/x",
    "https://fcm.googleapis.com/\nx",
    "https://fcm.googleapis.com/ş",
    "https://a@fcm.googleapis.com/x",
    "https://fcm.googleapis.com:abc/x",
    "https://[fcm.googleapis.com/x",
])
def test_push_endpoint_parser_tricks(url):
    assert push.valid_endpoint(url) is False


def test_one_bad_subscription_does_not_stop_everyones_alerts(monkeypatch):
    from server.db import get_connection
    with get_connection() as conn:
        item_id = conn.execute("INSERT INTO items (name, price, change) VALUES ('Alarm Testi', 5, '0%')").lastrowid
        conn.execute("DELETE FROM push_subscriptions")
    public, _ = push.generate_keypair()
    auth = push.b64u(b"a" * 16)
    alert = {"id": 1, "condition": "above", "target_price": 1}
    good = "https://fcm.googleapis.com/fcm/send/iyi"
    push.subscribe("https://fcm.googleapis.com/fcm/send/kotu", public, auth,
                   alerts=[{**alert, "item_id": 10 ** 30}, {**alert, "item_id": 1, "target_price": float("inf")}])
    push.subscribe(good, public, auth, alerts=[{**alert, "item_id": item_id}])
    with get_connection() as conn:             # eski sürümden kalmış bozuk kayıt
        conn.execute("UPDATE push_subscriptions SET alerts = ? WHERE endpoint LIKE '%kotu'",
                     (json.dumps([{**alert, "item_id": 10 ** 30, "is_active": 1}]),))
    sent = []
    monkeypatch.setattr(push, "send", lambda sub, message, **k: sent.append(sub["endpoint"]) or 201)
    try:
        assert push.check_browser_alerts(lambda i: 5.0) == 1
        assert sent == [good]
        assert push._item_names(set(range(1, 40000)))[item_id] == "Alarm Testi"
    finally:
        with get_connection() as conn:
            conn.execute("DELETE FROM push_subscriptions")
            conn.execute("DELETE FROM items WHERE id = ?", (item_id,))


def test_service_worker_never_ignores_query():
    code = (ROOT / "sw.js").read_text(encoding="utf-8")
    assert "ignoreSearch" not in code
    assert int(re.search(r'VERSION = "sp-pwa-(\d+)"', code).group(1)) >= 5


def test_backup_file_has_no_session_token():
    code = (ROOT / "public-store.js").read_text(encoding="utf-8")
    skipped = code.split("NOT_IN_BACKUP = new Set([")[1].split("]);")[0]
    assert "KEYS.admin" in skipped and '"cs2Account"' in skipped


def test_delete_account_removes_every_row(client):
    name = "g" + uuid.uuid4().hex[:10]
    reg = client.post("/account/register", json={"username": name, "password": "guclu-sifre-1"}).json()
    auth = {"Authorization": "Bearer " + reg["token"]}
    client.post("/account/login", json={"username": name, "password": "guclu-sifre-1"})
    client.put("/account/data", json={"data": {"cs2Lang": {"v": "tr", "t": 1}}, "base_version": 0}, headers=auth)

    def counts():
        with accounts._connect() as conn:
            uid = uid_of["id"]
            return [conn.one(f"SELECT COUNT(*) FROM {t} WHERE {c} = ?", (uid,))[0]
                    for t, c in (("sp_users", "id"), ("sp_sessions", "user_id"), ("sp_user_data", "user_id"))]

    with accounts._connect() as conn:
        uid_of = {"id": conn.one("SELECT id FROM sp_users WHERE username_key = ?", (name,))[0]}
    assert counts() == [1, 2, 1]
    assert client.post("/account/delete", json={"password": "guclu-sifre-1"}, headers=auth).status_code == 200
    assert counts() == [0, 0, 0]
    assert client.get("/account/data", headers=auth).status_code == 401
