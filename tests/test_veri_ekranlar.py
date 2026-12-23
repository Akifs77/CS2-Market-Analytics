"""Aynı fiyat her ekranda aynı görünsün: biçim, etiket, yaş ve hesaplayıcı denetimleri."""
import re

import pytest

from server import assistant, seo
from test_ekip_ozellikler_ekranlar import cut, read, run_js
from test_ekip_seo_pages import _variant, market  # noqa: F401 - fixture


def _script_helpers():
    js = read("script.js")
    return "\n".join([cut(js, "function parseSteamPrice(value) {", "\n}"), cut(js, "function getItemPrice(item) {", "\n}"),
                      cut(js, "function getPriceStatus(item) {", "\n}"), cut(js, "function itemPriceAge(item) {", "\n}"),
                      cut(js, "function priceSourceSummary(items, en) {", "\n}")])


def test_estimated_price_is_not_called_live_steam():
    items = ('[{steam_price:"$28.61",price_status:"skinport"},{steam_price:"$1,130.01",price_status:"skinport"},'
             '{steam_price:"$5.00",price_status:"fresh"},{price:69.5,price_status:"database"},{price_status:"database"}]')
    got = run_js(_script_helpers() + f"const a={items};console.log(JSON.stringify([priceSourceSummary(a,false),"
                 "priceSourceSummary(a,true),priceSourceSummary([],true)]))")
    assert got == ["1 canlı Steam · 2 tahmini (Skinport) · 1 eski fiyat", "1 live Steam · 2 estimated (Skinport) · 1 outdated", ""]


def test_old_database_price_shows_its_age():
    got = run_js(_script_helpers() + "console.log(JSON.stringify([itemPriceAge({price_age_minutes:null,data_age_minutes:17583.5}),"
                 "itemPriceAge({price_age_minutes:0,data_age_minutes:9}),itemPriceAge({})]))")
    assert got == [17583.5, 0, None]


def test_item_page_and_market_page_write_price_the_same():
    values = "[3695.51,24.4,0.03,-5,1465.27]"
    codes = [cut(read("item.js"), "function toNumber(value) {", "\n}") + cut(read("item.js"), "function formatPrice(value) {", "\n}"),
             cut(read("script.js"), "function formatPrice(value) {", "\n}")]
    item, table = (run_js(c + f"console.log(JSON.stringify({values}.map(formatPrice)))") for c in codes)
    assert item == table == ["$3,695.51", "$24.40", "$0.03", "-$5.00", "$1,465.27"]


@pytest.mark.parametrize("name", ["market-all.js", "cases.js", "pros.js", "pros-inv.js"])
def test_percent_sign_follows_rounded_value(name):
    js = read(name)
    helper = "function ok(v) { return v !== null && v !== undefined && Number.isFinite(Number(v)); }"
    code = helper + cut(js, "function pct(value, digits = 1) {", "\n    }")
    got = run_js(code + "console.log(JSON.stringify([-0.04,0.04,-0.05001,5.64,-15.7,0,null].map(v=>pct(v))))")
    assert got == ["0.0%", "0.0%", "-0.1%", "+5.6%", "-15.7%", "0.0%", "—"]


def test_seo_page_marks_asking_price_and_uses_local_thousands(client, market):  # noqa: F811
    base = market["bases"]["AK-47 | Test 1"]
    base["variants"] = [
        _variant("AK-47 | Test 1", "Field-Tested", 10.0, vol=1234, price_basis="sales_24h"),
        _variant("AK-47 | Test 1", "Factory New", 40.0, vol=0, price_basis="listing")]
    tr, en = client.get("/skin/ak-47-test-1").text, client.get("/en/skin/ak-47-test-1").text
    assert '<td>$40.00 <small class="muted">ilan</small></td>' in tr
    assert '<td>$40.00 <small class="muted">asking</small></td>' in en
    assert "<td>$10.00</td>" in tr and "<td>$10.00</td>" in en
    assert seo.T["tr"]["ask_note"] in tr and seo.T["en"]["ask_note"] in en
    assert "<td>1.234</td>" in tr and "1.234 satış" in tr
    assert "<td>1,234</td>" in en and "1,234 sales" in en


def test_seo_page_without_asking_price_or_range(client, market):  # noqa: F811
    market["bases"]["AK-47 | Test 2"]["variants"] = [
        _variant("AK-47 | Test 2", wear, 0.03, price_basis="sales_7d") for wear in ("Field-Tested", "Well-Worn")]
    page = client.get("/skin/ak-47-test-2").text
    assert seo.T["tr"]["ask_note"] not in page
    assert "$0.03 ile $0.03" not in page


@pytest.mark.parametrize("price,tr,en", [(0.03, "**1,54 ₺**", "**1.54 TRY**"), (0.005, "**0,26 ₺**", "**0.26 TRY**"),
                                         (24.4, "**1.256 ₺**", "**1,256 TRY**")])
def test_assistant_lira_line(monkeypatch, price, tr, en):
    monkeypatch.setattr(assistant, "_usdtry_cached", lambda: 51.462)
    line = assistant._tl_line({"last_price": price}, "kaç tl", {"price"}, "tr")
    assert tr in line and "51,46 ₺" in line
    line = assistant._tl_line({"last_price": price}, "how many tl", {"price"}, "en")
    assert en in line and "51.46 TRY" in line


def test_steam_fee_calculator():
    js = read("rahat.js")
    code = "".join(cut(js, f"function {n}(", "\n    }") for n in ("steamFeesFor", "steamReceive", "steamListFor"))
    # Elle: 115 = 100 + 5 + 10; 2861 = 2489 + 124 + 248
    got = run_js(code + "console.log(JSON.stringify([steamReceive(115),steamReceive(3),steamReceive(2),steamReceive(2861),steamListFor(100)]))")
    assert got == [100, 1, 0, 2489, 115]


def test_no_hand_written_skin_price_in_pages():
    for name in ("index.html", "item.html"):
        assert not re.findall(r"[$₺]\s?\d+[.,]\d{2}", read(name)), name


def test_seo_percent_sign():
    assert [seo.pct(v) for v in (-0.04, 0.0, 0.04, 5.64, -15.7, None)] == ["0.0%", "0.0%", "0.0%", "+5.6%", "-15.7%", "–"]


def test_inventory_without_known_price_is_not_zero():
    js = read("index-extras.js")
    code = ('const window={};const nodes={};const document={getElementById:id=>nodes[id]||(nodes[id]={})};'
            'const formatPrice=v=>"$"+Number(v).toFixed(2);const esc=String;'
            'const INV={entries:[],summary:{positions:2,units:3,total_cost:30,total_value:0,total_pnl:0,total_pnl_percent:null,'
            'net_value_after_fee:0,net_pnl_after_fee:0,missing_prices:2}};'
            + "".join(cut(js, f"function {n}(", "\n    }") for n in ("money", "signedMoney", "pnlClass", "renderInventory")))
    got = run_js(code + 'renderInventory();console.log(JSON.stringify(["invCost","invValue","invNet","invPnl","invPnlPct"]'
                 '.map(i=>nodes[i].textContent)))')
    assert got == ["$30.00", "--", "--", "--", "2 kalemin fiyatı yok"]
    assert "Steam en düşük ilan" not in read("market.html")
