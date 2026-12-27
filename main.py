"""
SkinPulse API (CS2 Skin Market Analytics)

Çalıştırma:
    python -m uvicorn main:app --reload

Sonra site: http://127.0.0.1:8000 (veya Live Server ile :5500).
Yayın (deploy) ayarları için server/deploy.py ve docs/turkce.md'deki "Yayına alma".

Kod server/ paketine bölünmüştür:
    server/config.py      sabitler ve ayarlar
    server/db.py          SQLite bağlantısı ve tablolar
    server/schemas.py     istek modelleri
    server/pricing.py     Steam fiyatı, önbellek, alarm kontrolü
    server/tasks.py       arka plan görevleri
    server/http_basics.py HEAD istekleri ve hatalı istek cevapları
    server/routes/*.py    API uç noktaları
    server/assistant.py   yapay zeka asistanı (Claude + kural motoru)
"""

import asyncio
import threading

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from server import accounts, bots, deploy, history_store, http_basics, push as web_push, push_store, seo, site, skinport_fallback, speed
from server.db import drop_orphan_journal, init_db, ensure_history_table, init_feature_tables
from server.routes import items, analytics, forecast, alerts, wear, inventory, fx, assistant, market, public, cases, pros, catalog, account, bots as bot_routes, push, tradeup as tradeup_routes, loadout as loadout_routes, takas as takas_routes, renk as renk_routes
from server.market_all import init_market_tables, automatic_market_refresher
from server.cases import init_case_tables
from server.pros import init_pro_tables
from server.tasks import (
    automatic_price_updater,
    automatic_history_importer,
    automatic_alert_watcher,
    first_market_data,
)

# --------------------------------------------------
# UYGULAMA AYARLARI
# --------------------------------------------------

app = FastAPI(title="SkinPulse API")

# Herkese açık mod / yönetici kuralları (server/deploy.py). CORS en dışta
# olsun diye ondan önce eklenir.
deploy.install(app)

# İzinli adresler: Live Server (:5500), yerel uvicorn (:8000) ve
# CS2_CORS_ORIGINS ortam değişkeniyle eklenenler. iPhone uygulaması API'ye
# "capacitor://localhost" adresinden gelir; sunucuda bu değişkene yazılır.
app.add_middleware(
    CORSMiddleware,
    allow_origins=deploy.cors_origins(),
    allow_credentials=False,
    allow_methods=[
        "GET",
        "HEAD",
        "POST",
        "PUT",
        "DELETE"
    , "PATCH"],
    allow_headers=[
        "Content-Type",
        "X-Admin-Token",
        "Authorization"
    ],
    expose_headers=["Retry-After"],
    max_age=86400      # izin sorgusu (preflight) her istekte yinelenmesin
)

# Hız: metin cevapları (sayfa, .js, .css, JSON) sıkıştırılarak gönderilir.
# 1 KB'den küçükler sıkıştırılmaz. Sayfanın indirilen boyutu ~%70-80 küçülür.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

# Uygulama başladığında veritabanını hazırla.
# Sunucuda veritabanı yoksa önce tohum kopyadan (seed/seed.db.gz) kurulur.
drop_orphan_journal()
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

# Render diski sildiyse biriken fiyat geçmişini Postgres'ten geri al (server/history_store.py).
history_store.restore_core()

# Uç noktaları ekle
for module in (items, analytics, forecast, alerts, wear, inventory, fx, assistant, market, public, cases, pros, catalog, account, bot_routes, push, tradeup_routes, loadout_routes, takas_routes, renk_routes):
    app.include_router(module.router)

# Ön yüz dosyaları (index.html, market.html ...) aynı sunucudan. En sona
# eklenir ki API yollarını gölgelemesin.
seo.install(app)           # /skins, /skin/<ad>, /en/..., /llms.txt (arama motoru + yapay zeka)
site.install(app)          # sitemap.xml, robots.txt, alan adı yönlendirmesi
deploy.install_static(app)


# HEAD: arama motorları, bağlantı önizlemeleri ve çalışırlık denetçileri sayfayı
# indirmeden yoklar. En dışta durur ki bütün kurallar GET ile aynı işlesin.
app.add_middleware(http_basics.HeadSupport)
app.add_exception_handler(RequestValidationError, http_basics.validation_error)
app.add_exception_handler(accounts.AccountError, lambda request, error: account._error(error))


# --------------------------------------------------
# ARKA PLAN GÖREVLERİ
# --------------------------------------------------

@app.on_event("startup")
async def start_background_tasks():

    jobs = {
        # Son kaydedilen + güncel piyasa verisi; ilk ziyaretçi beklemesin diye
        # piyasa dizini ve asistan özeti de burada hazırlanır.
        "warmup_task": first_market_data(deploy.warm_caches),
        "price_updater_task": automatic_price_updater(),
        "history_importer_task": automatic_history_importer(),
        "alert_watcher_task": automatic_alert_watcher(),
        # Tüm skinler (Skinport özeti) 15 dakikada bir tazelenir.
        "market_refresher_task": automatic_market_refresher(),
        # Fiyat geçmişini saatte bir kalıcı veritabanına yaz (DATABASE_URL varsa).
        "history_saver_task": history_store.automatic_history_saver(),
        # Telefon bildirimleri: tarayıcı alarmlarını birkaç dakikada bir kontrol et.
        "push_watcher_task": web_push.automatic_push_watcher(),
        # Telegram / Discord botu (ortam değişkeni yoksa hiçbir şey yapmaz).
        "bot_task": bots.bot_loop(),
    }
    app.state.background_tasks = []
    for name, job in jobs.items():
        task = asyncio.create_task(job, name=name)
        setattr(app.state, name, task)
        app.state.background_tasks.append(task)

    # CS2_INDEXNOW_KEY ayarlıysa sayfa listesini Bing/Yandex'e bildir (bir kez, 90 sn sonra).
    # Kendi iş parçacığında bekler: kapanış onu beklemez.
    threading.Thread(target=seo.submit_indexnow, name="indexnow", daemon=True).start()

    print("Arka plan görevleri başlatıldı.")


@app.on_event("shutdown")
async def stop_background_tasks():

    # Önce yeni iş başlatanları durdur, sonra son fiyatları kaydet.
    tasks = getattr(app.state, "background_tasks", [])
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=3)

    # Bildirim abonelikleri ve fiyat geçmişi aynı anda: kapanış süresi kısıtlı.
    await asyncio.gather(asyncio.to_thread(push_store.sync, 5, True), history_store.save_on_shutdown())

    forecast.stop_worker()
    speed.close()
    print("Arka plan görevleri durduruldu.")
