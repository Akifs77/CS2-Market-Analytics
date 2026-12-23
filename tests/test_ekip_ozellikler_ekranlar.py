"""Özellik ekranlarının (skin tablosu, pencere, notlar, trade-up) kaynak denetimleri.

Tarayıcı gerektirmeyen, geri gelmesi kolay hataları yakalar; saf JS yardımcıları node varsa çalıştırılır.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def cut(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i) + len(end)]


def run_js(code):
    node = shutil.which("node")
    if not node:
        pytest.skip("node yok")
    out = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize("name", ["market-all.js", "cases.js", "pros.js"])
def test_raw_server_error_is_not_shown(name):
    js = read(name)
    assert not re.search(r"T\((?:st|status)\.last_error\)", js)
    assert "(${error.message})" not in js
    assert "pip install" not in js


def test_error_text_uses_server_languages_then_own_text():
    js = read("market-all.js")
    code = "const IS_EN=%s;const L=(tr,en)=>IS_EN?en:tr;" + cut(js, "function staleHint(status) {", "\n    }")
    probe = ('console.log(JSON.stringify([staleHint({last_error:"pip install x",last_error_text:{tr:"T",en:"E"}}),'
             'staleHint({last_error:"pip install x",count:0}),staleHint({last_error:null})]))')
    tr, en = run_js(code % "false" + probe), run_js(code % "true" + probe)
    assert tr[0] == "T" and en[0] == "E" and tr[2] == en[2] == ""
    assert tr[1] != en[1] and "pip" not in tr[1] + en[1]


def test_note_cut_keeps_whole_characters():
    code = cut(read("pratik.js"), "function cutText(text, max) {", "\n    }")
    got = run_js(code + 'const f="\\u{1F468}\\u200D\\u{1F469}\\u200D\\u{1F467}";'
                 'console.log(JSON.stringify([cutText("a".repeat(299)+f+"son",300)==="a".repeat(299)+f,cutText("kısa",300),cutText(null,5)]))')
    assert got == [True, "kısa", ""]


def test_highlight_does_not_break_html():
    js = read("market-all.js")
    code = cut(js, "function esc(", "\n    }") + cut(js, "function highlight(", "\n    }")
    got = run_js(code + 'console.log(JSON.stringify(highlight("Mark & Amp <b>", "mark amp")))')
    assert got == "<mark>Mark</mark> &amp; <mark>Amp</mark> &lt;b&gt;"


def test_skin_page_slug_matches_server():
    from server.seo import slugify
    js = cut(read("market-all.js"), "function skinPage(baseName) {", "\n    }")
    names = ["AK-47 | Redline", "★ Butterfly Knife | Gamma Doppler", "M4A1-S | Hyper Beast", "Desert Eagle | Kumicho Dragon", "MP9 | Rosé"]
    got = run_js('const API="",IS_EN=false;' + js + f"console.log(JSON.stringify({json.dumps(names)}.map(skinPage)))")
    assert got == ["/skin/" + slugify(n) for n in names]


def test_tradeup_does_not_turn_missing_values_into_zero():
    js = read("tradeup.js")
    code = "const document={documentElement:{lang:'tr'}};" + cut(js, "const finite = (v) =>", ";\n")
    assert run_js(code + 'console.log(JSON.stringify([finite(null),finite(undefined),finite(""),finite("<img>"),finite(0),finite("1.5")]))') == [None, None, None, None, 0, 1.5]
    assert "expected_profit_estimate" in js and "profit_probability_min" in js


def test_phone_table_and_filter_rules_exist():
    css = read("market-all.css")
    phone = css[css.index("/* ---------- Telefon ---------- */"):]
    assert "min-width: 0 !important" in phone and ".ma-filter-toggle" in phone and "safe-area-inset" in phone


def test_dialogs_use_shared_helper():
    assert "window.SPDialog" in read("kolaylik.js")
    for name in ("market-all.js", "cases.js", "pros.js", "vitrin.js", "rahat.js"):
        assert re.search(r"SPDialog\??\.open\(", read(name)), name


def test_type_in_search_text_drops_default_variant():
    js = read("market-all.js")
    code = ('const FILTER_DEFAULTS={variant:"normal"};const table={state:{}};'
            + cut(js, "function typeFromSearch() {", "\n    }")
            + 'const f=(q,variant="normal",c=false)=>{table.state={q,variant};table.variantChosen=c;return typeFromSearch()};'
            'console.log(JSON.stringify([f("st awp asiimov ft"),f("AWP StatTrak"),f("stattrak™ ak"),f("awp asiimov"),f("stiletto"),'
            'f("st awp","normal",true),f("st awp","souvenir")]))')
    assert run_js(code) == [True, True, True, False, False, False, False]


def test_unknown_count_is_not_zero():
    code = 'const LOCALE="tr-TR";' + cut(read("market-all.js"), "function num(value) {", "\n    }")
    assert run_js(code + "console.log(JSON.stringify([num(null),num(undefined),num(0),num(5)]))") == ["—", "—", "0", "5"]
    assert "m.listings == null" in read("market-all.js") and "m.listings == null" in read("cases.js")


def test_windows_keep_history_in_one_place():
    """Pencereler adresi kendileri yazmaz; kaydı SPDialog ekler ve geri alır (çift kayıt olmasın)."""
    assert 'write("pushState"' in read("kolaylik.js") and '"popstate"' in read("kolaylik.js")
    for name, key in (("market-all.js", "skin"), ("cases.js", "case"), ("pros.js", "pro")):
        js = read(name)
        assert "pushState" not in js, name
        assert f'hash: "#{key}=" + encodeURIComponent(' in js, name
        assert 'addEventListener("hashchange", openFromHash)' in js, name
