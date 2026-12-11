"""
CS2 Market Analytics API

Çalıştırma:
    python -m uvicorn main:app --reload

Kod server/ paketine bölünmüştür:
    server/config.py      sabitler ve ayarlar
    server/db.py          SQLite bağlantısı ve tablolar
    server/schemas.py     istek modelleri
    server/pricing.py     Steam fiyatı, önbellek, alarm kontrolü
    server/tasks.py       arka plan görevleri
    server/routes/*.py    API uç noktaları
    server/assistant.py   yapay zeka asistanı (Claude + kural motoru)
"""

import asyncio

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from server.db import init_db, ensure_history_table, init_feature_tables
from server.routes import items, analytics, forecast, alerts, wear, inventory, fx, assistant, market
from server.market_all import init_market_tables, automatic_market_refresher
from server.tasks import (
    automatic_price_updater,
    automatic_history_importer,
    automatic_alert_watcher,
)

# --------------------------------------------------
# UYGULAMA AYARLARI
# --------------------------------------------------

app = FastAPI(title="CS2 Market Analytics API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500"
    ],
    allow_credentials=False,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "DELETE"
    ],
    allow_headers=[
        "Content-Type"
    ]
)

# Uygulama başladığında veritabanını hazırla
init_db()
ensure_history_table()
init_feature_tables()
init_market_tables()

# Uç noktaları ekle
for module in (items, analytics, forecast, alerts, wear, inventory, fx, assistant, market):
    app.include_router(module.router)


# --------------------------------------------------
# ARKA PLAN GÖREVLERİ
# --------------------------------------------------

@app.on_event("startup")
async def start_price_updater():

    app.state.price_updater_task = asyncio.create_task(
        automatic_price_updater()
    )
    app.state.history_importer_task = asyncio.create_task(
        automatic_history_importer()
    )
    app.state.alert_watcher_task = asyncio.create_task(
        automatic_alert_watcher()
    )
    # Tüm skinler (Skinport özeti) 30 dakikada bir tazelenir.
    app.state.market_refresher_task = asyncio.create_task(
        automatic_market_refresher()
    )

    print("Otomatik fiyat takip görevi başlatıldı.")


@app.on_event("shutdown")
async def stop_price_updater():

    history_task = getattr(app.state, "history_importer_task", None)
    if history_task:
        history_task.cancel()

    alert_task = getattr(app.state, "alert_watcher_task", None)
    if alert_task:
        alert_task.cancel()

    market_task = getattr(app.state, "market_refresher_task", None)
    if market_task:
        market_task.cancel()

    task = getattr(
        app.state,
        "price_updater_task",
        None
    )

    if task:

        task.cancel()

        try:
            await task

        except asyncio.CancelledError:
            print("Otomatik fiyat takip görevi başarıyla durduruldu.")
