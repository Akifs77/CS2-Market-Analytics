"""Fiyatı ya da değişimi bilinmeyen skinler listeyi bozmamalı."""
import pytest

from server import market_all as ma


def _row(name, price, change):
    return {"market_hash_name": name, "base_name": name, "wear": None, "variant": "normal", "category": None,
            "rarity": None, "price": price, "change_7d": change, "change_30d": change, "volume_30d": 1,
            "importance": 1, "trend": "flat", "signal": {"key": "hold", "score": 0},
            "forecast": {"d30": {"change": change}} if change is not None else None}


@pytest.fixture
def rows(monkeypatch):
    data = [_row("yok", None, None), _row("ucuz", 1.0, -9.0), _row("pahali", 50.0, 4.0)]
    monkeypatch.setitem(ma._state, "rows", data)


def _names(**kw):
    args = dict(q="", wear=None, variant=None, category=None, rarity=None, min_price=None, max_price=None,
                min_volume=0, signal=None, trend=None, sort="price", order="asc", page=1, page_size=25)
    return [r["market_hash_name"] for r in ma._list_rows_build(**{**args, **kw})["rows"]]


@pytest.mark.parametrize("sort", ["price", "change_7d", "change_30d", "forecast"])
def test_unknown_values_come_last_both_ways(rows, sort):
    assert _names(sort=sort, order="asc") == ["ucuz", "pahali", "yok"]
    assert _names(sort=sort, order="desc") == ["pahali", "ucuz", "yok"]


def test_price_filter_leaves_out_unknown_prices(rows):
    assert _names(max_price=5) == ["ucuz"]
    assert _names(min_price=0) == ["ucuz", "pahali"]
    assert len(_names()) == 3


@pytest.mark.parametrize("sort", ["price", "change_7d", "change_30d", "ev_ratio", "age"])
def test_cases_follow_the_same_rule(monkeypatch, sort):
    from server import cases
    values = {"yok": None, "az": 1.0, "cok": 9.0}
    data = [{"market_hash_name": n, "kind": "case", "price": v, "change_7d": v, "change_30d": v,
             "ev_ratio": v, "age_years": v} for n, v in values.items()]
    monkeypatch.setattr(cases, "_load", lambda: None)
    monkeypatch.setattr(cases, "status", lambda: {})
    monkeypatch.setitem(cases._state, "rows", data)
    names = lambda order: [r["market_hash_name"] for r in cases.list_cases("case", sort=sort, order=order)["rows"]]  # noqa: E731
    assert names("asc") == ["az", "cok", "yok"]
    assert names("desc") == ["cok", "az", "yok"]


def test_new_database_has_no_made_up_prices():
    from server.db import get_connection, init_db
    with get_connection() as conn:
        howl = conn.execute("SELECT id FROM items WHERE name = 'M4A4 | Howl'").fetchone()["id"]
        conn.execute("DELETE FROM price_history WHERE item_id = ?", (howl,))
        conn.execute("UPDATE items SET price = 1200 WHERE id = ?", (howl,))
    init_db()
    with get_connection() as conn:
        assert conn.execute("SELECT price FROM items WHERE id = ?", (howl,)).fetchone()["price"] == 0
