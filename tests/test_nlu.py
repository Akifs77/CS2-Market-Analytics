"""Soru anlama (yazım hatası, bitişik ek, argo, devam soruları) ve AI hız önbelleği testleri."""

import time

import pytest

from tests.test_assistant import market_data, no_claude  # noqa: F401  (fixture'lar)


def _chat(client, message, **extra):
    body = {"message": message, "mode": "rules", **extra}
    r = client.post("/assistant/chat", json=body)
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------
# Metin hazırlama
# --------------------------------------------------

def test_glued_question_particle_and_keyword_typos():
    from server import ai_engine, nlu
    assert nlu.prep("bu skin iyimi") == "bu skin iyi mi"
    assert nlu.prep("alınırmı") == "alinir mi"
    assert nlu.prep("durumu nasıl") == "durumu nasil"      # iyelik eki ayrılmaz
    assert nlu.prep("peki bunun") == "peki bunun"          # yaygın kelime düzeltilmez
    assert "signal" in ai_engine.detect("bu skin iyimi")
    assert "forecast" in ai_engine.detect("düşermi bu")
    assert "price" in ai_engine.detect("fiat ne")
    assert "forecast" in ai_engine.detect("tahmn ne")


def test_slang_and_new_intents():
    from server import ai_engine
    d = ai_engine.detect
    assert "forecast" in d("patlar mı bu")
    assert "forecast" in d("sence çakılır mı")
    assert "price" in d("kaç papel")
    assert "price" in d("kelebek fade kaç")
    assert "signal" in d("kazık mı bu fiyat")
    assert {"signal", "timing"} <= d("şimdi almak mı beklemek mi")
    assert "reliability" in d("fiyat tahminin ne kadar doğru")
    assert "cases" in d("kasaları açmak mantıklı mı")
    assert "cases" in d("hangi kasayı açayım")
    assert "cases" not in d("bu hangi kasadan çıkıyor")
    assert "greet" in d("mrb")
    assert "thanks" in d("tşk")


def test_budget_parsing_with_thousands_and_tl(monkeypatch):
    from server import ai_engine
    assert ai_engine.parse_budget("1 bin dolara ne alınır") == 1000
    assert ai_engine.parse_budget("$2k bütçe") == 2000
    assert ai_engine.parse_budget("1.500 dolar") == 1500
    monkeypatch.setattr(ai_engine, "fx_rate_fn", lambda: 40.0)
    assert ai_engine.parse_budget("5 bin tl bütçem var") == 125.0
    assert ai_engine.parse_tl_budget("500 tl'ye aldım") is None   # kâr sorusu, bütçe değil


def test_skin_words_removed_before_intent_detection():
    from server import nlu
    ctx_words = {"ak47", "redline", "field", "tested", "case", "hardened", "hot", "rod"}
    assert "case" not in nlu.strip_words("Case Hardened ne olur", ctx_words)
    assert "field" not in nlu.strip_words("AK-47 | Redline (Field-Tested) hakkında", ctx_words)


# --------------------------------------------------
# Skin bulma: yazım hatası, ek, Türkçe ad, bitişik yazım
# --------------------------------------------------

def test_fuzzy_skin_names(market_data):
    from server import skin_profile
    find = skin_profile.find_skin_in_text
    assert find("awp asimov")["base_name"] == "AWP | Asiimov"
    assert find("asimov ne olur")["base_name"] == "AWP | Asiimov"
    assert find("asiimovun fiyatı")["base_name"] == "AWP | Asiimov"
    assert find("ak redlin")["base_name"] == "AK-47 | Redline"
    assert find("redlineın tahmini")["base_name"] == "AK-47 | Redline"
    assert find("kırmızı çizgi ak")["base_name"] == "AK-47 | Redline"
    assert find("m4 hiperbeast")["base_name"] == "M4A1-S | Hyper Beast"
    assert find("m4a1 hb")["base_name"] == "M4A1-S | Hyper Beast"


def test_no_false_skin_from_everyday_words(market_data):
    from server import skin_profile
    for q in ["kaç tane skin var sitede", "param az ne alabilirim", "düşük hacimli skinlerden uzak dur",
              "piyasa nasıl gidiyor kanka", "bana bir yatırım önerisi ver", "how accurate are your forecasts"]:
        r = skin_profile.find_skin_in_text(q)
        assert r is None or r.get("weapon_only"), (q, r)


# --------------------------------------------------
# Uçtan uca
# --------------------------------------------------

def test_typo_skin_on_market_page(client, market_data):
    r = _chat(client, "awp asimov yükselirmi")
    assert r["skin"] == "AWP | Asiimov (Field-Tested)"
    assert r["ctx_key"] == "AWP | Asiimov (Field-Tested)"


def test_glued_compare(client, market_data):
    r = _chat(client, "ak redlinemı awp asimovmu")
    assert r["facts"] == ["compare"]


def test_market_follow_up_uses_focus(client, market_data):
    first = _chat(client, "awp asiimov")
    focus = first["skin"]
    # "sat mı tut mu" tek başına: son konuşulan skine dair
    r = _chat(client, "sat mı tut mu", focus=focus)
    assert r["skin"] == focus
    # piyasa kelimesi varsa piyasaya döner
    r2 = _chat(client, "piyasa geneli nasıl", focus=focus)
    assert r2["skin"] is None
    # "st'si kaç" -> aynı skinin StatTrak sürümü
    r3 = _chat(client, "peki st si kaç", focus=focus)
    assert r3["skin"] == "StatTrak™ AWP | Asiimov (Field-Tested)"


def test_seen_is_kept_per_skin(client, market_data):
    a = _chat(client, "awp asiimov ne olur")
    seen_map = {a["ctx_key"]: a["facts"] * 3}
    # başka bir skin: Asiimov'da söylenenler bunu "tekrar" yapmamalı
    b = _chat(client, "ak redline ne olur", seen_map=seen_map)
    assert "konuşmuştuk" not in b["reply"] and "az önce paylaştım" not in b["reply"]
    assert b["ctx_key"] == "AK-47 | Redline (Field-Tested)"


def test_why_did_it_move_answer(client, market_data):
    r = _chat(client, "awp asiimov neden düştü")
    assert "why_move" in r["facts"], r["facts"]


def test_case_question_goes_to_cases(client, market_data):
    r = _chat(client, "kasa açmak mantıklı mı")
    assert any(k.startswith("cases") for k in r["facts"]), r["facts"]


def test_tl_price_line(client, market_data, monkeypatch):
    from server import assistant
    monkeypatch.setattr(assistant, "_usdtry_cached", lambda: 40.0)
    r = _chat(client, "awp asiimov kaç tl")
    assert "₺" in r["reply"]


# --------------------------------------------------
# Hız: bağlam ve arama önbelleği
# --------------------------------------------------

def test_skin_context_and_search_are_cached(client, market_data):
    from server import assistant, market_all
    assistant.clear_context_cache()
    calls = []
    original = assistant._skin_context
    assistant._skin_context = lambda *a, **k: calls.append(a) or original(*a, **k)
    try:
        assistant.skin_context("AWP | Asiimov (Field-Tested)")
        first = assistant.skin_context("AWP | Asiimov (Field-Tested)")
        assert len(calls) == 1
        first["display_name"] = "değişti"   # kopya döner, önbellek bozulmaz
        assert assistant.skin_context("AWP | Asiimov (Field-Tested)")["display_name"] != "değişti"
    finally:
        assistant._skin_context = original
    r1 = market_all.search("asiimov")
    r1["results"].clear()
    assert market_all.search("asiimov")["results"]


def test_repeat_questions_are_fast(client, market_data):
    _chat(client, "awp asiimov ne olur")
    started = time.monotonic()
    for q in ("peki riski", "sat mı tut mu", "neden düştü"):
        _chat(client, q, focus="AWP | Asiimov (Field-Tested)")
    assert time.monotonic() - started < 3.0
