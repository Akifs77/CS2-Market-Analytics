"""Skin listesi, ekleme/silme, fiyat geçmişi ve Steam fiyatı uç noktaları."""

from fastapi import APIRouter, HTTPException, BackgroundTasks, Request
from fastapi.responses import JSONResponse, Response
from datetime import datetime, timezone, timedelta
import gzip
import sqlite3
import requests

import analysis
import steam_history

from .. import config
from ..config import DISPLAY_STALE_MINUTES, KEEP_STEAM_HOURS, NO_MARKET_RECHECK_HOURS
from .. import speed
from ..db import estimate_days, get_connection, load_item_series
from .. import skinport_fallback
from ..pricing import _hours_since, check_price_alerts, get_cached_steam_price, get_steam_price, one_fetch, parse_price, save_daily_price
from ..schemas import CatalogItemCreate, ItemCreate, ItemId, PriceHistoryCreate

router = APIRouter()


def _daily_change_text(conn, item_id, current_price, is_estimate=False):
    """Dünkü gerçek fiyata göre değişim; karşılaştıracak dünkü fiyat yoksa None.

    Tahmini fiyat gerçek fiyatla karşılaştırılmaz: fark piyasadan değil tahminden gelir."""
    try:
        price = float(current_price or 0)
    except (TypeError, ValueError):
        return None
    if price <= 0 or is_estimate:
        return None
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    # Önce aynı ölçü (en ucuz ilan), yoksa Steam'in günlük satış fiyatı.
    row = conn.execute(
        "SELECT price FROM price_history WHERE item_id = ? AND source IS NULL "
        "AND substr(recorded_at, 1, 10) = ? ORDER BY recorded_at DESC LIMIT 1",
        (item_id, yesterday),
    ).fetchone() or conn.execute(
        "SELECT price FROM price_daily WHERE item_id = ? AND date = ?",
        (item_id, yesterday),
    ).fetchone()
    if not row or not row["price"]:
        return None
    return f"{(price - float(row['price'])) / float(row['price']) * 100:+.2f}%"


def _estimate_response(item_id, market_hash_name, est, reason):
    """Skinport tahminini kaydeder ve uç nokta cevabını hazırlar."""
    fetched = skinport_fallback.save(item_id, est)
    save_daily_price(item_id, est["price"], fetched, source="skinport")
    check_price_alerts(item_id, est["price"])
    text = f"${est['price']:,.2f}"
    return {
        "success": True,
        "item_id": item_id,
        "market_hash_name": market_hash_name,
        "lowest_price": text,
        "median_price": text,
        "volume": est.get("volume"),
        "cached": False,
        "stale": False,
        "source": "skinport_estimate",
        "reason": reason,
        "skinport_price": est["skinport_price"],
        "steam_ratio": est["ratio"],
        "fetched_at": fetched,
        "message": "Steam fiyatı alınamadı; bu fiyat Skinport'tan tahmin edildi."
    }


# --------------------------------------------------
# ANA SAYFA
# --------------------------------------------------


@router.get("/api")
def home():
    return {"message": "CS2 Market API is running!"}


# --------------------------------------------------
# ITEM İŞLEMLERİ
# --------------------------------------------------


def _moment(text):
    """ISO metni -> UTC zaman; okunamıyorsa None."""
    try:
        moment = datetime.fromisoformat(text)
    except (ValueError, TypeError):
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _listed_price(text):
    """Kayıtlı Steam fiyat metni -> sayı. Tek bozuk kayıt bütün listeyi düşürmesin."""
    try:
        return parse_price(str(text)) if text else None
    except HTTPException:
        return None


def _add_price_status(item_data: dict, now: datetime) -> dict:
    """fetched_at / steam_price / cache_source alanlarından tazelik bilgisi üretir."""

    fetched_at_text = item_data.get("fetched_at")
    steam_price = item_data.get("steam_price")

    has_market_price = (
        steam_price is not None
        and str(steam_price).strip() != ""
    )

    item_data["has_market_price"] = has_market_price
    item_data["price_age_minutes"] = None

    # Gösterilen fiyatın kayıt zamanı: önbellek boşsa (ör. sunucu yeni açıldı)
    # son günlük kayıt. Böylece eski fiyatın yaşı hiçbir durumda gizli kalmaz.
    updated_at = _moment(fetched_at_text if has_market_price else item_data.get("last_recorded_at"))
    item_data["price_updated_at"] = updated_at.isoformat() if updated_at else None
    item_data["data_age_minutes"] = (
        round(max((now - updated_at).total_seconds(), 0) / 60, 1) if updated_at else None
    )
    item_data.pop("last_recorded_at", None)

    if not fetched_at_text:
        item_data["price_source"] = "database"
        item_data["price_is_stale"] = True
        item_data["price_status"] = "database"
        return item_data

    item_data["price_source"] = "steam_cache"
    fetched_at = _moment(fetched_at_text)

    if fetched_at is None:
        item_data["price_is_stale"] = True
        item_data["price_status"] = "stale" if has_market_price else "no_market_data"
        return item_data

    age = now - fetched_at
    cache_duration = (
        timedelta(minutes=DISPLAY_STALE_MINUTES)
        if has_market_price
        else timedelta(hours=NO_MARKET_RECHECK_HOURS)
    )
    is_stale = age.total_seconds() < 0 or age >= cache_duration
    item_data["price_is_stale"] = is_stale

    if age.total_seconds() >= 0:
        item_data["price_age_minutes"] = round(age.total_seconds() / 60, 1)

    if not has_market_price:
        item_data["price_status"] = "no_market_data"
    elif item_data.get("cache_source") == "skinport":
        item_data["price_status"] = "skinport"
        item_data["price_source"] = "skinport_estimate"
    elif is_stale:
        item_data["price_status"] = "stale"
    else:
        item_data["price_status"] = "fresh"

    return item_data


def _load_items(where: str = "", params: tuple = ()) -> list[dict]:
    with get_connection() as conn:
        items = [dict(row) for row in conn.execute(f"""
            SELECT
                items.*,
                steam_cache.fetched_at AS fetched_at,
                steam_cache.lowest_price AS steam_price,
                steam_cache.source AS cache_source,
                (SELECT MAX(recorded_at) FROM price_history
                 WHERE price_history.item_id = items.id) AS last_recorded_at
            FROM items
            LEFT JOIN steam_cache
                ON items.id = steam_cache.item_id
            {where}
            ORDER BY items.id
        """, params)]
        for item in items:
            current = _listed_price(item["steam_price"]) or item.get("price")
            item["change"] = _daily_change_text(conn, item["id"], current, item["cache_source"] == "skinport")

    now = datetime.now(timezone.utc)
    return [_add_price_status(item, now) for item in items]


@router.get("/items")
def get_items():
    return _load_items()


@router.get("/items/{item_id}")
def get_item(item_id: ItemId):
    items = _load_items("WHERE items.id = ?", (item_id,))

    if not items:
        raise HTTPException(
            status_code=404,
            detail="Item bulunamadı"
        )

    item = items[0]
    # Sayfa, price_source "steam_cache" görünce yaşına bakmadan "canlı" yazar;
    # burada tazelik yalnızca price_status / price_is_stale ile bildirilir.
    item.pop("price_source", None)
    return item


@router.post("/items")
def create_item(item: ItemCreate):

    with get_connection() as conn:
        cursor = conn.execute("""
            INSERT INTO items (name, price, change)
            VALUES (?, ?, ?)
        """, (
            item.name,
            item.price,
            item.change
        ))

        new_id = cursor.lastrowid

        created_item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (new_id,)
        ).fetchone()

    return dict(created_item)


@router.post("/watchlist")
def add_catalog_item(item: CatalogItemCreate, background_tasks: BackgroundTasks):

    market_hash_name = f"{item.name} ({item.wear})"

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id
            FROM items
            WHERE market_hash_name = ?
        """, (market_hash_name,)).fetchone()

        if existing:
            raise HTTPException(
                status_code=409,
                detail="Bu skin ve aşınma seviyesi zaten takip listesinde."
            )

        cursor = conn.execute("""
            INSERT INTO items (
                name,
                price,
                change,
                wear,
                market_hash_name,
                image_url,
                weapon,
                rarity
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            item.name,
            0,
            "0.00%",
            item.wear,
            market_hash_name,
            item.image_url,
            item.weapon,
            item.rarity
        ))

        new_id = cursor.lastrowid

        created_item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (new_id,)
        ).fetchone()

    # Yeni skinin güncel fiyatını ve Steam geçmişini arka planda getir.
    background_tasks.add_task(bootstrap_new_item, new_id)

    return {
        "success": True,
        "message": "Skin takip listesine eklendi.",
        "item": dict(created_item),
        "history_import": (
            "started" if steam_history.has_cookie() else "no_cookie"
        )
    }


@router.put("/items/{item_id}")
def update_item(item_id: ItemId, item: ItemCreate):

    with get_connection() as conn:
        existing_item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

        if existing_item is None:
            raise HTTPException(
                status_code=404,
                detail="Item bulunamadı"
            )

        conn.execute("""
            UPDATE items
            SET name = ?, price = ?, change = ?
            WHERE id = ?
        """, (
            item.name,
            item.price,
            item.change,
            item_id
        ))

        updated_item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

    return dict(updated_item)


@router.delete("/items/{item_id}")
def delete_item(item_id: ItemId):

    with get_connection() as conn:
        existing_item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

        if existing_item is None:
            raise HTTPException(
                status_code=404,
                detail="Item bulunamadı"
            )

        conn.execute(
            "DELETE FROM price_history WHERE item_id = ?",
            (item_id,)
        )

        conn.execute(
            "DELETE FROM steam_cache WHERE item_id = ?",
            (item_id,)
        )

        conn.execute(
            "DELETE FROM price_alerts WHERE item_id = ?",
            (item_id,)
        )

        # Yeni tablolar: günlük geçmiş ve envanter kayıtları.
        conn.execute(
            "DELETE FROM price_daily WHERE item_id = ?",
            (item_id,)
        )

        conn.execute(
            "DELETE FROM inventory WHERE item_id = ?",
            (item_id,)
        )

        conn.execute(
            "DELETE FROM skinport_ratio WHERE item_id = ?",
            (item_id,)
        )

        conn.execute(
            "DELETE FROM items WHERE id = ?",
            (item_id,)
        )

    return {"message": "Item başarıyla silindi"}


# --------------------------------------------------
# FİYAT GEÇMİŞİ İŞLEMLERİ
# --------------------------------------------------


@router.get("/items/{item_id}/history")
def get_price_history(request: Request, item_id: ItemId):
    """Grafik için birleşik günlük seri (Steam geçmişi + canlı kayıtlar).

    source='estimate': Skinport'tan hesaplanan gün, grafikte ayrı çizilir.
    in_series=False: yalnızca grafikte görünür, değişim ve ortalama hesaplarına girmez."""

    # Binlerce nokta sıkıştırılmış JSON olarak saklanır: her istekte yeniden
    # çevrilip sıkıştırılmaz, bellekte de az yer tutar.
    packed = speed.remember_item(
        "history", item_id, (),
        lambda: gzip.compress(JSONResponse(_price_history(item_id)).body, compresslevel=6, mtime=0))
    headers = {"Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        return Response(packed, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(gzip.decompress(packed), media_type="application/json", headers=headers)


def _price_history(item_id: int) -> list[dict]:
    _, series = load_item_series(item_id)
    estimates = estimate_days(item_id)
    used = {point["date"].isoformat() for point in series}

    points = [
        {
            "recorded_at": point["date"].isoformat() + "T00:00:00+00:00",
            "price": round(point["price"], 2),
            "volume": point["volume"],
            "source": "estimate" if point["date"].isoformat() in estimates else point["source"],
            "in_series": True,
        }
        for point in series
    ] + [
        {"recorded_at": f"{day}T00:00:00+00:00", "price": round(price, 2), "volume": None,
         "source": "estimate", "in_series": False}
        for day, price in estimates.items() if day not in used
    ]
    return sorted(points, key=lambda p: p["recorded_at"])


@router.get("/items/{item_id}/analytics")
def get_item_analytics(item_id: ItemId, days: int = 30):

    if days < 1 or days > 10000:
        raise HTTPException(
            status_code=400,
            detail="Gün aralığı 1 ile 10000 arasında olmalı."
        )

    def compute():
        item, series = load_item_series(item_id)
        return {
            "item_id": item_id,
            "item_name": item["name"],
            **analysis.compute_metrics(series, days)
        }

    return speed.remember_item("analytics", item_id, (days,), compute)


@router.post("/items/{item_id}/history")
def add_price_history(
    item_id: ItemId,
    history: PriceHistoryCreate
):

    with get_connection() as conn:
        item = conn.execute(
            "SELECT id FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

        if item is None:
            raise HTTPException(
                status_code=404,
                detail="Item bulunamadı"
            )

        recorded_at = history.recorded_at

        if recorded_at.tzinfo is None:
            recorded_at = recorded_at.replace(tzinfo=timezone.utc)
        else:
            recorded_at = recorded_at.astimezone(timezone.utc)

        cursor = conn.execute("""
            INSERT INTO price_history
            (item_id, recorded_at, price)
            VALUES (?, ?, ?)
        """, (
            item_id,
            recorded_at.isoformat(),
            history.price
        ))

        new_record = conn.execute(
            "SELECT * FROM price_history WHERE id = ?",
            (cursor.lastrowid,)
        ).fetchone()

    return dict(new_record)


# --------------------------------------------------
# STEAM FİYAT ENDPOINT'İ
# --------------------------------------------------


@router.get("/items/{item_id}/steam-price")
def steam_price(item_id: ItemId):

    # Hazır fiyat varsa sıraya girmeden döner. Yoksa aynı skini aynı anda isteyen
    # ziyaretçilerden biri Steam'e gider, diğerleri onun yazdığı fiyatı okur.
    try:
        if get_cached_steam_price(item_id) is not None:
            return _steam_price(item_id)
        with one_fetch(f"item:{item_id}"):
            return _steam_price(item_id)
    except sqlite3.OperationalError as error:
        # Veritabanı o an yazılıyor: sayfa hata yerine kayıtlı fiyatla açılsın.
        print(f"[{item_id}] Fiyat kaydedilemedi: {error}")
        return {
            "success": True,
            "item_id": item_id,
            "market_hash_name": None,
            "lowest_price": None,
            "median_price": None,
            "volume": None,
            "cached": False,
            "stale": True,
            "source": "database_fallback",
            "fetched_at": None,
            "message": "Fiyat şu an yenileniyor. Kayıtlı fiyat gösteriliyor."
        }


def _steam_price(item_id: int):

    # 1. Item kontrolü
    with get_connection() as conn:
        item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Item bulunamadı"
        )

    # 2. Önce geçerli cache kontrolü
    cached_data = get_cached_steam_price(item_id)

    if cached_data is not None:

        if not cached_data.get("lowest_price"):
            return {
                "success": True,
                "item_id": item_id,
                "lowest_price": None,
                "median_price": None,
                "volume": None,
                "cached": True,
                "stale": False,
                "source": "no_market_data",
                "fetched_at": cached_data["fetched_at"],
                "message": "Steam Market üzerinde fiyat verisi bulunamadı."
            }

        if cached_data.get("lowest_price"):

            cached_numeric_price = parse_price(
                cached_data["lowest_price"]
            )

            save_daily_price(
                item_id,
                cached_numeric_price,
                cached_data.get("fetched_at"),
                source="skinport" if cached_data["source"] == "skinport_estimate" else None
            )

            # PRICE ALERT KONTROLÜ
            check_price_alerts(
                item_id,
                cached_numeric_price
            )

        return cached_data

    # 3. Steam Market adı
    market_hash_name = (
    item["market_hash_name"]
    if item["market_hash_name"]
    else f"{item['name']} (Field-Tested)"
)
    # 4. Steam'den fiyat almaya çalış
    try:
        data = get_steam_price(market_hash_name)

    except (HTTPException, requests.exceptions.RequestException):

        with get_connection() as conn:
            old_cache = conn.execute("""
                SELECT *
                FROM steam_cache
                WHERE item_id = ?
            """, (item_id,)).fetchone()

        # Birkaç saatlik gerçek Steam fiyatı, Skinport tahmininden daha doğrudur.
        has_old = old_cache is not None and old_cache["lowest_price"]
        old_age = _hours_since(old_cache["fetched_at"]) if has_old else None
        keep_old = (
            has_old
            and old_cache["source"] != "skinport"
            and old_age is not None
            and 0 <= old_age < KEEP_STEAM_HOURS
        )

        if not keep_old:
            est = skinport_fallback.estimate(item_id, market_hash_name)
            if est:
                return _estimate_response(item_id, market_hash_name, est, "steam_error")

        if has_old:

            return {
                "success": True,
                "item_id": item_id,
                "market_hash_name": market_hash_name,
                "lowest_price": old_cache["lowest_price"],
                "median_price": old_cache["median_price"],
                "volume": old_cache["volume"],
                "cached": True,
                "stale": True,
                "source": "old_cache",
                "fetched_at": old_cache["fetched_at"],
                "message": "Steam'e ulaşılamıyor. Son kayıtlı fiyat gösteriliyor."
            }

        return {
            "success": True,
            "item_id": item_id,
            "market_hash_name": market_hash_name,
            "lowest_price": None,
            "median_price": None,
            "volume": None,
            "cached": False,
            "stale": True,
            "source": "database_fallback",
            "fetched_at": None,
            "message": "Steam'e ulaşılamıyor. Veritabanındaki fiyat korunuyor."
        }

    # 5. Steam yanıtı başarılı ama fiyat yoksa
    if not data.get("lowest_price"):

        # Steam'de ilan yok (ör. Howl): Skinport'ta satılıyorsa oradaki fiyatı göster.
        est = skinport_fallback.estimate(item_id, market_hash_name)
        if est:
            return _estimate_response(item_id, market_hash_name, est, "no_listing")

        now_text = datetime.now(timezone.utc).isoformat()

        with get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO steam_cache
                (item_id, fetched_at, lowest_price, median_price, volume)
                VALUES (?, ?, ?, ?, ?)
            """, (
                item_id,
                now_text,
                None,
                None,
                None
            ))

        return {
            "success": True,
            "item_id": item_id,
            "market_hash_name": market_hash_name,
            "lowest_price": None,
            "median_price": None,
            "volume": None,
            "cached": False,
            "stale": False,
            "source": "no_market_data",
            "fetched_at": now_text,
            "message": "Steam Market üzerinde fiyat verisi bulunamadı."
        }

    # 6. Fiyatı sayıya çevir
    numeric_price = parse_price(data["lowest_price"])

    now = datetime.now(timezone.utc)
    now_text = now.isoformat()

    # 7. Veritabanını güncelle
    with get_connection() as conn:

        conn.execute("""
            INSERT OR REPLACE INTO steam_cache
            (item_id, fetched_at, lowest_price, median_price, volume)
            VALUES (?, ?, ?, ?, ?)
        """, (
            item_id,
            now_text,
            data.get("lowest_price"),
            data.get("median_price"),
            data.get("volume")
        ))

        conn.execute("""
            UPDATE items
            SET price = ?
            WHERE id = ?
        """, (
            numeric_price,
            item_id
        ))

    # Steam/Skinport oranını taze tut (Steam yanıt vermezse tahmin buna dayanır).
    try:
        skinport_fallback.learn_ratio(item_id, market_hash_name, numeric_price)
    except Exception as error:
        print(f"[{item_id}] Skinport oranı yenilenemedi: {error}")

    # Her UTC gününde tek kayıt
    save_daily_price(
        item_id,
        numeric_price,
        now_text
    )

    # PRICE ALERT KONTROLÜ
    check_price_alerts(
        item_id,
        numeric_price
    )

    return {
        "success": True,
        "item_id": item_id,
        "market_hash_name": market_hash_name,
        "lowest_price": data.get("lowest_price"),
        "median_price": data.get("median_price"),
        "volume": data.get("volume"),
        "cached": False,
        "stale": False,
        "source": "steam_live",
        "fetched_at": now_text,
        "message": "Steam fiyatı başarıyla güncellendi."
    }


# ---------- 1) Yeni skin: fiyat + geçmiş ----------


def bootstrap_new_item(item_id: int):
    """/watchlist'e eklenen skinin fiyatını ve Steam geçmişini getirir."""

    try:
        steam_price(item_id)
    except Exception as error:
        print(f"[{item_id}] İlk fiyat alınamadı: {error}")

    if not steam_history.has_cookie():
        print(f"[{item_id}] .env çerezi yok, geçmiş aktarılmadı.")
        return

    try:
        results = steam_history.import_items([item_id], db_path=config.DB_PATH)
        print(f"[{item_id}] Geçmiş aktarımı: {results}")
    except Exception as error:
        print(f"[{item_id}] Geçmiş aktarılamadı: {error}")
