"""Yapay zeka asistanı testleri (Claude çağrılmaz, kural motoru test edilir)."""

from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture(autouse=True)
def no_claude(monkeypatch):
    # Gerçek .env'deki anahtar testlerde kullanılmasın.
    from server import assistant
    monkeypatch.setattr(assistant, "_api_key", lambda: None)


def _make_item(client, name="AI Test Skin", days=60):
    item_id = client.post(
        "/items", json={"name": name, "price": 10.0, "change": "+0%"}
    ).json()["id"]
    now = datetime.now(timezone.utc)
    for day in range(days):
        client.post(
            f"/items/{item_id}/history",
            json={
                "recorded_at": (now - timedelta(days=days - day)).isoformat(),
                "price": 10 + day * 0.1 + (0.4 if day % 3 == 0 else 0),
            },
        )
    return item_id


def _ask(client, message, seen=None, **extra):
    body = {"message": message, "seen": seen or [], **extra}
    return client.post("/assistant/chat", json=body).json()


# --------------------------------------------------
# Örnek tüm-piyasa verisi (Skinport özeti + katalog)
# --------------------------------------------------

@pytest.fixture
def market_data(client):
    from server import market_all
    from server.db import get_connection

    now = datetime.now(timezone.utc).isoformat()
    catalog = [
        ("AWP | Asiimov", "AWP", "Rifles", "Covert", 1, 1, 0.18, 1.0,
         "The Phoenix Collection", "Operation Phoenix Weapon Case"),
        ("AK-47 | Redline", "AK-47", "Rifles", "Classified", 1, 1, 0.10, 0.70,
         "The Phoenix Collection", "Operation Phoenix Weapon Case"),
        ("M4A1-S | Hyper Beast", "M4A1-S", "Rifles", "Covert", 1, 0, 0.0, 1.0,
         "The Falchion Collection", "Falchion Case"),
    ]

    def row(name, base, wear, variant, p, vol30=150):
        return (name, base, wear, variant, p * 0.98, p * 1.1, 40,
                p, p, 3, p * 0.99, p * 0.99, vol30 // 4, p * 0.95, p * 0.95, p * 0.8, p * 1.2, vol30,
                p * 1.05, p * 1.05, vol30 * 3, now)

    items = [
        row("AWP | Asiimov (Field-Tested)", "AWP | Asiimov", "Field-Tested", "normal", 90.0),
        row("AWP | Asiimov (Well-Worn)", "AWP | Asiimov", "Well-Worn", "normal", 62.0, 60),
        row("AWP | Asiimov (Battle-Scarred)", "AWP | Asiimov", "Battle-Scarred", "normal", 69.0, 120),
        row("StatTrak™ AWP | Asiimov (Field-Tested)", "AWP | Asiimov", "Field-Tested", "stattrak", 176.0, 24),
        row("AK-47 | Redline (Field-Tested)", "AK-47 | Redline", "Field-Tested", "normal", 21.0, 260),
        row("AK-47 | Redline (Minimal Wear)", "AK-47 | Redline", "Minimal Wear", "normal", 45.0, 90),
        row("M4A1-S | Hyper Beast (Field-Tested)", "M4A1-S | Hyper Beast", "Field-Tested", "normal", 82.0, 140),
    ]
    with get_connection() as conn:
        conn.executemany("""
            INSERT OR REPLACE INTO skin_catalog
            (base_name, weapon, category, rarity, stattrak, souvenir, min_float, max_float, collection, crate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", catalog)
        conn.executemany("INSERT OR REPLACE INTO market_items VALUES (" + ",".join("?" * 22) + ", NULL)", items)
        conn.execute("INSERT OR REPLACE INTO market_meta (key, value) VALUES ('market_fetched_at', ?)", (now,))
    market_all._state["rows"] = None
    yield
    with get_connection() as conn:
        conn.execute("DELETE FROM skin_catalog")
        conn.execute("DELETE FROM market_items")
        conn.execute("DELETE FROM market_meta")
    market_all._state["rows"] = None
    market_all._state["loaded_at"] = None


# --------------------------------------------------
# Testler
# --------------------------------------------------

def test_status_without_key(client):
    data = client.get("/assistant/status").json()
    assert data["claude_enabled"] is False
    assert "ANTHROPIC_API_KEY" in data["reason"]


def test_item_explain_and_topic_answers(client):
    item_id = _make_item(client)

    intro = client.get(f"/assistant/explain?item_id={item_id}").json()
    assert intro["source"] == "rules"
    assert "AI Test Skin" in intro["reply"]
    assert intro["facts"] and intro["suggestions"]

    rel = _ask(client, "Bu tahmin ne kadar güvenilir?", item_id=item_id)
    assert rel["source"] == "rules"
    assert set(rel["facts"]) & {"bt_naive", "bt_dir", "fc_why", "fc_rel", "bt_window"}

    risk = _ask(client, "riskleri neler", item_id=item_id)
    assert set(risk["facts"]) & {"vol", "dd", "ath", "liq", "fee", "big_move"}


def test_repeated_question_gives_new_information(client):
    item_id = _make_item(client, name="AI Repeat Skin")
    first = _ask(client, "Bu tahmini açıkla", item_id=item_id)
    second = _ask(client, "Bu tahmini açıkla", seen=first["facts"], item_id=item_id)
    assert first["reply"] != second["reply"]
    assert set(second["facts"]) - set(first["facts"]), "ikinci cevap yeni bilgi içermeli"


def test_profit_calculation(client):
    item_id = _make_item(client, name="AI Profit Skin")
    r = _ask(client, "12 dolara aldım, durumum ne?", item_id=item_id)
    assert "profit_calc" in r["facts"]
    assert "$12,00" in r["reply"]


def test_small_talk(client):
    assert _ask(client, "selam")["facts"] == ["greet"]
    assert "help" in _ask(client, "ne yapabilirsin?")["facts"]


def test_market_chat(client):
    _make_item(client, name="AI Market Skin")
    data = _ask(client, "hangisi ucuz?")
    assert data["source"] == "rules"
    assert "sinyal sıralaması" in data["reply"].lower()


def test_chat_missing_item_404(client):
    assert client.post(
        "/assistant/chat", json={"message": "x", "item_id": 999999}
    ).status_code == 404


def test_skin_mentioned_on_market_page(client, market_data):
    r = _ask(client, "AWP Asiimov hangi aşınma mantıklı?")
    assert r["skin"] == "AWP | Asiimov (Field-Tested)"
    assert r["switched"] is True
    assert "wear_table" in r["facts"]
    # Devam sorusu aynı skin hakkında; float 0.18'den başladığı için FN / MW yok
    follow = _ask(client, "peki float aralığı?", focus=r["skin"], seen=r["facts"])
    assert follow["skin"] == "AWP | Asiimov (Field-Tested)"
    assert "FN" in follow["reply"]


def test_skin_window_context_and_stattrak(client, market_data):
    intro = client.get("/assistant/explain", params={"skin": "AWP | Asiimov (Field-Tested)"}).json()
    assert "AWP | Asiimov (Field-Tested)" in intro["reply"]
    r = _ask(client, "StatTrak farkı ne kadar?", skin="AWP | Asiimov (Field-Tested)")
    assert "st_premium" in r["facts"]
    assert "StatTrak" in r["reply"]


def test_compare_two_skins(client, market_data):
    r = _ask(client, "AK Redline mı AWP Asiimov mu?")
    assert r["facts"] == ["compare"]
    assert "AK-47 | Redline" in r["reply"] and "AWP | Asiimov" in r["reply"]


def test_budget_and_weapon_questions(client, market_data):
    r = _ask(client, "100 dolara ne alınır?")
    assert any(k.startswith("m_budget") for k in r["facts"])
    w = _ask(client, "awp")
    assert any(k.startswith("w_") for k in w["facts"])


def test_history_cleaning():
    from server.assistant import _clean_history

    cleaned = _clean_history([
        {"role": "assistant", "content": "giriş"},
        {"role": "user", "content": "a"},
        {"role": "user", "content": "b"},
        {"role": "assistant", "content": "c"},
        {"role": "user", "content": "son"},
    ])
    assert [t["role"] for t in cleaned] == ["user", "assistant"]
    assert cleaned[0]["content"] == "a\n\nb"


def test_events_parsed_from_events_js():
    from server.assistant import load_events

    events = load_events()
    assert events and all(e["title"] for e in events)


def test_english_replies(client):
    item_id = _make_item(client, name="AI English Skin")

    status = client.get("/assistant/status?lang=en").json()
    assert "rule engine" in status["reason"]

    intro = client.get(f"/assistant/explain?item_id={item_id}&lang=en").json()
    assert "AI English Skin" in intro["reply"]
    for turkish in ("günlük", "Fiyat", "tahmin"):
        assert turkish not in intro["reply"]

    reply = _ask(client, "How reliable is the forecast?", item_id=item_id, lang="en")
    assert "reliab" in reply["reply"].lower()
    assert "güven" not in reply["reply"]

    market = _ask(client, "which one is cheap?", lang="en")
    assert "signal ranking" in market["reply"].lower()


def test_intent_detection():
    from server.ai_engine import detect, parse_bought_price, parse_budget

    assert "wear" in detect("Hangi aşınma mantıklı?")
    assert "stattrak" in detect("StatTrak farkı ne kadar")
    assert "gainers" in detect("en çok yükselenler")
    assert "forecast" not in detect("en çok yükselenler")
    assert parse_bought_price("80 dolara aldım") == 80
    assert parse_bought_price("I bought it for $45.5") == 45.5
    assert parse_budget("100 dolara ne alınır") == 100


def test_server_label_translation():
    from server.i18n import tx

    assert tx("Doğrusal regresyon (60 gün)", "en") == "Linear regression (60 days)"
    assert tx("Pahalı görünüyor", "en") == "Looks expensive"
    assert tx("Pahalı görünüyor", "tr") == "Pahalı görünüyor"
    assert tx("Holt üstel düzeltme · güvenilirlik düşük, yarım ağırlık", "en") == \
        "Holt exponential smoothing · low reliability, half weight"


def test_weekly_skins_and_importance(client, market_data):
    data = client.get("/market/weekly").json()
    assert data["week"] >= 1 and data["important"]
    assert {c["key"] for c in data["cards"]} & {"popular", "premium"}
    rows = client.get("/market/all").json()["rows"]
    scores = [r["importance"] for r in rows]
    assert scores == sorted(scores, reverse=True)
    # AWP Asiimov (pahalı + çok satılan) ucuz ve az satılan skinlerin önünde
    names = [r["market_hash_name"] for r in rows]
    assert names.index("AWP | Asiimov (Field-Tested)") < names.index("AWP | Asiimov (Well-Worn)")


def test_movers_skip_thin_weekly_sales():
    from server.market_all import analyze_row

    # Ortalama tek bir aşırı satışla bozulmuş; medyana göre değişim küçük.
    row = {"h24_vol": 0, "d7_avg": 60.0, "d7_med": 5.1, "d7_vol": 2,
           "d30_avg": 6.0, "d30_med": 5.0, "d30_min": 4.5, "d30_max": 110, "d30_vol": 40,
           "d90_avg": 5.0, "d90_med": 5.0, "d90_vol": 120, "min_price": 5.2, "quantity": 10}
    result = analyze_row(row)
    assert abs(result["change_7d"]) < 15


def test_free_form_market_questions(client, market_data):
    # Serbest sorular genel özete düşmemeli, kendi cevabını vermeli
    r = _ask(client, "ne alabilirim?")
    assert any(k.startswith("m_picks") for k in r["facts"]), r["facts"]
    assert r["skin"] is None
    again = _ask(client, "ne alabilirim?", seen=r["facts"])
    assert again["reply"] != r["reply"]

    t = _ask(client, "günün revaşta olan skini")
    assert any(k.startswith("m_trend_top") for k in t["facts"]), t["facts"]
    assert "revaçta" in t["reply"] or "gözde" in t["reply"]

    c = _ask(client, "en ucuz tüfek hangisi")
    assert any(k.startswith("m_cheapest") for k in c["facts"]), c["facts"]
    assert "AK-47 | Redline (Field-Tested)" in c["reply"]

    inv = _ask(client, "uzun vadede en iyi yatırım hangisi")
    assert not any(k.startswith("m_cheap:") for k in inv["facts"])

    unknown = _ask(client, "kanka canım sıkıldı ya")
    assert unknown["facts"] and unknown["skin"] is None


def test_market_wide_question_on_item_page(client, market_data):
    r = client.post("/assistant/chat", json={"message": "ne alabilirim?", "item_id": 1, "mode": "rules"}).json()
    assert any(k.startswith("m_picks") for k in r["facts"]), r["facts"]
    own = client.post("/assistant/chat", json={"message": "trend nasıl", "item_id": 1, "mode": "rules"}).json()
    assert not any(k.startswith("m_") for k in own["facts"])


def test_no_false_skin_match_from_common_words():
    from server import skin_profile
    tokens = {"coolant", "executioner", "asiimov", "redline"}
    assert not skin_profile._word_known("olan", tokens)
    assert not skin_profile._word_known("oner", tokens)
    assert skin_profile._word_known("asii", tokens)


# --------------------------------------------------
# Günlük sorular + detaylı analiz
# --------------------------------------------------

def test_daily_and_deep_intent_detection():
    from server import ai_engine
    assert "daily" in ai_engine.detect("bugün piyasada ne oldu?")
    assert "daily" in ai_engine.detect("dün en çok düşenler")
    assert "daily" in ai_engine.detect("what happened today?")
    assert "daily" in ai_engine.detect("son 24 saatte ne değişti")
    t = ai_engine.detect("günün revaçta skini")
    assert "trending" in t and "daily" not in t
    assert "deep" in ai_engine.detect("detaylı analiz yap")
    assert "deep" in ai_engine.detect("give me a comprehensive analysis")


def test_daily_market_summary_filters_outliers():
    from server import assistant

    def r(name, ch, v24=8, v7=40, price=10.0):
        return {"market_hash_name": name, "price": price, "change_24h": ch, "volume_24h": v24,
                "volume_7d": v7, "change_7d": 1.0, "importance": 1.0}

    rows = [r("Up A", 12), r("Up B", 5), r("Down A", -9), r("Flat", 0.1),
            r("Spike thin", 70, v24=4), r("Wild", 60, v24=9), r("Cheap", 20, price=0.2)]
    d = assistant.daily_market(rows)
    names = [g["market_hash_name"] for g in d["gainers"]]
    assert names[:2] == ["Up A", "Up B"]
    assert "Spike thin" not in names and "Wild" not in names and "Cheap" not in names
    assert d["losers"][0]["market_hash_name"] == "Down A"
    assert d["up"] >= 2 and d["down"] >= 1
    assert d["sales_24h"] == sum(x["volume_24h"] for x in rows)


def test_daily_market_answer(client, market_data):
    r = _ask(client, "bugün piyasada ne oldu?", mode="rules")
    assert "m_daily_head" in r["facts"], r["facts"]
    assert "24" in r["reply"]
    en = _ask(client, "what happened in the market today?", mode="rules", lang="en")
    assert "m_daily_head" in en["facts"]
    assert "Last 24 hours" in en["reply"] or "Today's summary" in en["reply"]


def test_daily_words_are_not_skin_names(market_data):
    from server import skin_profile
    assert skin_profile.find_skin_in_text("dün en çok yükselenler hangileri") is None
    assert skin_profile.find_skin_in_text("bugün piyasa nasıl") is None


def test_item_daily_answer(client):
    item_id = _make_item(client, name="AI Daily Skin")
    r = _ask(client, "bugün ne yaptı?", item_id=item_id, mode="rules")
    assert "d_change" in r["facts"], r["facts"]
    assert "Günlük bazda" in r["reply"]
    assert not any(k.startswith("m_") for k in r["facts"])
    en = _ask(client, "what did it do today?", item_id=item_id, mode="rules", lang="en")
    assert "d_change" in en["facts"] and "Day over day" in en["reply"]


def test_deep_analysis(client, market_data):
    item_id = _make_item(client, name="AI Deep Skin")
    r = _ask(client, "detaylı analiz yap", item_id=item_id, mode="rules")
    assert len(r["facts"]) >= 6, r["facts"]
    assert "**Tahmin**" in r["reply"] and "**Risk ve likidite**" in r["reply"]
    assert "verdict" in r["facts"]
    m = _ask(client, "piyasayı detaylı analiz et", mode="rules")
    assert "**Bu hafta**" in m["reply"], m["reply"]


def test_weekly_cards_are_rich_and_cached(client, market_data):
    from server import market_all

    data = client.get("/market/weekly").json()
    assert 1 <= len(data["cards"]) <= market_all.WEEKLY_CARD_COUNT
    assert len({c["base_name"] for c in data["cards"]}) == len(data["cards"])   # aynı skin iki kez yok
    card = data["cards"][0]
    for key in ("spark", "range_30d", "change_24h", "change_30d", "volume_7d", "forecast_30d", "signal"):
        assert key in card
    pulse = data["pulse"]
    assert pulse["up"] >= 0 and pulse["down"] >= 0 and pulse["sales_7d"] >= 0
    # Bellek dizini değişmedikçe aynı hesap tekrar yapılmaz
    first = market_all._state["memo"][("weekly", (market_all.datetime.now(market_all.timezone.utc).date().isoformat(),))]
    client.get("/market/weekly")
    again = market_all._state["memo"][("weekly", (market_all.datetime.now(market_all.timezone.utc).date().isoformat(),))]
    assert first is again


def test_steam_images_are_sized():
    from server.market_all import sized_image

    raw = "https://community.akamai.steamstatic.com/economy/image/abc123"
    assert sized_image(raw) == raw + "/256fx192f"
    assert sized_image(raw + "/256fx192f") == raw + "/256fx192f"      # iki kez eklenmez
    assert sized_image(raw, "128fx96f").endswith("/128fx96f")
    assert sized_image("https://example.com/x.png") == "https://example.com/x.png"
    assert sized_image(None) is None
