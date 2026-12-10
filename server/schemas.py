"""İstek gövdeleri için Pydantic modelleri."""

from pydantic import BaseModel, Field
from datetime import datetime


# --------------------------------------------------
# VERİ MODELLERİ
# --------------------------------------------------


class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    price: float = Field(gt=0)
    change: str = Field(max_length=30)


class CatalogItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    wear: str = Field(
        pattern="^(Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)$"
    )
    image_url: str | None = None
    weapon: str | None = None
    rarity: str | None = None


class PriceHistoryCreate(BaseModel):
    recorded_at: datetime
    price: float = Field(gt=0)


class PriceAlertCreate(BaseModel):
    item_id: int = Field(gt=0)
    condition: str = Field(pattern="^(above|below)$")
    target_price: float = Field(gt=0)


# ---------- 3) Envanter ----------


class InventoryCreate(BaseModel):
    item_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=100000)
    buy_price: float = Field(gt=0)
    buy_date: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)
