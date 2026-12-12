"""Olay takvimi ve tahmin açıklaması ("bu tahmin neye dayanıyor?") testleri."""

import math
import random
import re
from datetime import date, timedelta
from pathlib import Path

import analysis
import market_events as me

ROOT = Path(__file__).resolve().parent.parent


def _series(end: date, days: int, seed: int = 3, drift: float = 0.0005):
    rnd = random.Random(seed)
    price = 25.0
    out = []
    for i in range(days):
        price *= math.exp(rnd.gauss(drift, 0.015))
        out.append({"date": end - timedelta(days=days - 1 - i), "price": round(price, 2), "volume": 5})
    return out


def test_events_js_matches_python_calendar():
    text = (ROOT / "events.js").read_text(encoding="utf-8")
    js = set(re.findall(r'date:\s*"(\d{4}-\d{2}-\d{2})"(?:,\s*end:\s*"[\d-]+")?,\s*type:\s*"(\w+)"', text))
    py = {(e["date"], e["type"]) for e in me.EVENTS}
    assert js == py


def test_every_event_has_both_languages_and_known_type():
    for e in me.EVENTS:
        assert e["tr"] and e["en"]
        assert e["type"] in me.TYPE_LABELS
        if e.get("end"):
            assert e["end"] >= e["date"]


def test_item_category_detection():
    assert me.item_category("★ Karambit | Doppler (Factory New)") == "knife_glove"
    assert me.item_category("Souvenir AWP | Dragon Lore (Field-Tested)") == "souvenir"
    assert me.item_category("Sticker | s1mple (Gold) | Paris 2023") == "sticker"
    assert me.item_category("Kilowatt Case") == "case"
    assert me.item_category("AK-47 | Redline (Field-Tested)") == "weapon"


def test_forecast_has_explanation_with_weights_and_confidence():
    s = _series(date(2026, 12, 12), 500)
    fc = analysis.forecast(s, 30, item_name="AK-47 | Redline (Field-Tested)")
    ex = fc["explanation"]
    assert 5 <= ex["confidence"]["score"] <= 95
    assert len(ex["confidence"]["parts"]) == 5
    assert ex["drivers"][0]["key"] == "model"
    assert abs(sum(d["share_percent"] for d in ex["drivers"]) - 100) <= 2
    assert ex["basis"] and ex["summary"]
    # 12 Aralık 2026'dan 30 gün: Major (sürüyor) + Steam Kış İndirimi ufukta.
    kinds = {e["type"] for e in ex["events_upcoming"]}
    assert {"major", "sale"} <= kinds
    # Olay etkisi tahmine gerçekten yansıyor.
    assert fc["predictions"][-1]["predicted_price"] != fc["base_predicted_price"]


def test_sale_effect_is_negative_without_history_and_update_only_widens():
    up = me.upcoming_effects(date(2026, 12, 12), 30, "weapon", {})
    sale = next(e for e in up["events"] if e["type"] == "sale")
    assert sale["applied_percent"] < 0 and sale["source"] == "prior"
    assert up["sigma_mult"] > 1

    fake_update = {"date": "2030-01-05", "type": "update", "tr": "x", "en": "x"}
    me.EVENTS.append(fake_update)
    try:
        up2 = me.upcoming_effects(date(2030, 1, 1), 20, "weapon", {})
        upd = next(e for e in up2["events"] if e["type"] == "update")
        assert upd["applied_percent"] == 0
        assert up2["sigma_mult"] >= me.UNCERTAINTY["update"]
    finally:
        me.EVENTS.remove(fake_update)


def test_measured_history_blends_with_prior():
    s = _series(date(2026, 12, 12), 730)
    hist = me.measure_history(analysis.regularize(s))
    assert "major" in hist and hist["major"]["n"] >= 3
    eff = me.blended_effect("major", "souvenir", hist)
    assert eff["source"] in ("blend", "measured")
    lo, hi = sorted([hist["major"]["avg"], me.PRIORS["major"]["souvenir"]])
    assert lo - 1e-9 <= eff["percent"] <= hi + 1e-9


def test_english_explanation(client=None):
    s = _series(date(2026, 12, 12), 200)
    ex = analysis.forecast(s, 7, item_name="Kilowatt Case", lang="en")["explanation"]
    assert ex["lang"] == "en"
    assert "Expected change" in ex["summary"]
    assert ex["category"]["key"] == "case"


def test_small_data_still_explained():
    s = _series(date(2026, 12, 12), 12)
    fc = analysis.forecast(s, 7)
    assert fc["success"] and fc["explanation"]["confidence"]["key"] == "low"


def test_events_endpoint(client):
    r = client.get("/events?lang=en")
    assert r.status_code == 200
    data = r.json()
    assert len(data["events"]) == len(me.EVENTS)
    assert any("Steam" in e["title"] for e in data["events"])


def test_prediction_endpoint_returns_explanation(client):
    created = client.post("/items", json={"name": "Souvenir Test Skin", "price": 5, "change": "0%"})
    item_id = created.json()["id"]
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    for day in range(8):
        client.post(f"/items/{item_id}/history",
                    json={"recorded_at": (now - timedelta(days=8 - day)).isoformat(), "price": 5 + day * 0.1})
    r = client.get(f"/items/{item_id}/prediction?forecast_days=7&lang=en")
    assert r.status_code == 200
    ex = r.json()["explanation"]
    assert ex["lang"] == "en" and ex["category"]["key"] == "souvenir"
    client.delete(f"/items/{item_id}")


def test_quick_explanation_for_all_skins_row():
    from server import market_all
    row = market_all.analyze_row({
        "market_hash_name": "AK-47 | Redline (Field-Tested)",
        "h24_avg": 30, "h24_vol": 20, "h24_med": 30,
        "d7_avg": 29.5, "d7_vol": 140, "d7_med": 29.5,
        "d30_avg": 28.5, "d30_vol": 600, "d30_med": 28.5, "d30_min": 26, "d30_max": 31,
        "d90_avg": 27, "d90_vol": 1800, "d90_med": 27,
    })
    assert "event_change" in row["forecast"]["d30"]
    ex = market_all.quick_explanation(row, "AK-47 | Redline (Field-Tested)", "tr")
    assert ex["quick"] and ex["drivers"][0]["key"] == "model"
    assert ex["confidence"]["score"] <= 70
