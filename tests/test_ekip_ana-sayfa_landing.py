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


def test_english_home_has_no_untranslated_text():
    from server import seo_home

    assert [m for m in seo_home.missing_texts(PAGE) if m != "GitHub"] == []


def test_privacy_page_covers_the_stored_alert_list():
    # Sunucuda saklanan alarm alanları: yeni alan eklenirse gizlilik.html de güncellenmeli.
    from server import push

    stored = push._clean_alerts([{"id": 1, "item_id": 5, "condition": "below", "target_price": 10,
                                  "is_active": 1, "note": "kısa not", "start_price": 12}])[0]
    assert set(stored) <= {"id", "item_id", "market_hash_name", "condition", "target_price", "is_active", "note"}
    page = (ROOT / "gizlilik.html").read_text(encoding="utf-8")
    for text in ("alarm listen sunucuda", "kısa notu", "your alert list", "short note"):
        assert text in page


def test_small_pages_work_in_both_languages():
    offline = (ROOT / "offline.html").read_text(encoding="utf-8")
    assert "<link rel=\"stylesheet\"" not in offline and "<script src" not in offline   # internet yokken açılır
    for tag in ("h1", "p", "div"):
        assert re.search(rf"<{tag}[^>]*>.*?lang=\"en\"", offline, re.S)
    missing = (ROOT / "404.html").read_text(encoding="utf-8")
    words = (ROOT / "i18n-dict.js").read_text(encoding="utf-8")
    for text in re.findall(r"<(?:h1|p)>([^<]+)</", missing):
        assert f'["{text}"' in words
