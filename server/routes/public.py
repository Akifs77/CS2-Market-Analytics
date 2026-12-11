"""Herkese açık mod için durumsuz (stateless) uç noktalar.

Alarm ve envanter ziyaretçinin tarayıcısında (localStorage) saklanır;
tarayıcı kayıtlarını buraya gönderir, sunucu sadece güncel fiyatla
hesaplar ve hiçbir şey kaydetmez. Böylece ziyaretçiler birbirinin
verisini görmez ve sunucu yeniden başlasa da veriler kaybolmaz.
"""

from datetime import datetime, timezone

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..db import get_connection
from ..pricing import current_item_price
from .inventory import evaluate_inventory, inventory_value_history

router = APIRouter()

MAX_ROWS = 200


class BrowserAlert(BaseModel):
    id: int | str
    item_id: int = Field(gt=0)
    condition: str = Field(pattern="^(above|below)$")
    target_price: float = Field(gt=0)
    is_active: int = 1
    created_at: str | None = None
    triggered_at: str | None = None
    triggered_price: float | None = None


class AlertBatch(BaseModel):
    alerts: list[BrowserAlert] = Field(default_factory=list, max_length=MAX_ROWS)


class BrowserInventoryRow(BaseModel):
    id: int | str
    item_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=100000)
    buy_price: float = Field(gt=0)
    buy_date: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)
    created_at: str | None = None


class InventoryBatch(BaseModel):
    entries: list[BrowserInventoryRow] = Field(default_factory=list, max_length=MAX_ROWS)


def _items(ids):
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT id, name, wear, image_url FROM items WHERE id IN ({marks})",
            list(ids),
        ).fetchall()
    return {row["id"]: dict(row) for row in rows}


@router.post("/public/alerts/evaluate")
def evaluate_alerts(batch: AlertBatch):
    items = _items({a.item_id for a in batch.alerts})
    prices = {}
    now = datetime.now(timezone.utc).isoformat()
    result, fired = [], []

    for alert in batch.alerts:
        item = items.get(alert.item_id)
        if item is None:
            continue                     # takipten çıkarılmış skin
        if alert.item_id not in prices:
            prices[alert.item_id] = current_item_price(alert.item_id)
        current = prices[alert.item_id]

        row = alert.model_dump()
        row["item_name"] = item["name"]
        row["current_price"] = round(current, 2) if current else None

        if row["is_active"] and current:
            hit = (
                (alert.condition == "below" and current <= alert.target_price)
                or (alert.condition == "above" and current >= alert.target_price)
            )
            if hit:
                row.update(is_active=0, triggered_at=now, triggered_price=round(current, 2))
                fired.append(alert.id)
        result.append(row)

    return {"alerts": result, "fired": fired, "checked_at": now}


@router.post("/public/inventory/evaluate")
def evaluate_inventory_batch(batch: InventoryBatch):
    items = _items({e.item_id for e in batch.entries})
    rows = []
    for entry in batch.entries:
        item = items.get(entry.item_id)
        if item is None:
            continue
        rows.append({
            **entry.model_dump(),
            "item_name": item["name"],
            "wear": item["wear"],
            "image_url": item["image_url"],
        })
    rows.sort(key=lambda r: (r.get("created_at") or ""), reverse=True)
    return evaluate_inventory(rows)


@router.post("/public/inventory/history")
def inventory_history_batch(batch: InventoryBatch, days: int = 90):
    """Tarayıcıdaki envanterin zaman içindeki değeri (hiçbir şey saklanmaz)."""
    items = _items({e.item_id for e in batch.entries})
    rows = [e.model_dump() for e in batch.entries if e.item_id in items]
    return inventory_value_history(rows, days)
