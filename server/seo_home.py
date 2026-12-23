"""İngilizce ana sayfa (/en/): index.html'in sunucuda İngilizceye çevrilmiş hali.

Metinler i18n-dict.js'deki [Türkçe, İngilizce] çiftlerinden alınır; tarayıcıdaki
i18n.js ile aynı sözlük. Böylece JavaScript çalıştırmayan tarayıcılar da (yapay
zeka botları, sosyal ağ önizlemeleri) sayfayı İngilizce okur. Sözlükte olmayan
metin olduğu gibi kalır; missing_texts() bunları listeler.
"""

from __future__ import annotations

import html
import json
import re

from . import config, site

TITLE = "CS2 Skin Prices and Market Analytics | SkinPulse"
DESCRIPTION = ("Current prices of 1,900+ CS2 skins in every wear, price history and backtested 30 day forecasts. "
               "Case values, trade-ups and price alerts. Free.")

_PAIR = re.compile(r'\[\s*("(?:[^"\\]|\\.)*")\s*,\s*("(?:[^"\\]|\\.)*")\s*\]')
_EDGES = re.compile(r"^([\s·:|•▲▼▶★☆⌕←→↻✓✕×⚠\uFE0F+\-–—(\[]*)(.*?)([\s·:|•….!?)\]→]*)$", re.S)
_SEPARATOR = re.compile(r"( · | — | – |: )")
_TOKEN = re.compile(r"(<!--.*?-->|<script\b.*?</script>|<style\b.*?</style>|<svg\b.*?</svg>|<[^>]+>)", re.S | re.I)
_ATTR = re.compile(r'(\s(?:placeholder|title|aria-label|alt|data-tooltip)=")([^"]*)(")')
_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_LETTERS = re.compile(r"[^\W\d_]")
_LD = re.compile(r'(<script type="application/ld\+json">)(.*?)(</script>)', re.S)

_dict_cache: dict = {"stamp": None, "words": {}}
_page_cache: dict = {}


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub("[İIı]", "i", text).lower()).strip()


def _core(text: str) -> str:
    return _EDGES.match(text).group(2)


def dictionary() -> dict:
    path = config.BASE_DIR / "i18n-dict.js"
    try:
        stamp = path.stat().st_mtime_ns
        if _dict_cache["stamp"] != stamp:
            words = {}
            for a, b in _PAIR.findall(path.read_text(encoding="utf-8")):
                try:
                    tr, en = json.loads(a), json.loads(b)
                except ValueError:
                    continue
                if "{" not in tr:
                    words.setdefault(_fold(_core(tr)), _core(en))
            _dict_cache.update(stamp=stamp, words=words)
    except OSError:
        pass
    return _dict_cache["words"]


def translate(text: str, missing: list | None = None) -> str:
    if not _LETTERS.search(text):
        return text
    pre, core, post = _EDGES.match(text).groups()
    words = dictionary()
    hit = words.get(_fold(core))
    if hit is not None:
        return pre + hit + post
    parts = _SEPARATOR.split(core)
    if len(parts) > 1:
        done = [p if i % 2 else translate(p) for i, p in enumerate(parts)]
        if done != parts:
            return pre + "".join(done) + post
    if missing is not None:
        missing.append(re.sub(r"\s+", " ", core))
    return text


def _translate_body(body: str, missing: list | None = None) -> str:
    out, skip = [], 0       # skip: data-no-i18n / <code> içindeki derinlik
    for i, token in enumerate(_TOKEN.split(body)):
        if i % 2 == 0:
            if skip or not token.strip():
                out.append(token)
            else:
                out.append(html.escape(translate(html.unescape(token), missing), quote=False))
            continue
        tag = _TAG.match(token)
        name = tag.group(2).lower() if tag else ""
        if name in ("script", "style", "svg") or not tag:
            out.append(token)
            continue
        opening = not tag.group(1) and name not in _VOID and not token.endswith("/>")
        if skip:
            skip += 1 if opening else -1 if tag.group(1) else 0
        elif "data-no-i18n" in token or name in ("code", "pre", "textarea"):
            skip = 1 if opening else 0
        else:
            token = _ATTR.sub(
                lambda m: m.group(1) + html.escape(translate(html.unescape(m.group(2)), missing)) + m.group(3), token)
        out.append(token)
    return "".join(out)


def _english_ld(match) -> str:
    """Yapılandırılmış veri, sayfadaki İngilizce metinle aynı olmalı; çevrilemeyen blok çıkarılır."""
    try:
        data = json.loads(match.group(2))
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    kind = data.get("@type")
    missing: list = []
    if kind == "FAQPage":
        data["inLanguage"] = "en"
        for question in data.get("mainEntity") or []:
            question["name"] = translate(question.get("name") or "", missing)
            answer = question.get("acceptedAnswer") or {}
            answer["text"] = translate(answer.get("text") or "", missing)
        if missing:
            return ""
    elif kind == "WebSite":
        target = (data.get("potentialAction") or {}).get("target")
        if isinstance(target, dict) and "/en/" not in target.get("urlTemplate", ""):
            target["urlTemplate"] = target.get("urlTemplate", "").replace("/skins?", "/en/skins?")
    elif kind == "WebApplication":
        data["description"] = DESCRIPTION
    text = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return match.group(1) + text + match.group(3)


def english_index(page: str) -> str:
    """index.html (ham dosya) -> İngilizce sayfa. Sonuç dosya ve sözlük değişene kadar saklanır."""
    dictionary()
    key = (hash(page), _dict_cache["stamp"])
    if key in _page_cache:
        return _page_cache[key]
    head, sep, body = page.partition("</head>")
    head = re.sub(r"<html\b[^>]*>", '<html lang="en">', head, count=1)
    title, desc = html.escape(TITLE), html.escape(DESCRIPTION)
    head = re.sub(r"<title>[^<]*</title>", lambda m: f"<title>{title}</title>", head, count=1)
    for attr, name, value in (("property", "og:title", title), ("name", "twitter:title", title),
                              ("name", "description", desc), ("property", "og:description", desc),
                              ("name", "twitter:description", desc), ("property", "og:locale", "en_US")):
        head = site._replace_meta(head, attr, name, value)
    home = re.escape(site.DEFAULT_SITE_URL) + "/"
    head = re.sub(rf'(<link rel="canonical" href="{home})(")', r"\1en/\2", head)
    head = re.sub(rf'(<meta property="og:url" content="{home})(")', r"\1en/\2", head)
    head = _LD.sub(_english_ld, head)
    page = head + sep + _translate_body(body)
    # Sayfa /en/ altında: göreli adresler köke, dil sayfası olan bağlantılar İngilizcesine gider.
    page = re.sub(r'(\s(?:href|src)=")(?=[A-Za-z0-9_-]+(?:[./][^":]*)?")', r"\1/", page)
    page = re.sub(r'(<a\b[^>]*\shref=")/(?:index\.html)?(["#])', r"\1/en/\2", page)
    page = re.sub(r'(<a\b[^>]*\shref=")(/skins?)(?=[/"?#])', r"\1/en\2", page)
    page = re.sub(r'(<a\b[^>]*\shref=")/kasalar(")', r"\1/en/cases\2", page)
    page = re.sub(r'(<a\b[^>]*\shref=")/kasa/', r"\1/en/case/", page)
    _page_cache.clear()
    _page_cache[key] = page
    return page


def missing_texts(page: str) -> list[str]:
    """Sözlükte karşılığı olmayan ana sayfa metinleri (test ve bakım için)."""
    missing: list = []
    _translate_body(page.partition("</head>")[2], missing)
    return missing


__all__ = ["english_index", "translate", "missing_texts", "TITLE", "DESCRIPTION"]
