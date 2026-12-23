"""Sunucu çekirdeği: HEAD, sınır dışı sayılar, tahmin önbelleği, CORS, fiyat yaşı."""

import threading
import time
from datetime import date, timedelta

import pytest

import analysis
from server import speed
from server.db import get_connection
from server.routes import forecast

HUGE = 10 ** 20


@pytest.fixture
def item(client):
    today = date.today()
    with get_connection() as conn:
        item_id = conn.execute(
            "INSERT INTO items (name, price, change) VALUES ('Ekip | Skin', 10, '0')").lastrowid
        conn.executemany(
            "INSERT INTO price_daily (item_id, date, price, volume, source, imported_at) "
            "VALUES (?, ?, ?, 5, 'steam_history', ?)",
            [(item_id, (today - timedelta(days=i)).isoformat(), 10 + i % 7, today.isoformat())
             for i in range(200)])
    forecast._compute_limiter.clear()
    yield item_id
    with get_connection() as conn:
        for table in ("price_daily", "price_history", "steam_cache"):
            conn.execute(f"DELETE FROM {table} WHERE item_id = ?", (item_id,))
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))


@pytest.mark.parametrize("path", ["/", "/market.html", "/skins", "/robots.txt", "/healthz", "/script.js"])
def test_head_matches_get_without_body(client, path):
    head, get = client.head(path), client.get(path)
    assert head.status_code == get.status_code == 200
    assert head.content == b""
    assert head.headers["content-type"] == get.headers["content-type"]
    assert client.head("/yok-boyle-sayfa").status_code == 404


@pytest.mark.parametrize("path", [
    f"/items/{HUGE}", f"/items/-{HUGE}", f"/items/{HUGE}/history", f"/items/{HUGE}/steam-price",
    f"/items/{HUGE}/prediction", f"/items/{HUGE}/signal", f"/items/{HUGE}/wear-compare",
    f"/analytics/compare?item_ids={HUGE},1", f"/market/history?ref=id:{HUGE}",
    f"/assistant/explain?item_id={HUGE}",
])
def test_huge_ids_are_clean_errors(client, path):
    assert client.get(path).status_code in (400, 404, 422)


def test_wear_compare_huge_days(client, item):
    r = client.get(f"/items/{item}/wear-compare?days=99999999")
    assert r.status_code == 200 and r.json()["days"] == 7300


def test_infinite_number_in_body_is_422(client):
    r = client.post("/public/alerts/evaluate", headers={"Content-Type": "application/json"},
                    content='{"alerts":[{"id":1,"item_id":1,"condition":"above","target_price":1e999}]}')
    assert r.status_code == 422 and r.json()["detail"]


def test_forecasts_are_computed_once_until_the_item_changes(client, item, monkeypatch):
    calls = []
    real = analysis.accuracy
    monkeypatch.setattr(analysis, "accuracy", lambda *a: calls.append(1) or real(*a))
    url = f"/items/{item}/prediction/accuracy"
    first = client.get(url).json()
    assert first["success"] and client.get(url).json() == first
    client.get(url + "?days=77")                       # kullanılmayan değer önbelleği aşmasın
    assert len(calls) == 1
    with get_connection() as conn:                      # başka skin: yeniden hesap yok
        other = conn.execute("INSERT INTO items (name, price, change) VALUES ('Öbür', 1, '0')").lastrowid
        conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, '2026-01-01', 5)", (other,))
    client.get(url)
    assert len(calls) == 1
    with get_connection() as conn:
        conn.execute("UPDATE price_daily SET price = price + 1 WHERE item_id = ?", (item,))
    client.get(url)
    assert len(calls) == 2


def test_forecast_limit_counts_only_real_work(client, item, monkeypatch):
    from server import deploy
    monkeypatch.setattr(deploy, "PUBLIC_MODE", True)
    monkeypatch.setattr(forecast._compute_limiter, "per_ip", 2)
    url = f"/items/{item}/prediction?forecast_days="
    assert [client.get(url + d).status_code for d in ("3", "3", "4", "4", "3")] == [200] * 5
    blocked = client.get(url + "5")
    assert blocked.status_code == 429 and blocked.headers["retry-after"]
    assert client.get(url + "4").status_code == 200


def test_same_request_at_once_runs_once():
    calls, results = [], []

    def slow():
        calls.append(1)
        time.sleep(0.2)
        return "x"

    threads = [threading.Thread(target=lambda: results.append(speed.remember("t", 1, "a", slow)))
               for _ in range(10)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(calls) == 1 and results == ["x"] * 10


def test_failed_compute_is_not_cached_and_size_is_bounded():
    def broken():
        raise ValueError("bozuk")
    with pytest.raises(ValueError):
        speed.remember("t2", 1, "a", broken)
    assert speed.remember("t2", 1, "a", lambda: "tamam") == "tamam"
    for i in range(20):
        speed.remember("t3", i, "a", lambda: i, max_entries=5)
    assert len(speed._store["t3"]) == 5 and speed.peek("t3", 19, "a") == 19


def test_item_reports_price_age_when_cache_is_empty(client, item):
    old = (date.today() - timedelta(days=12)).isoformat() + "T00:00:00+00:00"
    with get_connection() as conn:
        conn.execute("INSERT INTO price_history (item_id, recorded_at, price) VALUES (?, ?, 9)", (item, old))
    row = client.get(f"/items/{item}").json()
    assert row["price_updated_at"] == old and row["price_is_stale"] is True
    assert row["data_age_minutes"] >= 11 * 24 * 60
    listed = next(r for r in client.get("/items").json() if r["id"] == item)
    assert listed["data_age_minutes"] >= 11 * 24 * 60 and listed["price_source"] == "database"


def test_one_unreadable_price_does_not_break_the_lists(client, item):
    with get_connection() as conn:
        conn.execute("INSERT INTO steam_cache (item_id, fetched_at, lowest_price) VALUES (?, '2026-01-01', '--')", (item,))
    for path in ("/items", f"/items/{item}", "/analytics/summary", "/analytics/overview"):
        assert client.get(path).status_code == 200


def test_iphone_app_origin(monkeypatch):
    """CS2_CORS_ORIGINS=capacitor://localhost: ön yüzün bütün yöntem ve başlıkları geçer."""
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.testclient import TestClient
    import main
    from server import deploy

    origin = "capacitor://localhost"
    monkeypatch.setenv("CS2_CORS_ORIGINS", origin)
    options = next(m.kwargs for m in main.app.user_middleware if m.cls is CORSMiddleware)
    app = FastAPI()
    app.add_middleware(CORSMiddleware, **{**options, "allow_origins": deploy.cors_origins()})
    app.get("/x")(lambda: {"ok": True})
    web = TestClient(app)
    for method in ("GET", "POST", "PUT", "DELETE"):
        r = web.options("/x", headers={
            "Origin": origin, "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization, content-type, x-admin-token"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
    assert web.get("/x", headers={"Origin": origin}).headers["access-control-allow-origin"] == origin
    assert "access-control-allow-origin" not in web.get("/x", headers={"Origin": "https://baska.example"}).headers


@pytest.mark.parametrize("path, body", [
    ("/public/alerts/evaluate", '{"alerts":[{"id":1,"item_id":%s,"condition":"above","target_price":%s}]}'),
    ("/public/inventory/evaluate", '{"entries":[{"id":1,"item_id":%s,"buy_price":%s}]}'),
])
def test_browser_rows_reject_out_of_range_numbers(client, path, body):
    def send(item_id, amount):
        return client.post(path, content=body % (item_id, amount),
                           headers={"Content-Type": "application/json"}).status_code
    assert send(1, 5) == 200
    assert send(2 ** 63 - 1, 5) == 200          # sınırın kendisi: böyle skin yok, hata da yok
    assert send(HUGE, 5) == send(1, "1e999") == send(1, "NaN") == 422


@pytest.mark.parametrize("path", ["/market/all", "/market/movers"])
@pytest.mark.parametrize("name", ["min_price", "max_price"])
@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_market_price_filters_reject_infinity(client, path, name, value):
    assert client.get(path, params={name: value}).status_code == 422


def test_css_bundle_accepts_relative_and_root_links(tmp_path):
    from server import static_cache

    for name in ("a.css", "b.css", "c.css"):
        (tmp_path / name).write_text(f".{name[0]}{{}}", encoding="utf-8")

    def page(*links):
        return "<head>\n" + "\n".join(f'<link rel="stylesheet" href="{x}">' for x in links) + "\n</head>"

    relative = static_cache.bundle_css(page("a.css", "b.css", "c.css"), tmp_path)
    assert relative.count("<link") == 1 and "f=a.css~b.css~c.css" in relative
    assert static_cache.bundle_css(page("/a.css", "/b.css", "/c.css"), tmp_path) == relative
    assert static_cache.bundle_css(page("/a.css", "b.css", "/c.css"), tmp_path) == relative
    # Dış adres ve alt klasör pakete girmez.
    other = page("//cdn.example/a.css", "/fonts/b.css")
    assert static_cache.bundle_css(other, tmp_path) == other
