"""Telefon bildirimleri (Web Push): şifreleme, VAPID, abonelik, alarm kontrolü."""

import base64
import json

import pytest

from server import push
from server.db import get_connection


def _browser_keys():
    """Gerçek bir tarayıcı aboneliği gibi: P-256 anahtar + 16 bayt auth."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    return key, push.b64u(public), push.b64u(auth), auth


ENDPOINT = "https://fcm.googleapis.com/fcm/send/test-abc"


@pytest.fixture(autouse=True)
def clean(client):
    push.init_tables()
    with get_connection() as conn:
        conn.execute("DELETE FROM push_subscriptions")
    yield


def test_encrypt_roundtrip_with_http_ece():
    http_ece = pytest.importorskip("http_ece")
    key, p256dh, auth_b64, auth = _browser_keys()
    message = json.dumps({"title": "Fiyat alarmı: AK-47 | Redline", "body": "şu an $12.34"}).encode()
    body = push.encrypt(message, p256dh, auth_b64)
    plain = http_ece.decrypt(body, private_key=key, auth_secret=auth, version="aes128gcm")
    assert plain == message


def test_vapid_header_is_valid_es256_jwt():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    keys = dict(zip(("public", "private"), push.generate_keypair()))
    header = push.vapid_header(ENDPOINT, keys)
    assert header.startswith("vapid t=") and header.endswith(f", k={keys['public']}")
    token = header[len("vapid t="):].split(",")[0]
    head, claims, sig = token.split(".")
    data = json.loads(base64.urlsafe_b64decode(claims + "=="))
    assert data["aud"] == "https://fcm.googleapis.com" and data["exp"] > 0
    raw = push.b64u_decode(sig)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.b64u_decode(keys["public"]))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                  f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize("url,ok", [
    (ENDPOINT, True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
    ("https://web.push.apple.com/abc", True),
    ("https://wns2-db5p.notify.windows.com/w/?token=x", True),
    ("http://fcm.googleapis.com/fcm/send/x", False),
    ("https://evil.example.com/fcm.googleapis.com", False),
    ("https://fcm.googleapis.com.evil.com/x", False),
    ("https://127.0.0.1/x", False),
    ("https://fcm.googleapis.com:8443/x", False),
])
def test_endpoint_allowlist(url, ok):
    assert push.valid_endpoint(url) is ok


def test_config_and_sync_and_unsubscribe(client):
    cfg = client.get("/push/config").json()
    assert cfg["enabled"] is True and len(push.b64u_decode(cfg["public_key"])) == 65

    _, p256dh, auth, _ = _browser_keys()
    alerts = [{"id": "a1", "item_id": 1, "condition": "below", "target_price": 5, "is_active": 1}]
    res = client.post("/push/sync", json={"subscription": {"endpoint": ENDPOINT, "keys": {"p256dh": p256dh, "auth": auth}},
                                          "alerts": alerts, "lang": "en"})
    assert res.status_code == 200, res.text
    assert res.json()["active"] == 1 and res.json()["fired"] == []
    sub = push.get_subscription(ENDPOINT)
    assert sub["lang"] == "en" and json.loads(sub["alerts"])[0]["id"] == "a1"

    bad = client.post("/push/sync", json={"subscription": {"endpoint": "https://evil.example.com/x",
                                                           "keys": {"p256dh": p256dh, "auth": auth}}})
    assert bad.status_code == 400

    assert client.post("/push/unsubscribe", json={"endpoint": ENDPOINT}).json()["removed"] is True
    assert push.get_subscription(ENDPOINT) is None


def _tracked_item():
    with get_connection() as conn:
        row = conn.execute("SELECT id, name FROM items ORDER BY id LIMIT 1").fetchone()
        if row is None:
            conn.execute("INSERT INTO items (name, price, change) VALUES ('AK-47 | Redline', 12.0, '0%')")
            row = conn.execute("SELECT id, name FROM items ORDER BY id LIMIT 1").fetchone()
    return row["id"], row["name"]


def test_browser_alert_fires_once_and_reported_on_sync(monkeypatch):
    item_id, name = _tracked_item()
    _, p256dh, auth, _ = _browser_keys()
    push.subscribe(ENDPOINT, p256dh, auth, alerts=[
        {"id": "x1", "item_id": item_id, "condition": "below", "target_price": 20, "is_active": 1},
        {"id": "x2", "item_id": item_id, "condition": "above", "target_price": 999, "is_active": 1},
    ])
    sent = []

    class Resp:
        status_code = 201

    def fake_post(url, data=None, headers=None, **kw):
        sent.append((url, headers, data))
        return Resp()

    monkeypatch.setattr("requests.post", fake_post)
    assert push.check_browser_alerts(price_of=lambda _id: 10.0) == 1
    assert len(sent) == 1
    url, headers, data = sent[0]
    assert url == ENDPOINT and headers["Content-Encoding"] == "aes128gcm"
    assert headers["Authorization"].startswith("vapid t=")

    # İkinci tur: aynı alarm tekrar bildirilmez.
    assert push.check_browser_alerts(price_of=lambda _id: 10.0) == 0

    # Tarayıcı (hâlâ aktif sanıyor) eşitleyince tetiklenen alarm ona bildirilir ve aktif sayılmaz.
    result = push.subscribe(ENDPOINT, p256dh, auth, alerts=[
        {"id": "x1", "item_id": item_id, "condition": "below", "target_price": 20, "is_active": 1},
        {"id": "x2", "item_id": item_id, "condition": "above", "target_price": 999, "is_active": 1},
    ])
    assert [f["alert_id"] for f in result["fired"]] == ["x1"]
    assert result["fired"][0]["item_name"] == name and result["active"] == 1

    # Tarayıcı alarmı silince kayıt da temizlenir.
    result = push.subscribe(ENDPOINT, p256dh, auth, alerts=[])
    assert result["fired"] == [] and result["active"] == 0


def test_gone_subscription_is_removed(monkeypatch):
    _, p256dh, auth, _ = _browser_keys()
    push.subscribe(ENDPOINT, p256dh, auth, alerts=[])

    class Gone:
        status_code = 410

    monkeypatch.setattr("requests.post", lambda *a, **k: Gone())
    assert push.send(push.get_subscription(ENDPOINT), push.test_message()) == 410
    assert push.get_subscription(ENDPOINT) is None


def test_resubscribe_moves_alerts():
    item_id, _ = _tracked_item()
    _, p256dh, auth, _ = _browser_keys()
    push.subscribe(ENDPOINT, p256dh, auth, alerts=[
        {"id": "m1", "item_id": item_id, "condition": "below", "target_price": 3, "is_active": 1}])
    new = ENDPOINT + "-new"
    result = push.subscribe(new, p256dh, auth, alerts=None, old_endpoint=ENDPOINT)
    assert result["active"] == 1
    assert push.get_subscription(ENDPOINT) is None and push.get_subscription(new) is not None


def test_alert_message_languages():
    entry = {"alert_id": 7, "item_id": 3, "item_name": "AWP | Asiimov", "condition": "above",
             "target_price": 100, "triggered_price": 101.5}
    tr, en = push.alert_message(entry, "tr"), push.alert_message(entry, "en")
    assert "üstüne" in tr["body"] and "$101.50" in tr["body"] and tr["url"] == "/item.html?id=3"
    assert en["title"].startswith("Price alert") and en["tag"] == "cs2-alert-7"


def test_pwa_files_served(client):
    man = client.get("/manifest.webmanifest")
    assert man.status_code == 200 and "manifest+json" in man.headers["content-type"]
    data = man.json()
    assert data["display"] == "standalone" and any(i["purpose"] == "maskable" for i in data["icons"])
    for icon in data["icons"]:
        assert client.get(icon["src"]).status_code == 200, icon["src"]
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["cache-control"] == "no-cache"
    assert "javascript" in sw.headers["content-type"]
    assert client.get("/offline.html").status_code == 200
    page = client.get("/market.html").text
    assert 'rel="manifest"' in page and "pwa.js?v=" in page


def test_public_mode_allows_push_but_forces_browser_mode(client, monkeypatch):
    from server import deploy

    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    _, p256dh, auth, _ = _browser_keys()
    res = client.post("/push/sync", json={"subscription": {"endpoint": ENDPOINT, "keys": {"p256dh": p256dh, "auth": auth}},
                                          "mode": "server", "alerts": []})
    assert res.status_code == 200, res.text
    assert res.json()["mode"] == "browser"
    assert client.post("/push/test", json={"endpoint": ENDPOINT + "-nope"}).status_code == 404
