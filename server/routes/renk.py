"""Renge göre skin uç noktası (hesap: server/renk.py)."""

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import deploy, market_all, renk

router = APIRouter()


@router.get("/colours/skins", dependencies=[Depends(deploy.limited(240))])
def colour_skins(
    hex: list[str] = Query(default=[], max_length=3),
    like: str | None = Query(None, min_length=3, max_length=200),
    category: str | None = Query(None, pattern="^(Knives|Gloves|Rifles|Pistols|SMGs|Heavy)$"),
    min_price: float | None = Query(None, ge=0, allow_inf_nan=False),
    max_price: float | None = Query(None, ge=0, allow_inf_nan=False),
    stattrak: bool = False,
    page: int = Query(1, ge=1, le=200),
    page_size: int = Query(24, ge=4, le=60),
):
    """hex = 1-3 renk (#rrggbb) ya da like = renkleri alınacak skin."""
    market_all.ensure_data(allow_fetch=False)
    source = None
    if like:
        source = renk.like(like)
        if source is None:
            raise HTTPException(status_code=404, detail="Bu skinin renk bilgisi yok. / No colour data for this skin.")
        hex = source["colours"]
    if not hex or not all(renk.HEX_RE.match(h) for h in hex):
        raise HTTPException(status_code=400, detail="Geçersiz renk. / Invalid colour.")
    data = renk.find(hex, category=category, min_price=min_price, max_price=max_price, stattrak=stattrak,
                     exclude=source["base_name"] if source else None, page=page, page_size=page_size)
    return {**data, "colours": hex, "source": source}
