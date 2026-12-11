"""Tahmin, geri test, Steam geçmişi aktarımı ve al/sat sinyali uç noktaları."""

import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

import analysis
import steam_history

from .. import config
from ..db import get_connection, load_item_series

router = APIRouter()


# --------------------------------------------------
# PRICE PREDICTION ENGINE
# --------------------------------------------------


@router.get("/items/{item_id}/prediction")
def predict_item_price(
    item_id: int,
    days: int = 30,
    forecast_days: int = 7
):
    # "days" eski istemcilerle uyum için duruyor; modeller mevcut
    # geçmişin tamamını (en fazla 730 gün) kullanır.
    if forecast_days < 1 or forecast_days > 30:
        raise HTTPException(
            status_code=400,
            detail="Tahmin süresi 1-30 gün arasında olmalı."
        )

    item, series = load_item_series(item_id)
    result = analysis.forecast(series, forecast_days)

    return {
        "item_id": item_id,
        "item_name": item["name"],
        **result
    }


# --------------------------------------------------
# PREDICTION BACKTESTING / MODEL ACCURACY
# --------------------------------------------------


@router.get("/items/{item_id}/prediction/accuracy")
def prediction_accuracy(item_id: int, days: int = 365, horizon: int = 7):

    if horizon < 1 or horizon > 30:
        raise HTTPException(
            status_code=400,
            detail="Ufuk 1-30 gün arasında olmalı."
        )

    item, series = load_item_series(item_id)
    result = analysis.accuracy(series, horizon)

    return {
        "item_id": item_id,
        "item_name": item["name"],
        **result
    }


# --------------------------------------------------
# TAHMİN MODELİ KARŞILAŞTIRMA
# --------------------------------------------------


@router.get("/items/{item_id}/prediction/models")
def compare_prediction_models(item_id: int, days: int = 365, horizon: int = 7):

    if horizon < 1 or horizon > 30:
        raise HTTPException(
            status_code=400,
            detail="Ufuk 1-30 gün arasında olmalı."
        )

    item, series = load_item_series(item_id)
    bt = analysis.backtest(series, horizon)
    public = {k: v for k, v in bt.items() if not k.startswith("_")}

    if bt["success"]:
        public["best_model_mae"] = bt["models"][bt["best_model"]]["mae"]
    else:
        public["models"] = {}

    return {
        "item_id": item_id,
        "item_name": item["name"],
        **public
    }


# Rapor tüm skinlerin geri testini çalıştırır; sık istenirse diye kısa önbellek.
_REPORT_CACHE: dict[int, tuple[float, dict]] = {}
_REPORT_TTL_SECONDS = 15 * 60


@router.get("/backtest/report")
def backtest_report(horizon: int = 7, refresh: bool = False):
    """Takip edilen tüm skinler için geri test raporu."""

    if horizon < 1 or horizon > 30:
        raise HTTPException(
            status_code=400,
            detail="Ufuk 1-30 gün arasında olmalı."
        )

    now = time.time()
    cached = _REPORT_CACHE.get(horizon)
    if cached and not refresh and now - cached[0] < _REPORT_TTL_SECONDS:
        return cached[1]

    with get_connection() as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM items ORDER BY id")]

    named = []
    for item_id in ids:
        item, series = load_item_series(item_id)
        named.append((item_id, item["name"], series))

    report = analysis.backtest_report(named, horizon)
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    _REPORT_CACHE[horizon] = (now, report)
    return report


@router.post("/items/{item_id}/import-history")
def import_item_history(item_id: int):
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


@router.get("/items/{item_id}/signal")
def get_item_signal(item_id: int):
    item, series = load_item_series(item_id)
    return {
        "item_id": item_id,
        "item_name": item["name"],
        **analysis.signal(series, 30),
    }


@router.get("/signals")
def get_all_signals():
    """Tüm takip edilen skinlerin sinyal etiketleri (Market Watch rozetleri için)."""
    with get_connection() as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM items ORDER BY id")]
    result = {}
    for item_id in ids:
        try:
            _, series = load_item_series(item_id)
            sig = analysis.signal(series, 30)
            result[item_id] = {
                "label": sig["label"], "label_key": sig["label_key"], "score": sig["score"],
            }
        except Exception as error:
            result[item_id] = {"label": "Hata", "label_key": "unknown", "score": None,
                               "error": str(error)}
    return result
