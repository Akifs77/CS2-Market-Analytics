"""
SkinPulse API (CS2 Skin Market Analytics)

Çalıştırma:
    python -m uvicorn main:app --reload

Sonra site: http://127.0.0.1:8000 (veya Live Server ile :5500).
Yayın (deploy) ayarları için server/deploy.py ve README'deki "Yayına alma".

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
from fastapi.middleware.gzip import GZipMiddleware

from server import accounts, bots, deploy, push as web_push, seo, site, skinport_fallback
from server.db import init_db, ensure_history_table, init_feature_tables
from server.routes import items, analytics, forecast, alerts, wear, inventory, fx, assistant, market, public, cases, pros, catalog, account, bots as bot_routes, push, tradeup as tradeup_routes, loadout as loadout_routes
from server.market_all import init_market_tables, automatic_market_refresher
from server.cases import init_case_tables
from server.pros import init_pro_tables
from server.tasks import (
    automatic_price_updater,
    automatic_history_importer,
    automatic_alert_watcher,
)

# --------------------------------------------------
# UYGULAMA AYARLARI
# --------------------------------------------------

app = FastAPI(title="SkinPulse API")

# Herkese açık mod / yönetici kuralları (server/deploy.py). CORS en dışta
# olsun diye ondan önce eklenir.
deploy.install(app)

# İzinli adresler: Live Server (:5500), yerel uvicorn (:8000) ve
# CS2_CORS_ORIGINS ortam değişkeniyle eklenenler.
app.add_middleware(
    CORSMiddleware,
    allow_origins=deploy.cors_origins(),
    allow_credentials=False,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "DELETE"
    ],
    allow_headers=[
        "Content-Type",
        "X-Admin-Token",
        "Authorization"
    ]
)

# Hız: metin cevapları (sayfa, .js, .css, JSON) sıkıştırılarak gönderilir.
# 1 KB'den küçükler sıkıştırılmaz. Sayfanın indirilen boyutu ~%70-80 küçülür.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

# Uygulama başladığında veritabanını hazırla.
# Sunucuda veritabanı yoksa önce tohum kopyadan (seed/seed.db.gz) kurulur.
deploy.restore_seed_db()
init_db()
ensure_history_table()
init_feature_tables()
init_market_tables()
init_case_tables()
init_pro_tables()
skinport_fallback.init_tables()
bots.init_tables()
web_push.init_tables()     # telefon bildirimleri (server/push.py)

# Kullanıcı hesapları (DATABASE_URL varsa Postgres). Veritabanına ulaşılamazsa
# site yine açılır; tablolar ilk hesap isteğinde yeniden denenir.
try:
    accounts.init_tables()
except Exception as exc:  # noqa: BLE001
    print("Hesap veritabanı hazırlanamadı:", type(exc).__name__)

# Uç noktaları ekle
for module in (items, analytics, forecast, alerts, wear, inventory, fx, assistant, market, public, cases, pros, catalog, account, bot_routes, push, tradeup_routes, loadout_routes):
    app.include_router(module.router)

# Ön yüz dosyaları (index.html, market.html ...) aynı sunucudan. En sona
# eklenir ki API yollarını gölgelemesin.
seo.install(app)           # /skins, /skin/<ad>, /en/..., /llms.txt (arama motoru + yapay zeka)
site.install(app)          # sitemap.xml, robots.txt, alan adı yönlendirmesi
deploy.install_static(app)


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

    # Telefon bildirimleri: tarayıcı alarmlarını birkaç dakikada bir kontrol et.
    app.state.push_watcher_task = asyncio.create_task(web_push.automatic_push_watcher())

    # İlk ziyaretçi beklemesin: piyasa dizinini ve asistan özetini önceden hazırla.
    app.state.warmup_task = asyncio.create_task(asyncio.to_thread(deploy.warm_caches))

    # CS2_INDEXNOW_KEY ayarlıysa sayfa listesini Bing/Yandex'e bildir (bir kez, 90 sn sonra).
    app.state.indexnow_task = asyncio.create_task(asyncio.to_thread(seo.submit_indexnow))

    # Telegram / Discord botu (ortam değişkeni yoksa hiçbir şey yapmaz).
    app.state.bot_task = asyncio.create_task(bots.bot_loop())

    print("Otomatik fiyat takip görevi başlatıldı.")


@app.on_event("shutdown")
async def stop_price_updater():

    history_task = getattr(app.state, "history_importer_task", None)
    if history_task:
        history_task.cancel()

    alert_task = getattr(app.state, "alert_watcher_task", None)
    if alert_task:
        alert_task.cancel()

    bot_task = getattr(app.state, "bot_task", None)
    if bot_task:
        bot_task.cancel()
    push_task = getattr(app.state, "push_watcher_task", None)
    if push_task:
        push_task.cancel()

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
