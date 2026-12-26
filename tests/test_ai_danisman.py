"""Karar soruları ("kaça düşerse alayım", "hangisini alayım"), renkli listeler ve kalıpsız cevap (server/ai_danisman.py)."""

import re

import pytest

from server import ai_cevap, ai_danisman, ai_renk, market_all
from test_ai_anlama import ASI, RED, Chat, _first
from test_assistant import market_data  # noqa: F401  (ortak örnek veri)


@pytest.mark.parametrize("question, fact", [
    ("hangi sitede satmalıyım", "spread"), ("skinimi nerede satayım", "spread"), ("where should i sell my skins", "spread"),
    ("skinport güvenilir mi", "safety:market"), ("csfloat güvenli mi", "safety:market"),
    ("steamden para nasıl çekilir", "concept:steam_balance"),
    ("nereden başlamalıyım", "begin"), ("hiç skinim yok ne yapayım", "begin"),
    ("skinlerden para kazanılır mı", "earn"), ("can you make money with skins", "earn"),
    ("hangi skin asla değer kaybetmez", "no_guarantee"),
    ("uzun vadede hangi skin değerlenir", "longterm"),
    ("hangi aşınmayı almalıyım", "wearchoice"), ("fn mi ft mi almalıyım", "wearchoice"),
    ("stattrak almaya değer mi", "stworth"),
    ("skin fiyatları neden değişiyor", "whatmoves"), ("what makes skin prices change", "whatmoves"),
    ("cs2 ye yeni kasa gelecek mi", "newcase"), ("son güncelleme ne getirdi", "patch"),
    ("eldivenime uyan bıçak öner", "askcolour"),
])
def test_general_decision_questions_get_their_own_answer(client, market_data, question, fact):  # noqa: F811
    r = Chat(client).ask(question)
    assert fact in r["facts"], r["reply"]
    assert "anlayamadım" not in r["reply"]


@pytest.mark.parametrize("question, fact", [
    ("kaça düşerse alayım", "buy_level"), ("hedef fiyat ne olmalı", "buy_level"),
    ("ne zaman satmalıyım", "sell_level"), ("kaça satayım", "sell_level"),
    ("satayım mı tutayım mı", "hold_or_sell"), ("zararına satayım mı", "hold_or_sell"),
    ("al sat yapsam kazanır mıyım", "flip"), ("neden düştü", "why_move"),
    ("detaylı analiz yap", "report"), ("tahmin ne kadar güvenilir", "fc_rel"),
])
def test_decision_questions_about_the_current_skin(client, market_data, question, fact):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ne kadar")
    r = c.ask(question)
    assert fact in r["facts"], r["reply"]
    assert r["skin"] == RED and "Redline" in r["reply"]


def test_buy_level_is_below_the_medians_and_offers_an_alert(client, market_data):  # noqa: F811
    row = market_all._state["by_name"][RED]
    r = Chat(client).ask("ak redline ft kaça düşerse alayım")
    level = float(re.search(r"\*\*\$([\d.,]+)\*\*", r["reply"]).group(1).replace(".", "").replace(",", "."))
    assert level < min(x for x in (row["avg_30d"], row["avg_90d"]) if x)
    if row["price"] > level:
        asked = Chat(client)
        asked.ask("ak redline ft ne kadar")
        assert asked.ask(r["suggestions"][0])["action"], r["suggestions"][0]


def test_flip_uses_the_fee_as_break_even(client, market_data):  # noqa: F811
    row = market_all._state["by_name"][RED]
    r = Chat(client).ask("ak redline ft al sat yapsam kazanır mıyım")
    assert "%8,7" in r["reply"]
    assert f"{row['price'] / 0.92:.2f}".replace(".", ",") in r["reply"]


def test_why_question_does_not_accept_a_false_premise(client, market_data):  # noqa: F811
    Chat(client).ask("ak redline ft ne kadar")      # piyasa verisi yüklensin
    row = market_all._state["by_name"][RED]
    old = row["change_7d"], row["change_30d"]
    row["change_7d"], row["change_30d"] = 6.0, 12.0
    try:
        assert "düşmedi" in _first(Chat(client).ask("ak redline ft neden düştü")["reply"])
        assert "düşmedi" not in Chat(client).ask("ak redline ft neden yükseldi")["reply"]
    finally:
        row["change_7d"], row["change_30d"] = old


def test_which_should_i_buy_is_not_answered_with_the_cheaper_one(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline mı awp asiimov mu")
    r = c.ask("hangisini alayım")
    assert "daha ucuz:" not in _first(r["reply"])
    assert re.search(r"(önde|başa baş)", r["reply"]), r["reply"]


def test_thin_sales_do_not_win_on_forecast():
    def v(n, change, vol):
        return ai_cevap.View("x", "x", {"volume_30d": n, "forecast": {"d30": {"change": change}}, "volatility": vol, "price": 10, "avg_90d": 10}, "x", None, "normal")
    best, wins = ai_danisman.pick_better([v(3, 40, 1), v(300, 1, 15)])
    assert best == 1 and wins[0] == []


def test_total_adds_the_prices(client, market_data):  # noqa: F811
    by = market_all._state["by_name"]
    r = Chat(client).ask("ak redline ft ile awp asiimov ft toplam kaç para")
    assert f"{by[RED]['price'] + by[ASI]['price']:,.2f}".translate(str.maketrans(",.", ".,")) in _first(r["reply"])


def test_colour_is_a_filter_and_not_ignored(client, market_data):  # noqa: F811
    r = Chat(client).ask("kırmızı ak öner")
    assert "kırmızı" in _first(r["reply"])
    names = re.findall(r"\*\*?((?:★ )?[\w\- ]+ \| [^(*]+) \(", r["reply"]) + re.findall(r"- ((?:★ )?[\w\- ]+ \| [^(]+) \(", r["reply"])
    assert names and all(ai_renk.matches(n, "red") for n in names), r["reply"]


def test_new_question_after_a_list_does_not_keep_the_old_wear(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("fn ak öner")
    assert "FN" not in _first(c.ask("kırmızı ak skini var mı")["reply"])


def test_small_budget_words_mean_cheap_skins(client, market_data):  # noqa: F811
    r = Chat(client).ask("öğrenciyim az param var ne alayım")
    prices = [float(x.replace(".", "").replace(",", ".")) for x in re.findall(r"\*\*\$([\d.,]+)\*\*", r["reply"])]
    assert "$10" in r["reply"] and all(p <= 10 for p in prices)


def test_market_question_is_answered(client, market_data):  # noqa: F811
    for q in ("piyasa nasıl", "bugün piyasada ne oldu?", "how is the market"):
        r = Chat(client).ask(q)
        assert "m_daily_head" in r["facts"] and "anlayamadım" not in r["reply"], q


def test_fee_question_after_a_compare_is_the_general_rule(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline mı awp asiimov mu")
    assert "%13" in _first(c.ask("steam komisyonu ne kadar")["reply"])


FILLER = re.compile(r"(⚠|Merak edersen sor|Sıradaki soru için|konusuna da bakabilirim|Genel tablo:|Dürüst cevap:|Kapsamlı tablo:|Her açıdan bakalım|İşte detaylı|Rakamlar şunu|Günün nabzı|Next question idea|Feel free to ask|Honest answer|The big picture)")


@pytest.mark.parametrize("question", ["neden düştü", "rsi kaç", "olaylar neler", "detaylı analiz", "ne zaman almalı", "bu skin nasıl", "tahmin ne kadar güvenilir"])
def test_no_filler_openers_or_closers(client, market_data, question):  # noqa: F811
    for skin in ({"item_id": market_data["Redline"]} if isinstance(market_data, dict) and "Redline" in market_data else {}, {}):
        c = Chat(client, **skin)
        c.ask("ak redline ne kadar")
        for _ in range(3):
            assert not FILLER.search(c.ask(question)["reply"])


def test_disclaimer_like_line_is_said_once_per_chat(client, market_data):  # noqa: F811
    c = Chat(client)
    a, b = c.ask("en çok yükselen 5 skin")["reply"], c.ask("en çok düşen 5 skin")["reply"]
    assert (a + b).count("garanti etmez") <= 1


def test_every_colour_name_exists_and_is_asked_in_both_languages():
    assert set(ai_renk.COLOURS) == set(ai_renk.FINISHES)
    assert ai_renk.asked("mavi eldiven") == "blue" and ai_renk.asked("a red ak") == "red" and ai_renk.asked("ak redline") is None
    assert ai_renk.asked("morali bozuk") is None


@pytest.mark.parametrize("text, days", [("gecen ay kacti", 30), ("3 ay once ne kadardi", 90), ("a year ago", 365), ("dun kacti", 1), ("ne kadar", None)])
def test_ago_days(text, days):
    assert ai_danisman.ago_days(text) == days


# --------------------------------------------------
# KASA, OLAY VE HAFTA GÜNÜ CEVAPLARI
# --------------------------------------------------

ISO_RE = re.compile(r"\b20\d\d-\d\d-\d\d\b")


@pytest.mark.parametrize("kind", ["sale", "major", "case", "update"])
@pytest.mark.parametrize("lang", ["tr", "en"])
def test_event_answers_are_short_and_dates_are_readable(client, kind, lang):
    text = ai_cevap.ai_plus.event_answer(kind, lang)["text"]
    assert not ISO_RE.search(text) and "→" not in text
    assert len(text) < 750, len(text)


def _case_row(**extra):
    return {"market_hash_name": "Kilowatt Case", "kind": "case", "price": 0.4, "change_7d": 3.0, "change_30d": -5.0, "volume_7d": 200, "volume_30d": 900,
            "liquidity": "high", "ev": 0.9, "ev_ratio": 0.31, "profit_chance": 4.0, "age_years": 2.5, "avg_90d": 0.5,
            "forecast": {"confidence": "low", "d30": {"change": 1.0, "price": 0.41}}, "signal": {"key": "neutral"}, **extra}


def test_case_answer_is_short_and_says_what_opening_returns():
    text = ai_cevap.ai_plus.container_answer(_case_row(), "tr")["text"]
    assert text.startswith("**Kilowatt Case**") and "$0.40" in _first(text)
    assert "%31" in text and len(text) < 600 and "→" not in text


def test_reliability_and_report_describe_the_same_forecast(client, market_data):  # noqa: F811
    c = Chat(client)
    row = c.ask("ak redline ft tahmini ne") and market_all._state["by_name"][RED]
    fc = row["forecast"]["d30"]
    want = ai_cevap.usd(round(fc["low"], 2)).replace(".", ",")
    assert want in c.ask("tahmin ne kadar güvenilir")["reply"].replace(".", ",")
    assert want in c.ask("detaylı analiz yap")["reply"].replace(".", ",")


def test_rsi_question_is_about_rsi(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ft ne kadar")
    r = c.ask("rsi kaç")
    assert "RSI" in _first(r["reply"]) and r["facts"] == ["rsi"]
    assert c.ask("rsi nedir")["facts"] == ["concept:rsi"]


def test_same_pair_table_is_not_repeated(client, market_data):  # noqa: F811
    c = Chat(client)
    assert "vs" in c.ask("ak redline mı awp asiimov mu")["reply"]
    assert " vs " not in c.ask("hangisi daha riskli")["reply"]


# --------------------------------------------------
# İKİNCİ TUR: DENEMEDE BULUNAN HATALAR
# --------------------------------------------------

def _plan(text, state=None, names=()):
    return ai_cevap.make(text, state, None, names, 40.0)


def test_english_colour_is_not_read_as_a_skin_name(client, market_data):  # noqa: F811
    Chat(client).ask("ak redline")
    from server import ai_anla
    fake = ai_anla.Subject(base="★ Butterfly Knife | Blue Steel", score=8)
    assert ai_renk.only_colour(fake.base, "blue knives under # 200")
    assert not ai_renk.only_colour(fake.base, "butterfly blue steel") and not ai_renk.only_colour("AK-47 | Redline", "red ak redline")


def test_new_case_effect_question_is_not_about_data_age(client, market_data):  # noqa: F811
    assert Chat(client).ask("yeni kasa eski skinleri etkiler mi")["facts"] == ["event_case"]


def test_new_list_question_does_not_inherit_budget_or_sort(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("100 dolara awp")
    old = _plan("100 dolara awp")
    assert _plan("en iyi m4 hangisi", old).money is None
    assert _plan("ucuz awp var mı", old).sort == "cheap"
    assert _plan("sadece m4 olsun", old).money.high == 100


def test_follow_up_after_a_compare_with_a_verdict_keeps_both(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline mı awp asiimov mu hangisi daha mantıklı")
    assert c.ask("toplamı ne kadar")["facts"] == ["total"]
    assert _first(c.ask("ikincisinin tahmini ne")["reply"]).startswith("**AWP | Asiimov")


def test_case_follow_up_stays_on_the_case(client, monkeypatch):
    monkeypatch.setattr("server.cases.case_names", lambda: ["Kilowatt Case"])
    history = [{"role": "user", "content": "kilowatt kasası ne kadar"}, {"role": "assistant", "content": "**Kilowatt Case** Skinport'ta **$0,15**."}]
    assert ai_cevap.case_topic("açmaya değer mi", history) == "Kilowatt Case"
    assert ai_cevap.case_topic("ak redline ne kadar", history) is None or not _plan("açmaya değer mi").subjects
    assert ai_cevap.case_topic("açmaya değer mi", []) is None


@pytest.mark.parametrize("question, sort", [("arkadaşıma hediye skin", "budget"), ("en karlı skin", "forecast")])
def test_loose_list_questions(client, market_data, question, sort):  # noqa: F811
    Chat(client).ask("ak redline")
    p = _plan(question)
    assert (p.kind, p.sort) == ("list", sort)


def test_gun_or_knife_with_one_budget_lists_both(client, market_data):  # noqa: F811
    Chat(client).ask("ak redline")
    p = _plan("100 dolara awp mi bıçak mı")
    assert p.kind == "either" and p.weapons and p.category == "Knives"


def test_zero_change_has_no_minus_sign():
    assert "-" not in ai_cevap.pc(-0.04, "tr") and "-" not in ai_cevap.pc(-0.04, "en")


@pytest.mark.parametrize("question, fact", [
    ("20 dolara alınır mı", "ask_price"), ("30 dolara satılır mı", "ask_price"), ("mw mi ft mi almalıyım", "wear_table"),
    ("statrak farkı ne kadar", "st_none"), ("fiyatı neden skinportta farklı", "spread"), ("kaç kişi satıyor", "sp_listing_gap"),
    ("bunu alıp 1 yıl beklesem", "sp_fc"),
])
def test_more_questions_about_the_current_skin(client, market_data, question, fact):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ne kadar")
    r = c.ask(question)
    assert fact in r["facts"], r["reply"]


def test_ask_price_compares_the_offer_with_real_sales(client, market_data):  # noqa: F811
    c = Chat(client)
    assert "ucuz" in _first(c.ask("ak redline ft 10 dolara alınır mı")["reply"])
    assert "pahalı" in _first(c.ask("ak redline ft 60 dolara alınır mı")["reply"])
    assert "zor" in _first(c.ask("ak redline ft 60 dolara satılır mı")["reply"])


@pytest.mark.parametrize("question, fact", [
    ("sticker takılı satsam değeri artar mı", "concept:applied"), ("pattern önemli mi", "concept:pattern"), ("fade ne demek", "concept:fade"),
    ("cs2 skinleri yasaklanır mı", "concept:ban"), ("valve kasaları kaldırırsa ne olur", "concept:nocases"),
    ("sticker yatırımı mantıklı mı", "concept:sticker_hold"), ("bıçaklar neden bu kadar pahalı", "why_category"),
    ("yarın alsam mı bugün mü", "direction"),
])
def test_general_knowledge_questions(client, market_data, question, fact):  # noqa: F811
    assert fact in Chat(client).ask(question)["facts"]


def test_which_skins_will_fall_lists_the_lowest_forecasts(client, market_data):  # noqa: F811
    Chat(client).ask("ak redline")
    p = _plan("hangi skinler düşecek")
    assert (p.kind, p.sort) == ("list", "fcdown")


def test_two_named_wears_are_compared_directly(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ne kadar")
    lead = _first(c.ask("mw mi ft mi almalıyım")["reply"])
    assert "FT" in lead and "MW" in lead and "BS" not in lead


def test_fade_is_explained_even_with_a_skin_in_focus(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ne kadar")
    assert "concept:fade" in c.ask("fade ne demek")["facts"]


def test_account_ban_worry_gets_its_own_answer(client, market_data):  # noqa: F811
    r = Chat(client).ask("skin alırsam ban yer miyim")
    assert "concept:account_ban" in r["facts"] and _first(r["reply"]).startswith("**Hayır")


def test_gift_without_a_budget_assumes_a_modest_one(client, market_data):  # noqa: F811
    p = _plan("arkadaşıma hediye skin")
    assert (p.kind, p.sort, p.money.high) == ("list", "budget", 25.0)


def test_priced_skin_request_is_a_list(client, market_data):  # noqa: F811
    p = _plan("50 dolara satılacak skin")
    assert p.kind == "list" and p.money.high == 50


def test_timing_answer_has_one_disclaimer(client, market_data):  # noqa: F811
    c = Chat(client, lang="en")
    c.ask("ak redline")
    text = c.ask("should i buy now or tomorrow")["reply"]
    assert text.count("I can't") == 1


@pytest.mark.parametrize("question", ["skin satmak için en iyi zaman", "ne zaman skin alınır", "ne zaman satmalıyım", "skinler ne zaman ucuzlar", "when is the best time to sell skins"])
def test_when_to_trade_in_general(client, market_data, question):  # noqa: F811
    assert "when_trade" in Chat(client).ask(question)["facts"]


def test_when_to_sell_the_current_skin_stays_on_that_skin(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ne kadar")
    assert "Redline" in c.ask("ne zaman satmalıyım")["reply"]


def test_the_skin_is_remembered_in_a_long_chat(client, market_data):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ft ne kadar")
    for q in ("riski ne", "tahmini ne", "günde kaç tane satılıyor", "en düşük fiyatı neydi", "20 dolara alınır mı", "likit mi", "komisyonu ne kadar"):
        c.ask(q)
    assert "ask_price" in c.ask("30 dolara satılır mı")["facts"]


@pytest.mark.parametrize("question", ["hangi sitede satmalıyım", "nerede satmalıyım", "which site should i sell on"])
def test_where_to_sell_after_a_skin(client, market_data, question):  # noqa: F811
    c = Chat(client)
    c.ask("ak redline ne kadar")
    r = c.ask(question)
    assert {"spread", "wheresell"} & set(r["facts"]), r["reply"]


def test_where_to_sell_without_a_steam_price_still_answers(client, market_data):  # noqa: F811
    text = Chat(client).ask("awp asiimov bs nerede satmalıyım")["reply"]
    assert "Nakit" in text and "Steam" in text and text.count("$") >= 2
