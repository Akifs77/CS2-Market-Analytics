"""Son görünüm rötuşları: tarayıcıda bulunan kusurlar geri gelmesin."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_weekly_title_is_not_repeated_while_loading():
    page = read("market.html")
    eyebrow = re.search(r'id="wsWeek">(.*?)</span>', page).group(1)
    assert eyebrow == "&nbsp;"


def test_space_is_reserved_until_data_arrives():
    css = read("defter.css")
    assert '.ws-list[aria-busy="true"] { min-height' in css
    assert ".cs-highlights:empty { min-height" in css
    assert '$("wsCards").removeAttribute("aria-busy")' in read("market-all.js")
    # Piyasa bölümünde tek sekme var: alt sekme çubuğu görünüp kaybolmasın
    assert '<div class="sp-subs" data-group="piyasa" hidden>' in read("market.html")


def test_failed_first_load_offers_retry():
    js = read("market-all.js")
    assert "data-ws-retry" in js and 'closest("[data-ws-retry]")' in js


def test_account_form_survives_late_status_answer():
    js = read("hesap.js")
    assert "status = s; showStatus();" in js
    assert "status = s; renderPanel();" not in js


def test_account_window_keeps_and_returns_focus():
    js = read("hesap.js")
    assert "trapTab(e)" in js and "opener.focus(" in js


def test_text_boxes_have_names():
    page = read("market.html")
    for box in ("catalogSearchInput", "prInvInput", "prSearch"):
        tag = re.search(rf'<input[^>]*id="{box}"[^>]*>', page, re.S).group(0)
        assert "aria-label=" in tag, box
    assert re.search(r'<textarea class="pr-text"[^>]*aria-label=', read("pratik.js"))


def _contrast(a, b):
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def test_light_theme_change_colours_are_readable_on_skin_pages():
    light = re.search(r"html\[data-theme=light\]\{(.*?)\}", read("server/seo.py")).group(1)
    colour = dict(p.split(":") for p in light.split(";"))
    for name in ("--up", "--down", "--muted"):
        assert _contrast(colour[name], colour["--bg"]) >= 4.5, name


def test_date_icon_is_visible_in_dark_theme():
    assert 'input[type="date"] { color-scheme: dark; }' in read("defter.css")
