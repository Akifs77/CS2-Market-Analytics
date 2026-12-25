"""Telegram / Discord botu: komutlar, alarm, günlük özet, yedek, webhook güvenliği."""

import json
import time
from datetime import datetime, timezone

import pytest

from server import bots, market_all
from server.db import get_connection

TOKEN = "123456789:" + "A" * 35


def _row(name, base, price, ch7, wear="FT"):
    return {"market_hash_name": name, "base_name": base, "wear_short": wear, "variant": "normal",
            "category": "Rifles", "image": "https://community.steamstatic.com/economy/image/x", "price": price,
            "change_24h": 0.5, "change_7d": ch7, "change_30d": ch7 * 2, "volume_7d": 40, "volume_30d": 150,
            "signal": {"key": "cheap"}, "forecast": {"d30": {"change": 3.2}}, "tracked_id": None}


@pytest.fixture
def env(monkeypatch):
    rows = [
        _row("AK-47 | Redline (Field-Tested)", "AK-47 | Redline", 30.0, 4.0),
        _row("AWP | Asiimov (Field-Tested)", "AWP | Asiimov", 100.0, -3.0),
    ]
    by_name = {r["market_hash_name"]: r for r in rows}
    monkeypatch.setitem(market_all._state, "rows", rows)
    monkeypatch.setitem(market_all._state, "by_name", by_name)
    monkeypatch.setattr(market_all, "_load_index", lambda force=False: None)
    monkeypatch.setitem(market_all._state, "loaded_at", datetime.now(timezone.utc).isoformat() + "|")

    def fake_search(q, limit=8, wear=None, variant=None):
        q = q.lower()
        hits = [r for r in rows if any(w in r["market_hash_name"].lower() for w in q.split() if len(w) > 2)]
        return {"results": [{"market_hash_name": r["market_hash_name"], "price": r["price"], "wears": []}
                            for r in hits[:limit]]}
    monkeypatch.setattr(market_all, "search", fake_search)
    monkeypatch.setattr(market_all, "movers", lambda limit=3, list_min=None: {
        "liquid": 2, "up": 1, "down": 1, "median_change_7d": 0.5,
        "gainers": rows[:1], "losers": rows[1:], "most_traded": rows})
    monkeypatch.setattr(market_all, "weekly", lambda: {"cards": rows})
    monkeypatch.setattr(bots, "_fx_rate", lambda: 40.0)
    from server import vitrin
    monkeypatch.setattr(vitrin, "mood", lambda: {"score": 66, "level": "greed",
                                                 "readings": {"24h": {"score": 80}, "30d": {"score": 20}}})

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    sent = []

    def fake_tg(method, params, files=None, raise_blocked=False):
        sent.append((method, params, files))
        if method in ("sendMessage", "sendPhoto", "sendDocument"):
            if str(params.get("chat_id")) == "666" and raise_blocked:
                raise bots.SendBlocked("blocked")
            return {"message_id": len(sent)}
        return True
    monkeypatch.setattr(bots, "tg_call", fake_tg)

    bots.init_tables()
    with get_connection() as conn:
        # Piyasa tablosu az önce indirilmiş (bayat tabloyla alarm mesajı gitmez).
        market_all._meta_set(conn, "market_fetched_at", datetime.now(timezone.utc).isoformat())
        for table in ("bot_chats", "bot_alerts", "bot_meta"):
            conn.execute(f"DELETE FROM {table}")
    bots._tg_limiter.clear()
    return {"rows": rows, "sent": sent}


def _texts(sent, method=None):
    return [p.get("text") or p.get("caption") for m, p, _ in sent if method is None or m == method]


def test_parse_alarm():
    assert bots.parse_alarm("awp asiimov ft 95") == ("awp asiimov ft", 95.0, None, False)
    assert bots.parse_alarm("redline 1200 tl") == ("redline", 1200.0, None, True)
    assert bots.parse_alarm("karambit fn 800,5 altı") == ("karambit fn", 800.5, "below", False)
    assert bots.parse_alarm("ak redline >35$") == ("ak redline", 35.0, "above", False)
    assert bots.parse_alarm("m4a4 howl") == ("m4a4 howl", None, None, False)


def test_price_and_plain_text(env):
    bots.handle_telegram_update({"message": {"text": "/fiyat ak redline", "chat": {"id": 5, "type": "private"},
                                             "from": {"id": 5, "language_code": "tr"}}})
    method, params, _ = env["sent"][-1]
    assert method == "sendPhoto"
    assert "AK-47 | Redline (Field-Tested)" in params["caption"]
    assert "$30.00" in params["caption"] and "1.200 TL" in params["caption"]
    assert "market.html#skin=AK-47%20%7C%20Redline" in params["caption"]
    # komutsuz yazı özelde fiyat sorusu sayılır, grupta yok sayılır
    bots.handle_telegram_update({"message": {"text": "asiimov", "chat": {"id": 5, "type": "private"},
                                             "from": {"id": 5, "language_code": "en"}}})
    assert "AWP | Asiimov" in env["sent"][-1][1]["caption"]
    n = len(env["sent"])
    bots.handle_telegram_update({"message": {"text": "asiimov", "chat": {"id": -9, "type": "group"},
                                             "from": {"id": 5}}})
    assert len(env["sent"]) == n


def test_other_bot_command_ignored(env):
    bots.meta_set("tg_username", "SkinPulseBot")
    bots.handle_telegram_update({"message": {"text": "/fiyat@BaskaBot ak", "chat": {"id": -9, "type": "group"},
                                             "from": {"id": 5}}})
    assert env["sent"] == []
    bots.handle_telegram_update({"message": {"text": "/fiyat@SkinPulseBot ak redline", "chat": {"id": -9, "type": "group"},
                                             "from": {"id": 5}}})
    assert env["sent"]


def test_alarm_flow_and_fire(env):
    out = bots.handle_command("telegram", "5", "5", "alarm", "ak redline 35", "tr")
    assert "Alarm kuruldu" in out["text"] and "$35.00" in out["text"]
    out = bots.handle_command("telegram", "5", "5", "alarm", "asiimov 3600 tl", "tr")   # 3600/40 = $90 -> below
    alerts = bots.alerts_of("telegram", "5", "5")
    assert [(a["direction"], a["target"]) for a in alerts] == [("above", 35.0), ("below", 90.0)]
    listing = bots.handle_command("telegram", "5", "5", "alarmlar", "", "tr")["text"]
    assert "1. AK-47" in listing and "2. AWP" in listing

    assert bots.check_alerts() == 0
    env["rows"][1]["price"] = 88.0
    assert bots.check_alerts() == 1
    fired = _texts(env["sent"], "sendMessage")[-1]
    assert "Fiyat alarmı" in fired and "AWP | Asiimov" in fired
    assert len(bots.alerts_of("telegram", "5", "5")) == 1        # tetiklenen silindi

    out = bots.handle_command("telegram", "5", "5", "sil", "hepsi", "tr")
    assert "1 alarm silindi" in out["text"]


def test_alarm_limit_and_errors(env):
    assert "Kullanım" in bots.handle_command("telegram", "5", "5", "alarm", "ak redline", "tr")["text"]
    assert "bulamadım" in bots.handle_command("telegram", "5", "5", "alarm", "zzzz 5", "tr")["text"]
    for _ in range(bots.MAX_ALERTS_PER_USER):
        bots.handle_command("telegram", "5", "5", "alarm", "ak redline 40", "tr")
    assert "En fazla" in bots.handle_command("telegram", "5", "5", "alarm", "ak redline 40", "tr")["text"]
    # başka kullanıcı etkilenmez
    assert "Alarm kuruldu" in bots.handle_command("telegram", "5", "7", "alarm", "ak redline 40", "tr")["text"]


def test_blocked_user_removed(env):
    bots.handle_command("telegram", "666", "666", "alarm", "ak redline 10", "tr")   # şu an 30 >= 10? hayır: below
    env["rows"][0]["price"] = 9.0
    bots.check_alerts()
    with get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM bot_alerts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM bot_chats").fetchone()[0] == 0


def test_daily_summary_once_per_day(env, monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "@skinpulse_test")
    bots.handle_command("telegram", "5", "5", "gunluk", "", "tr")
    text = bots.daily_summary("tr")
    assert "günlük piyasa özeti" in text and "66/100 coşku" in text and "En çok yükselenler" in text
    assert "Yatırım tavsiyesi değildir" in text
    result = bots.send_daily()
    assert result["sent"] == 2                       # kanal + abone
    assert bots.send_daily()["skipped"] == "already"
    en = bots.daily_summary("en")
    assert "daily market summary" in en and "greed" in en


def test_backup_roundtrip(env, monkeypatch):
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "1111")
    bots.handle_command("telegram", "5", "5", "alarm", "ak redline 35", "en")
    assert bots.save_backup()
    method, params, files = [s for s in env["sent"] if s[0] == "sendDocument"][-1]
    payload = json.loads(files["document"][1])
    assert payload["alerts"][0]["market_hash_name"] == "AK-47 | Redline (Field-Tested)"
    assert any(m == "pinChatMessage" for m, _, _ in env["sent"])
    assert not bots.save_backup()                    # değişiklik yok
    # yeniden başlatma: tablo boş -> yedekten geri
    with get_connection() as conn:
        conn.execute("DELETE FROM bot_alerts")
        conn.execute("DELETE FROM bot_chats")
    assert bots.import_state(payload) >= 2
    assert bots.alerts_of("telegram", "5", "5")[0]["target"] == 35.0
    assert bots.import_state({"version": 9}) == 0


def test_telegram_webhook_requires_secret(client, env, monkeypatch):
    called = []
    monkeypatch.setattr(bots, "handle_telegram_update", lambda u: called.append(u))
    upd = {"message": {"text": "/yardim", "chat": {"id": 5, "type": "private"}, "from": {"id": 5}}}
    assert client.post("/bot/telegram", json=upd).status_code == 404
    assert client.post("/bot/telegram", json=upd,
                       headers={"X-Telegram-Bot-Api-Secret-Token": "yanlis"}).status_code == 404
    r = client.post("/bot/telegram", json=upd, headers={"X-Telegram-Bot-Api-Secret-Token": bots.tg_secret()})
    assert r.status_code == 200 and called == [upd]


def test_bot_paths_open_in_public_mode(client, monkeypatch):
    from server import deploy
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    # imza yok: genel yazma kuralı değil, botun kendi kontrolü cevap verir
    assert client.post("/bot/discord", content=b"{}").status_code == 401
    assert client.get("/bot/status").status_code == 200


def _signed(key, payload: dict):
    body = json.dumps(payload).encode()
    ts = str(int(time.time()))
    sig = key.sign(ts.encode() + body).hex()
    return body, {"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts, "Content-Type": "application/json"}


def test_discord_interactions(client, env, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", pub)
    monkeypatch.setenv("DISCORD_APP_ID", "123456789012")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "x")

    body, headers = _signed(key, {"type": 1})
    assert client.post("/bot/discord", content=body, headers=headers).json() == {"type": 1}
    bad = dict(headers, **{"X-Signature-Ed25519": "00" * 64})
    assert client.post("/bot/discord", content=body, headers=bad).status_code == 401

    base = {"guild_id": "1", "channel_id": "77", "locale": "tr", "member": {"user": {"id": "42"}}}
    body, headers = _signed(key, {**base, "type": 2, "data": {"name": "fiyat", "options": [
        {"name": "skin", "value": "AK-47 | Redline (Field-Tested)"}]}})
    data = client.post("/bot/discord", content=body, headers=headers).json()
    assert data["type"] == 4 and data["data"]["embeds"][0]["title"] == "AK-47 | Redline (Field-Tested)"

    body, headers = _signed(key, {**base, "type": 2, "data": {"name": "alarm", "options": [
        {"name": "skin", "value": "AWP | Asiimov (Field-Tested)"}, {"name": "fiyat", "value": 90}]}})
    data = client.post("/bot/discord", content=body, headers=headers).json()
    assert data["data"]["flags"] == 64 and "Alarm kuruldu" in data["data"]["content"]
    assert bots.alerts_of("discord", "77", "42")[0]["direction"] == "below"

    body, headers = _signed(key, {**base, "type": 4, "data": {"name": "fiyat", "options": [
        {"name": "skin", "value": "redline", "focused": True}]}})
    choices = client.post("/bot/discord", content=body, headers=headers).json()["data"]["choices"]
    assert choices and choices[0]["value"].startswith("AK-47")

    # alarm tetiklenince kanala etiketle gönderilir
    posted = []

    class Resp:
        status_code = 200
    monkeypatch.setattr(bots.requests, "post", lambda url, **kw: posted.append((url, kw)) or Resp())
    env["rows"][1]["price"] = 85.0
    assert bots.check_alerts() == 1
    url, kw = posted[-1]
    assert url.endswith("/channels/77/messages") and kw["json"]["content"].startswith("<@42>")
    assert "**Fiyat alarmı**" in kw["json"]["content"]


def test_status_and_commands(monkeypatch):
    for name in ("TELEGRAM_BOT_TOKEN", "DISCORD_APP_ID", "DISCORD_PUBLIC_KEY", "DISCORD_BOT_TOKEN", "DISCORD_WEBHOOK_URL"):
        monkeypatch.delenv(name, raising=False)
    assert not bots.enabled()
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/123/abc-DEF")
    assert bots.enabled() and bots.status()["discord"]["enabled"]
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://kotu.example/api/webhooks/1/a")
    assert not bots.dc_webhook()
    names = [c["name"] for c in bots.discord_commands()]
    assert names == ["fiyat", "alarm", "alarmlar", "sil", "ozet", "gunluk", "yardim"]
    assert "**kalın**" in bots.html_to_md("<b>kalın</b>")


def test_start_deep_link_shows_skin(env):
    out = bots.handle_command("telegram", "9", "9", "start", "s-ak-47-redline-field-tested", "tr")
    assert "AK-47 | Redline (Field-Tested)" in out["text"]
    assert "/alarm AK-47 | Redline (Field-Tested) 27" in out["text"]
    assert out["photo"]
    # bilinmeyen / bozuk kısaltma -> yardım
    assert "Komutlar" in bots.handle_command("telegram", "9", "9", "start", "s-yok-boyle-skin", "tr")["text"]
    assert "Komutlar" in bots.handle_command("telegram", "9", "9", "start", "s-<b>", "tr")["text"]
