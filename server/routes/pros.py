"""E-sporcu envanterleri: pro oyuncu kataloğu + Steam envanter analizi."""

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from .. import pros

router = APIRouter()


@router.get("/pros")
def pro_catalog():
    return pros.pro_list()


@router.get("/pros/inventory")
def pro_inventory(
    profile: str = Query(..., min_length=2, max_length=200),
    refresh: bool = False,
):
    try:
        return pros.analyze_inventory(profile, refresh=refresh)
    except pros.InventoryError as error:
        return JSONResponse(status_code=error.status,
                            content={"detail": error.message, "code": error.code})
