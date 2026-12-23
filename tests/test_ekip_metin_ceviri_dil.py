"""Çeviri ve dil seçimi testleri (i18n.js, i18n-dict.js, fonts.css).

Tarama Node ile çalışır (tests/araclar/ceviri_tara.cjs); Node yoksa o testler atlanır.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tests" / "araclar" / "ceviri_tara.cjs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="Node kurulu değil")


def node(code: str):
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def run(opts: dict, expr: str):
    return node(f"const {{load}}=require({json.dumps(str(TOOL))});const p=load({json.dumps(opts)});"
                f"console.log(JSON.stringify({expr}))")


def pairs():
    text = (ROOT / "i18n-dict.js").read_text(encoding="utf-8")
    body = text[text.index("window.I18N_PAIRS"):text.index("window.I18N_ALIASES")]
    rows = re.findall(r'^\s*(\[".*"\]),?\s*$', body, re.M)
    return [json.loads(r) for r in rows]


@needs_node
def test_no_untranslated_interface_text():
    out = subprocess.run([NODE, str(TOOL), str(ROOT)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr
    missing = json.loads(out.stdout)
    assert not missing, "Sözlükte olmayan metinler:\n" + "\n".join(f"{m['file']}: {m['text']}" for m in missing[:40])


def test_pairs_are_well_formed():
    rows = pairs()
    assert len(rows) > 1700
    for row in rows:
        assert len(row) == 2 and all(x.strip() for x in row), row
        names = [sorted(set(re.findall(r"\{(\w+)\}", x))) for x in row]
        assert all(n == names[0] for n in names), f"Yer tutucular farklı: {row}"


def test_old_wordings_point_to_existing_rows():
    text = (ROOT / "i18n-dict.js").read_text(encoding="utf-8")
    block = text[text.index("window.I18N_ALIASES"):text.index("window.I18N_KEEP")]
    aliases = json.loads("{" + ",".join(re.findall(r'^\s*(".*": ".*"),$', block, re.M)) + "}")
    known = {r[0] for r in pairs()}
    assert len(aliases) > 100
    for old, tr in aliases.items():
        assert tr in known, (old, tr)
        assert sorted(re.findall(r"\{(\w+)\}", old)) == sorted(re.findall(r"\{(\w+)\}", tr)), (old, tr)


def test_english_side_has_no_turkish_letters():
    bad = [r for r in pairs() if re.search("[çğışöüÇĞİŞÖÜ]", r[1])]
    assert not bad, bad


def test_forecast_wording_makes_no_promise_or_order():
    banned = re.compile(r"garantili|kesin kazan|kesin yüksel|hemen al\b|satmayı düşün|guaranteed (profit|return)|"
                        r"consider selling|buy now|will (rise|go up)|sure profit", re.I)
    bad = [r[:2] for r in pairs() if banned.search(r[0]) or banned.search(r[1])]
    assert not bad, bad


@needs_node
@pytest.mark.parametrize("opts,lang", [
    ({"path": "/", "languages": ["tr-TR"]}, "tr"),
    # Googlebot İngilizce tarayıcı gibi davranır: taranan Türkçe sayfa Türkçe kalmalı.
    ({"path": "/", "languages": ["en-US"]}, "tr"),
    ({"path": "/market.html", "languages": ["en-US"]}, "tr"),
    ({"path": "/item.html", "languages": ["en-US"]}, "tr"),
    ({"path": "/en/", "languages": ["tr-TR"]}, "en"),
    ({"path": "/en", "saved": "tr"}, "en"),
    ({"path": "/enstruman", "languages": ["tr-TR"]}, "tr"),
    ({"path": "/market.html", "saved": "en"}, "en"),
    ({"path": "/market.html", "saved": "tr", "session": {"spLangHint": "en"}}, "tr"),
    ({"path": "/market.html", "session": {"spLangHint": "en"}}, "en"),
    ({"path": "/", "session": {"spLangHint": "en"}}, "tr"),
    ({"path": "/yok", "noindex": True, "languages": ["en-GB"]}, "en"),
    ({"path": "/yok", "noindex": True, "languages": ["tr"]}, "tr"),
    # iPhone uygulaması: cihazın dili, kayıtlı seçim önce gelir.
    ({"path": "/index.html", "native": True, "languages": ["en-US"]}, "en"),
    ({"path": "/index.html", "native": True, "languages": ["tr-TR"]}, "tr"),
    ({"path": "/index.html", "native": True, "languages": ["en-US"], "saved": "tr"}, "tr"),
])
def test_language_choice(opts, lang):
    assert run(opts, "p.lang") == lang


@needs_node
@pytest.mark.parametrize("opts,target,nav", [
    ({"path": "/"}, "en", ["/en/"]),
    ({"path": "/en/"}, "tr", ["/"]),
    ({"path": "/market.html"}, "en", ["reload"]),
    ({"path": "/index.html", "native": True}, "en", ["reload"]),
])
def test_language_button_address(opts, target, nav):
    got = run(opts, f"(p.I18N.set({json.dumps(target)}),{{nav:p.nav,saved:p.store.cs2Lang}})")
    assert got == {"nav": nav, "saved": target}


@needs_node
@pytest.mark.parametrize("saved,text,expected", [
    ("en", "average return %99", "average return 99%"),
    ("en", "%12,5", "12.5%"),
    ("tr", "Prediction", "Tahmin"),
    ("en", "Prediction", "Forecast"),
    ("tr", "Satmayı düşün", "Pahalı tarafta"),
    ("en", "Ortalama Mutlak Hata", "Average error (MAE)"),
    ("tr", "History is shorter than the selected period", "Geçmiş, seçilen dönemden kısa"),
    ("en", "Gizlilik", "Privacy"),
    ("en", "Destek", "Support"),
    ("tr", "AK-47 | Redline", "AK-47 | Redline"),
])
def test_translation_output(saved, text, expected):
    assert run({"saved": saved}, f"p.I18N.t({json.dumps(text)})") == expected


def test_fonts_cover_turkish_in_every_weight():
    css = (ROOT / "fonts.css").read_text(encoding="utf-8")
    faces = {}
    for block in re.findall(r"@font-face\s*{([^}]*)}", css):
        family = re.search(r"font-family:\s*'([^']+)'", block).group(1)
        weight = re.search(r"font-weight:\s*([\d ]+)", block).group(1).strip()
        assert (ROOT / re.search(r"url\(/?([^)]+)\)", block).group(1)).is_file()
        for a, b in re.findall(r"U\+([0-9A-F]+)(?:-([0-9A-F]+))?", block):
            faces.setdefault((family, weight), []).append((int(a, 16), int(b or a, 16)))
    assert faces
    for key, ranges in faces.items():
        lost = [c for c in "çğıöşüÇĞİÖŞÜâîû₺" if not any(a <= ord(c) <= b for a, b in ranges)]
        assert not lost, (key, lost)
