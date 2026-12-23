"""Gizlilik ve destek sayfaları: App Store ikisini de ister, iki dilde de açılmalı."""
import json
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("sayfa", ["gizlilik.html", "destek.html"])
def test_sayfa_iki_dilde_ve_seo_etiketleri_tam(sayfa):
    html = (KOK / sayfa).read_text(encoding="utf-8")
    assert len(re.findall(r"<h1[ >]", html)) == 1
    assert len(re.findall(r"<title>[^<]+</title>", html)) == 1
    assert re.search(r'<meta name="description" content="[^"]{40,}"', html)
    assert re.search(rf'<link rel="canonical" href="[^"]*/{re.escape(sayfa)}"', html)
    assert '<article lang="tr">' in html and '<article lang="en">' in html


def test_yapay_zeka_paylasimi_gizlilikte_yazili():
    html = (KOK / "gizlilik.html").read_text(encoding="utf-8")
    assert html.count("Anthropic") >= 2 and 'id="yapay-zeka"' in html and 'id="silme"' in html


@pytest.mark.skipif(not (KOK / "mobil").is_dir(), reason="iPhone projesi bu kopyada yok")
def test_uygulama_her_yerde_ayni_kimligi_kullanir():
    kimlik = json.loads((KOK / "mobil/capacitor.config.json").read_text(encoding="utf-8"))["appId"]
    proje = (KOK / "mobil/ios/App/App.xcodeproj/project.pbxproj").read_text(encoding="utf-8")
    assert set(re.findall(r"PRODUCT_BUNDLE_IDENTIFIER = \"?([^;\"]+)", proje)) == {kimlik}
    assert f"bundle_identifier: {kimlik}" in (KOK / "mobil/ci/codemagic.yaml").read_text(encoding="utf-8")
