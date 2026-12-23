"""Fiyat alarmları ve bildirim geçmişi uç noktaları."""

from fastapi import APIRouter, HTTPException
from datetime import datetime, timezone


from ..db import get_connection
from ..pricing import check_price_alerts, current_item_price
from ..schemas import ItemId, PriceAlertCreate

router = APIRouter()


# --------------------------------------------------
# PRICE ALERT API
# --------------------------------------------------


@router.get("/notification-history")
def get_notification_history(
    limit: int = 100,
    start_date: str = None,
    end_date: str = None
):

    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code=400,
            detail="Limit 1 ile 500 arasında olmalı."
        )

    # Tarih formatlarını doğrula
    for date_value in (start_date, end_date):

        if date_value is not None:
            try:
                datetime.strptime(date_value, "%Y-%m-%d")

            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail="Tarih YYYY-MM-DD formatında olmalı."
                )

    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="Başlangıç tarihi bitiş tarihinden sonra olamaz."
        )

    query = """
        SELECT
            id,
            alert_id,
            item_id,
            item_name,
            condition,
            target_price,
            triggered_price,
            triggered_at,
            created_at
        FROM notification_history
        WHERE 1 = 1
    """

    params = []

    if start_date:
        query += " AND date(triggered_at) >= date(?)"
        params.append(start_date)

    if end_date:
        query += " AND date(triggered_at) <= date(?)"
        params.append(end_date)

    query += """
        ORDER BY triggered_at DESC, id DESC
        LIMIT ?
    """

    params.append(limit)

    with get_connection() as conn:
        history = conn.execute(
            query,
            params
        ).fetchall()

    return {
        "success": True,
        "total": len(history),
        "filters": {
            "start_date": start_date,
            "end_date": end_date
        },
        "history": [dict(record) for record in history]
    }


@router.delete("/notification-history")
def clear_notification_history():

    with get_connection() as conn:

        cursor = conn.execute("""
            DELETE FROM notification_history
        """)

        deleted_count = cursor.rowcount

    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": "Bildirim geçmişi temizlendi."
    }


@router.post("/alerts")
def create_price_alert(alert: PriceAlertCreate):

    if alert.condition not in ("below", "above"):
        raise HTTPException(
            status_code=400,
            detail="Koşul below veya above olmalı."
        )

    if alert.target_price <= 0:
        raise HTTPException(
            status_code=400,
            detail="Hedef fiyat sıfırdan büyük olmalı."
        )

    with get_connection() as conn:

        item = conn.execute("""
            SELECT id
            FROM items
            WHERE id = ?
        """, (alert.item_id,)).fetchone()

        if item is None:
            raise HTTPException(
                status_code=404,
                detail="Skin bulunamadı."
            )

        cursor = conn.execute("""
            INSERT INTO price_alerts (
                item_id,
                condition,
                target_price,
                created_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            alert.item_id,
            alert.condition,
            alert.target_price,
            datetime.now(timezone.utc).isoformat()
        ))

        new_alert = conn.execute("""
            SELECT
                price_alerts.*,
                items.name AS item_name
            FROM price_alerts
            JOIN items
                ON items.id = price_alerts.item_id
            WHERE price_alerts.id = ?
        """, (cursor.lastrowid,)).fetchone()

    result = dict(new_alert)

    # Hedef zaten geçilmişse alarmı hemen tetikle (30 dk beklemesin).
    try:
        current = current_item_price(alert.item_id)
        if current:
            fired = check_price_alerts(alert.item_id, current)
            result["triggered_now"] = result["id"] in fired
            if result["triggered_now"]:
                result["is_active"] = 0
                result["triggered_price"] = current
            result["current_price"] = current
    except Exception as error:
        print(f"Anlık alarm kontrolü yapılamadı: {error}")

    return result


@router.get("/alerts")
def get_price_alerts():

    with get_connection() as conn:

        alerts = conn.execute("""
            SELECT
                price_alerts.*,
                items.name AS item_name
            FROM price_alerts
            JOIN items
                ON items.id = price_alerts.item_id
            ORDER BY price_alerts.created_at DESC
        """).fetchall()

    return [dict(alert) for alert in alerts]


@router.delete("/alerts/{alert_id}")
def delete_price_alert(alert_id: ItemId):

    with get_connection() as conn:

        alert = conn.execute("""
            SELECT id
            FROM price_alerts
            WHERE id = ?
        """, (alert_id,)).fetchone()

        if alert is None:
            raise HTTPException(
                status_code=404,
                detail="Alarm bulunamadı."
            )

        conn.execute("""
            DELETE FROM price_alerts
            WHERE id = ?
        """, (alert_id,))

    return {
        "success": True,
        "message": "Fiyat alarmı silindi."
    }
