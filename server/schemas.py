"""İstek gövdeleri için Pydantic modelleri."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import Path
from pydantic import BaseModel, BeforeValidator, Field, model_validator

# SQLite'ın tutabildiği en büyük tam sayı. Daha büyüğü sorguda OverflowError
# (500) verirdi; artık istek 422 ile geri çevrilir.
MAX_ID = 2 ** 63 - 1

# Adresteki kayıt numarası: /items/{item_id}, /alerts/{alert_id} ...
ItemId = Annotated[int, Path(ge=-MAX_ID, le=MAX_ID)]
# JSON "1e999" sayısı sonsuza dönüşür ve cevap JSON'a yazılamazdı.
# Üst sınır: fiyat x adet toplamı da sonsuza taşmasın.
Price = Annotated[float, Field(gt=0, le=1e12, allow_inf_nan=False)]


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


MAX_SKIN_NAME = 120             # en uzun gerçek ad 61 harf


class SkinRef(BaseModel):
    """Takip numarası ya da (takip edilmeyen skin için) market_hash_name."""
    item_id: int | None = Field(default=None, gt=0, le=MAX_ID)
    market_hash_name: str | None = Field(default=None, min_length=1, max_length=MAX_SKIN_NAME)

    @model_validator(mode="after")
    def _one_of(self):
        if self.item_id is None and self.market_hash_name is None:
            raise ValueError("item_id ya da market_hash_name gerekli")
        if self.item_id is not None:
            self.market_hash_name = None
        return self


def _not_bool(value):
    if isinstance(value, bool):          # yoksa true, 1 dolar sayılırdı
        raise ValueError("sayı olmalı")
    return value


Condition = Literal["below", "above"]
AlertPrice = Annotated[Price, BeforeValidator(_not_bool)]
# Uzunluk ve üst sınır uçta denetlenir: kullanıcı okunur bir Türkçe hata görür (routes/alerts.py).
AlertNote = Annotated[str, Field(max_length=5000)]


class PriceAlertCreate(SkinRef):
    condition: Condition
    target_price: AlertPrice
    note: AlertNote | None = None


class PriceAlertUpdate(BaseModel):
    """Yalnızca gönderilen alanlar değişir; note: null notu siler."""
    target_price: AlertPrice | None = None
    condition: Condition | None = None
    note: AlertNote | None = None
    is_active: Literal[0, 1] | None = None


class PriceAlertRearm(BaseModel):
    target_price: AlertPrice | None = None
    condition: Condition | None = None


# ---------- 3) Envanter ----------


class InventoryCreate(BaseModel):
    item_id: int = Field(gt=0, le=MAX_ID)
    quantity: int = Field(default=1, ge=1, le=100000)
    buy_price: Price
    buy_date: str | None = Field(default=None, max_length=20)
    note: str | None = Field(default=None, max_length=200)
