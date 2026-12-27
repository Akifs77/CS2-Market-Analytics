"""Bütçeye göre loadout önerisi (hesap: server/loadout.py)."""

from fastapi import APIRouter, Query

from .. import loadout, market_all

router = APIRouter()


@router.get("/loadout")
def loadout_build(
    budget: float = Query(..., gt=0, le=1_000_000),
    side: str = Query("both", pattern="^(t|ct|both)$"),
    knife: bool = True,
    gloves: bool = True,
    wear: str = Query("any", pattern="^(any|clean|fn|ft)$"),
    stattrak: bool = False,
    hex: list[str] = Query(default=[], max_length=3),
):
    market_all.ensure_data(allow_fetch=False)
    return loadout.build(budget, side=side, knife=knife, gloves=gloves, wear=wear, stattrak=stattrak, colours=hex)
