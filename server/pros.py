"""E-sporcu envanterleri.

1) Pro kataloğu: server/pro_data.py'deki el ile hazırlanmış listeyi
   Skinport fiyatlarıyla (market_all) değerler.
2) Steam envanter analizi: herkese açık bir CS2 envanterini Steam'den
   çekip aynı fiyatlarla değerler. Steam sık isteği engellediği için
   istekler sıraya girer, sonuç 30 dk önbellekte tutulur, 429 gelirse
   bir süre Steam'e hiç gidilmez (varsa eski sonuç döner).
"""

import json
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import requests

from . import market_all as ma
from . import cases
from . import inventory_insights as insights
from .db import get_connection
from .pro_data import PROS, TEAMS, CHECKED_AT, RANKING_DATE, SOURCES

STEAM_INVENTORY_URL = "https://steamcommunity.com/inventory/{sid}/730/2"
STEAM_PROFILE_XML = "https://steamcommunity.com/profiles/{sid}/?xml=1"
STEAM_VANITY_XML = "https://steamcommunity.com/id/{name}/?xml=1"
STEAM_IMAGE = "https://community.cloudflare.steamstatic.com/economy/image/{icon}/256fx256f"

CACHE_MINUTES_OK = 30          # başarılı envanter bu kadar dakika taze
CACHE_MINUTES_PRIVATE = 10     # gizli / boş envanter sonucu
STEAM_GAP_SECONDS = 3          # iki Steam isteği arası
RATE_LIMIT_BACKOFF = 180       # 429 sonrası Steam'e gitmeme süresi (sn)
FORCE_MIN_SECONDS = 120        # aynı profil için elle yenileme sıklığı

WEAR_FULL = {"FN": "Factory New", "MW": "Minimal Wear", "FT": "Field-Tested",
             "WW": "Well-Worn", "BS": "Battle-Scarred"}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (SkinPulse CS2 analytics; hobby project)",
    "Accept-Language": "en-US,en;q=0.8",
}

MAX_STEAM_JOBS = 4             # aynı anda en fazla bu kadar istek Steam'i bekler (fazlası 429)
LOCK_WAIT_SECONDS = 45         # sıradaki bir istek en fazla bu kadar bekler

_steam_lock = threading.Lock()
_steam_slots = threading.BoundedSemaphore(MAX_STEAM_JOBS)
_steam_job = threading.local()
_state = {"last_call": 0.0, "blocked_until": 0.0}

_ID64_RE = re.compile(r"^7656119\d{10}$")
_PROFILE_RE = re.compile(r"steamcommunity\.com/profiles/(7656119\d{10})", re.I)
_VANITY_RE = re.compile(r"steamcommunity\.com/id/([A-Za-z0-9_-]{2,64})", re.I)
_VANITY_PLAIN_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")


class InventoryError(Exception):
    """Kullanıcıya gösterilecek, anlaşılır hata (code: private, not_found,
    rate_limited, bad_input, steam_error)."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# --------------------------------------------------
# TABLO
# --------------------------------------------------

def init_pro_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pro_inventory_cache (
                steam_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                payload TEXT
            )
        """)
        # Skinport'un ayrı sürüm (faz) olarak verdiği Doppler fiyatları.
        # Ana tablolar bunları atlar; burada yalnız pro/envanter değeri için tutulur.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS skin_versions (
                market_hash_name TEXT NOT NULL,
                version TEXT NOT NULL,
                h24_avg REAL, h24_med REAL, h24_vol INTEGER,
                d7_avg REAL, d7_med REAL, d7_vol INTEGER,
                d30_avg REAL, d30_med REAL, d30_min REAL, d30_max REAL, d30_vol INTEGER,
                d90_avg REAL, d90_med REAL, d90_vol INTEGER,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (market_hash_name, version)
            )
        """)
        have = {r["name"] for r in conn.execute("PRAGMA table_info(skin_versions)")}
        for column, kind in (("min_price", "REAL"), ("quantity", "INTEGER"), ("listings_at", "TEXT")):   # faz bazında ilanlar
            if column not in have:
                conn.execute(f"ALTER TABLE skin_versions ADD COLUMN {column} {kind}")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS steam_vanity_cache (
                vanity TEXT PRIMARY KEY,
                steam_id TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            )
        """)
    insights.init_tables()


def _now_text():
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------
# FİYAT YARDIMCILARI
# --------------------------------------------------

_versions = {"stamp": None, "by_name": {}}


VERSION_COLUMNS = ("market_hash_name, version, h24_avg, h24_med, h24_vol, d7_avg, d7_med, d7_vol, "
                   "d30_avg, d30_med, d30_min, d30_max, d30_vol, d90_avg, d90_med, d90_vol, updated_at, "
                   "min_price, quantity, listings_at")


def store_versions(entries, now_text: str, listings=None, listings_at: str | None = None) -> int:
    """market_all yenilemesinden gelen sürümlü (Doppler fazı) satırları yazar.
    listings: (ad, faz) -> Skinport ilan özeti (varsa)."""
    rows = []
    for e in entries or []:
        name, version = e.get("market_hash_name"), str(e.get("version") or "").strip()
        if not name or not version:
            continue
        h24, d7 = e.get("last_24_hours") or {}, e.get("last_7_days") or {}
        d30, d90 = e.get("last_30_days") or {}, e.get("last_90_days") or {}
        ask, _, quantity, seen_at = ma.listing_values((listings or {}).get((name, version)), now_text, listings_at)
        n, i = ma._num, ma._int
        rows.append((name, version,
                     n(h24.get("avg")), n(h24.get("median")), i(h24.get("volume")),
                     n(d7.get("avg")), n(d7.get("median")), i(d7.get("volume")),
                     n(d30.get("avg")), n(d30.get("median")), n(d30.get("min")), n(d30.get("max")),
                     i(d30.get("volume")),
                     n(d90.get("avg")), n(d90.get("median")), i(d90.get("volume")), now_text,
                     ask, quantity, seen_at))
    if not rows:
        return 0
    with get_connection() as conn:
        conn.execute("DELETE FROM skin_versions")
        conn.executemany(f"INSERT OR REPLACE INTO skin_versions ({VERSION_COLUMNS}) "
                         f"VALUES ({', '.join(['?'] * 20)})", rows)
    _versions["stamp"] = None
    return len(rows)


def _load_versions():
    with get_connection() as conn:
        stamp = conn.execute("SELECT COUNT(*), MAX(updated_at) FROM skin_versions").fetchone()
        stamp = (*stamp, ma._state["listings_epoch"])
        if stamp == _versions["stamp"]:
            return _versions["by_name"]
        rows = [ma.with_listing_age(dict(r)) for r in conn.execute("SELECT * FROM skin_versions")]
    by_name = {}
    for r in rows:
        analysed = ma.analyze_row(r)
        if not analysed.get("price"):
            continue
        by_name.setdefault(r["market_hash_name"], {})[r["version"].lower()] = {
            "market_hash_name": r["market_hash_name"], "version": r["version"], **analysed}
    _versions.update(stamp=stamp, by_name=by_name)
    return by_name


def _version_row(name: str, phase: str | None):
    """Faz biliniyorsa o fazın fiyatı; bilinmiyorsa en ucuz faz (temkinli).
    (satır, yaklaşık_mı) döner."""
    phases = _load_versions().get(name) or {}
    if not phases:
        return None, False
    if phase:
        key = phase.lower()
        for version, row in phases.items():
            if version == key or key in version:
                return row, False
    return min(phases.values(), key=lambda r: r["price"]), True


def _market_row(name: str):
    row = (ma._state.get("by_name") or {}).get(name)
    if row is not None and row.get("phases"):
        return None      # Doppler: faz ortalaması yerine _version_row'daki faz fiyatı kullanılır
    if row is None:
        row = (cases._state.get("by_name") or {}).get(name)
    return row


def _fallback_row(base: str):
    """Tam aşınma Skinport'ta yoksa aynı skinin en çok satan normal hâli."""
    variants = ((ma._state.get("bases") or {}).get(base) or {}).get("variants") or []
    pool = [v for v in variants if v.get("price") and v.get("variant") == "normal"] or \
           [v for v in variants if v.get("price")]
    if not pool:
        return None
    return max(pool, key=lambda v: v.get("volume_30d") or 0)


def _ensure_prices():
    try:
        cases.ensure_data()   # market_all.ensure_data'yı da çağırır
    except Exception as error:  # fiyat olmadan da katalog açılsın
        print(f"E-sporcu: fiyat verisi yüklenemedi: {error}")


# --------------------------------------------------
# PRO KATALOĞU
# --------------------------------------------------

def _skin_entry(base: str, wear_code: str | None, note: str | None):
    catalog = ma._state.get("catalog") or {}
    info = catalog.get(base, {})
    wear = WEAR_FULL.get(wear_code or "")
    name = ma.build_market_name(base, wear, "normal")
    row = _market_row(name)
    approx = False
    if row is None or not row.get("price"):
        vrow, approx = _version_row(name, note)
        if vrow is not None:
            row = {**vrow, "market_hash_name": name}
    if row is None or not row.get("price"):
        fb = _fallback_row(base)
        if fb is not None:
            row, approx = fb, True
    slot = "knife" if base.startswith("★") and "Gloves" not in base and "Wraps" not in base else \
        "gloves" if base.startswith("★") else "weapon"
    return {
        "market_hash_name": name,
        "open_name": (row or {}).get("market_hash_name") or name,
        "base_name": base,
        "weapon": info.get("weapon") or base.split(" | ")[0].replace("★ ", ""),
        "skin": base.split(" | ", 1)[1] if " | " in base else base,
        "wear": wear,
        "wear_short": wear_code,
        "note": note,
        "slot": slot,
        "image": info.get("image"),
        "rarity_color": info.get("rarity_color"),
        "price": (row or {}).get("price"),
        "price_approx": approx,
        "change_7d": (row or {}).get("change_7d"),
        "change_30d": (row or {}).get("change_30d"),
        "signal": ((row or {}).get("signal") or {}).get("key"),
        "in_market": row is not None,
    }


def pro_list():
    _ensure_prices()
    pros = []
    for p in PROS:
        skins = [_skin_entry(b, w, n) for b, w, n in p["skins"]]
        order = {"knife": 0, "gloves": 1, "weapon": 2}
        skins.sort(key=lambda s: (order[s["slot"]], -(s["price"] or 0)))
        priced = [s for s in skins if s["price"]]
        total = round(sum(s["price"] for s in priced), 2)
        weighted = sum(s["price"] * s["change_7d"] for s in priced if s["change_7d"] is not None)
        base_sum = sum(s["price"] for s in priced if s["change_7d"] is not None)
        pros.append({
            "id": p["id"], "name": p["name"], "team": p["team"], "team_id": p.get("team_id"),
            "country": p["country"],
            "role": p["role"], "steam_id": p.get("steam_id"),
            "skins": skins,
            "loadout_value": total,
            "loadout_change_7d": round(weighted / base_sum, 2) if base_sum else None,
            "priced_count": len(priced),
        })
    with get_connection() as conn:
        fetched = ma._meta_get(conn, "market_fetched_at")
    # En çok kullanılan skinler (birden fazla proda olanlar)
    usage = {}
    for p in pros:
        for s in p["skins"]:
            key = s["base_name"]
            u = usage.setdefault(key, {"base_name": key, "image": s["image"], "rarity_color": s["rarity_color"],
                                       "open_name": s["open_name"], "price": s["price"], "pros": []})
            u["pros"].append(p["name"])
            # Aynı skinin fazı/aşınması oyuncudan oyuncuya değişir: tek fiyat yerine aralık
            if s["price"]:
                u["price_min"] = min(u.get("price_min") or s["price"], s["price"])
                u["price_max"] = max(u.get("price_max") or s["price"], s["price"])
    popular = sorted((u for u in usage.values() if len(u["pros"]) > 1),
                     key=lambda u: (-len(u["pros"]), -(u["price"] or 0)))[:8]
    teams = []
    for t in TEAMS:
        members = [p for p in pros if p.get("team_id") == t["id"]]
        value = round(sum(p["loadout_value"] for p in members), 2)
        w = sum(p["loadout_value"] * p["loadout_change_7d"] for p in members if p["loadout_change_7d"] is not None)
        wb = sum(p["loadout_value"] for p in members if p["loadout_change_7d"] is not None)
        richest = max(members, key=lambda p: p["loadout_value"], default=None)
        teams.append({**t, "players": [p["id"] for p in members], "value": value,
                      "change_7d": round(w / wb, 2) if wb else None,
                      "richest": richest["name"] if richest else None})
    return {
        "teams": teams,
        "ranking_date": RANKING_DATE,
        "pros": pros,
        "popular": popular,
        "checked_at": CHECKED_AT,
        "sources": SOURCES,
        "prices_updated_at": fetched,
    }


# --------------------------------------------------
# STEAM ENVANTERİ
# --------------------------------------------------

def _busy_error():
    return InventoryError("rate_limited",
                          "Şu an çok sayıda envanter analiz ediliyor. Birkaç dakika sonra tekrar deneyin.", 429)


@contextmanager
def _steam_slot():
    """Steam'i bekleyen iş sayısını sınırlar; dolu ise beklemeden 429. Bir analizin bütün
    Steam istekleri tek yer tutar, yani başlayan analiz yarıda sıradan düşmez."""
    if getattr(_steam_job, "active", False):
        yield
        return
    if not _steam_slots.acquire(blocking=False):
        raise _busy_error()
    _steam_job.active = True
    try:
        yield
    finally:
        _steam_job.active = False
        _steam_slots.release()


def _steam_get(url: str, params=None, timeout=20):
    """Steam'e sıralı ve aralıklı istek. 429'da bir süre engeller."""
    _check_blocked()
    with _steam_slot():
        if not _steam_lock.acquire(timeout=LOCK_WAIT_SECONDS):
            raise _busy_error()
        try:
            _check_blocked()      # sırada beklerken Steam engellemiş olabilir
            return _steam_request(url, params, timeout)
        finally:
            _steam_lock.release()


def _check_blocked():
    if time.time() < _state["blocked_until"]:
        wait = int(_state["blocked_until"] - time.time())
        raise InventoryError("rate_limited",
                             f"Steam çok fazla istek nedeniyle geçici olarak engelledi. {wait} sn sonra tekrar deneyin.",
                             429)


def _steam_request(url, params, timeout):
    gap = STEAM_GAP_SECONDS - (time.time() - _state["last_call"])
    if gap > 0:
        time.sleep(gap)
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
    except requests.RequestException as error:
        raise InventoryError("steam_error", f"Steam'e bağlanılamadı ({type(error).__name__}).", 502)
    finally:
        _state["last_call"] = time.time()
    if response.status_code == 429:
        _state["blocked_until"] = time.time() + RATE_LIMIT_BACKOFF
        raise InventoryError("rate_limited",
                             "Steam çok fazla istek nedeniyle geçici olarak engelledi. Birkaç dakika sonra tekrar deneyin.",
                             429)
    return response


def _xml_tag(text: str, tag: str):
    match = re.search(rf"<{tag}>\s*(?:<!\[CDATA\[(.*?)\]\]>|([^<]*))\s*</{tag}>", text, re.S)
    if not match:
        return None
    return (match.group(1) if match.group(1) is not None else match.group(2) or "").strip() or None


def resolve_steam_id(profile: str) -> str:
    """SteamID64, profil bağlantısı veya özel URL adından SteamID64 bulur."""
    text = (profile or "").strip()
    if not text:
        raise InventoryError("bad_input", "Steam profil bağlantısı veya SteamID64 girin.")
    if _ID64_RE.match(text):
        return text
    match = _PROFILE_RE.search(text)
    if match:
        return match.group(1)
    match = _VANITY_RE.search(text)
    vanity = match.group(1) if match else (text if _VANITY_PLAIN_RE.match(text) else None)
    if not vanity:
        raise InventoryError("bad_input",
                             "Bu bir Steam profili gibi görünmüyor. Örnek: steamcommunity.com/id/kullaniciadi veya 7656119…")
    vanity_key = vanity.lower()
    with get_connection() as conn:
        row = conn.execute("SELECT steam_id FROM steam_vanity_cache WHERE vanity = ?", (vanity_key,)).fetchone()
    if row:
        return row["steam_id"]
    response = _steam_get(STEAM_VANITY_XML.format(name=vanity))
    sid = _xml_tag(response.text, "steamID64") if response.ok else None
    if not sid or not _ID64_RE.match(sid):
        raise InventoryError("not_found", f"'{vanity}' adlı bir Steam profili bulunamadı.", 404)
    with get_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO steam_vanity_cache (vanity, steam_id, fetched_at) VALUES (?, ?, ?)",
                     (vanity_key, sid, _now_text()))
    return sid


def _profile_info(sid: str) -> dict:
    try:
        response = _steam_get(STEAM_PROFILE_XML.format(sid=sid), timeout=15)
    except InventoryError as error:
        if error.code == "rate_limited":
            raise
        return {}
    if not response.ok:
        return {}
    text = response.text
    return {
        "persona": _xml_tag(text, "steamID"),
        "avatar": _xml_tag(text, "avatarMedium"),
        "privacy": _xml_tag(text, "privacyState"),
    }


def _tag(desc: dict, category: str):
    for t in desc.get("tags") or []:
        if t.get("category") == category:
            return t
    return {}


GROUP_OF_TYPE = {
    "Knife": "knife", "Gloves": "gloves", "Rifle": "rifle", "Sniper Rifle": "rifle",
    "Pistol": "pistol", "SMG": "smg", "Shotgun": "heavy", "Machinegun": "heavy",
    "Container": "case", "Sticker": "sticker", "Agent": "agent", "Patch": "sticker",
    "Graffiti": "other", "Music Kit": "other", "Collectible": "other", "Key": "other",
    "Pass": "other", "Tool": "other", "Equipment": "other",
}


def _fetch_inventory(sid: str):
    """Steam'den envanteri çeker (en fazla 2 sayfa x 2000). (assets, descs, props) döner.
    props: Steam verirse assetid -> float/desen (asset_properties)."""
    assets, descs, props = [], {}, {}
    params = {"l": "english", "count": 2000}
    for _ in range(2):
        response = _steam_get(STEAM_INVENTORY_URL.format(sid=sid), params=params)
        if response.status_code in (401, 403):
            raise InventoryError("private", "Bu oyuncunun envanteri gizli. Sadece herkese açık envanterler analiz edilebilir.", 403)
        if response.status_code == 404:
            raise InventoryError("not_found", "Bu profilin CS2 envanteri bulunamadı.", 404)
        if response.status_code >= 500 or response.status_code == 400:
            raise InventoryError("steam_error", f"Steam şu an yanıt vermiyor (HTTP {response.status_code}).", 502)
        try:
            data = response.json()
        except ValueError:
            raise InventoryError("steam_error", "Steam'den beklenmeyen yanıt geldi.", 502)
        if not data:
            raise InventoryError("private", "Bu oyuncunun envanteri gizli. Sadece herkese açık envanterler analiz edilebilir.", 403)
        if data.get("success") not in (1, True):
            raise InventoryError("steam_error", "Steam envanteri döndürmedi.", 502)
        assets.extend(data.get("assets") or [])
        for d in data.get("descriptions") or []:
            descs[(d.get("classid"), d.get("instanceid"))] = d
        props.update(insights.asset_props(data))
        if data.get("more_items") and data.get("last_assetid"):
            params = {**params, "start_assetid": data["last_assetid"]}
        else:
            break
    return assets, descs, props


def _value_inventory(assets, descs, props=None):
    props = props or {}
    grouped = {}
    extra = {}   # ad -> (açıklama bilgisi, floatlar, desenler)
    for a in assets:
        d = descs.get((a.get("classid"), a.get("instanceid")))
        if not d:
            continue
        name = d.get("market_hash_name") or d.get("name") or "?"
        amount = int(a.get("amount") or 1)
        g = grouped.get(name)
        if g is None:
            type_tag = _tag(d, "Type")
            rarity = _tag(d, "Rarity")
            g = grouped[name] = {
                "market_hash_name": name,
                "name": d.get("name") or name,
                "count": 0,
                "type": type_tag.get("localized_tag_name") or d.get("type"),
                "group": GROUP_OF_TYPE.get(type_tag.get("localized_tag_name") or "", "other"),
                "image": STEAM_IMAGE.format(icon=d["icon_url"]) if d.get("icon_url") else None,
                "rarity_color": ("#" + rarity["color"]) if rarity.get("color") else None,
                "marketable": bool(d.get("marketable")),
                "tradable": bool(d.get("tradable")),
            }
            extra[name] = (insights.describe(d), [], [])
        g["count"] += amount
        info, floats, patterns = extra[name]
        p = props.get(str(a.get("assetid") or ""))
        if p:
            floats.append(p.get("float"))
            patterns.append(p.get("pattern"))
        # Aynı ada sahip ama farklı çıkartmalı/kilitli kopyalar: bilgileri birleştir
        if info is not None and g["count"] > amount:
            more = insights.describe(d)
            for sticker in more["stickers"]:
                if sticker not in info["stickers"]:
                    info["stickers"].append(sticker)
            if more["trade_lock"] and (not info["trade_lock"] or more["trade_lock"] > info["trade_lock"]):
                info["trade_lock"] = more["trade_lock"]

    items = []
    for g in grouped.values():
        row = _market_row(g["market_hash_name"]) if g["marketable"] else None
        approx = False
        if row is None and g["marketable"]:
            row, approx = _version_row(g["market_hash_name"], None)
        price = (row or {}).get("price")
        g.update({
            "price_approx": approx,
            "price": price,
            "total": round(price * g["count"], 2) if price else None,
            "change_7d": (row or {}).get("change_7d"),
            "signal": ((row or {}).get("signal") or {}).get("key"),
            "in_market": row is not None and g["group"] != "case" and not approx,
            "is_case": row is not None and g["group"] == "case",
        })
        info, floats, patterns = extra[g["market_hash_name"]]
        insights.enrich_item(g, row, info, floats, patterns)
        items.append(g)
    items.sort(key=lambda i: (-(i["total"] or 0), i["market_hash_name"]))

    priced = [i for i in items if i["total"]]
    total = round(sum(i["total"] for i in priced), 2)
    w = sum(i["total"] * i["change_7d"] for i in priced if i["change_7d"] is not None)
    wbase = sum(i["total"] for i in priced if i["change_7d"] is not None)
    groups = {}
    for i in priced:
        gr = groups.setdefault(i["group"], {"group": i["group"], "value": 0.0, "count": 0})
        gr["value"] += i["total"]
        gr["count"] += i["count"]
    breakdown = sorted(({**g, "value": round(g["value"], 2),
                         "share": round(g["value"] / total * 100, 1) if total else 0}
                        for g in groups.values()), key=lambda g: -g["value"])
    return {
        "items": items,
        "total_value": total,
        "change_7d": round(w / wbase, 2) if wbase else None,
        "item_count": sum(i["count"] for i in items),
        "unique_count": len(items),
        "priced_count": sum(i["count"] for i in priced),
        "unpriced_count": sum(i["count"] for i in items if not i["total"]),
        "breakdown": breakdown,
        "portfolio": insights.portfolio(items),
        "has_floats": bool(props),
    }


def _cache_get(sid: str):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM pro_inventory_cache WHERE steam_id = ?", (sid,)).fetchone()
    return dict(row) if row else None


def _cache_put(sid: str, status: str, payload):
    with get_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO pro_inventory_cache (steam_id, status, fetched_at, payload) VALUES (?, ?, ?, ?)",
                     (sid, status, _now_text(), json.dumps(payload, ensure_ascii=False)))


def _pro_for(sid: str):
    for p in PROS:
        if p.get("steam_id") == sid:
            return {"id": p["id"], "name": p["name"], "team": p["team"]}
    return None


def analyze_inventory(profile: str, refresh: bool = False) -> dict:
    sid = resolve_steam_id(profile)
    cached = _cache_get(sid)
    age = ma._age_minutes(cached["fetched_at"]) if cached else None

    if cached and age is not None and age >= 0:
        ttl = CACHE_MINUTES_OK if cached["status"] == "ok" else CACHE_MINUTES_PRIVATE
        too_soon = age * 60 < FORCE_MIN_SECONDS
        if age < ttl and (not refresh or too_soon):
            return _finish(sid, cached)

    try:
        with _steam_slot():
            profile_info = _profile_info(sid)
            assets, descs, props = _fetch_inventory(sid)
    except InventoryError as error:
        if error.code == "rate_limited" and cached and cached["status"] == "ok":
            result = _finish(sid, cached)
            result["stale"] = True
            result["notice"] = error.message
            return result
        if error.code in ("private", "not_found"):
            _cache_put(sid, error.code, {"code": error.code, "message": error.message})
        raise

    payload = {"profile": profile_info, "assets": assets,
               "descriptions": list(descs.values()), "props": props}
    _cache_put(sid, "ok", payload)
    return _finish(sid, {"status": "ok", "fetched_at": _now_text(), "payload": json.dumps(payload)})


def _finish(sid: str, cached: dict) -> dict:
    payload = json.loads(cached.get("payload") or "{}")
    if cached["status"] != "ok":
        raise InventoryError(payload.get("code") or cached["status"],
                             payload.get("message") or "Envanter alınamadı.",
                             403 if cached["status"] == "private" else 404)
    _ensure_prices()
    descs = {(d.get("classid"), d.get("instanceid")): d for d in payload.get("descriptions") or []}
    valued = _value_inventory(payload.get("assets") or [], descs, payload.get("props") or {})
    insights.record_value(sid, valued["total_value"], valued["item_count"])
    return {
        "steam_id": sid,
        "profile": payload.get("profile") or {},
        "profile_url": f"https://steamcommunity.com/profiles/{sid}",
        "pro": _pro_for(sid),
        "fetched_at": cached["fetched_at"],
        "stale": False,
        **valued,
        "value_history": insights.value_history(sid),
    }
