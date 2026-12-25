"""Yayın öncesi kontrolde (24 Aralık 2026) bulunan hataların testleri."""

import math
import sys
import threading
import time
import types
from datetime import date, timedelta

import pytest

import analysis
from server import accounts, deploy, market_all, push_store, vitrin
from server.routes import market


# ---------- tahmin ----------

def _row(**extra):
    row = {"market_hash_name": "AK-47 | Test (Field-Tested)", "min_price": None, "suggested_price": None,
           "quantity": None, "h24_avg": 12, "h24_med": 12, "h24_vol": 3, "d7_avg": 11, "d7_med": 11, "d7_vol": 20,
           "d30_avg": 10, "d30_med": 10, "d30_min": 8, "d30_max": 13, "d30_vol": 80,
           "d90_avg": 9, "d90_med": 9, "d90_vol": 200}
    return {**row, **extra}


def test_quick_forecast_returns_half_way_to_the_monthly_median():
    d30 = market_all.analyze_row(_row())["forecast"]["d30"]
    assert d30["trend_change"] == pytest.approx((math.sqrt(10 / 12) - 1) * 100, abs=0.01)
    low = market_all.analyze_row(_row(h24_med=8, h24_avg=8))["forecast"]["d30"]
    assert low["trend_change"] > 0


def test_quick_forecast_reads_no_direction_from_an_asking_price():
    row = _row(h24_med=None, h24_avg=None, h24_vol=0, d7_med=None, d7_avg=None, d7_vol=0, min_price=14, quantity=5)
    result = market_all.analyze_row(row)
    assert result["price_basis"] == "listing"
    assert result["forecast"]["d30"]["trend_change"] == 0


def test_forecast_is_not_counted_twice_in_the_signal():
    factors = {f["key"]: f["points"] for f in market_all.analyze_row(_row())["signal"]["factors"]}
    assert factors["forecast"] == 0 and factors["vs30"] < 0


def _series(prices):
    start = date(2026, 1, 1)
    return [{"date": start + timedelta(days=i), "price": p, "volume": 10} for i, p in enumerate(prices)]


def test_skin_page_does_not_extend_a_falling_line():
    prices = [100.0] * 200 + [100 - 0.5 * i for i in range(60)]
    result = analysis.forecast(_series(prices), 30, use_events=False)
    assert result["model_key"] == "ensemble"
    last = result["predictions"][-1]
    assert last["predicted_price"] > 65          # düz çizgi 55'e inerdi
    assert last["lower_bound"] <= last["predicted_price"] <= last["upper_bound"]


def test_flat_history_still_has_a_range():
    last = analysis.forecast(_series([4.94] * 200), 7, use_events=False)["predictions"][-1]
    assert last["lower_bound"] < 4.94 < last["upper_bound"]


def test_long_horizon_is_never_high_confidence():
    prices = [50 + math.sin(i / 9) for i in range(500)]
    result = analysis.forecast(_series(prices), 30, item_name="AK-47 | Redline (Field-Tested)")
    assert result["explanation"]["confidence"]["key"] != "high"


# ---------- güvenlik ve dayanıklılık ----------

@pytest.mark.parametrize("url", [
    "https://127.0.0.1\\.steamcommunity.com/economy/image/x",
    "https://127.0.0.1 .steamcommunity.com/economy/image/x",
    "",
])
def test_card_image_rejects_ambiguous_hosts(url):
    assert not vitrin.allowed_image_url(url)


def test_card_image_accepts_real_images():
    assert vitrin.allowed_image_url("https://community.akamai.steamstatic.com/economy/image/i0CoZ-81_x/256fx192f")


def test_market_refresh_is_limited_per_visitor(client, monkeypatch):
    calls = []
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    monkeypatch.setattr(market_all, "refresh_market", lambda force: calls.append(1) or {"refreshed": False})
    market._refresh_limiter.clear()
    for _ in range(8):
        assert client.post("/market/refresh").status_code == 200
    market._refresh_limiter.clear()
    assert len(calls) == 6


def test_heavy_pages_are_limited(monkeypatch):
    from fastapi import HTTPException, Request
    check = deploy.limited(2)
    request = Request({"type": "http", "headers": [], "client": ("203.0.113.9", 1)})
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    check(request), check(request)
    with pytest.raises(HTTPException) as error:
        check(request)
    assert error.value.status_code == 429


def test_password_hashing_runs_two_at_a_time(monkeypatch):
    running, peak, lock = [0], [0], threading.Lock()

    def slow(*args, **kwargs):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.02)
        with lock:
            running[0] -= 1
        return b"x" * 32

    monkeypatch.setattr(accounts.hashlib, "scrypt", slow)
    threads = [threading.Thread(target=accounts.hash_secret, args=("deneme",)) for _ in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert peak[0] == 2


def test_account_pages_answer_503_when_database_is_down(client, monkeypatch):
    class Down(Exception):
        pass

    def connect(*args, **kwargs):
        raise Down("gizli-adres")

    monkeypatch.setitem(sys.modules, "psycopg", types.SimpleNamespace(connect=connect, OperationalError=Down))
    monkeypatch.setattr(accounts, "DATABASE_URL", "postgres://x")
    login = client.post("/account/login", json={"username": "deneme", "password": "deneme-sifre"})
    me = client.get("/account/me", headers={"Authorization": "Bearer " + "a" * 43})
    for response in (login, me):
        assert response.status_code == 503 and response.json()["code"] == "unavailable"
        assert "gizli" not in response.text


def test_push_storage_waits_after_a_failure(monkeypatch):
    tries = []
    monkeypatch.setattr(push_store, "enabled", lambda: True)
    monkeypatch.setattr(push_store, "_restore", lambda: tries.append(1) or 1 / 0)
    monkeypatch.setitem(push_store._state, "restored", False)
    monkeypatch.setitem(push_store._state, "retry_at", 0.0)
    push_store.sync(), push_store.sync()
    assert len(tries) == 1
    push_store.sync(force=True)              # kapanışta yine de denenir
    assert len(tries) == 2


def test_huge_prices_are_rejected(client):
    body = {"entries": [{"id": 1, "item_id": 1, "buy_price": 1e308, "quantity": 100000}]}
    assert client.post("/public/inventory/evaluate", json=body).status_code == 422


# ---------- asistan ----------

def test_a_year_from_now_is_a_new_question_not_a_filter(client):
    listed = "Bu sınıra uyan 5 bıçak (en fazla $100,00):"
    body = {"message": "fiyatı 1 yıl sonra ne olur", "lang": "tr", "mode": "rules",
            "history": [{"role": "user", "content": "100 dolar altı bıçaklar"}, {"role": "assistant", "content": listed}]}
    reply = client.post("/assistant/chat", json=body).json()["reply"]
    assert "sınıra uyan" not in reply


def test_browser_files_keep_the_fixes():
    from pathlib import Path
    root = Path(analysis.__file__).parent
    assert '"data-label"' in (root / "i18n.js").read_text(encoding="utf-8")
    assert "history.pushState(null" in (root / "kolaylik.js").read_text(encoding="utf-8")
    assert 'src=""' not in (root / "market.html").read_text(encoding="utf-8")


def test_estimate_starts_from_the_last_real_steam_price(client, monkeypatch):
    """Fiyat yeni sıçradıysa başlık ile tahmin iki ayrı güncel fiyat göstermesin (Giraffe, 24.12.2026)."""
    from datetime import datetime, timedelta, timezone
    from server import skinport_fallback as sf
    from server.db import get_connection
    now = datetime.now(timezone.utc)
    with get_connection() as conn:
        item_id = conn.execute("INSERT INTO items (name, price, change, wear) VALUES ('Oran | Yeni', 1, '', 'FT')").lastrowid
        for back, price in ((6, 278.82), (5, 278.82), (4, 278.82), (3, 278.82), (1, 394.87), (0, 394.75)):
            conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, ?)",
                         (item_id, (now - timedelta(days=back)).isoformat(), price))
        # Önceki açılışta yedi günün ortancasından kaydedilmiş oran da düzelmeli.
        conn.execute("INSERT INTO skinport_ratio (item_id, ratio, steam_ref, skinport_ref, steam_last_date, computed_at) "
                     "VALUES (?, 1.791, 278.82, 155.69, ?, ?)", (item_id, now.date().isoformat(), now.isoformat()))
    row = {"price": 160.0, "avg_7d": 155.69, "avg_30d": 155.69}
    monkeypatch.setattr(sf, "_market_row", lambda name: row)
    assert sf.estimate(item_id, "x")["price"] == pytest.approx(394.75, abs=0.05)
    with get_connection() as conn:             # eski sürümün 2'de kestiği oran
        conn.execute("UPDATE skinport_ratio SET ratio = 2.0 WHERE item_id = ?", (item_id,))
    assert sf.estimate(item_id, "x")["price"] == pytest.approx(394.75, abs=0.05)
    row["avg_7d"] = 171.26                     # Skinport %10 artınca tahmin de artar, oran sabit kalır
    assert sf.estimate(item_id, "x")["price"] == pytest.approx(434.2, abs=0.3)


def test_old_index_in_memory_is_not_a_current_price(monkeypatch):
    """Açılışta tablo yenilenmiş ama dizin hâlâ kurulumla gelense fiyat ve alarm üretilmez (25.12.2026)."""
    from datetime import datetime, timezone
    from server import market_all, skin_prices, skinport_fallback as sf
    from server.db import get_connection
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        market_all._meta_set(conn, "market_fetched_at", now)
    monkeypatch.setattr(market_all, "_load_index", lambda force=False: None)     # yeni dizin hâlâ kuruluyor
    monkeypatch.setitem(market_all._state, "by_name", {"X": {"price": 80.85, "avg_7d": 80.85}})
    monkeypatch.setitem(market_all._state, "loaded_at", "2026-01-01T00:00:00+00:00|x")
    assert sf._market_row("X") is None and skin_prices.fresh() is False
    monkeypatch.setitem(market_all._state, "loaded_at", now + "|x")
    assert sf._market_row("X")["price"] == 80.85 and skin_prices.fresh() is True


def test_price_request_survives_a_long_database_write(client, monkeypatch):
    """Açılışta uzun süren tablo yazması sırasında fiyat isteği 500 veriyordu (25.12.2026)."""
    import sqlite3
    from datetime import datetime, timezone
    from server import config, pricing
    from server.db import get_connection
    from server.routes import items as items_route
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        ids = [conn.execute("INSERT INTO items (name, price, change, wear) VALUES (?, 5, '', 'FT')",
                            (name,)).lastrowid for name in ("Kilit | Hazır", "Kilit | Yeni")]
        conn.execute("INSERT INTO steam_cache (item_id, fetched_at, lowest_price, median_price) "
                     "VALUES (?, ?, '$5.00', '$5.00')", (ids[0], now))
    pricing.save_daily_price(ids[0], 5.0, now)
    monkeypatch.setattr(items_route, "get_steam_price", lambda name: {"lowest_price": "$7.00"})
    monkeypatch.setattr(config, "SQLITE_TIMEOUT_SECONDS", 0.1)
    writer = sqlite3.connect(config.DB_PATH, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        ready, new = (client.get(f"/items/{i}/steam-price") for i in ids)
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert (ready.status_code, ready.json()["lowest_price"]) == (200, "$5.00")
    assert (new.status_code, new.json()["source"]) == (200, "database_fallback")
    assert client.get(f"/items/{ids[1]}/steam-price").json()["lowest_price"] == "$7.00"
