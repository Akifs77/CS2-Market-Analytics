"""analysis.py içindeki saf fonksiyonların testleri (veritabanı gerekmez)."""

import math
from datetime import date, timedelta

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


def test_forecast_continues_an_upward_trend():
    series = make_series(300, daily_growth=0.002)
    result = analysis.forecast(series, 7)
    assert result["success"] is True
    assert len(result["predictions"]) == 7
    last_price = series[-1]["price"]
    first = result["predictions"][0]
    assert first["predicted_price"] > last_price


def test_signal_requires_thirty_days():
    result = analysis.signal(make_series(10))
    assert result["success"] is False
    assert result["label_key"] == "unknown"


def test_signal_score_is_within_range():
    result = analysis.signal(make_series(400, daily_growth=-0.001))
    assert result["score"] is not None
    assert -4 <= result["score"] <= 4


def test_backtest_report_summarizes_models_and_skips_short_series():
    trending = make_series(260, daily_growth=0.01)
    flat = make_series(260)
    short = make_series(10)

    report = analysis.backtest_report(
        [(1, "Trending", trending), (2, "Flat", flat), (3, "Short", short)], horizon=7
    )

    summary = report["summary"]
    assert summary["total"] == 3
    assert summary["evaluated"] == 2
    assert summary["skipped"] == 1
    assert sum(m["wins"] for m in summary["models"].values()) == 2

    by_name = {row["name"]: row for row in report["items"]}
    assert by_name["Trending"]["beats_naive"] is True
    assert by_name["Trending"]["improvement_vs_naive_percent"] > 0
    assert by_name["Short"]["success"] is False
    # Yetersiz verili skinler listenin sonunda
    assert report["items"][-1]["name"] == "Short"
