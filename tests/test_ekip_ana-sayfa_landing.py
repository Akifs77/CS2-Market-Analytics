"""Ana sayfa: gerçek skin bağlantıları, kök adresler, doğru sayılar (index.html, intro.js)."""

import re
from pathlib import Path

from server import seo

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "index.html").read_text(encoding="utf-8")


def test_all_local_addresses_are_root_absolute():
    # Aynı sayfa /en/ altında da sunulur: göreli adres orada kırılır.
    addresses = re.findall(r'\s(?:src|href)="([^"]+)"', PAGE)
    assert addresses
    assert [a for a in addresses if not re.match(r"(https?://|/|#)", a)] == []
    assert "index.html" not in PAGE


def test_local_files_exist():
    # gizlilik.html ve destek.html ayrı bir işte ekleniyor.
    pending = {"gizlilik.html", "destek.html", "llms.txt"}   # llms.txt sunucuda üretilir
    files = set(re.findall(r'\s(?:src|href)="/([\w./-]+\.\w+)', PAGE)) - pending
    assert [f for f in files if not (ROOT / f).is_file()] == []


def test_popular_skins_placeholder_once():
    assert PAGE.count("<!-- SP_POPULAR_SKINS -->") == 1


def test_example_links_match_server_slugs():
    links = re.findall(r'<a href="/skin/([^"]+)" data-sp-skins="/skin/([^"]+)" data-skin="([^"]+)"', PAGE)
    assert len(links) == 4
    for slug, target, name in links:
        assert slug == target == seo.slugify(name)


def test_skin_count_is_not_the_price_count():
    # 16.000+ fiyat sayısıdır (aşınma ve StatTrak ayrı); skin sayısı diye yazılmaz.
    assert not re.search(r"16\.000(\+|'den fazla) skin", PAGE)


def test_faq_text_matches_structured_data():
    visible = re.findall(r"<summary>(.*?)</summary>\s*<p>(.*?)</p>", PAGE, re.S)
    assert visible
    for question, answer in visible:
        assert f'"name": "{question}"' in PAGE and f'"text": "{answer}"' in PAGE


def test_board_preload_matches_request():
    path = "/market/movers?limit=6&min_volume=30&min_price=3"
    assert path in PAGE
    assert path in (ROOT / "intro.js").read_text(encoding="utf-8")
