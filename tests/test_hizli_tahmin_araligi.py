"""Hızlı tahminin aralığı ve dönem değişimi: denetimde bulunan hataların testleri."""
from datetime import date, timedelta

import analysis
from server import market_all as m


def _row(sales, day_sales=0, low=9.0, high=11.0):
    return {"market_hash_name": "AK-47 | X (Field-Tested)", "base_name": "AK-47 | X", "wear": "Field-Tested",
            "variant": "normal", "min_price": 10, "suggested_price": 10, "quantity": 20,
            "h24_avg": 10 if day_sales else None, "h24_med": 10 if day_sales else None, "h24_vol": day_sales,
            "d7_avg": 10, "d7_med": 10, "d7_vol": max(1, sales // 4),
            "d30_avg": 10, "d30_med": 10, "d30_min": low, "d30_max": high, "d30_vol": sales,
            "d90_avg": 10, "d90_med": 10, "d90_vol": sales * 3, "updated_at": "2026-12-23T00:00:00+00:00"}


def _width(row, horizon="d30"):
    f = m.analyze_row(row)["forecast"][horizon]
    return f["high"] / f["low"]


def test_rarely_sold_skin_gets_a_wider_range():
    assert _width(_row(3)) > 1.5 * _width(_row(300, 40))


def test_price_from_one_sale_is_less_certain_than_from_many():
    assert _width(_row(120, 1), "d7") > 1.3 * _width(_row(120, 30), "d7")


def test_single_recorded_price_still_gets_a_real_range():
    assert _width(_row(1, low=10, high=10)) > 1.5


def test_wider_past_range_and_longer_horizon_widen_the_band():
    assert _width(_row(60, low=6, high=16)) > _width(_row(60))
    assert _width(_row(60, 5)) > _width(_row(60, 5), "d7")


def _series(prices, end=date(2026, 12, 23)):
    first = end - timedelta(days=len(prices) - 1)
    return [{"date": first + timedelta(days=i), "price": p, "volume": 1, "source": "steam_history"}
            for i, p in enumerate(prices)]


def test_period_change_starts_exactly_that_many_days_ago():
    prices = [50.0] * 10 + [10.0] + [20.0] * 29 + [15.0]       # 30 gün önce 10, 29 gün önce 20
    out = analysis.compute_metrics(_series(prices), 30, today=date(2026, 12, 23))
    assert out["first_price"] == 10 and out["change_percent"] == 50
    assert out["change_percent"] == out["indicators"]["change_30d_percent"]


def test_one_record_does_not_mean_zero_change():
    out = analysis.compute_metrics(_series([10.0]), 7, today=date(2026, 12, 23))
    assert out["data_points"] == 1 and out["change_percent"] is None


def test_souvenir_package_uses_souvenir_prices(monkeypatch):
    from server import cases
    variants = [{"wear": "Field-Tested", "variant": v, "price": p, "volume_30d": 5, "market_hash_name": n}
                for v, p, n in (("normal", 0.09, "PP-Bizon | Anolis (Field-Tested)"),
                                ("stattrak", 3.0, "StatTrak™ PP-Bizon | Anolis (Field-Tested)"),
                                ("souvenir", 0.02, "Souvenir PP-Bizon | Anolis (Field-Tested)"))]
    monkeypatch.setitem(m._state, "bases", {"PP-Bizon | Anolis": {"variants": variants},
                                            "Yalnız normal": {"variants": variants[:1]}})
    monkeypatch.setitem(m._state, "catalog", {})
    value = cases.skin_value("PP-Bizon | Anolis", souvenir=True)
    assert value["value"] == 0.02 and value["stattrak"] is None and value["open_name"].startswith("Souvenir")
    assert cases.skin_value("PP-Bizon | Anolis")["value"] > 0.09
    assert cases.skin_value("Yalnız normal", souvenir=True)["value"] is None
