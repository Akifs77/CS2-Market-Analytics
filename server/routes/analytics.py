"""Piyasa özeti, performans, genel bakış ve karşılaştırma uç noktaları."""

from fastapi import APIRouter, Depends, HTTPException
from datetime import datetime, timezone, timedelta
import statistics
import math

import analysis

from ..config import OVERVIEW_GAP_DAYS, OVERVIEW_SPARK_POINTS, OVERVIEW_STALE_DAYS
from .. import deploy, speed
from ..db import get_connection, load_item_series
from ..pricing import parse_price
from ..schemas import MAX_ID

router = APIRouter()


# --------------------------------------------------
# ANALYTICS SUMMARY
# --------------------------------------------------


@router.get("/analytics/summary")
def get_analytics_summary():

    with get_connection() as conn:

        total_items = conn.execute("""
            SELECT COUNT(*) FROM items
        """).fetchone()[0]

        price_records = conn.execute("""
            SELECT
                items.name,
                steam_cache.lowest_price,
                steam_cache.fetched_at
            FROM items
            INNER JOIN steam_cache
                ON items.id = steam_cache.item_id
            WHERE steam_cache.lowest_price IS NOT NULL
              AND TRIM(steam_cache.lowest_price) != ''
        """).fetchall()

    valid_items = []

    for record in price_records:

        try:
            price = parse_price(record["lowest_price"])
        except HTTPException:      # okunamayan tek kayıt özeti düşürmesin
            continue

        if price is not None and price > 0:

            valid_items.append({
                "name": record["name"],
                "price": round(price, 2)
            })

    if valid_items:

        average_price = sum(
            item["price"] for item in valid_items
        ) / len(valid_items)

        most_expensive = max(
            valid_items,
            key=lambda item: item["price"]
        )

        cheapest = min(
            valid_items,
            key=lambda item: item["price"]
        )

    else:

        average_price = 0
        most_expensive = None
        cheapest = None

    return {
        "total_items": total_items,
        "priced_items": len(valid_items),
        "average_price": round(average_price, 2),
        "most_expensive": most_expensive,
        "cheapest": cheapest,
        # Hesaba giren en eski ve en yeni fiyatın çekildiği zaman (UTC).
        "oldest_price_at": min((r["fetched_at"] for r in price_records), default=None),
        "newest_price_at": max((r["fetched_at"] for r in price_records), default=None),
    }


# --------------------------------------------------
# MARKET PERFORMANCE
# --------------------------------------------------


@router.get("/analytics/performance")
def get_market_performance():

    with get_connection() as conn:

        items = conn.execute("""
            SELECT id, name, price
            FROM items
        """).fetchall()

        results = []

        for item in items:

            history = conn.execute("""
                SELECT price, recorded_at
                FROM price_history
                WHERE item_id = ?
                ORDER BY recorded_at ASC, id ASC
            """, (item["id"],)).fetchall()

            # Günlük fiyatları tut.
            daily_prices = {}

            for record in history:

                try:
                    price = float(record["price"])

                    if not math.isfinite(price) or price <= 0:
                        continue

                    recorded_at = datetime.fromisoformat(
                        record["recorded_at"]
                    )

                    if recorded_at.tzinfo is None:
                        recorded_at = recorded_at.replace(
                            tzinfo=timezone.utc
                        )
                    else:
                        recorded_at = recorded_at.astimezone(
                            timezone.utc
                        )

                    day = recorded_at.date().isoformat()

                    # Aynı günün son kaydı geçerli olsun.
                    daily_prices[day] = (
                        recorded_at,
                        price
                    )

                except (ValueError, TypeError):
                    continue

            # Tarihleri kronolojik sırala.
            daily_history = sorted(
                daily_prices.values(),
                key=lambda record: record[0]
            )

            if len(daily_history) < 2:
                continue

            first_price = daily_history[0][1]
            last_price = daily_history[-1][1]

            change = (
                (last_price - first_price) / first_price
            ) * 100

            results.append({
                "item_id": item["id"],
                "name": item["name"],
                "first_price": round(first_price, 2),
                "last_price": round(last_price, 2),
                "change_percent": round(change, 2)
            })

    results.sort(
        key=lambda item: item["change_percent"],
        reverse=True
    )

    rising = [
        item for item in results
        if item["change_percent"] > 0
    ]

    falling = [
        item for item in results
        if item["change_percent"] < 0
    ]

    falling.sort(
        key=lambda item: item["change_percent"]
    )

    return {
        "most_rising": rising[:3],
        "most_falling": falling[:3],
        "all_items": results
    }


def _downsample(points, limit):
    if len(points) <= limit:
        return points
    step = (len(points) - 1) / (limit - 1)
    picked = [points[round(i * step)] for i in range(limit - 1)]
    picked.append(points[-1])
    return picked


@router.get("/analytics/overview", dependencies=[Depends(deploy.limited(90))])
@speed.cached(max_entries=12, stale=20 * 60)     # uzun dönem cevabı büyüktür (3650 gün)
def get_market_overview(days: int = 30):

    if days < 2 or days > 3650:
        raise HTTPException(
            status_code=400,
            detail="Gün aralığı 2 ile 3650 arasında olmalı."
        )

    with get_connection() as conn:
        items = conn.execute("""
            SELECT
                items.id,
                items.name,
                items.wear,
                items.image_url,
                steam_cache.lowest_price,
                (SELECT recorded_at || '|' || price FROM price_history
                 WHERE item_id = items.id ORDER BY recorded_at DESC, id DESC LIMIT 1) AS last_record
            FROM items
            LEFT JOIN steam_cache
                ON items.id = steam_cache.item_id
            ORDER BY items.id
        """).fetchall()

    prepared = []

    for item in items:
        try:
            _, series = load_item_series(item["id"])
        except HTTPException:
            continue

        if not series:
            continue

        prepared.append((item, series, analysis.regularize(series)))

    if not prepared:
        return {
            "days": days,
            "end_date": None,
            "items": [],
            "index": [],
            "breadth": {"rising": 0, "falling": 0, "flat": 0},
            "stats": {},
        }

    global_end = max(regular[-1][0] for _, _, regular in prepared)
    window_start = global_end - timedelta(days=days)

    results = []
    index_members = []
    member_days = set()      # endeks üyelerinden en az birinin gerçek kaydı olan günler

    for item, series, regular in prepared:
        last_day, last_price = regular[-1]
        age_days = (global_end - last_day).days
        stale = age_days > OVERVIEW_STALE_DAYS

        item_start = last_day - timedelta(days=days)
        window = [(d, p) for d, p in regular if d >= item_start]
        partial = regular[0][0] > item_start

        # Uzun veri boşluğu (ör. Steam geçmişi 2024'te bitmiş, sonra yalnızca
        # güncel fiyat var): dönem başı fiyatı aylar önceki son satıştan
        # taşınırsa sahte bir "+%77" çıkar. Böyle durumda dönem, boşluktan
        # sonraki ilk gerçek kayıttan başlar ve kısa geçmiş sayılır.
        observed = [point["date"] for point in series]
        before = [d for d in observed if d <= item_start]
        gap = bool(before) and (item_start - before[-1]).days > OVERVIEW_GAP_DAYS
        if gap:
            after = [d for d in observed if d > item_start]
            if after:
                window = [(d, p) for d, p in regular if d >= after[0]]
            partial = True

        anchor_price = window[0][1] if window else None
        # Dönem başı fiyatı ayda bir iki satıştan geliyorsa yüzde yanıltır: gösterilmez.
        few_sales = bool(window) and analysis.thin_anchor(series, window[0][0])
        change = None
        if anchor_price and not few_sales:
            change = (last_price - anchor_price) / anchor_price * 100

        prices = [p for _, p in window]

        log_returns = [
            math.log(prices[i] / prices[i - 1])
            for i in range(1, len(prices))
            if prices[i - 1] > 0 and prices[i] > 0
        ]
        volatility = None
        if len(log_returns) >= 5:
            mean_r = sum(log_returns) / len(log_returns)
            var_r = sum((r - mean_r) ** 2 for r in log_returns) / (len(log_returns) - 1)
            volatility = math.sqrt(var_r) * 100  # günlük oynaklık (%)

        volumes = [
            point["volume"] for point in series
            if point["date"] >= item_start and point["volume"] is not None
        ]
        total_volume = sum(volumes) if volumes else None

        # Tek günlük uç satışlar (ör. hacmi 1 olan tek işlem) zirveyi
        # şişirmesin: 3 günlük kayan medyanın en yükseği kullanılır.
        raw_prices = [point["price"] for point in series]
        if len(raw_prices) >= 3:
            all_time_high = max(
                sorted(raw_prices[i - 1:i + 2])[1]
                for i in range(1, len(raw_prices) - 1)
            )
            all_time_high = max(all_time_high, last_price)
        else:
            all_time_high = max(raw_prices)

        spark = _downsample(
            [{"d": d.isoformat(), "p": round(p, 2)} for d, p in window],
            OVERVIEW_SPARK_POINTS
        )

        try:
            listing_price = parse_price(item["lowest_price"]) if item["lowest_price"] else None
        except HTTPException:
            listing_price = None
        # Sunucu yeni açıldıysa önbellek boştur: kartta görünen son kayıtlı ilan fiyatı
        # kullanılır (günlük geçmiş, o günün satış ortalamasıdır; farklı bir ölçü).
        if listing_price is None and item["last_record"]:
            recorded_at, _, recorded = item["last_record"].partition("|")
            if recorded_at[:10] >= last_day.isoformat():
                listing_price = float(recorded)

        results.append({
            "item_id": item["id"],
            "name": item["name"],
            "wear": item["wear"],
            "image_url": item["image_url"],
            "price": round(last_price, 2),
            "listing_price": round(listing_price, 2) if listing_price else None,
            "change_percent": round(change, 2) if change is not None else None,
            "period_high": round(max(prices), 2) if prices else None,
            "period_low": round(min(prices), 2) if prices else None,
            "all_time_high": round(all_time_high, 2),
            "from_ath_percent": round((last_price - all_time_high) / all_time_high * 100, 2),
            "volatility": round(volatility, 1) if volatility is not None else None,
            "volume": total_volume,
            "avg_daily_volume": round(total_volume / max(len(window), 1), 1) if total_volume is not None else None,
            "last_date": last_day.isoformat(),
            "data_age_days": age_days,
            "stale": stale,
            "partial": partial,
            "data_gap": gap,
            "few_sales": few_sales,
            "history_days": len(series),
            "sparkline": spark,
        })

        if not stale and not gap and not few_sales and regular[0][0] <= window_start:
            index_members.append(regular)
            member_days.update(observed)

    # Eşit ağırlıklı (geometrik) endeks: her skin dönem başında 100 kabul edilir.
    index = []
    if index_members:
        lookups = []
        for regular in index_members:
            by_day = dict(regular)
            lookups.append((by_day, regular[-1]))

        bases = []
        for by_day, _ in lookups:
            bases.append(by_day.get(window_start))

        day = window_start
        while day <= global_end:
            values = []
            for (by_day, (last_day, last_price)), base in zip(lookups, bases):
                if not base:
                    continue
                price = by_day.get(day, last_price if day > last_day else None)
                if price is not None and price > 0:
                    values.append(math.log(price / base))
            if values:
                # Geometrik ortalama: tek bir uç skin endeksi domine etmesin.
                point = {
                    "d": day.isoformat(),
                    "v": round(math.exp(sum(values) / len(values)) * 100, 2)
                }
                if day not in member_days:
                    # O gün hiç kayıt yok: değer son bilinen günden taşındı,
                    # grafik bu bölümü kesik çizer (düz piyasa sanılmasın).
                    point["carried"] = True
                index.append(point)
            day += timedelta(days=1)

    changes = [r["change_percent"] for r in results if r["change_percent"] is not None and not r["stale"] and not r["data_gap"]]
    rising = sum(1 for c in changes if c > 0.5)
    falling = sum(1 for c in changes if c < -0.5)
    flat = len(changes) - rising - falling

    vols = [r["volatility"] for r in results if r["volatility"] is not None and not r["stale"]]
    volumes = [r["volume"] for r in results if r["volume"] is not None]

    stats = {
        "index_change_percent": round(index[-1]["v"] - 100, 2) if index else None,
        "index_members": len(index_members),
        "index_missing_days": sum(1 for p in index if p.get("carried")),
        "median_change_percent": round(statistics.median(changes), 2) if changes else None,
        "average_volatility": round(sum(vols) / len(vols), 1) if vols else None,
        "total_volume": sum(volumes) if volumes else None,
        "total_value": round(sum(r["listing_price"] or r["price"] for r in results), 2),
        "stale_items": sum(1 for r in results if r["stale"]),
    }

    return {
        "days": days,
        "end_date": global_end.isoformat(),
        "items": results,
        "index": index,
        "breadth": {"rising": rising, "falling": falling, "flat": flat},
        "stats": stats,
    }


# --------------------------------------------------
# SKIN KARŞILAŞTIRMA
# --------------------------------------------------


@router.get("/analytics/compare")
def compare_items(item_ids: str, days: int = 30):

    if days < 1 or days > 365:
        raise HTTPException(
            status_code=400,
            detail="Gün sayısı 1 ile 365 arasında olmalı."
        )

    try:
        ids = list(dict.fromkeys(
            int(x.strip()) for x in item_ids.split(",")
        ))

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="item_ids geçerli sayısal ID'lerden oluşmalı."
        )

    if any(abs(item_id) > MAX_ID for item_id in ids):
        raise HTTPException(
            status_code=400,
            detail="item_ids geçerli sayısal ID'lerden oluşmalı."
        )

    if len(ids) < 2 or len(ids) > 4:
        raise HTTPException(
            status_code=400,
            detail="En az 2, en fazla 4 skin karşılaştırabilirsin."
        )

    placeholders = ",".join("?" for _ in ids)

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    with get_connection() as conn:

        item_rows = conn.execute(
            f"""
            SELECT id, name
            FROM items
            WHERE id IN ({placeholders})
            """,
            ids
        ).fetchall()

        items_by_id = {
            row["id"]: row["name"]
            for row in item_rows
        }

        missing_ids = [
            item_id for item_id in ids
            if item_id not in items_by_id
        ]

        if missing_ids:
            raise HTTPException(
                status_code=404,
                detail=f"Bulunamayan skin ID'leri: {missing_ids}"
            )

        history_rows = conn.execute(
            f"""
            SELECT item_id, recorded_at, price
            FROM price_history
            WHERE item_id IN ({placeholders})
            ORDER BY recorded_at ASC
            """,
            ids
        ).fetchall()

    result_items = []

    for item_id in ids:

        records = []

        for row in history_rows:

            if row["item_id"] != item_id:
                continue

            try:
                recorded_at = datetime.fromisoformat(
                    str(row["recorded_at"]).replace(
                        "Z", "+00:00"
                    )
                )

                if recorded_at.tzinfo is None:
                    recorded_at = recorded_at.replace(
                        tzinfo=timezone.utc
                    )
                else:
                    recorded_at = recorded_at.astimezone(
                        timezone.utc
                    )

                if recorded_at < cutoff:
                    continue

                records.append({
                    "date": recorded_at.date().isoformat(),
                    "timestamp": recorded_at,
                    "price": float(row["price"])
                })

            except (ValueError, TypeError):
                continue

        daily_data = {}

        for record in records:

            day = record["date"]

            if (
                day not in daily_data
                or record["timestamp"] >
                daily_data[day]["timestamp"]
            ):
                daily_data[day] = record

        daily_records = sorted(
            daily_data.values(),
            key=lambda x: x["date"]
        )

        if not daily_records:

            result_items.append({
                "item_id": item_id,
                "name": items_by_id[item_id],
                "data_points": 0,
                "first_price": None,
                "last_price": None,
                "change_percent": None,
                "volatility_percent": None,
                "daily_prices": [],
                "message": "Bu dönem için fiyat geçmişi bulunamadı."
            })

            continue

        first_price = daily_records[0]["price"]
        last_price = daily_records[-1]["price"]

        if first_price > 0:
            change_percent = (
                (last_price - first_price) / first_price
            ) * 100
        else:
            change_percent = None

        normalized_prices = []

        for record in daily_records:

            if first_price > 0:
                normalized_change = (
                    (record["price"] - first_price)
                    / first_price
                ) * 100
            else:
                normalized_change = None

            normalized_prices.append({
                "date": record["date"],
                "price": round(record["price"], 2),
                "change_percent": (
                    round(normalized_change, 2)
                    if normalized_change is not None
                    else None
                )
            })

        daily_returns = []

        for i in range(1, len(daily_records)):

            previous_price = daily_records[i - 1]["price"]
            current_price = daily_records[i]["price"]

            if previous_price > 0:

                daily_return = (
                    (current_price - previous_price)
                    / previous_price
                ) * 100

                daily_returns.append(daily_return)

        volatility = (
            statistics.pstdev(daily_returns)
            if len(daily_returns) >= 2
            else None
        )

        result_items.append({
            "item_id": item_id,
            "name": items_by_id[item_id],
            "data_points": len(daily_records),
            "first_price": round(first_price, 2),
            "last_price": round(last_price, 2),
            "change_percent": (
                round(change_percent, 2)
                if change_percent is not None
                else None
            ),
            "volatility_percent": (
                round(volatility, 2)
                if volatility is not None
                else None
            ),
            "daily_prices": normalized_prices
        })

    comparable_items = [
        item for item in result_items
        if item["change_percent"] is not None
    ]

    best_performer = (
        max(
            comparable_items,
            key=lambda x: x["change_percent"]
        )
        if comparable_items
        else None
    )

    return {
        "days": days,
        "items": result_items,
        "best_performer": (
            best_performer["name"]
            if best_performer
            else None
        ),
        "comparison_type": "percentage_change_from_first_price"
    }
