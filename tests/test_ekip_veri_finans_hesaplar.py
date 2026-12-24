"""Veri ve finans: elle hesaplanmış örneklerle fiyat, kasa, trade-up, tahmin ve kilit testleri."""

import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest

import analysis
from server import cases, inventory_insights, market_all as m, pros, tradeup
from server.config import STEAM_SELLER_FEE_DIVISOR

NAME = "★ Karambit | Doppler (Factory New)"


def _phase(version, price, d90, h24=0, h24_price=None):
    row = {"market_hash_name": NAME, "version": version, "updated_at": "x"}
    for p, vol in (("h24", h24), ("d7", d90 // 9), ("d30", d90 // 3), ("d90", d90)):
        row[f"{p}_vol"] = vol
        row[f"{p}_avg"] = row[f"{p}_med"] = (h24_price if p == "h24" and h24_price else price) if vol else None
    row["d30_min"], row["d30_max"] = price * 0.9, price * 1.1
    return row


def test_phase_price_is_weighted_by_sales():
    # P1 100$ (90 satış) + Ruby 1000$ (10 satış): 0,9 x 100 + 0,1 x 1000 = 190$
    row = m.phase_rows([_phase("Phase 1", 100.0, 90), _phase("Ruby", 1000.0, 10)])[0]
    assert row["d90_med"] == pytest.approx(190.0)
    assert m.analyze_row(row)["price"] == pytest.approx(190.0)


def test_one_ruby_sale_does_not_move_the_price():
    # Son 24 saatte yalnızca Ruby satıldı: karışım sabit kaldığı için fiyat yine 190$.
    out = m.analyze_row(m.phase_rows([_phase("Phase 1", 100.0, 90), _phase("Ruby", 1000.0, 10, h24=1)])[0])
    assert out["price"] == pytest.approx(190.0)
    assert out["change_24h"] == pytest.approx(0.0)


def test_doppler_is_in_the_index_with_phases(client):
    def entry(version, price):
        block = {"avg": price, "median": price, "min": price, "max": price, "volume": 50}
        return {"market_hash_name": NAME, "version": version,
                **{f"last_{k}": block for k in ("24_hours", "7_days", "30_days", "90_days")}}
    with m.get_connection() as conn:
        m._meta_set(conn, "market_fetched_at", "test-phases")
    pros.store_versions([entry("Phase 1", 100.0), entry("Ruby", 1000.0)], datetime.now(timezone.utc).isoformat(),
                        {(NAME, "Phase 1"): {"min_price": 95.0, "quantity": 7}})
    try:
        m._load_index(True)
        row = m._state["by_name"][NAME]
        assert row["price"] == pytest.approx(550.0) and row["price_basis"] == "phases"
        assert [p["version"] for p in row["phases"]] == ["Phase 1", "Ruby"]
        assert row["listings"] == 7 and row["min_price"] == 95.0
        # Envanterde faz bilinmiyorsa ortalama değil, temkinli en ucuz faz kullanılır.
        assert pros._market_row(NAME) is None
        assert pros._version_row(NAME, None)[0]["price"] == 100.0
    finally:
        with m.get_connection() as conn:
            conn.execute("DELETE FROM skin_versions")
        pros._versions["stamp"] = None
        m._load_index(True)


def test_wear_shares_follow_the_game_roll():
    w = cases._wear_weights(0.0, 1.0)
    assert [round(w[n], 4) for n, _, _ in cases.WEAR_RANGES] == [0.03, 0.24, 0.33, 0.24, 0.16]
    # 0-0,08: FN sınırı ham 0,875 -> 0,84 + 0,16 x (0,875 - 0,45) / 0,55 = 0,9636
    assert cases._wear_weights(0.0, 0.08)["Factory New"] == pytest.approx(0.9636, abs=1e-4)


@pytest.fixture
def one_skin(monkeypatch):
    prices = {("normal", "Factory New"): 100.0, ("normal", "Field-Tested"): 1.0,
              ("stattrak", "Factory New"): 200.0, ("stattrak", "Field-Tested"): 5.0}
    variants = [{"market_hash_name": f"{v} {w}", "wear": w, "variant": v, "price": p, "volume_30d": 5}
                for (v, w), p in prices.items()]
    monkeypatch.setattr(m, "_load_index", lambda *a, **k: None)
    monkeypatch.setitem(m._state, "bases", {f"S{i}": {"variants": variants} for i in range(5)})
    monkeypatch.setitem(m._state, "catalog", {f"S{i}": {"min_float": 0.0, "max_float": 1.0} for i in range(5)})


def test_chance_sums_over_wear_and_stattrak(one_skin):
    # Bilinen aşınmalar FN 0,03 ve FT 0,33 -> paylar 1/12 ve 11/12.
    contains = [{"name": f"S{i}", "rarity": t} for i, t in enumerate(cases.TIER_ORDER[:4])]
    op = cases.opening_analysis(contains, [{"name": "S4"}], 1.51)     # maliyet 4,00$
    # Kazandıran: normal FN (0,9/12) + StatTrak FN (0,1/12) + StatTrak FT 5$ (0,1 x 11/12) = 0,175
    assert op["complete"] and op["profit_chance"] == pytest.approx(17.5)
    # Beklenen değer: 0,9 x (100 + 11)/12 + 0,1 x (200 + 55)/12 = 10,45
    assert op["expected_value"] == pytest.approx(10.45, abs=0.01)
    assert all("_prices" not in i for i in op["items"] + op["rare_items"])


def test_tier_without_prices_is_not_called_complete(one_skin):
    contains = [{"name": f"S{i}", "rarity": t} for i, t in enumerate(cases.TIER_ORDER[:4])]
    op = cases.opening_analysis(contains, [{"name": "S4"}, {"name": "Yok 1"}], 1.51)
    assert op["expected_value"] is None and op["profit_chance"] is None and not op["complete"]
    assert op["coverage"] < 100


def test_steam_fee_is_the_shared_constant():
    assert 100 * (1 - tradeup.FEES["steam"]) == pytest.approx(100 / STEAM_SELLER_FEE_DIVISOR)
    assert inventory_insights.STEAM_FEE_DIV == STEAM_SELLER_FEE_DIVISOR


def _row(**kw):
    base = {"h24_avg": 10, "h24_med": 10, "h24_vol": 5, "d7_avg": 10, "d7_med": 10, "d7_vol": 40,
            "d30_avg": 10, "d30_med": 10, "d30_min": 9.5, "d30_max": 10.5, "d30_vol": 150,
            "d90_avg": 10, "d90_med": 10, "d90_vol": 450, "min_price": 10, "quantity": 20, "suggested_price": 10}
    return {**base, **kw}


def test_wide_interval_is_not_high_confidence():
    calm = m.analyze_row(_row())["forecast"]
    wild = m.analyze_row(_row(d30_min=3.4, d30_max=29.0))["forecast"]
    assert calm["data_depth"] == wild["data_depth"] == "high"
    assert calm["confidence"] == "high" and wild["confidence"] == "low"
    text = m.quick_explanation(m.analyze_row(_row(d30_min=3.4, d30_max=29.0)), "AK-47 | X (Field-Tested)")
    assert text["confidence"]["key"] == "low" and text["confidence"]["limited_by"] == "range"


def test_dream_asking_price_is_not_the_price():
    quiet = dict(h24_vol=0, h24_med=None, h24_avg=None, d7_vol=0, d7_med=None, d7_avg=None, quantity=1)
    out = m.analyze_row(_row(**quiet, min_price=500))
    assert out["price"] == 10 and out["price_basis"] == "sales_30d"
    out = m.analyze_row(_row(**quiet, min_price=13))
    assert out["price"] == 13 and out["price_basis"] == "listing"
    assert out["signal"]["key"] != "expensive"


def test_cheap_skin_model_is_chosen_on_unrounded_error():
    # 1 sentten her gün %0,3 yükselen skin: bütün hatalar 0,01$'ın altında.
    start = date(2025, 1, 1)
    series = [{"date": start + timedelta(days=i), "price": 0.01 * 1.003 ** i, "volume": 9,
               "source": "steam_history"} for i in range(300)]
    bt = analysis.backtest(series, 7)
    assert bt["best_model"] == "drift" and bt["beats_naive"] and bt["gain_vs_naive_percent"] > 90
    fc = analysis.forecast(series, 7)
    # Tahmin seçilen tek modelle değil karışımla yapılır (analysis.FORECAST_MODEL).
    assert fc["model_key"] == "ensemble" and fc["backtest"]["used_model"] == "ensemble"
    assert not [k for k in fc if k.startswith("_")]


def test_liquidity_steps_depend_on_the_market():
    assert analysis._liquidity_key(8, "steam") == "medium"
    assert analysis._liquidity_key(12, "skinport") == "high"
    start = date.today() - timedelta(days=59)
    series = [{"date": start + timedelta(days=i), "price": 5.0, "volume": 12, "source": "steam_history"}
              for i in range(60)]
    assert analysis.signal(series, 7, data_source="snapshots")["source"] == "skinport"
    ind = analysis.compute_metrics(series, 60, data_source="snapshots")["indicators"]
    assert ind["liquidity_key"] == "high" and ind["liquidity_source"] == "skinport"


@pytest.mark.parametrize("value", ["inf", "nan", "-inf"])
def test_infinite_price_filter_is_not_an_error(client, value):
    assert client.get("/market/movers", params={"max_price": value}).status_code < 500
    assert client.get("/market/movers", params={"min_price": value}).status_code < 500


def test_technical_error_never_reaches_visitors(client):
    with m.get_connection() as conn:
        m._meta_set(conn, "market_last_error", "Skinport Brotli istiyor: 'pip install brotli' çalıştırın.")
    m._state.pop("status_cache", None)
    try:
        data = client.get("/market/status").json()
        assert "pip" not in str(data)
        assert data["last_error_code"] == "unavailable" and data["last_error_text"]["en"]
    finally:
        with m.get_connection() as conn:
            m._meta_set(conn, "market_last_error", "")
        m._state.pop("status_cache", None)


def test_only_one_request_rebuilds_the_index(client, monkeypatch):
    m._load_index(True)
    before = m._state["rows"]
    builds, release = [], threading.Event()
    real = m._build_index

    def slow(stamp):
        builds.append(1)
        release.wait(5)
        real(stamp)

    monkeypatch.setattr(m, "_build_index", slow)
    with m.get_connection() as conn:
        m._meta_set(conn, "market_fetched_at", f"test-lock-{time.time()}")
    first = threading.Thread(target=m._load_index)
    first.start()
    while not builds:
        time.sleep(0.01)
    started = time.time()
    for _ in range(5):
        m._load_index()                       # beklemeden önceki dizinle döner
    assert time.time() - started < 2 and m._state["rows"] is before
    release.set()
    first.join(5)
    m._load_index()
    assert len(builds) == 1 and m._state["rows"] is not before


def test_steam_queue_is_bounded(monkeypatch):
    monkeypatch.setattr(pros, "STEAM_GAP_SECONDS", 0)
    monkeypatch.setitem(pros._state, "blocked_until", 0.0)
    release, inside = threading.Event(), []

    def hang(*args, **kwargs):
        inside.append(1)
        release.wait(5)
        return "ok"

    monkeypatch.setattr(pros.requests, "get", hang)
    monkeypatch.setattr(pros, "_steam_request", lambda *a: hang())
    monkeypatch.setattr(pros, "_steam_lock", threading.Semaphore(pros.MAX_STEAM_JOBS))
    workers = [threading.Thread(target=lambda: _quiet(pros._steam_get)) for _ in range(pros.MAX_STEAM_JOBS)]
    for w in workers:
        w.start()
    while len(inside) < pros.MAX_STEAM_JOBS:
        time.sleep(0.01)
    with pytest.raises(pros.InventoryError) as error:
        pros._steam_get("https://steamcommunity.com/x")
    assert error.value.status == 429 and error.value.code == "rate_limited"
    release.set()
    for w in workers:
        w.join(5)
    with pros._steam_slot():        # yerler geri verildi
        pass


def _quiet(call):
    try:
        call("https://steamcommunity.com/x")
    except Exception:
        pass


def test_case_age_reads_both_date_formats():
    assert cases._age_years("2015/1/8") == cases._age_years("2015-01-08") > 11
    assert cases._age_years("bilinmiyor") is None and cases._age_years("2015") is None


@pytest.mark.parametrize("change,sales,price,median,ok", [
    (185.7, 12, 4.23, 1.5, False),    # %100 üstü değişim için 30 satış gerekir
    (185.7, 40, 4.23, 1.5, True),
    (60, 5, 20.0, 12.0, False),       # haftada 10 satıştan az
    (77, 12, 0.65, 0.81, False),      # güncel fiyat 30 günlük medyanın altında: yükselen değil
    (-26, 11, 7.53, 6.96, False),
    (60, 23, 31.0, 20.0, True),
])
def test_only_credible_moves_are_featured(change, sales, price, median, ok):
    assert m._credible_mover({"change_7d": change, "volume_7d": sales, "price": price, "avg_30d": median}) is ok


def _series(offsets, last=date(2026, 12, 20)):
    return analysis.build_series([(last - timedelta(days=d), p, 5) for d, p in offsets], [])


def _change(series, key):
    return analysis.compute_metrics(series, 365, today=date(2026, 12, 20))["indicators"][key]


def test_change_needs_a_record_near_the_target_day():
    # Dün kayıt yok: 5 gün önceki fiyatla kıyaslanıp "1 günlük" denmez.
    gap = _series([(40, 8.0), (5, 10.0), (0, 12.0)])
    assert _change(gap, "change_1d_percent") is None
    assert _change(gap, "change_7d_percent") is None
    full = _series([(8, 8.0), (1, 10.0), (0, 12.0)])
    assert _change(full, "change_1d_percent") == pytest.approx(20.0)
    assert _change(full, "change_7d_percent") == pytest.approx(50.0)   # 8 gün önceki kayıt yeterince yakın


def test_range_cap_has_no_cliff():
    # 1,37 ve 1,42 oranları neredeyse aynı aralık: puan 94 yerine 64'e sıçramaz.
    assert abs(analysis.band_score(100, 137) - analysis.band_score(100, 142)) < 8
    scores = [analysis.band_score(100, r) for r in range(101, 800)]
    assert scores == sorted(scores, reverse=True)
    assert max(a - b for a, b in zip(scores, scores[1:])) < 2
    # Etiket sınırları korunur: geniş aralık "Yüksek", çok geniş aralık "Orta" olamaz.
    assert analysis.band_score(100, 141) < 65 and analysis.band_score(100, 201) < 40


def test_tracked_skin_has_one_confidence(monkeypatch):
    name = "AK-47 | Redline (Field-Tested)"
    today = date.today()
    rows = [(today - timedelta(days=d), 20 + (d % 7) * 0.1 + d * 0.01, 50) for d in range(300, -1, -1)]
    series = analysis.build_series(rows, [])
    monkeypatch.setitem(m._state, "by_name", {name: {"tracked_id": 1}})
    monkeypatch.setattr(m, "load_item_series", lambda item_id: ({"name": "AK-47 | Redline"}, series))
    # Piyasa penceresinin kendi geçmişi eski kalmış olsa da skin sayfasıyla aynı sonuç çıkar.
    monkeypatch.setattr(m, "_steam_history_series", lambda *a, **k: (rows[:-20], "cached"))
    window = m.deep_history(name, [])["forecast"]["explanation"]["confidence"]
    page = analysis.forecast(series, 30, item_name="AK-47 | Redline")["explanation"]["confidence"]
    assert (window["score"], window["key"]) == (page["score"], page["key"])
    assert window["source"] == "backtest" and window["source_label"]


def _market_row(**kw):
    return {"price": 1.0, "price_basis": "sales_24h", "volume_7d": 15, "volume_30d": 40, "listings": 30,
            "min_price": 1.05, "avg_30d": 1.0, **kw}


@pytest.mark.parametrize("change", [
    {"price_basis": "listing"}, {"volume_7d": 9}, {"listings": 9}, {"min_price": 1.4}, {"min_price": None},
    {"avg_30d": 1.4}])
def test_trade_up_input_must_be_buyable(change):
    assert tradeup._buyable(_market_row(), 10)
    assert not tradeup._buyable(_market_row(**change), 10)


@pytest.mark.parametrize("change", [
    {"price_basis": "listing"}, {"volume_30d": 6}, {"price": 1221.33, "avg_30d": 320.67}, {"avg_30d": None}])
def test_trade_up_outcome_price_must_rest_on_sales(change):
    assert tradeup._solid_outcome(_market_row(), 10)
    assert not tradeup._solid_outcome(_market_row(**change), 10)


SKIN, CASE = "AK-47 | Deneme (Field-Tested)", "Deneme Case"


def _sales(name, price=10.0, version=None):
    block = {"avg": price, "median": price, "min": price, "max": price, "volume": 30}
    return {"market_hash_name": name, "version": version,
            **{f"last_{k}": block for k in ("24_hours", "7_days", "30_days", "90_days")}}


@pytest.fixture
def skinport(client, monkeypatch):
    """Skinport'un iki ucu: satış özeti hep gelir, ilan listesi testin verdiği gibi davranır."""
    tables = ("market_items", "case_items", "skin_versions", "market_snap_daily", "case_catalog")
    history = [_sales(SKIN), _sales("AK-47 | Ilansiz (Field-Tested)"), _sales(CASE, 1.0),
               _sales(NAME, 100.0, "Phase 1"), _sales(NAME, 900.0, "Ruby")]
    asks = [{"market_hash_name": SKIN, "min_price": 9.5, "suggested_price": 11.0, "quantity": 12},
            {"market_hash_name": CASE, "min_price": 0.9, "suggested_price": 1.1, "quantity": 400},
            {"market_hash_name": NAME, "version": "Phase 1", "min_price": 95.0, "quantity": 7}]

    def clean():
        with m.get_connection() as conn:
            for table in tables:
                conn.execute(f"DELETE FROM {table}")
            conn.execute("DELETE FROM skin_catalog")
            conn.execute("DELETE FROM market_meta WHERE key IN ('market_fetched_at', 'case_fetched_at')")
        cases._state["names"] = None
        pros._versions["stamp"] = None
        m._load_index(True)
        cases._load(True)

    def refresh(listings):
        def get(url):
            if url == m.SKINPORT_HISTORY_URL:
                return history
            if isinstance(listings, Exception):
                raise listings
            return listings
        monkeypatch.setattr(m, "_skinport_get", get)
        monkeypatch.setitem(m._state, "last_attempt", 0)
        assert m.refresh_market(force=True)["refreshed"]
        m._state["status_cache"] = None
        m._load_index()
        cases._load()
        return m._state["by_name"], cases._state["by_name"]

    monkeypatch.setattr(m, "refresh_catalog", lambda *a, **k: 0)
    monkeypatch.setattr(cases, "refresh_case_catalog", lambda *a, **k: 0)
    clean()
    refresh.asks = asks
    yield refresh
    clean()


REFUSED = RuntimeError("Skinport istek limiti doldu")


@pytest.mark.parametrize("answer", [REFUSED, [], {"errors": ["x"]}])
def test_refused_listings_keep_the_last_known_ones(skinport, answer):
    skinport(skinport.asks)
    first = m.status()
    assert first["listings_state"] == "fresh"
    skins, boxes = skinport(answer)
    assert (skins[SKIN]["min_price"], skins[SKIN]["suggested_price"], skins[SKIN]["listings"]) == (9.5, 11.0, 12)
    assert (boxes[CASE]["min_price"], boxes[CASE]["listings"]) == (0.9, 400)
    assert (skins[NAME]["min_price"], skins[NAME]["listings"]) == (95.0, 7)
    assert skins["AK-47 | Ilansiz (Field-Tested)"]["listings"] == 0      # ilan olmadığı biliniyordu
    # Korunan ilan yeni sayılmaz: kendi zamanını taşır, satış özetinin zamanını değil.
    status = m.status()
    assert status["listings_state"] == "kept"
    assert status["listings_fetched_at"] == first["listings_fetched_at"] < status["fetched_at"]
    assert skins[SKIN]["listings_at"] == boxes[CASE]["listings_at"] == skins[NAME]["listings_at"] \
        == first["listings_fetched_at"]
    # İkinci ret de zamanı tazelemez.
    assert skinport(answer)[0][SKIN]["listings_at"] == first["listings_fetched_at"]


def test_refused_listings_without_earlier_data_are_unknown(skinport):
    skins, boxes = skinport(REFUSED)
    for row in (skins[SKIN], skins[NAME], boxes[CASE]):
        assert row["listings"] is None and row["min_price"] is None and row["listings_at"] is None
        assert row["price"]
    assert m.status()["listings_state"] == "missing"
    assert cases.summary(cases._state["rows"])["market_value_listed"] is None
    data = tradeup.ideas()
    assert data["ideas"] == [] and data["reason"] == "listings_missing"
    assert data["reason_text"]["tr"] and data["reason_text"]["en"]
    # İlanlar gelince neden değişir.
    skinport(skinport.asks)
    assert tradeup.ideas()["reason"] == "no_match"


def test_too_old_listings_are_dropped(skinport, monkeypatch):
    skinport(skinport.asks)
    old = (datetime.now(timezone.utc) - timedelta(hours=m.LISTINGS_MAX_AGE_HOURS, minutes=5)).isoformat()
    with m.get_connection() as conn:
        for table in ("market_items", "case_items", "skin_versions"):
            conn.execute(f"UPDATE {table} SET listings_at = ?", (old,))
    skins, boxes = skinport(REFUSED)
    for row in (skins[SKIN], skins[NAME], boxes[CASE]):
        assert row["listings"] is None and row["min_price"] is None
    assert m.status()["listings_state"] == "missing"


def test_listings_expire_without_a_refresh(skinport, monkeypatch):
    skins, _ = skinport(skinport.asks)
    assert skins[SKIN]["listings"] == 12
    later = time.time() + (m.LISTINGS_MAX_AGE_HOURS + 1) * 3600
    monkeypatch.setattr(m.time, "time", lambda: later)
    real = m._age_minutes
    monkeypatch.setattr(m, "_age_minutes", lambda text: None if real(text) is None else real(text) + 25 * 60)
    m._load_index()
    cases._load()
    assert m._state["by_name"][SKIN]["listings"] is None
    assert cases._state["by_name"][CASE]["listings"] is None


def test_status_count_matches_the_table_and_home_page(skinport):
    skinport(skinport.asks)
    assert m.status()["count"] == m.movers()["total"] == m.list_rows()["total"] == 3


def test_typed_stattrak_works_without_a_variant(monkeypatch, client):
    def row(name, variant):
        return {"market_hash_name": name, "base_name": "AWP | Asiimov", "wear": "Field-Tested", "variant": variant,
                "price": 90.0, "volume_30d": 5, "change_7d": None, "change_30d": None, "forecast": None,
                "importance": 1.0, "category": "Rifles", "rarity": "Covert", "trend": "flat",
                "signal": {"key": "neutral", "score": 0}, "wear_short": "FT", "tracked_id": None}
    rows = [row("AWP | Asiimov (Field-Tested)", "normal"), row("StatTrak™ AWP | Asiimov (Field-Tested)", "stattrak")]
    base = {"base_name": "AWP | Asiimov", "tokens": ["asiimov", "awp"], "joined": "awpasiimov",
            "variants": rows, "volume": 10, "importance": 1.0}
    monkeypatch.setattr(m, "_load_index", lambda *a, **k: None)
    monkeypatch.setitem(m._state, "rows", rows)
    monkeypatch.setitem(m._state, "bases", {"AWP | Asiimov": base})
    monkeypatch.setitem(m._state, "loaded_at", "test-variant")
    for q in ("st awp asiimov ft", "stattrak awp asiimov"):
        assert [r["variant"] for r in m.list_rows(q=q)["rows"]] == ["stattrak"]
        assert m.search(q)["results"][0]["variant"] == "stattrak"
    assert m.list_rows(q="awp asiimov")["total"] == 2
    assert m.list_rows(q="st awp asiimov ft", variant="normal")["total"] == 1   # ziyaretçinin seçimi geçerli
