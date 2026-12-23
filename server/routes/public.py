"""Herkese açık mod için durumsuz (stateless) uç noktalar.

Alarm ve envanter ziyaretçinin tarayıcısında (localStorage) saklanır;
tarayıcı kayıtlarını buraya gönderir, sunucu sadece güncel fiyatla
hesaplar ve hiçbir şey kaydetmez. Böylece ziyaretçiler birbirinin
verisini görmez ve sunucu yeniden başlasa da veriler kaybolmaz.
"""

from datetime import datetime, timezone

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from .. import skin_prices
from ..db import get_connection
from ..pricing import current_item_price
from ..schemas import MAX_ID, Price
from .inventory import evaluate_inventory

router = APIRouter()

MAX_ROWS = 200


class SkinRef(BaseModel):
    """Takip numarası ya da (takip edilmeyen skin için) market_hash_name."""
    item_id: int | None = Field(default=None, gt=0, le=MAX_ID)
    market_hash_name: str | None = Field(default=None, min_length=1, max_length=skin_prices.MAX_NAME)

    @model_validator(mode="after")
    def _one_of(self):
        if self.item_id is None and self.market_hash_name is None:
            raise ValueError("item_id ya da market_hash_name gerekli")
        if self.item_id is not None:
            self.market_hash_name = None
        return self


class BrowserAlert(SkinRef):
    id: int | str
    condition: str = Field(pattern="^(above|below)$")
    target_price: Price
    is_active: int = 1
    created_at: str | None = None
    triggered_at: str | None = None
    triggered_price: float | None = Field(default=None, allow_inf_nan=False)


class AlertBatch(BaseModel):
    alerts: list[BrowserAlert] = Field(default_factory=list, max_length=MAX_ROWS)


class BrowserInventoryRow(SkinRef):
    id: int | str
    quantity: int = Field(default=1, ge=1, le=100000)
    buy_price: Price
    buy_date: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)
    created_at: str | None = None


class InventoryBatch(BaseModel):
    entries: list[BrowserInventoryRow] = Field(default_factory=list, max_length=MAX_ROWS)


def _items(ids):
    ids = {i for i in ids if i is not None}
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
    names = {a.market_hash_name for a in batch.alerts if a.market_hash_name}
    known = skin_prices.rows(names)
    table_ready = bool(known) or not names or skin_prices.ready()
    table_fresh = bool(known) and skin_prices.fresh()
    prices = {}
    now = datetime.now(timezone.utc).isoformat()
    result, fired = [], []

    for alert in batch.alerts:
        name = alert.market_hash_name
        if name:
            if name not in known and table_ready:
                continue                 # böyle bir skin yok
            current, label, can_fire = skin_prices.price(known.get(name)), name, table_fresh
        else:
            item = items.get(alert.item_id)
            if item is None:
                continue                 # takipten çıkarılmış skin
            if alert.item_id not in prices:
                prices[alert.item_id] = current_item_price(alert.item_id)
            current, label, can_fire = prices[alert.item_id], item["name"], True

        row = alert.model_dump()
        row["item_name"] = label
        row["current_price"] = round(current, 2) if current else None

        if row["is_active"] and current and can_fire:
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
    known = skin_prices.rows({e.market_hash_name for e in batch.entries})
    rows = []
    for entry in batch.entries:
        if entry.market_hash_name:
            # Fiyatı bulunamasa da kayıt listede kalır (fiyatı "--" görünür).
            skin = known.get(entry.market_hash_name) or {}
            rows.append({
                **entry.model_dump(),
                "item_name": entry.market_hash_name,
                "wear": None,            # aşınma adın içinde yazıyor
                "image_url": skin.get("image"),
                "skinport_price": skin_prices.price(skin),
            })
            continue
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
