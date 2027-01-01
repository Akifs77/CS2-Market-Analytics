"""Kurulumda sıkıştırılan dosyalar: sunucu açılışta hiç sıkıştırma yapmamalı."""
import gzip
import re

import pytest
from fastapi.testclient import TestClient

import main
from server import config, site, static_cache


@pytest.fixture
def ready(tmp_path, monkeypatch):
    monkeypatch.setattr(static_cache, "READY_DIR", tmp_path / "hazir")
    monkeypatch.setattr(static_cache, "_cache", {})
    return tmp_path


def test_no_compression_left_for_the_first_visitor(ready, monkeypatch):
    # Hız için kalite düşürülür; burada yalnız kapsam denenir.
    monkeypatch.setattr(static_cache, "_compress", lambda raw: {
        "identity": raw, "gzip": gzip.compress(raw, 1), "br": b"br" + raw[:20]})
    pages = [site.version_assets(p.read_text(encoding="utf-8")) for p in config.BASE_DIR.glob("*.html")]
    assert static_cache.prepare(config.BASE_DIR, pages) > 40

    late = []
    monkeypatch.setattr(static_cache, "_compress", lambda raw: late.append(len(raw)) or {"identity": raw})
    client = TestClient(main.app)
    seen = set()
    for page in ("/", "/en/", "/market.html", "/en/market.html", "/item.html", "/gizlilik.html", "/skins", "/yok"):
        html = client.get(page).text
        for url in re.findall(r'(?:src|href)="(/?[A-Za-z0-9_./-]+\.(?:js|css|svg)[^"]*)"', html):
            url = "/" + url.lstrip("/").replace("&amp;", "&")
            if url in seen:
                continue
            seen.add(url)
            assert client.get(url, headers={"accept-encoding": "gzip"}).status_code == 200, url
    assert len(seen) > 20 and any("sp-bundle.css" in u for u in seen) and any("sp-bundle.js" in u for u in seen)
    assert [n for n in late if n >= 512] == []


def test_changed_file_never_uses_the_old_copy(ready):
    path = ready / "a.css"
    path.write_bytes(b".a{color:red}" * 100)
    static_cache._save_ready(path.read_bytes())
    path.write_bytes(b".b{color:blue}" * 100)
    entry = static_cache.file_entry(path)
    assert gzip.decompress(entry["variants"]["gzip"]) == path.read_bytes()


def test_half_written_copy_is_ignored(ready):
    raw = b".a{color:red}" * 100
    static_cache._save_ready(raw)
    next(static_cache.READY_DIR.glob("*.gz")).unlink()
    assert static_cache._ready(raw) is None
