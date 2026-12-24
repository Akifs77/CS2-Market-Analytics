"""Tüm skinler: piyasa tablosu, akıllı arama, piyasa özeti, skin analizi."""

import asyncio

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.concurrency import run_in_threadpool

from .. import market_all, vitrin, deploy
from ..db import load_item_series
from ..schemas import MAX_ID

import analysis

router = APIRouter()


def _ensure(allow_fetch: bool = True):
    # Veri yoksa ilk istekte çekilir; sonra arka plan görevi 30 dk'da bir tazeler.
    market_all.ensure_data(allow_fetch=allow_fetch)


@router.get("/market/status")
def market_status():
    return market_all.status()


_refresh_limiter = deploy.RateLimiter(per_ip=6, window=10 * 60)


@router.post("/market/refresh")
async def market_refresh(request: Request):
    if deploy.PUBLIC_MODE and not deploy.is_admin(request) and not _refresh_limiter.allow(deploy.client_ip(request)):
        return {"refreshed": False, "throttled": True, **await run_in_threadpool(market_all.status)}
    try:
        result = await asyncio.wait_for(run_in_threadpool(market_all.refresh_market, True), timeout=45)
    except asyncio.TimeoutError:
        return {"refreshed": False, "loading": True, **market_all.status()}
    except Exception as error:
        print("Piyasa verisi alınamadı:", error)
        raise HTTPException(status_code=502, detail="Piyasa verisi şu an alınamadı, biraz sonra tekrar dene. / Market data is unavailable right now, try again later.")
    await run_in_threadpool(market_all._load_index)      # tablo değiştiyse yeniden kurulur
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
    min_price: float | None = Query(None, ge=0, allow_inf_nan=False),
    max_price: float | None = Query(None, ge=0, allow_inf_nan=False),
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
    min_price: float | None = Query(None, ge=0, allow_inf_nan=False),
    max_price: float | None = Query(None, ge=0, allow_inf_nan=False),
):
    _ensure()
    return market_all.movers(limit=limit, min_volume=min_volume,
                             list_min=min_price, list_max=max_price)


@router.get("/market/weekly")
def market_weekly():
    """Haftanın Skinleri kartları + en önemli skinler."""
    _ensure()
    return market_all.weekly()


@router.get("/market/heatmap")
def market_heatmap(
    period: str = Query("7d", pattern="^(24h|7d|30d)$"),
    category: str | None = Query(None, max_length=20),
):
    """Piyasa ısı haritası: kategori -> skin kutuları (boyut = işlem hacmi, renk = değişim)."""
    _ensure()
    return vitrin.heatmap(period, category)


@router.get("/market/mood")
def market_mood():
    """Piyasa ruh hali (korku / coşku) puanı ve bileşenleri."""
    _ensure()
    return vitrin.mood()


_card_limiter = deploy.RateLimiter(60)


@router.get("/market/card-image")
def market_card_image(request: Request, url: str = Query(..., min_length=20, max_length=600)):
    """Paylaşım kartı için Steam skin görseli (canvas'ın çizebilmesi için aynı kaynaktan)."""
    if not vitrin.allowed_image_url(url):
        raise HTTPException(status_code=400, detail="Yalnızca Steam skin görselleri.")
    if deploy.PUBLIC_MODE and not _card_limiter.allow(deploy.client_ip(request)):
        raise HTTPException(status_code=429, detail="Çok fazla istek, biraz sonra tekrar dene.")
    try:
        body, ctype = vitrin.card_image(url)
    except Exception:
        raise HTTPException(status_code=502, detail="Görsel alınamadı.")
    return Response(content=body, media_type=ctype,
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/market/prices")
def market_prices(name: list[str] = Query(..., min_length=1, max_length=60)):
    """Birden çok skinin güncel fiyatı tek istekte (favoriler, hedefler,
    "son ziyaretinden beri" kartı). Bilinmeyen isimler atlanır."""
    _ensure()
    market_all._load_index()
    by_name = market_all._state.get("by_name") or {}
    out = {}
    for raw in name[:60]:
        key = (raw or "").strip()[:200]
        row = by_name.get(key)
        if not row or key in out:
            continue
        out[key] = {
            "price": row.get("price"),
            "change_24h": row.get("change_24h"),
            "change_7d": row.get("change_7d"),
            "image": row.get("image"),
            "rarity_color": row.get("rarity_color"),
            "base_name": row.get("base_name"),
            "wear_short": row.get("wear_short"),
            "tracked_id": row.get("tracked_id"),
        }
    return {"prices": out, "fetched_at": market_all.status().get("fetched_at")}


@router.get("/market/skin")
def market_skin(
    name: str = Query(..., min_length=3, max_length=200),
    history: bool = False,
    refresh: bool = False,
    lang: str = "tr",
):
    _ensure()
    detail = market_all.skin_detail(name, with_history=history, refresh=refresh,
                                    lang="en" if lang == "en" else "tr")
    if detail is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")
    detail["fetched_at"] = market_all.status().get("fetched_at")     # fiyatların çekildiği zaman
    return detail


def _ref_history(ref: str, days: int) -> dict:
    """ref = "id:<takip edilen skin id>" ya da Skinport market_hash_name."""
    if ref.startswith("id:"):
        try:
            item_id = int(ref[3:])
        except ValueError:
            raise HTTPException(status_code=400, detail="Geçersiz skin.")
        if abs(item_id) > MAX_ID:
            raise HTTPException(status_code=400, detail="Geçersiz skin.")
        item, series = load_item_series(item_id)
        return {"item_id": item_id, "item_name": item["name"], "ref": ref,
                "source": "tracked", **analysis.compute_metrics(series, days)}
    _ensure()
    data = market_all.skin_period_history(ref, days)
    if data is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")
    return {"ref": ref, **data}


@router.get("/market/history")
def market_history(
    ref: str = Query(..., min_length=3, max_length=200),
    days: int = Query(30, ge=1, le=3650),
):
    """Fiyat Geçmişi: takip edilen ya da tüm skinlerden herhangi biri."""
    return _ref_history(ref, days)


@router.get("/market/compare")
def market_compare(
    ref: list[str] = Query(..., min_length=2, max_length=4),
    days: int = Query(30, ge=1, le=3650),
):
    """Karşılaştır: 2-4 skin, ilk fiyata göre % değişim (her skin tüm skinlerden seçilebilir)."""
    refs = list(dict.fromkeys(r.strip() for r in ref if r and r.strip()))
    if len(refs) < 2:
        raise HTTPException(status_code=400, detail="İki farklı skin seç.")

    items = []
    for one in refs:
        data = _ref_history(one, days)
        points = data.get("daily_prices") or []
        first = data.get("first_price")
        items.append({
            "ref": one,
            "item_id": data.get("item_id") or data.get("tracked_id"),
            "name": data.get("item_name") or one,
            "source": data.get("source"),
            "data_points": data.get("data_points") or 0,
            "first_price": first,
            "last_price": data.get("last_price"),
            "change_percent": data.get("change_percent"),
            "volatility_percent": data.get("volatility_percent"),
            "daily_prices": [
                {"date": p["date"], "price": p["price"],
                 "change_percent": round((p["price"] / first - 1) * 100, 2) if first else None}
                for p in points
            ],
        })

    comparable = [i for i in items if i["change_percent"] is not None]
    best = max(comparable, key=lambda i: i["change_percent"]) if comparable else None
    return {
        "days": days,
        "items": items,
        "best_performer": best["name"] if best else None,
        "comparison_type": "percentage_change_from_first_price",
    }
