"""analysis.py içindeki saf fonksiyonların testleri (veritabanı gerekmez)."""

import math
from datetime import date, timedelta

import pytest

import analysis


def make_series(days, start_price=10.0, daily_growth=0.0):
    start = date(2025, 1, 1)
    return [
        {
            "date": start + timedelta(days=i),
            "price": start_price * math.exp(daily_growth * i),
            "volume": 5,
            "source": "steam_history",
        }
        for i in range(days)
    ]


def test_build_series_prefers_steam_history_over_live_rows():
    daily = [("2025-01-01", 10.0, 3), ("2025-01-02", 11.0, 4)]
    live = [
        ("2025-01-02T12:00:00+00:00", 99.0),  # Steam geçmişi olan gün: yok sayılmalı
        ("2025-01-03T12:00:00+00:00", 12.0),
        ("2025-01-03T18:00:00+00:00", 12.5),  # aynı gün: sonuncusu kalmalı
    ]

    series = analysis.build_series(daily, live)

    assert [row["price"] for row in series] == [10.0, 11.0, 12.5]
    assert [row["source"] for row in series] == ["steam_history", "steam_history", "live"]


def test_build_series_skips_invalid_prices():
    daily = [("2025-01-01", 0, 1), ("2025-01-02", "abc", 1), ("2025-01-03", 5.0, None)]
    series = analysis.build_series(daily, [])
    assert len(series) == 1
    assert series[0]["price"] == 5.0
    assert series[0]["volume"] is None


def test_regularize_forward_fills_missing_days():
    series = [
        {"date": date(2025, 1, 1), "price": 10.0},
        {"date": date(2025, 1, 4), "price": 13.0},
    ]
    filled = analysis.regularize(series)
    assert [price for _, price in filled] == [10.0, 10.0, 10.0, 13.0]


def test_forecast_needs_at_least_five_days():
    result = analysis.forecast(make_series(3), 7)
    assert result["success"] is False
    assert result["predictions"] == []


def test_backtest_picks_drift_for_a_steady_trend():
    result = analysis.backtest(make_series(300, daily_growth=0.002), 7)
    assert result["success"] is True
    assert result["best_model"] == "drift"
    assert result["beats_naive"] is True


def test_forecast_stays_close_to_the_price_in_a_steady_trend():
    series = make_series(300, daily_growth=0.002)
    result = analysis.forecast(series, 7)
    assert result["success"] is True
    assert len(result["predictions"]) == 7
    last_price = series[-1]["price"]
    first = result["predictions"][0]
    # Karışım trendi uzatmaz; 30/90 günlük ortalamaya doğru biraz çekilir.
    assert first["predicted_price"] == pytest.approx(last_price, rel=0.03)


def test_signal_requires_thirty_days():
    result = analysis.signal(make_series(10))
    assert result["success"] is False
    assert result["label_key"] == "unknown"


def test_signal_score_is_within_range():
    result = analysis.signal(make_series(400, daily_growth=-0.001))
    assert result["score"] is not None
    assert -4 <= result["score"] <= 4


# ---------- Dec 13 2026: yeni modeller + ayrıntılı açıklama ----------

import random


def _noisy_series(days, seed=7, start_price=20.0, vol=0.02):
    rng = random.Random(seed)
    start = date(2024, 1, 1)
    price = start_price
    out = []
    for i in range(days):
        price *= math.exp(rng.gauss(0, vol))
        out.append({"date": start + timedelta(days=i), "price": price, "volume": 30,
                    "source": "steam_history"})
    return out


def test_backtest_includes_new_models_and_win_rate():
    bt = analysis.backtest(_noisy_series(500), 7)
    assert bt["success"]
    assert {"mean_reversion", "ensemble"} <= set(bt["models"])
    assert bt["models"]["naive"]["win_rate_vs_naive_percent"] is None
    assert bt["models"]["holt"]["win_rate_vs_naive_percent"] is not None
    assert bt["test_points"] == analysis.DEFAULT_TEST_ORIGINS


def test_mean_reversion_moves_towards_median():
    y = [math.log(10.0)] * 89 + [math.log(12.0)]
    fc = analysis._Forecasters(y, holt_fit_end=len(y))
    preds = fc.predict("mean_reversion", len(y) - 1, 30)
    assert math.log(10.0) < preds[-1] < math.log(12.0)
    assert preds[0] > preds[-1]


def test_forecast_explanation_has_detail_sections():
    result = analysis.forecast(_noisy_series(600), 30, item_name="AK-47 | Redline (Field-Tested)")
    ex = result["explanation"]
    assert "detail_error" not in ex
    assert [s["days"] for s in ex["scenarios"]] == [7, 14, 30]
    for s in ex["scenarios"]:
        assert s["low"] <= s["expected"] <= s["high"]
    assert ex["accuracy"]["test_points"] == analysis.DEFAULT_TEST_ORIGINS
    assert ex["accuracy"]["band"]["tested"] > 0
    assert 1 <= len(ex["track_record"]) <= 6
    assert sum(1 for m in ex["model_board"] if m["chosen"]) == 1
    assert ex["model_why"]
    assert ex["data_info"]["sources"][0]["key"] == "steam"
    assert ex["data_info"]["liquidity"]["key"] == "medium"


def test_sparse_history_is_flagged_in_english():
    series = _noisy_series(400)[::20]  # 20 günde bir satış
    result = analysis.forecast(series, 7, lang="en", data_source="snapshots")
    ex = result["explanation"]
    assert ex["data_info"]["sources"][0]["key"] == "snapshots"
    assert ex["data_info"]["filled_percent_last_year"] > 50
    assert any("No sales were recorded" in r for r in ex["risks"])
    data_part = next(p for p in ex["confidence"]["parts"] if p["key"] == "data")
    assert "real sales" in data_part["note"]
