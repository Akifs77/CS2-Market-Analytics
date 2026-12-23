"""Fiyat alarmları ve bildirim geçmişi uç noktaları."""

from fastapi import APIRouter, HTTPException
from datetime import datetime
from typing import Literal

from .. import alert_store
from ..db import get_connection
from ..schemas import ItemId, PriceAlertCreate, PriceAlertRearm, PriceAlertUpdate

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
            NULLIF(item_id, 0) AS item_id,
            market_hash_name,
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


# ---------- alarmlar (kayıt ve tetikleme: server/alert_store.py) ----------


def _call(work, *args):
    try:
        return work(*args)
    except alert_store.AlertError as error:
        raise HTTPException(error.status, error.message)


def _target(value: float) -> float:
    if value > alert_store.MAX_TARGET:
        raise HTTPException(400, "Hedef fiyat çok büyük.")
    return value


def _note(value: str | None) -> str | None:
    """Not düz metindir (HTML'i sayfa kaçırır); görünmez denetim karakterleri atılır."""
    text = " ".join("".join(c if c.isprintable() else " " for c in value or "").split())
    if len(text) > alert_store.MAX_NOTE:
        raise HTTPException(400, f"Not en fazla {alert_store.MAX_NOTE} karakter olabilir.")
    return text or None


@router.post("/alerts")
def create_price_alert(alert: PriceAlertCreate):
    ref = (("item_id", alert.item_id) if alert.item_id else
           ("market_hash_name", alert.market_hash_name))
    return _call(alert_store.create, ref, alert.condition, _target(alert.target_price), _note(alert.note))


@router.get("/alerts")
def get_price_alerts():
    return alert_store.list_all()


@router.patch("/alerts/{alert_id}")
def update_price_alert(alert_id: ItemId, body: PriceAlertUpdate):
    changes = body.model_dump(exclude_none=True)
    if "note" in body.model_fields_set:
        changes["note"] = _note(body.note)
    if not changes:
        raise HTTPException(400, "Değiştirilecek bir alan gönderilmedi.")
    if "target_price" in changes:
        _target(changes["target_price"])
    return _call(alert_store.update, alert_id, changes)


@router.post("/alerts/{alert_id}/rearm")
def rearm_price_alert(alert_id: ItemId, body: PriceAlertRearm | None = None):
    changes = body.model_dump(exclude_none=True) if body else {}
    if "target_price" in changes:
        _target(changes["target_price"])
    return _call(alert_store.rearm, alert_id, changes)


@router.delete("/alerts")
def delete_triggered_alerts(state: Literal["triggered"]):
    """Yalnızca tetiklenmiş alarmları toplu siler (state zorunlu: hepsi yanlışlıkla silinmesin)."""
    return {"success": True, "deleted_count": alert_store.delete_triggered()}


@router.delete("/alerts/{alert_id}")
def delete_price_alert(alert_id: ItemId):
    _call(alert_store.delete, alert_id)
    return {
        "success": True,
        "message": "Fiyat alarmı silindi."
    }
