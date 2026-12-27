"""market.html kabuğu: sekmeler, başlıklar, telefon güvenli alanı (arayüz)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "market.html").read_text(encoding="utf-8")
TABS = ["overview", "market", "inventory", "compare", "history", "forecast",
        "alerts", "explorer", "cases", "tradeup", "pros", "colours", "caseopen", "trade"]


def test_every_tab_is_kept_and_belongs_to_a_group():
    # Sıra da korunur: 1-9 klavye kısayolları sekme sırasını kullanır.
    buttons = re.findall(r'<button[^>]*class="nav-tab[^"]*"[^>]*data-tab="(\w+)" data-in="(\w+)"', PAGE)
    assert [tab for tab, _ in buttons] == TABS
    groups = re.findall(r'class="sp-group[^"]*" data-group="(\w+)"', PAGE)
    assert len(groups) == 5
    assert {group for _, group in buttons} == set(groups)
    for tab in TABS:
        assert f'id="tab-{tab}"' in PAGE


def test_ids_are_unique():
    ids = re.findall(r'\sid="([^"]+)"', PAGE)
    assert len(ids) == len(set(ids))


def test_one_descriptive_h1():
    h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", PAGE, re.S)
    assert len(h1) == 1 and "skin fiyatları" in h1[0]


def test_turkish_source_headings():
    text = " ".join(re.findall(r"<h2[^>]*>(.*?)</h2>", PAGE, re.S))
    for word in ("Market Overview", "Price", "Comparison", "Explorer", "Accuracy", "History"):
        assert word not in text


def test_phone_shell():
    assert "viewport-fit=cover" in PAGE
    css = (ROOT / "defter.css").read_text(encoding="utf-8")
    assert "safe-area-inset-top" in css and "safe-area-inset-bottom" in css
    assert 'href="/gizlilik.html"' in PAGE and 'href="/destek.html"' in PAGE


def test_catalog_is_rendered_in_steps():
    js = (ROOT / "script.js").read_text(encoding="utf-8")
    assert "CATALOG_STEP" in js and "Gecikmiş fiyat" in js
