"""Skin listesi, ekleme/silme, fiyat geçmişi ve Steam fiyatı uç noktaları."""

from fastapi import APIRouter, HTTPException, BackgroundTasks
from datetime import datetime, timezone, timedelta
import requests

import analysis
import steam_history

from .. import config
from ..config import CACHE_MINUTES, NO_MARKET_RECHECK_HOURS
from .. import speed
from ..db import get_connection, load_item_series
from .. import skinport_fallback
from ..pricing import check_price_alerts, get_cached_steam_price, get_steam_price, parse_price, save_daily_price
from ..schemas import CatalogItemCreate, ItemCreate, PriceHistoryCreate

router = APIRouter()


def _daily_change_text(conn, item_id, current_price, stored_change):
    """Kayıtlı değişim yalnızca son yenilemeye göredir (çoğu zaman %0.00).
    Önceki günün fiyatı varsa günlük değişimi döndürür; yoksa kayıtlı değeri bırakır."""
    try:
        price = float(current_price or 0)
    except (TypeError, ValueError):
        return stored_change
    if price <= 0:
        return stored_change
    today = datetime.now(timezone.utc).date().isoformat()
    row = conn.execute(
        "SELECT price, date FROM price_daily WHERE item_id = ? AND date < ? ORDER BY date DESC LIMIT 1",
        (item_id, today),
    ).fetchone()
    if not row or not row["price"]:
        return stored_change
    # Bir haftadan eski bir kayda göre "günlük değişim" anlamsız olur.
    try:
        if (datetime.now(timezone.utc).date() - datetime.fromisoformat(row["date"]).date()).days > 7:
            return stored_change
    except ValueError:
        return stored_change
    return f"{(price - float(row['price'])) / float(row['price']) * 100:+.2f}%"


# --------------------------------------------------
# ANA SAYFA
# --------------------------------------------------


@router.get("/api")
def home():
    return {"message": "CS2 Market API is running!"}


# --------------------------------------------------
# ITEM İŞLEMLERİ
# --------------------------------------------------


@router.get("/items")
def get_items():

    with get_connection() as conn:
        items = conn.execute("""
            SELECT
                items.*,
                steam_cache.fetched_at AS fetched_at,
                steam_cache.lowest_price AS steam_price,
                steam_cache.source AS cache_source
            FROM items
            LEFT JOIN steam_cache
                ON items.id = steam_cache.item_id
            ORDER BY items.id
        """).fetchall()
        items = [dict(item) for item in items]
        for item in items:
            current = parse_price(item.get("steam_price")) if item.get("steam_price") else item.get("price")
            item["change"] = _daily_change_text(conn, item["id"], current, item.get("change"))

    result = []
    now = datetime.now(timezone.utc)

    for item in items:

        item_data = dict(item)
        fetched_at_text = item_data.get("fetched_at")
        steam_price = item_data.get("steam_price")

        has_market_price = (
            steam_price is not None
            and str(steam_price).strip() != ""
        )

        item_data["has_market_price"] = has_market_price
        item_data["price_age_minutes"] = None

        if not fetched_at_text:

            item_data["price_source"] = "database"
            item_data["price_is_stale"] = True
            item_data["price_status"] = "database"

        else:

            item_data["price_source"] = "steam_cache"

            try:

                fetched_at = datetime.fromisoformat(fetched_at_text)

                if fetched_at.tzinfo is None:
                    fetched_at = fetched_at.replace(
                        tzinfo=timezone.utc
                    )
                else:
                    fetched_at = fetched_at.astimezone(
                        timezone.utc
                    )

                age = now - fetched_at

                cache_duration = (
                    timedelta(minutes=CACHE_MINUTES)
                    if has_market_price
                    else timedelta(hours=NO_MARKET_RECHECK_HOURS)
                )

                is_stale = (
                    age.total_seconds() < 0
                    or age >= cache_duration
                )

                item_data["price_is_stale"] = is_stale

                if age.total_seconds() >= 0:
                    item_data["price_age_minutes"] = round(
                        age.total_seconds() / 60,
                        1
                    )

                if not has_market_price:
                    item_data["price_status"] = "no_market_data"

                elif is_stale:
                    item_data["price_status"] = "stale"

                elif item_data.get("cache_source") == "skinport":
                    item_data["price_status"] = "skinport"
                    item_data["price_source"] = "skinport_estimate"

                else:
                    item_data["price_status"] = "fresh"

            except (ValueError, TypeError):

                item_data["price_is_stale"] = True

                item_data["price_status"] = (
                    "stale" if has_market_price
                    else "no_market_data"
                )

        result.append(item_data)

    return result


@router.get("/items/{item_id}")
def get_item(item_id: int):
    with get_connection() as conn:
        item = conn.execute(
            "SELECT * FROM items WHERE id = ?",
            (item_id,)
        ).fetchone()

        if item is not None:
            item = dict(item)
            cached = conn.execute(
                "SELECT lowest_price FROM steam_cache WHERE item_id = ?", (item_id,)
            ).fetchone()
            current = parse_price(cached["lowest_price"]) if cached and cached["lowest_price"] else item.get("price")
            item["change"] = _daily_change_text(conn, item_id, current, item.get("change"))

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Item bulunamadı"
        )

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
def update_item(item_id: int, item: ItemCreate):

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
def delete_item(item_id: int):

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
            "DELETE FROM items WHERE id = ?",
            (item_id,)
        )

    return {"message": "Item başarıyla silindi"}


# --------------------------------------------------
# FİYAT GEÇMİŞİ İŞLEMLERİ
# --------------------------------------------------


@router.get("/items/{item_id}/history")
@speed.cached()
def get_price_history(item_id: int):
    """Grafik için birleşik günlük seri (Steam geçmişi + canlı kayıtlar)."""

    _, series = load_item_series(item_id)

    return [
        {
            "recorded_at": point["date"].isoformat() + "T00:00:00+00:00",
            "price": round(point["price"], 2),
            "volume": point["volume"],
            "source": point["source"],
        }
        for point in series
    ]


@router.get("/items/{item_id}/analytics")
def get_item_analytics(item_id: int, days: int = 30):

    if days < 1 or days > 10000:
        raise HTTPException(
            status_code=400,
            detail="Gün aralığı 1 ile 10000 arasında olmalı."
        )

    item, series = load_item_series(item_id)
    result = analysis.compute_metrics(series, days)

    return {
        "item_id": item_id,
        "item_name": item["name"],
        **result
    }


@router.post("/items/{item_id}/history")
def add_price_history(
    item_id: int,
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
def steam_price(item_id: int):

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
                cached_data.get("fetched_at")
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

        # Steam'e ulaşılamıyor (canlı sunucuda hep böyle): Skinport'tan hesapla.
        est = skinport_fallback.estimate(item_id, market_hash_name)
        if est:
            fetched = skinport_fallback.save(item_id, est)
            save_daily_price(item_id, est["price"], fetched)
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
                "skinport_price": est["skinport_price"],
                "steam_ratio": est["ratio"],
                "fetched_at": fetched,
                "message": "Steam'e ulaşılamadığı için fiyat Skinport'tan hesaplandı."
            }

        with get_connection() as conn:
            old_cache = conn.execute("""
                SELECT *
                FROM steam_cache
                WHERE item_id = ?
            """, (item_id,)).fetchone()

        if old_cache is not None and old_cache["lowest_price"]:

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

    # 7. Önceki fiyatla değişimi hesapla
    old_price = float(item["price"])

    if old_price > 0:

        percentage_change = (
            (numeric_price - old_price) / old_price
        ) * 100

        change_text = f"{percentage_change:+.2f}%"

    else:
        change_text = "0.00%"

    # 8. Veritabanını güncelle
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
            SET price = ?, change = ?
            WHERE id = ?
        """, (
            numeric_price,
            change_text,
            item_id
        ))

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
