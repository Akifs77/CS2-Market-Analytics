"""Kasalar: kasa piyasası listesi, özet, kasa analizi + kasa açma analizi."""

from fastapi import APIRouter, HTTPException, Query

from .. import cases

router = APIRouter()


@router.get("/cases")
def cases_list(
    kind: str = Query("case", pattern="^(case|capsule|souvenir|other|all)$"),
    q: str = Query("", max_length=100),
    sort: str = "importance",
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    cases.ensure_data()
    return cases.list_cases(kind=None if kind == "all" else kind, q=q, sort=sort, order=order)


@router.get("/cases/detail")
def case_detail(
    name: str = Query(..., min_length=2, max_length=200),
    history: bool = False,
    refresh: bool = False,
):
    cases.ensure_data()
    data = cases.case_detail(name, with_history=history, refresh=refresh)
    if data is None:
        raise HTTPException(status_code=404, detail="Kasa bulunamadı.")
    return data


@router.get("/cases/drops")
def case_drops(name: str = Query(..., min_length=2, max_length=200)):
    """Kasa açma simülatörü: her sonucun ihtimali ve güncel fiyatı."""
    cases.ensure_data()
    data = cases.drop_table(name)
    if data is None:
        raise HTTPException(status_code=404, detail="Kasa bulunamadı.")
    return data


@router.get("/cases/status")
def cases_status():
    return cases.status()
