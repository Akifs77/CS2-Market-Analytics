"""Veri ve finans denetimi (23 Aralık 2026): gerçek Skinport satırlarıyla bulunan hatalar."""

import json
import threading
from datetime import date, timedelta

import pytest

import analysis
from server import cases, tradeup
from server import market_all as m

KEYS = ("h24", "d7", "d30", "d90")


def row(name, **periods):
    """periods: h24=(ortalama, medyan, satış) ..."""
    out = {"market_hash_name": name}
    for key in KEYS:
        out[f"{key}_avg"], out[f"{key}_med"], out[f"{key}_vol"] = periods.get(key, (None, None, 0))
    return out


# StatTrak Redline: 30 günde 53 satışın biri 5.347,25 $; medyan 51,96 $.
REDLINE = row("StatTrak™ AK-47 | Redline (Field-Tested)", h24=(157.81, 47.54, 3), d7=(96.8, 47.54, 13),
              d30=(177.92, 51.96, 53), d90=(107.44, 55.61, 161))


@pytest.mark.parametrize("field,periods,expected", [
    # Uzun dönemin ortalamasını tek aşırı satış bozmuş: -%79,79 yazıyordu, medyanlar 126,88 -> 135,55.
    ("change_7d", dict(d7=(135.55, 135.55, 1), d30=(536.84, 126.88, 4)), 6.83),
    ("change_24h", dict(h24=(29.53, 29.53, 1), d7=(72.08, 29.45, 9)), 0.27),
    ("change_30d", dict(d30=(14.11, 14.11, 1), d90=(67.97, 13.04, 14)), 8.21),
])
def test_single_recent_sale_is_still_checked_against_medians(field, periods, expected):
    assert m.analyze_row(row("Test (Field-Tested)", **periods))[field] == pytest.approx(expected, abs=0.01)


def test_undistorted_change_keeps_the_average_formula():
    # Önceki 23 gün: (30×100 - 10×106) / 20 = 97; 106 / 97 = +%9,28.
    out = m.analyze_row(row("Test (Field-Tested)", d7=(106, 106, 10), d30=(100, 100, 30)))
    assert out["change_7d"] == pytest.approx(9.28)


def test_one_huge_sale_does_not_turn_the_forecast_up():
    # 5.347 $'lık tek satış yüzünden tahmin +%19,8 diyordu. Medyanlarla: 47,54 -> 51,96'ya yarı yol.
    trend = m.analyze_row(REDLINE)["forecast"]["d30"]["trend_change"]
    assert trend == pytest.approx(4.55, abs=0.1)


def test_buckets_use_averages_unless_distorted():
    clean = row("Test (Field-Tested)", d7=(106, 100, 10), d30=(100, 100, 30))
    assert m._period_buckets(clean)[2] == (pytest.approx(97), 20)
    assert m._period_buckets(REDLINE)[0] == (47.54, 3)
    assert max(price for price, _ in m._period_buckets(REDLINE)) < 60


def test_approximate_chart_has_no_invented_peak(client):
    # Grafikte 5 Aralık'a 204,28 $ yazılıyordu; o dönemde tipik satış ~53 $.
    columns = ["market_hash_name", "base_name", "variant", "updated_at",
               *(f"{k}_{f}" for k in KEYS for f in ("avg", "med", "vol"))]
    values = {**REDLINE, "base_name": "AK-47 | Redline", "variant": "stattrak", "updated_at": "2026-12-23"}
    with m.get_connection() as conn:
        conn.execute(f"INSERT OR REPLACE INTO market_items ({', '.join(columns)}) "
                     f"VALUES ({', '.join('?' * len(columns))})", [values[c] for c in columns])
    prices = [price for _, price, _ in m._skinport_bucket_rows(REDLINE["market_hash_name"])]
    assert len(prices) == 4 and all(45 < p < 60 for p in prices)


def test_category_median_of_an_even_count(monkeypatch):
    """16 skin: ortadaki iki değerin ortalaması (7,5); üstteki (8) değil."""
    def r(i):
        base = m.analyze_row(row(f"S{i} (Field-Tested)", d7=(5, 5, 10), d30=(5, 5, 30)))
        return {**base, "market_hash_name": f"S{i} (Field-Tested)", "base_name": f"S{i}", "variant": "normal",
                "category": "Rifles", "change_7d": float(i)}
    monkeypatch.setitem(m._state, "rows", [r(i) for i in range(16)])
    assert m._weekly_build("x")["pulse"]["best_category"]["change_7d"] == 7.5


def test_missing_case_catalog_is_fetched_without_a_market_refresh(client, monkeypatch):
    """Uyanan sunucuda fiyatlar taze, katalog boş: kasa açma değeri 15 dk boş kalıyordu."""
    crate = {"name": "Deneme Case", "type": "Case", "contains_rare": [{"name": "★ Karambit | Fade"}],
             "contains": [{"name": "AK-47 | Redline", "rarity": {"name": "Classified"}}]}
    done, calls = threading.Event(), []

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return [crate]

    real = cases.refresh_case_catalog

    def refresh():
        calls.append(1)
        try:
            return real()
        finally:
            done.set()

    with cases.get_connection() as conn:
        conn.execute("DELETE FROM case_catalog")
        conn.execute("DELETE FROM market_meta WHERE key = 'case_catalog_fetched_at'")
    monkeypatch.setitem(cases._state, "names", None)
    monkeypatch.setitem(cases._state, "catalog_tried_at", 0.0)
    monkeypatch.setattr(cases.requests, "get", lambda *a, **k: Answer())
    monkeypatch.setattr(cases, "refresh_case_catalog", refresh)
    monkeypatch.setitem(tradeup._state, "skins", None)

    tradeup._load()                 # bıçak kontratı da aynı kataloğu kullanır
    assert done.wait(10)
    cases.ensure_catalog()          # dolu katalog yeniden indirilmez
    assert calls == [1]
    with cases.get_connection() as conn:
        saved = conn.execute("SELECT name, rare FROM case_catalog").fetchall()
        conn.execute("DELETE FROM case_catalog")
    assert [r["name"] for r in saved] == ["Deneme Case"]
    assert json.loads(saved[0]["rare"])[0]["name"] == "★ Karambit | Fade"
    cases._state["names"] = None
    tradeup._state["skins"] = None


def test_forecast_band_is_not_zero_width_without_recent_sales():
    """M4A4 | Howl: son iki yılda satış yok; %90 aralık 3702,08 - 3702,08 $ çıkıyordu."""
    rows = [((date(2023, 1, 1) + timedelta(days=30 * i)).isoformat(), 1800 + 100 * (i % 3), 1) for i in range(24)]
    series = analysis.build_series(rows + [("2026-12-23", 3695.51, None)], [])
    result = analysis.forecast(series, 7, use_events=False)
    last = result["predictions"][-1]
    assert last["lower_bound"] < 3695.51 * 0.97 and last["upper_bound"] > 3695.51 * 1.03
    assert result["band_check"] is None and result["reliability"] == "low"
