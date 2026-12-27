"""Takas hesabı uç noktaları (hesap: server/takas.py). Hiçbir şey kaydedilmez."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import deploy, market_all, takas

router = APIRouter()


class TradeItem(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    qty: int = Field(1, ge=1, le=takas.MAX_QTY)
    phase: str | None = Field(None, max_length=40)
    price: float | None = Field(None, ge=0, le=10_000_000, allow_inf_nan=False)


class TradeRequest(BaseModel):
    give: list[TradeItem] = Field(default_factory=list, max_length=takas.MAX_ITEMS)
    get: list[TradeItem] = Field(default_factory=list, max_length=takas.MAX_ITEMS)


class TradeText(BaseModel):
    text: str = Field(..., min_length=1, max_length=6000)


@router.post("/trade/check", dependencies=[Depends(deploy.limited(240))])
def trade_check(body: TradeRequest):
    market_all.ensure_data(allow_fetch=False)
    return takas.check([i.model_dump() for i in body.give], [i.model_dump() for i in body.get])


@router.post("/trade/parse", dependencies=[Depends(deploy.limited(30))])
def trade_parse(body: TradeText):
    """Yapıştırılan listeyi skinlere çevirir (satır başına bir skin)."""
    market_all.ensure_data(allow_fetch=False)
    return takas.parse(body.text)
