"""Trade-up kontrat hesaplayıcı uç noktaları (hesap: server/tradeup.py)."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import deploy, market_all, tradeup

router = APIRouter()

# Hesap ucuzdur ama herkese açık sitede biri durmadan çağırmasın.
_calc_limiter = deploy.RateLimiter(per_ip=120, window=10 * 60)


class TradeupInput(BaseModel):
    model_config = {"populate_by_name": True}

    name: str = Field(..., min_length=2, max_length=200)
    wear_float: float | None = Field(None, ge=0, le=1, alias="float")
    price: float | None = Field(None, ge=0, le=1_000_000)


class TradeupRequest(BaseModel):
    mode: str = Field("normal", pattern="^(normal|knife)$")
    stattrak: bool = False
    fee: str = Field("steam", pattern="^(steam|skinport|none)$")
    inputs: list[TradeupInput] = Field(..., min_length=1, max_length=10)


@router.get("/tradeup/search")
def tradeup_search(
    q: str = Query("", max_length=100),
    mode: str = Query("normal", pattern="^(normal|knife)$"),
    rarity: str | None = Query(None, max_length=40),
    stattrak: bool = False,
    limit: int = Query(8, ge=1, le=20),
):
    """Kontrata eklenebilecek skinler (uygun olmayanlar nedeniyle birlikte)."""
    if len(q.strip()) < 2:
        return {"results": []}
    market_all.ensure_data(allow_fetch=False)
    return {"results": tradeup.search_inputs(q, mode=mode, rarity=rarity, stattrak=stattrak, limit=limit)}


@router.post("/tradeup/calc")
def tradeup_calc(body: TradeupRequest, request: Request):
    if deploy.PUBLIC_MODE and not _calc_limiter.allow(deploy.client_ip(request)):
        raise HTTPException(status_code=429, detail="Çok fazla hesap isteği, biraz bekle. / Too many requests, wait a bit.")
    market_all.ensure_data(allow_fetch=False)
    try:
        return tradeup.calculate([i.model_dump(by_alias=True) for i in body.inputs], mode=body.mode,
                                 stattrak=body.stattrak, fee=body.fee)
    except tradeup.TradeupError as error:
        raise HTTPException(status_code=422, detail={"tr": error.tr, "en": error.en})


@router.get("/tradeup/ideas", dependencies=[Depends(deploy.limited(60))])
def tradeup_ideas(
    mode: str = Query("normal", pattern="^(normal|knife)$"),
    stattrak: bool = False,
    fee: str = Query("steam", pattern="^(steam|skinport|none)$"),
    max_cost: float | None = Query(None, ge=0, le=1_000_000),
    limit: int = Query(15, ge=1, le=50),
):
    """Getiri oranına göre sıralı kontrat fikirleri (aynı skinden 10 / 5 adet, tipik aşınma)."""
    market_all.ensure_data(allow_fetch=False)
    return tradeup.ideas(mode=mode, stattrak=stattrak, fee=fee, max_cost=max_cost, limit=limit)


@router.get("/tradeup/collections")
def tradeup_collections():
    """Tüm koleksiyonlar: skin sayısı, nadirlikler, en ucuz aşınmalarla set maliyeti."""
    market_all.ensure_data(allow_fetch=False)
    return {"collections": tradeup.collections()}


@router.get("/tradeup/collection")
def tradeup_collection(name: str = Query(..., min_length=2, max_length=200), stattrak: bool = False):
    """Bir koleksiyonun skinleri nadirliğe göre; her aşınmanın güncel fiyatı."""
    market_all.ensure_data(allow_fetch=False)
    data = tradeup.collection_detail(name, stattrak=stattrak)
    if data is None:
        raise HTTPException(status_code=404, detail="Koleksiyon bulunamadı. / Collection not found.")
    return data
