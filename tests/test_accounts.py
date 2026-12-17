"""Kullanıcı hesabı ve senkron testleri (geçici SQLite)."""

import uuid

import pytest

from server import accounts, deploy
from server.routes import account as account_routes


@pytest.fixture(autouse=True)
def _reset_limits():
    for limiter in (account_routes._login_limiter, account_routes._register_limiter,
                    account_routes._sync_limiter):
        limiter.clear()
    yield


def _name():
    return "u" + uuid.uuid4().hex[:10]


def _register(client, name=None, password="guclu-sifre-1"):
    name = name or _name()
    r = client.post("/account/register", json={"username": name, "password": password})
    assert r.status_code == 201, r.text
    return name, r.json()


def _auth(token):
    return {"Authorization": "Bearer " + token}


def test_register_login_me(client):
    name, reg = _register(client)
    assert reg["token"] and reg["recovery_code"].count("-") == 4
    assert reg["user"]["username"] == name
    assert "no-store" in client.post("/account/login", json={"username": name, "password": "guclu-sifre-1"}).headers["cache-control"]

    r = client.get("/account/me", headers=_auth(reg["token"]))
    assert r.status_code == 200 and r.json()["username"] == name

    # Büyük/küçük harf fark etmez, aynı ad ikinci kez alınamaz.
    r = client.post("/account/register", json={"username": name.upper(), "password": "baska-sifre-9"})
    assert r.status_code == 409

    r = client.post("/account/login", json={"username": name.upper(), "password": "guclu-sifre-1"})
    assert r.status_code == 200 and r.json()["token"] != reg["token"]


def test_bad_inputs(client):
    assert client.post("/account/register", json={"username": "ab", "password": "guclu-sifre-1"}).status_code == 400
    assert client.post("/account/register", json={"username": "<script>", "password": "guclu-sifre-1"}).status_code == 400
    assert client.post("/account/register", json={"username": _name(), "password": "kisa"}).status_code == 400
    assert client.post("/account/register", json={"username": _name(), "password": "aaaaaaaaaa"}).status_code == 400
    name, _ = _register(client)
    r = client.post("/account/login", json={"username": name, "password": "yanlis-sifre"})
    assert r.status_code == 401
    r2 = client.post("/account/login", json={"username": "yok_" + name, "password": "yanlis-sifre"})
    # Var olan / olmayan kullanıcıda aynı mesaj (kullanıcı adı tahmini yok).
    assert r2.status_code == 401 and r2.json()["detail"] == r.json()["detail"]


def test_no_token_or_fake_token(client):
    assert client.get("/account/me").status_code == 401
    assert client.get("/account/data", headers=_auth("sahte")).status_code == 401
    assert client.put("/account/data", json={"data": {}, "base_version": 0}).status_code == 401


def test_passwords_not_stored_plain(client):
    name, reg = _register(client, password="cok-gizli-sifre-42")
    with accounts._connect() as conn:
        row = conn.one("SELECT pw_hash, recovery_hash FROM sp_users WHERE username_key = ?", (name.lower(),))
        sess = conn.execute("SELECT token_hash FROM sp_sessions").fetchall()
    assert "cok-gizli-sifre-42" not in row[0] and row[0].startswith("scrypt$")
    assert reg["recovery_code"].replace("-", "") not in row[1]
    assert all(reg["token"] != s[0] for s in sess)


def test_sync_roundtrip_and_conflict(client):
    _, reg = _register(client)
    h = _auth(reg["token"])
    r = client.get("/account/data", headers=h)
    assert r.json() == {"data": {}, "version": 0, "updated_at": None}

    data = {
        "cs2SkinFavorites": {"v": '["AK-47 | Redline"]', "t": 1000},
        "cs2AdminToken": {"v": "gizli", "t": 1},        # asla senkronlanmaz
        "bad key": {"v": "x", "t": 1},
        "cs2Theme": {"v": None, "t": 5},               # silinmiş kayıt
    }
    r = client.put("/account/data", json={"data": data, "base_version": 0}, headers=h)
    assert r.status_code == 200 and r.json()["version"] == 1

    got = client.get("/account/data", headers=h).json()
    assert set(got["data"]) == {"cs2SkinFavorites", "cs2Theme"}
    assert got["version"] == 1

    # Eski sürümle yazma -> 409 ve güncel veri geri gelir.
    r = client.put("/account/data", json={"data": {}, "base_version": 0}, headers=h)
    assert r.status_code == 409
    assert r.json()["version"] == 1 and "cs2SkinFavorites" in r.json()["data"]

    r = client.put("/account/data", json={"data": {"cs2Lang": {"v": "en", "t": 2}}, "base_version": 1}, headers=h)
    assert r.status_code == 200 and r.json()["version"] == 2


def test_users_cannot_see_each_other(client):
    _, a = _register(client)
    _, b = _register(client)
    client.put("/account/data", json={"data": {"cs2SkinNotes": {"v": "[1]", "t": 1}}, "base_version": 0},
               headers=_auth(a["token"]))
    assert client.get("/account/data", headers=_auth(b["token"])).json()["data"] == {}


def test_too_large(client):
    _, reg = _register(client)
    big = {"cs2Big": {"v": "x" * (accounts.MAX_DATA_BYTES + 10), "t": 1}}
    r = client.put("/account/data", json={"data": big, "base_version": 0}, headers=_auth(reg["token"]))
    assert r.status_code == 413


def test_logout_password_change_recover_delete(client):
    name, reg = _register(client)
    login2 = client.post("/account/login", json={"username": name, "password": "guclu-sifre-1"}).json()

    # Şifre değişince diğer cihazın oturumu kapanır, bu cihaz açık kalır.
    r = client.post("/account/password", json={"old_password": "guclu-sifre-1", "new_password": "yeni-sifre-77"},
                    headers=_auth(reg["token"]))
    assert r.status_code == 200
    assert client.get("/account/me", headers=_auth(login2["token"])).status_code == 401
    assert client.get("/account/me", headers=_auth(reg["token"])).status_code == 200

    # Kurtarma kodu: yanlış kod reddedilir, doğru kod yeni şifre + yeni kod verir.
    bad = client.post("/account/recover", json={"username": name, "recovery_code": "AAAA-BBBB-CCCC-DDDD-EEEE",
                                                "new_password": "kurtarilan-1"})
    assert bad.status_code == 401
    rec = client.post("/account/recover", json={"username": name, "recovery_code": reg["recovery_code"].lower(),
                                                "new_password": "kurtarilan-1"})
    assert rec.status_code == 200 and rec.json()["recovery_code"] != reg["recovery_code"]
    assert client.get("/account/me", headers=_auth(reg["token"])).status_code == 401
    token = rec.json()["token"]
    assert client.post("/account/login", json={"username": name, "password": "kurtarilan-1"}).status_code == 200
    # Eski kurtarma kodu artık çalışmaz.
    assert client.post("/account/recover", json={"username": name, "recovery_code": reg["recovery_code"],
                                                 "new_password": "baska-sifre-2"}).status_code == 401

    client.post("/account/logout", headers=_auth(token))
    assert client.get("/account/me", headers=_auth(token)).status_code == 401

    token = client.post("/account/login", json={"username": name, "password": "kurtarilan-1"}).json()["token"]
    assert client.post("/account/delete", json={"password": "yanlis"}, headers=_auth(token)).status_code == 401
    assert client.post("/account/delete", json={"password": "kurtarilan-1"}, headers=_auth(token)).status_code == 200
    assert client.post("/account/login", json={"username": name, "password": "kurtarilan-1"}).status_code == 401


def test_login_rate_limit(client):
    name, _ = _register(client)
    codes = [client.post("/account/login", json={"username": name, "password": "yanlis-sifre"}).status_code
             for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429


def test_public_mode_allows_account_writes(client, monkeypatch):
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    name, reg = _register(client)
    r = client.put("/account/data", json={"data": {"cs2Lang": {"v": "tr", "t": 1}}, "base_version": 0},
                   headers=_auth(reg["token"]))
    assert r.status_code == 200
    # Diğer yazmalar hâlâ kapalı.
    assert client.post("/alerts", json={}).status_code == 403


def test_body_size_guard(client):
    r = client.put("/account/data", content=b"{" + b" " * (deploy.ACCOUNT_MAX_BODY + 5) + b"}",
                   headers={"Content-Type": "application/json"})
    assert r.status_code == 413
