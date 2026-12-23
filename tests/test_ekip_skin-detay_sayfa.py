"""Skin detay sayfası: item.html ile betikleri birbirini tutuyor mu, güven düzeyi
geniş aralıkta düşüyor mu? (Tarayıcı davranışı Edge ile ayrıca denendi.)"""

import inspect
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_page_links_and_assets(client):
    page = client.get("/item.html").text
    assert 'href="index.html"' not in page
    assert 'class="brand" href="/"' in page
    assert page.count('class="back-link') == 2          # uygulamada geri düğmesi yok
    assert client.get("/item-page.css").status_code == 200


def test_ids_used_by_scripts_exist_in_page():
    html = read("item.html")
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    for needed in ("itemProblem", "itemProblemForm", "itemProblemList", "mainForecastBody", "forecastRange",
                   "priceChartSummary", "priceChartNote", "priceChartLegend", "returnsSummary",
                   "forecastChartSummary", "wearLegend", "wearNote", "wearAxisNote", "signalSource",
                   "analysisPeriod", "itemChange", "itemChange30", "itemChange365", "itemPriceLabel"):
        assert needed in ids, needed


def test_brand_is_not_a_heading():
    """Sayfanın görünen tek h1'i skin adı; itemProblemTitle yalnız skin yokken görünür."""
    html = read("item.html")
    assert re.findall(r'<h1[^>]*id="([^"]+)"', html) == ["itemProblemTitle", "itemName"]
    assert html.count("<h1") == 2
    assert 'class="brand-name"' in html


def test_server_still_fills_head_and_early_image():
    """server/site.py item.html'e ad ve görsel yazar; erken indirme betiği og:image'ı ondan okur."""
    from server import site

    if "item" not in inspect.signature(site.render_page).parameters:
        pytest.skip("eski sunucu kodu: render_page item almıyor")
    image = "https://community.akamai.steamstatic.com/economy/image/abc"
    page = site.render_page(read("item.html"), "item.html", {"id": "1"}, item={
        "id": 1, "title": "AK-47 | Redline", "image": image, "market_hash_name": ""})
    assert f'property="og:image" content="{image}"' in page
    assert '<link rel="canonical"' in page and "AK-47 | Redline" in page.split("</title>")[0]
    assert page.index('property="og:image"') < page.index("SP_EARLY_IMAGE") < page.index('rel="stylesheet"')


def test_new_static_texts_have_english():
    """data-no-i18n içindeki sabit Türkçe metinlerin İngilizcesi data-ip-en'de durur."""
    html = read("item.html")
    for match in re.finditer(r'data-ip-en="([^"]*)"', html):
        assert match.group(1).strip()


NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node yok")
@pytest.mark.parametrize("low,high,key,coverage,depth,expected", [
    (90, 110, "high", 92, "high", "high"),       # dar aralık
    (94, 235, "high", None, "high", "low"),      # çok geniş aralık: veri çok olsa da düşük
    (80, 130, "high", 92, "high", "medium"),
    (90, 110, "high", 65, "high", "medium"),     # aralık geçmişte tutmamış
    (90, 110, "low", 92, "high", "low"),         # sunucunun düzeyi yükseltilmez
    (100, 100, "medium", 99, None, "low"),       # aralık yok
])
def test_confidence_respects_range(low, high, key, coverage, depth, expected):
    explanation = {"lang": "en", "confidence": {"key": key, "score": 94}, "data_depth": depth,
                   "accuracy": {"band": {"coverage_percent": coverage}}}
    script = ("globalThis.window = globalThis;" + read("forecast-explain.js") +
              f";console.log(JSON.stringify(ForecastExplain.assess({json.dumps(explanation)},"
              f"{{low:{low},high:{high}}})))")
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
    result = json.loads(out.stdout)
    assert result["key"] == expected
    assert result["score"] <= {"high": 100, "medium": 64, "low": 39}[expected]
    if depth:
        assert "Amount of data: high" in result["text"]
