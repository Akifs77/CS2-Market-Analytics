"""Tüm skinler: piyasa tablosu, akıllı arama, piyasa özeti, skin analizi."""

import asyncio

from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from .. import market_all

router = APIRouter()


def _ensure(allow_fetch: bool = True):
    # Veri yoksa ilk istekte çekilir; sonra arka plan görevi 30 dk'da bir tazeler.
    market_all.ensure_data(allow_fetch=allow_fetch)


@router.get("/market/status")
def market_status():
    return market_all.status()


@router.post("/market/refresh")
async def market_refresh():
    try:
        result = await asyncio.wait_for(run_in_threadpool(market_all.refresh_market, True), timeout=45)
    except asyncio.TimeoutError:
        return {"refreshed": False, "loading": True, **market_all.status()}
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Piyasa verisi alınamadı: {error}")
    await run_in_threadpool(market_all._load_index, True)
    return {**result, **market_all.status()}


@router.get("/market/search")
def market_search(
    q: str = Query("", max_length=100),
    limit: int = Query(8, ge=1, le=30),
    wear: str | None = None,
    variant: str | None = Query(None, pattern="^(normal|stattrak|souvenir)$"),
):
    _ensure()
    return market_all.search(q, limit=limit, wear=wear, variant=variant)


@router.get("/market/all")
def market_all_rows(
    q: str = Query("", max_length=100),
    wear: str | None = None,
    variant: str | None = Query(None, pattern="^(normal|stattrak|souvenir)$"),
    category: str | None = None,
    rarity: str | None = None,
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    min_volume: int = Query(0, ge=0),
    signal: str | None = Query(None, pattern="^(cheap|neutral|expensive|unknown)$"),
    trend: str | None = Query(None, pattern="^(up|down|flat)$"),
    sort: str = "importance",
    order: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=5, le=100),
):
    _ensure()
    data = market_all.list_rows(
        q=q, wear=wear or None, variant=variant or None, category=category or None,
        rarity=rarity or None, min_price=min_price, max_price=max_price,
        min_volume=min_volume, signal=signal, trend=trend, sort=sort, order=order,
        page=page, page_size=page_size,
    )
    data["status"] = market_all.status()
    return data


@router.get("/market/movers")
def market_movers(
    limit: int = Query(6, ge=1, le=20),
    min_volume: int = Query(20, ge=0),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
):
    _ensure()
    return market_all.movers(limit=limit, min_volume=min_volume,
                             list_min=min_price, list_max=max_price)


@router.get("/market/weekly")
def market_weekly():
    """Haftanın Skinleri kartları + en önemli skinler."""
    _ensure()
    return market_all.weekly()


@router.get("/market/skin")
def market_skin(
    name: str = Query(..., min_length=3, max_length=200),
    history: bool = False,
    refresh: bool = False,
):
    _ensure()
    detail = market_all.skin_detail(name, with_history=history, refresh=refresh)
    if detail is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")
    return detail
