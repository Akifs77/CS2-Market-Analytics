"""Hız: ön yüz dosyalarını bir kez sıkıştırıp bellekte tutar, CSS'leri birleştirir.

Önceden her .js/.css isteğinde GZip ara katmanı dosyayı yeniden
sıkıştırıyordu (Render'ın ücretsiz sunucusunda işlemci çok kısıtlı).
Artık her dosya ilk istekte bir kez Brotli (en iyi oran) ve gzip ile
sıkıştırılır, sonraki istekler hazır baytları alır. Brotli gzip'ten
%15-25 daha küçük.

CSS birleştirme: market.html gibi sayfalar <head> içinde 20'den fazla ayrı
stil dosyası yüklüyordu. Sayfa gönderilirken art arda gelen yerel stil
dosyaları tek bir adrese (sp-bundle.css?v=...&f=a~b~c) toplanır: tarayıcı
sayfayı çizmeden önce 20+ yerine tek dosya bekler. Sıra korunur; dosya
içerikleri aynıdır. Kapatmak için: CS2_NO_CSS_BUNDLE=1.

Hazır kopyalar: en iyi sıkıştırma yavaştır; ücretsiz sunucu yeni açılınca ilk
ziyaretçi bunu beklerdi. Dockerfile, tools/hazirla.py ile kopyaları kurulumda
.hazir/ klasörüne yazar. Dosya adı içeriğin özetidir: içerik değişirse eski
kopya kullanılmaz. Klasör yoksa (yerelde) ilk istekte sıkıştırılır.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import threading
from pathlib import Path

try:
    import brotli  # requirements.txt'de var
except Exception:  # pragma: no cover - brotli yoksa sadece gzip
    brotli = None

from fastapi import Request
from fastapi.responses import Response

COMPRESSIBLE = {".js", ".css", ".svg", ".webmanifest", ".txt", ".json"}
MEDIA_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json",
}
BUNDLE_NAME = "sp-bundle.css"
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,60}\.css$")
MAX_BUNDLE_FILES = 40
_MAX_CACHE = 400
READY_DIR = Path(__file__).resolve().parent.parent / ".hazir"
_READY_EXT = {"gzip": ".gz", "br": ".br"}

_lock = threading.Lock()
_cache: dict = {}


def _compress(raw: bytes) -> dict:
    variants = {"identity": raw}
    if len(raw) >= 512:
        variants["gzip"] = gzip.compress(raw, compresslevel=9, mtime=0)
        if brotli is not None:
            try:
                variants["br"] = brotli.compress(raw, quality=11)
            except Exception:
                pass
    return variants


def _ready(raw: bytes) -> dict | None:
    """Kurulumda hazırlanan kopyalar; biri bile eksikse None."""
    name = hashlib.sha256(raw).hexdigest()
    variants = {"identity": raw}
    try:
        for encoding, ext in _READY_EXT.items():
            if encoding == "br" and brotli is None:
                continue
            variants[encoding] = (READY_DIR / (name + ext)).read_bytes()
    except OSError:
        return None
    return variants


def _save_ready(raw: bytes) -> bool:
    if len(raw) < 512:
        return False
    READY_DIR.mkdir(exist_ok=True)
    name = hashlib.sha256(raw).hexdigest()
    for encoding, data in _compress(raw).items():
        if encoding in _READY_EXT:
            (READY_DIR / (name + _READY_EXT[encoding])).write_bytes(data)
    return True


def _entry(key, build):
    with _lock:
        hit = _cache.get(key)
    if hit is not None:
        return hit
    raw = build()
    entry = {"variants": _ready(raw) or _compress(raw), "etag": '"' + hashlib.sha1(raw).hexdigest()[:16] + '"'}
    with _lock:
        if len(_cache) >= _MAX_CACHE:
            _cache.clear()
        _cache[key] = entry
    return entry


def file_entry(path: Path) -> dict:
    st = path.stat()
    return _entry(("f", str(path), st.st_mtime_ns, st.st_size), path.read_bytes)


def pick_encoding(request: Request | None, variants: dict) -> str:
    accept = (request.headers.get("accept-encoding", "") if request is not None else "").lower()
    if "br" in variants and re.search(r"(^|[\s,])br($|[\s,;])", accept):
        return "br"
    if "gzip" in variants and "gzip" in accept:
        return "gzip"
    return "identity"


def respond(request: Request, entry: dict, media_type: str, cache_control: str) -> Response:
    headers = {"Cache-Control": cache_control, "ETag": entry["etag"], "Vary": "Accept-Encoding"}
    if request is not None and request.headers.get("if-none-match") == entry["etag"]:
        return Response(status_code=304, headers=headers)
    encoding = pick_encoding(request, entry["variants"])
    if encoding != "identity":
        headers["Content-Encoding"] = encoding
    return Response(entry["variants"][encoding], media_type=media_type, headers=headers)


def is_compressible(path: Path) -> bool:
    return path.suffix.lower() in COMPRESSIBLE


def serve_file(request: Request, path: Path, cache_control: str) -> Response:
    media = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return respond(request, file_entry(path), media, cache_control)


# ---------------- CSS birleştirme ----------------

def bundle_enabled() -> bool:
    return os.environ.get("CS2_NO_CSS_BUNDLE", "").strip().lower() not in {"1", "true", "yes", "on"}


def _bundle_files(root: Path, names: list[str]) -> list[Path] | None:
    if not names or len(names) > MAX_BUNDLE_FILES:
        return None
    files = []
    for name in names:
        if not _NAME_RE.match(name) or name == BUNDLE_NAME:
            return None
        path = root / name
        if not path.is_file():
            return None
        files.append(path)
    return files


def bundle_version(root: Path, names: list[str]) -> str | None:
    files = _bundle_files(root, names)
    if files is None:
        return None
    digest = hashlib.sha1()
    for path in files:
        st = path.stat()
        digest.update(f"{path.name}:{st.st_mtime_ns}:{st.st_size};".encode())
    return digest.hexdigest()[:10]


def bundle_entry(root: Path, names: list[str]) -> dict | None:
    files = _bundle_files(root, names)
    if files is None:
        return None
    stamp = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in files)
    return _entry(("b", str(root), stamp), lambda: _join_css(files))


def _join_css(files: list[Path]) -> bytes:
    parts = []
    for path in files:
        parts.append(f"/* ---- {path.name} ---- */\n".encode())
        parts.append(path.read_bytes().rstrip() + b"\n")
    return b"".join(parts)


def prepare(root: Path, pages: list[str]) -> int:
    """Kurulumda çağrılır: tek dosyaları ve sayfalardaki CSS paketlerini sıkıştırıp yazar.

    pages: site.version_assets'ten geçmiş sayfa metinleri (paket adresleri içlerinde)."""
    count = 0
    for folder in (root, root / "images"):
        for path in sorted(folder.glob("*")):
            if path.is_file() and not path.name.startswith(".") and is_compressible(path):
                count += _save_ready(path.read_bytes())
    bundles = {names for page in pages for names in _BUNDLE_HREF_RE.findall(page)}
    for names in sorted(bundles):
        files = _bundle_files(root, parse_bundle_names(names))
        if files:
            count += _save_ready(_join_css(files))
    return count


_LINK_RE = re.compile(r'<link rel="stylesheet" href="/?([A-Za-z0-9_.-]+\.css)">')
_BUNDLE_HREF_RE = re.compile(re.escape(BUNDLE_NAME) + r'\?v=[0-9a-f]+&amp;f=([A-Za-z0-9_.~-]+)"')
_GAP_RE = re.compile(r"^(?:\s|<!--(?:(?!-->).)*-->)*$", re.S)


def bundle_css(page: str, root: Path) -> str:
    """Art arda gelen (araları boşluk/yorum) yerel stil bağlantılarını tek bağlantıya çevirir."""
    if not bundle_enabled():
        return page
    matches = list(_LINK_RE.finditer(page))
    if len(matches) < 2:
        return page
    groups, current = [], [matches[0]]
    for prev, match in zip(matches, matches[1:]):
        if _GAP_RE.match(page[prev.end():match.start()]):
            current.append(match)
        else:
            groups.append(current)
            current = [match]
    groups.append(current)

    out, pos = [], 0
    for group in groups:
        if len(group) < 2:
            continue
        names = [m.group(1) for m in group]
        version = bundle_version(root, names)
        if not version:
            continue
        out.append(page[pos:group[0].start()])
        out.append(f'<link rel="stylesheet" href="/{BUNDLE_NAME}?v={version}&amp;f={"~".join(names)}">')
        pos = group[-1].end()
    out.append(page[pos:])
    return "".join(out)


def parse_bundle_names(value: str | None) -> list[str]:
    return [n for n in (value or "").split("~") if n]


__all__ = ["serve_file", "is_compressible", "bundle_css", "bundle_entry", "bundle_version",
           "parse_bundle_names", "respond", "BUNDLE_NAME"]
