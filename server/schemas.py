"""İstek gövdeleri için Pydantic modelleri."""

from datetime import datetime
from typing import Annotated

from fastapi import Path
from pydantic import BaseModel, Field

# SQLite'ın tutabildiği en büyük tam sayı. Daha büyüğü sorguda OverflowError
# (500) verirdi; artık istek 422 ile geri çevrilir.
MAX_ID = 2 ** 63 - 1

# Adresteki kayıt numarası: /items/{item_id}, /alerts/{alert_id} ...
ItemId = Annotated[int, Path(ge=-MAX_ID, le=MAX_ID)]
# JSON "1e999" sayısı sonsuza dönüşür ve cevap JSON'a yazılamazdı.
Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]


# --------------------------------------------------
# VERİ MODELLERİ
# --------------------------------------------------


class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    price: Price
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
    price: Price


class PriceAlertCreate(BaseModel):
    item_id: int = Field(gt=0, le=MAX_ID)
    condition: str = Field(pattern="^(above|below)$")
    target_price: Price


# ---------- 3) Envanter ----------


class InventoryCreate(BaseModel):
    item_id: int = Field(gt=0, le=MAX_ID)
    quantity: int = Field(default=1, ge=1, le=100000)
    buy_price: Price
    buy_date: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)
