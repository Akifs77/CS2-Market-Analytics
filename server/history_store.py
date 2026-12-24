"""Fiyat geçmişini kalıcı Postgres'te saklar (Render'ın diski her açılışta silinir).

Site SQLite (market.db) ile çalışmaya devam eder. DATABASE_URL varsa
(kullanıcı hesaplarıyla aynı Neon veritabanı):

    açılışta   tohum kopya kurulur, üstüne Postgres'teki kayıtlar eklenir
    saatte bir değişen günler Postgres'e yazılır
    kapanırken son durum bir kez daha yazılır

Saklananlar (sp_history tablosu, her satır sıkıştırılmış bir paket):
    items / all          takip listesi (id'leriyle) + yöneticinin sildikleri
    market / latest      son Skinport tablosu (tüm skinler, kasalar, Doppler fazları):
                         uyanan sunucu tohumdaki günler öncesinin fiyatını göstermesin
    ratios / all         takip edilen skinlerin Steam / Skinport oranı
    prices / 2026-12     price_history, ay ay
    snap / 2026-12-22    market_snap_daily, gün gün (~8.000 satır tek pakette)

Kişisel veri (alarm, envanter) buraya yazılmaz.

Güvenlik kuralı: Postgres'teki paket bu süreçte hiç okunmadıysa ya da biz
okuduktan sonra değiştiyse (açılışta bağlantı kurulamadı, eski sunucu
kapanırken yazdı...) üstüne yazmadan önce yereldeki veriyle birleştirilir.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import accounts, config

SAVE_SECONDS = 60 * 60
FIRST_SAVE_SECONDS = 5 * 60        # açılıştan sonra ilk fiyat turu bitsin
SHUTDOWN_SECONDS = 20              # Render kapanışta 30 sn verir
# Açılışta geri yüklenen gün sayısı. Daha eskisi Postgres'te durmaya devam eder.
RESTORE_DAYS = int(os.environ.get("CS2_HISTORY_DAYS", "365") or 365)

ITEM_COLUMNS = ("name", "price", "change", "wear", "market_hash_name",
                "image_url", "weapon", "rarity")
# Silinen skinle birlikte temizlenen tablolar.
ITEM_TABLES = ("price_history", "steam_cache", "price_alerts", "price_daily",
               "inventory", "skinport_ratio")

# Takip listesi numarasının (items.id) geçtiği diğer tablolar.
ITEM_ID_TABLES = ITEM_TABLES + ("notification_history",)

# Son piyasa tablosu: her yenilemede baştan yazılan tablolar ve zaman damgaları.
MARKET_KEY = ("market", "latest")
RATIO_COLUMNS = ("ratio", "steam_ref", "skinport_ref", "steam_last_date", "computed_at")
MARKET_TABLES = ("market_items", "case_items", "skin_versions")
MARKET_META = ("market_fetched_at", "case_fetched_at")

_lock = threading.Lock()
_seen: dict[tuple, str] = {}       # (tür, parça) -> bu süreçte okunan/yazılan özet
_known_items: set[str] = set()     # son okunan/yazılan takip listesi
_state = {"days_restored": False, "saved_at": None, "error": None}


def enabled() -> bool:
    """Postgres varsa açık. CS2_HISTORY_SYNC=0 kapatır; =1 yerelde accounts.db ile dener."""
    flag = os.environ.get("CS2_HISTORY_SYNC", "").strip()
    return flag != "0" and (bool(accounts.DATABASE_URL) or flag == "1")


def status() -> dict:
    return {"enabled": enabled(), "restored": _state["days_restored"],
            "saved_at": _state["saved_at"], "error": _state["error"]}


# --------------------------------------------------
# BAĞLANTILAR VE PAKETLER
# --------------------------------------------------

@contextmanager
def _local():
    # Piyasa yenilemesi aynı anda yazıyor olabilir: uzun bekleme süresi.
    conn = sqlite3.connect(config.DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def _remote():
    with accounts._connect() as conn:
        blob = "BYTEA" if conn.pg else "BLOB"
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS sp_history (
                kind TEXT NOT NULL,
                part TEXT NOT NULL,
                digest TEXT NOT NULL,
                data {blob} NOT NULL,
                updated_at BIGINT NOT NULL,
                PRIMARY KEY (kind, part)
            )
        """)
        yield conn


def _pack(value) -> tuple[str, bytes]:
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest(), gzip.compress(raw, 6, mtime=0)


def _index(remote) -> dict[tuple, str]:
    rows = remote.execute("SELECT kind, part, digest FROM sp_history").fetchall()
    return {(r[0], r[1]): r[2] for r in rows}


def _fetch(remote, key):
    row = remote.one("SELECT digest, data FROM sp_history WHERE kind = ? AND part = ?", key)
    return (row[0], json.loads(gzip.decompress(bytes(row[1])))) if row else (None, None)


def _put(remote, key, digest: str, data: bytes) -> None:
    remote.execute("""
        INSERT INTO sp_history (kind, part, digest, data, updated_at) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (kind, part) DO UPDATE SET
            digest = excluded.digest, data = excluded.data, updated_at = excluded.updated_at
    """, (*key, digest, data, int(time.time())))


# --------------------------------------------------
# YERELDEN OKU
# --------------------------------------------------

def _item_ids(conn) -> dict[str, int]:
    """Takip edilen skinin kalıcı anahtarı (market adı) -> yerel id."""
    return {r["market_hash_name"] or r["name"]: r["id"]
            for r in conn.execute("SELECT id, name, market_hash_name FROM items ORDER BY id DESC")}


def _last_item_id(conn) -> int:
    """Şimdiye kadar verilmiş en büyük skin numarası (silinmiş olsa bile)."""
    row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'items'").fetchone()
    return row[0] if row else 0


def _market_time(conn) -> str:
    try:
        row = conn.execute("SELECT value FROM market_meta WHERE key = 'market_fetched_at'").fetchone()
    except sqlite3.OperationalError:
        return ""
    return (row[0] if row else "") or ""


def _read_market(conn) -> dict:
    tables = {}
    for table in MARKET_TABLES:
        try:
            cursor = conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2")
        except sqlite3.OperationalError:
            continue                        # tablo bu kurulumda yok
        tables[table] = {"columns": [c[0] for c in cursor.description],
                         "rows": [list(r) for r in cursor]}
    marks = ", ".join("?" * len(MARKET_META))
    meta = {r[0]: r[1] for r in conn.execute(
        f"SELECT key, value FROM market_meta WHERE key IN ({marks}) ORDER BY key", MARKET_META)}
    return {"meta": meta, "tables": tables}


def _read(conn, key, deleted=()):
    kind, part = key
    if kind == "items":
        rows = conn.execute(f"SELECT {', '.join(ITEM_COLUMNS)} FROM items ORDER BY id").fetchall()
        # "ids" ve "next" sonradan eklendi; eski paketlerde yoktur.
        return {"items": [list(r) for r in rows], "deleted": sorted(deleted),
                "ids": [r[0] for r in conn.execute("SELECT id FROM items ORDER BY id")],
                "next": _last_item_id(conn)}
    if kind == "market":
        return _read_market(conn)
    if kind == "ratios":
        names = {i: k for k, i in _item_ids(conn).items()}
        rows = conn.execute(f"SELECT item_id, {', '.join(RATIO_COLUMNS)} FROM skinport_ratio ORDER BY item_id")
        return [[names[r[0]], *tuple(r)[1:]] for r in rows if r[0] in names]
    if kind == "prices":
        names = {i: k for k, i in _item_ids(conn).items()}
        rows = conn.execute("""
            SELECT item_id, recorded_at, price, source FROM price_history
            WHERE substr(recorded_at, 1, 7) = ? ORDER BY item_id, recorded_at, id
        """, (part,)).fetchall()
        return [[names[r[0]], r[1], r[2], r[3]] for r in rows if r[0] in names]
    return [list(r) for r in conn.execute("""
        SELECT market_hash_name, price, volume FROM market_snap_daily
        WHERE date = ? ORDER BY market_hash_name
    """, (part,))]


# --------------------------------------------------
# YERELE EKLE
# --------------------------------------------------

def _raise_last_item_id(conn, last: int) -> None:
    """Silinmiş skinin numarası yeni eklenen skine verilmesin."""
    if last > _last_item_id(conn):
        conn.execute("DELETE FROM sqlite_sequence WHERE name = 'items'")
        conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('items', ?)", (last,))


def _restore_ids(conn, items, stored_ids) -> None:
    """Yereldeki skinlere saklanan numaralarını geri verir (yalnızca açılışta).

    Saklanan numara, depoda hiç olmayan yerel bir skindeyse (yeni tohumla gelmiş)
    o skin sona, kullanılmamış bir numaraya taşınır."""
    local = _item_ids(conn)
    target = {}
    for row, stored_id in zip(items, stored_ids):
        item = dict(zip(ITEM_COLUMNS, row))
        key = item["market_hash_name"] or item["name"]
        if stored_id is not None:
            target.setdefault(key, stored_id)

    moves = {local[key]: new for key, new in target.items() if key in local and local[key] != new}
    wanted = set(target.values())
    occupied = [r[0] for r in conn.execute("SELECT id FROM items ORDER BY id")]
    keeps = {local[key] for key in target if key in local}
    free = max([_last_item_id(conn), *occupied, *wanted], default=0) + 1
    for item_id in occupied:
        if item_id in wanted and item_id not in keeps:
            moves[item_id] = free
            free += 1
    if not moves:
        return

    # Önce hepsi eksi numaraya, sonra yerine: yer değiştirenler çakışmasın.
    for old, new in [(o, -o) for o in moves] + [(-o, n) for o, n in moves.items()]:
        conn.execute("UPDATE items SET id = ? WHERE id = ?", (new, old))
        for table in ITEM_ID_TABLES:
            try:
                conn.execute(f"UPDATE {table} SET item_id = ? WHERE item_id = ?", (new, old))
            except sqlite3.OperationalError:
                pass                       # tablo bu kurulumda yok
    _raise_last_item_id(conn, free - 1)


def _apply_market(conn, value) -> None:
    """Yalnızca depodaki tablo yereldekinden yeniyse yazar; taze veriyi ezmez."""
    if not value.get("meta", {}).get("market_fetched_at"):
        return
    conn.execute("BEGIN IMMEDIATE")        # karşılaştırma ile yazma arasına yenileme girmesin
    if value["meta"]["market_fetched_at"] <= _market_time(conn):
        return
    for table in MARKET_TABLES:
        stored = value.get("tables", {}).get(table)
        if not stored or not stored["rows"]:
            continue
        known = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if not known or not set(stored["columns"]) <= known:
            continue                        # tablo yapısı değişmiş
        conn.execute(f"DELETE FROM {table}")
        conn.executemany(f"INSERT INTO {table} ({', '.join(stored['columns'])}) "
                         f"VALUES ({', '.join('?' * len(stored['columns']))})", stored["rows"])
    conn.executemany("INSERT OR REPLACE INTO market_meta (key, value) VALUES (?, ?)",
                     [(k, v) for k, v in value["meta"].items() if k in MARKET_META])


def _apply_items(conn, value, remote_wins: bool) -> None:
    ids = _item_ids(conn)
    for key in value.get("deleted", []):
        if key not in ids:
            continue
        for table in ITEM_TABLES:
            try:
                conn.execute(f"DELETE FROM {table} WHERE item_id = ?", (ids[key],))
            except sqlite3.OperationalError:
                pass                       # tablo bu kurulumda yok
        conn.execute("DELETE FROM items WHERE id = ?", (ids[key],))

    # Ziyaretçinin alarmı ve envanteri tarayıcısında bu numarayla durur: silinen bir
    # skinden sonra numaralar kayarsa kayıtlar başka skini gösterirdi.
    stored_ids = value.get("ids") or [None] * len(value["items"])
    if remote_wins:
        _restore_ids(conn, value["items"], stored_ids)
        ids = _item_ids(conn)
    used = {r[0] for r in conn.execute("SELECT id FROM items")}
    if value.get("next"):
        _raise_last_item_id(conn, value["next"])

    for row, stored_id in zip(value["items"], stored_ids):
        item = dict(zip(ITEM_COLUMNS, row))
        item_id = ids.get(item["market_hash_name"] or item["name"])
        if item_id is None:
            if stored_id in used:
                stored_id = None            # numara bu arada başka skine verilmiş: yenisini al
            cursor = conn.execute(f"INSERT INTO items (id, {', '.join(ITEM_COLUMNS)}) "
                                  f"VALUES (?, {', '.join('?' * len(ITEM_COLUMNS))})", (stored_id, *row))
            used.add(cursor.lastrowid)
        elif remote_wins:
            conn.execute(f"UPDATE items SET {', '.join(c + ' = ?' for c in ITEM_COLUMNS)} "
                         "WHERE id = ?", (*row, item_id))


def _apply_prices(conn, value, remote_wins: bool) -> None:
    """Gün gün birleştirir. Gerçek Steam fiyatı tahmine her zaman üstün gelir."""
    ids = _item_ids(conn)
    days: dict[tuple, list] = {}
    for key, recorded_at, price, source in value:
        if key in ids:
            days.setdefault((ids[key], recorded_at[:10]), []).append((recorded_at, price, source))

    for (item_id, day), rows in days.items():
        local = conn.execute("""
            SELECT source FROM price_history WHERE item_id = ? AND substr(recorded_at, 1, 10) = ?
        """, (item_id, day)).fetchall()
        if local:
            local_real = any(not r["source"] for r in local)
            remote_real = any(not r[2] for r in rows)
            if not (remote_real if remote_real != local_real else remote_wins):
                continue
            conn.execute("DELETE FROM price_history WHERE item_id = ? AND substr(recorded_at, 1, 10) = ?",
                         (item_id, day))
        conn.executemany("INSERT INTO price_history (item_id, recorded_at, price, source) "
                         "VALUES (?, ?, ?, ?)", [(item_id, *r) for r in rows])


def _apply_ratios(conn, value) -> None:
    """Oran, Steam'in son cevap verdiği günlerden kalır. Her açılışta bugünkü Skinport
    fiyatıyla yeniden hesaplanırsa o günden beri olan fiyat değişimi silinirdi."""
    ids = _item_ids(conn)
    local = {r["item_id"]: r["steam_last_date"] or "" for r in conn.execute(
        "SELECT item_id, steam_last_date FROM skinport_ratio")}
    for key, *row in value:
        stored = dict(zip(RATIO_COLUMNS, row))
        if key in ids and (stored["steam_last_date"] or "") >= local.get(ids[key], ""):
            conn.execute(f"INSERT OR REPLACE INTO skinport_ratio (item_id, {', '.join(RATIO_COLUMNS)}) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (ids[key], *row))


def _apply(conn, key, value, remote_wins: bool) -> None:
    kind, part = key
    if kind == "items":
        _apply_items(conn, value, remote_wins)
    elif kind == "prices":
        _apply_prices(conn, value, remote_wins)
    elif kind == "ratios":
        _apply_ratios(conn, value)
    elif kind == "market":
        _apply_market(conn, value)
    elif kind == "snap":
        conn.executemany(
            f"INSERT OR {'REPLACE' if remote_wins else 'IGNORE'} INTO market_snap_daily "
            "(market_hash_name, date, price, volume) VALUES (?, ?, ?, ?)",
            [(name, part, price, volume) for name, price, volume in value])


def _pull(remote, key, remote_wins: bool):
    """Uzaktaki paketi yerele işler; okunan içeriği döndürür."""
    digest, value = _fetch(remote, key)
    if value is None:
        return None
    with _local() as conn:
        _apply(conn, key, value, remote_wins)
        if key[0] == "items":
            _known_items.clear()
            _known_items.update(_item_ids(conn))
    _seen[key] = digest
    return value


def _failed(what: str, error: Exception) -> None:
    # Hata metninde bağlantı adresi olabilir: yalnızca türü yazılır.
    _state["error"] = type(error).__name__
    print(f"Kalıcı geçmiş {what}: {type(error).__name__}")


# --------------------------------------------------
# GERİ YÜKLE
# --------------------------------------------------

def restore_core() -> bool:
    """Açılışta, site cevap vermeden önce: takip listesi ve fiyat kayıtları (küçük)."""
    if not enabled():
        return False
    try:
        with _lock, _remote() as remote:
            keys = [k for k in _index(remote) if k[0] in ("items", "prices", "ratios")]
            for key in sorted(keys):       # items önce: fiyatlar skin id'sine bağlanır
                _pull(remote, key, remote_wins=True)
        print(f"Kalıcı geçmiş: {len(keys)} fiyat paketi geri yüklendi.")
        return True
    except Exception as error:  # noqa: BLE001 - site yine de açılmalı
        _failed("okunamadı", error)
        return False


def restore_market() -> bool:
    """Açılıştan hemen sonra, arka planda: son piyasa tablosu.

    Tohumdaki tablo günler öncesinden kalmadır; Skinport cevap verene kadar (ya da
    vermezse) ziyaretçi en son kaydedilen fiyatları görür."""
    if not enabled():
        return False
    try:
        with _lock, _remote() as remote:
            if MARKET_KEY in _seen or MARKET_KEY not in _index(remote):
                return False
            with _local() as conn:
                before = _market_time(conn)
            _pull(remote, MARKET_KEY, remote_wins=False)
            with _local() as conn:
                newer = _market_time(conn) > before
        if newer:
            print("Kalıcı geçmiş: son piyasa tablosu geri yüklendi.")
        return newer
    except Exception as error:  # noqa: BLE001
        _failed("okunamadı", error)
        return False


def restore_days() -> bool:
    """Arka planda: günlük piyasa kayıtları, en yeniden eskiye."""
    if not enabled() or _state["days_restored"]:
        return _state["days_restored"]
    try:
        oldest = (datetime.now(timezone.utc).date() - timedelta(days=RESTORE_DAYS)).isoformat()
        with _remote() as remote:
            keys = sorted((k for k in _index(remote)
                           if k[0] == "snap" and k[1] >= oldest and k not in _seen), reverse=True)
            for key in keys:
                # Kilit gün gün alınır: uzun süren geri yükleme sırasında sunucu
                # kapanırsa son kayıt (save) beklemeden yazılabilsin.
                with _lock:
                    if key not in _seen:
                        _pull(remote, key, remote_wins=False)   # bu arada yazılan bugün korunur
                time.sleep(0.05)                        # ziyaretçilere de işlemci kalsın
        _state["days_restored"] = True
        print(f"Kalıcı geçmiş: {len(keys)} günlük piyasa kaydı geri yüklendi.")
        return True
    except Exception as error:  # noqa: BLE001
        _failed("okunamadı", error)
        return False


# --------------------------------------------------
# KAYDET
# --------------------------------------------------

def _local_keys(conn) -> list[tuple]:
    keys = [("items", "all")]
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'skinport_ratio'").fetchone():
        keys.append(("ratios", "all"))
    keys += [("prices", r[0]) for r in conn.execute(
        "SELECT DISTINCT substr(recorded_at, 1, 7) FROM price_history ORDER BY 1")]
    keys += [("snap", r[0]) for r in conn.execute(
        "SELECT DISTINCT date FROM market_snap_daily ORDER BY 1")]
    if _market_time(conn):
        keys.append(MARKET_KEY)            # en büyük paket: kapanışta en sona kalsın
    return keys


def _can_change(key, today) -> bool:
    """Geçmiş gün ve aylar artık değişmez; her seferinde yeniden okunmaz."""
    kind, part = key
    yesterday = (today - timedelta(days=1)).isoformat()
    return kind in ("items", "ratios", "market") or part >= (yesterday[:7] if kind == "prices" else yesterday)


def save(lock_timeout: float = 60) -> int:
    """Değişen paketleri Postgres'e yazar; yazılan paket sayısını döndürür."""
    if not enabled() or not _lock.acquire(timeout=lock_timeout):
        return 0
    try:
        today = datetime.now(timezone.utc).date()
        written = 0
        with _remote() as remote:
            index = _index(remote)
            with _local() as conn:
                keys = _local_keys(conn)
            for key in keys:
                stored = index.get(key)
                if stored and key in _seen and _seen[key] == stored and not _can_change(key, today):
                    continue
                if stored and _seen.get(key) != stored:
                    _pull(remote, key, remote_wins=False)

                deleted: set[str] = set()
                with _local() as conn:
                    if key[0] == "items":
                        current = set(_item_ids(conn))
                        if stored:
                            deleted = set(_fetch(remote, key)[1].get("deleted", []))
                        deleted = (deleted | _known_items) - current
                    value = _read(conn, key, deleted)
                digest, data = _pack(value)
                if digest != stored:
                    _put(remote, key, digest, data)
                    remote.raw.commit()
                    written += 1
                _seen[key] = digest
                if key[0] == "items":
                    _known_items.clear()
                    _known_items.update(current)
        _state["saved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _state["error"] = None
        return written
    except Exception as error:  # noqa: BLE001
        _failed("yazılamadı", error)
        return 0
    finally:
        _lock.release()


# --------------------------------------------------
# ARKA PLAN
# --------------------------------------------------

async def automatic_history_saver():
    if not enabled():
        return
    await asyncio.to_thread(restore_days)
    await asyncio.sleep(FIRST_SAVE_SECONDS)
    while True:
        await asyncio.to_thread(restore_days)      # açılışta başarısız olduysa yeniden dener
        count = await asyncio.to_thread(save)
        if count:
            print(f"Kalıcı geçmiş: {count} paket kaydedildi.")
        await asyncio.sleep(SAVE_SECONDS)


async def save_on_shutdown():
    if not enabled():
        return
    try:
        await asyncio.wait_for(asyncio.to_thread(save, 5), SHUTDOWN_SECONDS)
    except asyncio.TimeoutError:
        print("Kalıcı geçmiş: kapanışta kayıt zamanında bitmedi.")
