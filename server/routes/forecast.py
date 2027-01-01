"""Tahmin, geri test, Steam geçmişi aktarımı ve al/sat sinyali uç noktaları."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

import analysis
import market_events
import steam_history

from .. import config, deploy
from .. import speed
from ..db import get_connection, load_item_series
from ..schemas import ItemId

router = APIRouter()


# --------------------------------------------------
# AĞIR HESAPLAR: ÖNBELLEK + SIRA + IP SINIRI
# --------------------------------------------------
# Tahmin ve geri test saf işlemci işidir. Her istekte yeniden hesaplanınca
# aynı anda gelen onlarca istek sayfaları da bekletiyordu. Artık:
#   - cevap, o skinin fiyat verisi (ya da gün) değişene kadar hazır tutulur,
#   - hesaplar ayrı tek bir iş parçacığında sıraya girer; sayfaları sunan
#     iş parçacıklarını doldurmaz,
#   - IP sınırı yalnızca hazır olmayan (gerçekten hesaplanan) cevapları sayar.

_FORECAST_TTL = 60 * 60
_FORECAST_MAX = 300
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tahmin")
_compute_limiter = deploy.RateLimiter(per_ip=60, window=10 * 60)
_waiting: dict[tuple, asyncio.Future] = {}      # sıradaki hesaplar (yalnızca olay döngüsünde kullanılır)


def stop_worker() -> None:
    """Sunucu kapanırken sırada bekleyen hesapları bırakır (main.py)."""
    _worker.shutdown(wait=False, cancel_futures=True)


def _item_stamp(item_id: int):
    stamp = speed.item_stamp(item_id)
    if stamp is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")
    # Tahmin bugünün tarihine ve yaklaşan olaylara da bağlıdır.
    return datetime.now(timezone.utc).date().isoformat(), stamp


async def _answer(request: Request, kind: str, item_id: int, options: tuple, build) -> Response:
    """build(series) sonucunu item_id/item_name ile birlikte hazır JSON olarak döndürür."""
    stamp = await run_in_threadpool(_item_stamp, item_id)
    space, key = f"forecast.{kind}", (item_id, *options)
    body = speed.peek(space, key, stamp)

    flight = (space, key, stamp)
    if body is None and flight in _waiting:
        # Aynı hesap zaten sırada: sonucu paylaşılır, sınırdan düşmez.
        body = await asyncio.shield(_waiting[flight])

    if body is None:
        if (deploy.PUBLIC_MODE and not deploy.is_admin(request)
                and not _compute_limiter.allow(deploy.client_ip(request))):
            raise HTTPException(
                status_code=429,
                detail="Çok fazla tahmin isteği, birkaç dakika sonra tekrar dene. "
                       "/ Too many forecast requests, please try again in a few minutes.",
                headers={"Retry-After": "60"},
            )

        def compute() -> bytes:
            item, series = load_item_series(item_id)
            result = {"item_id": item_id, "item_name": item["name"], **build(item, series)}
            return JSONResponse(jsonable_encoder(result)).body

        job = asyncio.get_running_loop().run_in_executor(
            _worker, lambda: speed.remember(space, key, stamp, compute,
                                            ttl=_FORECAST_TTL, max_entries=_FORECAST_MAX))
        _waiting[flight] = job
        job.add_done_callback(lambda _: _waiting.pop(flight, None))
        body = await asyncio.shield(job)     # ziyaretçi ayrılsa da bekleyen diğerleri sonucu alır

    return Response(body, media_type="application/json")


def _check_horizon(horizon: int, detail: str = "Ufuk 1-30 gün arasında olmalı.") -> None:
    if horizon < 1 or horizon > 30:
        raise HTTPException(status_code=400, detail=detail)


# --------------------------------------------------
# PRICE PREDICTION ENGINE
# --------------------------------------------------


@router.get("/items/{item_id}/prediction")
async def predict_item_price(
    request: Request,
    item_id: ItemId,
    days: int = 30,
    forecast_days: int = 7,
    lang: str = "tr",
):
    # "days" eski istemcilerle uyum için duruyor; modeller mevcut
    # geçmişin tamamını (en fazla 730 gün) kullanır.
    _check_horizon(forecast_days, "Tahmin süresi 1-30 gün arasında olmalı.")
    lang = "en" if lang == "en" else "tr"
    return await _answer(
        request, "prediction", item_id, (forecast_days, lang),
        lambda item, series: analysis.forecast(series, forecast_days, item_name=item["name"], lang=lang))


# --------------------------------------------------
# PREDICTION BACKTESTING / MODEL ACCURACY
# --------------------------------------------------


@router.get("/items/{item_id}/prediction/accuracy")
async def prediction_accuracy(request: Request, item_id: ItemId, days: int = 365, horizon: int = 7):
    _check_horizon(horizon)
    return await _answer(request, "accuracy", item_id, (horizon,),
                         lambda item, series: analysis.accuracy(series, horizon))


# --------------------------------------------------
# TAHMİN MODELİ KARŞILAŞTIRMA
# --------------------------------------------------


def _public_backtest(series, horizon: int) -> dict:
    bt = analysis.backtest(series, horizon)
    public = {k: v for k, v in bt.items() if not k.startswith("_")}

    if bt["success"]:
        public["best_model_mae"] = bt["models"][bt["best_model"]]["mae"]
    else:
        public["models"] = {}
    return public


@router.get("/items/{item_id}/prediction/models")
async def compare_prediction_models(request: Request, item_id: ItemId, days: int = 365, horizon: int = 7):
    _check_horizon(horizon)
    return await _answer(request, "models", item_id, (horizon,),
                         lambda item, series: _public_backtest(series, horizon))


@router.post("/items/{item_id}/import-history")
def import_item_history(item_id: ItemId):
    """Tek bir skin için Steam fiyat geçmişini hemen aktarır."""

    with get_connection() as conn:
        exists = conn.execute(
            "SELECT id FROM items WHERE id = ?", (item_id,)
        ).fetchone()

    if exists is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")

    try:
        results = steam_history.import_items([item_id], db_path=config.DB_PATH)
    except steam_history.SteamHistoryError as error:
        raise HTTPException(status_code=400, detail=str(error))

    result = results[0] if results else {"ok": False, "error": "Skin bulunamadı."}

    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error"))

    return result


@router.get("/history-import/status")
def history_import_status():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT items.id, items.name,
                   COUNT(price_daily.date) AS days,
                   MIN(price_daily.date) AS first_date,
                   MAX(price_daily.date) AS last_date,
                   MAX(price_daily.imported_at) AS imported_at
            FROM items
            LEFT JOIN price_daily ON price_daily.item_id = items.id
            GROUP BY items.id
            ORDER BY items.id
        """).fetchall()

    return {
        "cookie_configured": steam_history.has_cookie(),
        "items": [dict(row) for row in rows]
    }


# ---------- 6) Al/sat sinyali ----------


def _signal(item_id: int) -> dict:
    """Skin sayfası ve /signals aynı hesabı paylaşır; fiyatı değişmeyen skin yeniden hesaplanmaz."""
    return speed.remember_item("signal", item_id, (),
                               lambda: analysis.signal(load_item_series(item_id)[1], 30))


@router.get("/items/{item_id}/signal")
async def get_item_signal(request: Request, item_id: ItemId):
    return await _answer(request, "signal", item_id, (), lambda item, series: _signal(item_id))


@router.get("/signals")
@speed.cached(stale=20 * 60)
def get_all_signals():
    """Tüm takip edilen skinlerin sinyal etiketleri (Market Watch rozetleri için)."""
    with get_connection() as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM items ORDER BY id")]
    result = {}
    for item_id in ids:
        try:
            sig = _signal(item_id)
            result[item_id] = {
                "label": sig["label"], "label_key": sig["label_key"], "score": sig["score"],
            }
        except Exception as error:
            result[item_id] = {"label": "Hata", "label_key": "unknown", "score": None,
                               "error": str(error)}
    return result


# ---------- Piyasa olay takvimi (Major, kasa, güncelleme, Steam indirimi) ----------


@router.get("/events")
def list_events(lang: str = "tr"):
    lang = "en" if lang == "en" else "tr"
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).date()
    return {
        "events": market_events.public_events(lang),
        "upcoming": market_events.next_events(today, lang, limit=8),
    }
