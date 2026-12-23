"""Uygulama genelindeki sabitler ve ayarlar."""

import os
from pathlib import Path

# Proje kök klasörü (main.py'nin bulunduğu yer).
BASE_DIR = Path(__file__).resolve().parent.parent

# Veritabanı varsayılan olarak proje kökündeki market.db.
# Testler veya farklı bir kurulum için CS2_DB_PATH ortam değişkeniyle değiştirilebilir.
DB_PATH = Path(os.environ.get("CS2_DB_PATH", BASE_DIR / "market.db"))

# SQLite WAL kipi: 16 bin satırlık piyasa yenilemesi yazılırken sayfalar okumaya
# devam eder (eski kipte okuyanlar bekler, 5 sn sonra "database is locked" olurdu).
# Yerelde veritabanı OneDrive klasöründe durabildiği için yalnızca sunucuda açılır;
# CS2_SQLITE_WAL=1 / 0 ile elle değiştirilebilir.
SQLITE_WAL = (
    os.environ.get("CS2_SQLITE_WAL", "").strip()
    or os.environ.get("CS2_PUBLIC_MODE", "").strip()
).lower() in ("1", "true", "yes", "on")

# Başka bir yazma sürüyorsa bu kadar saniye beklenir.
SQLITE_TIMEOUT_SECONDS = 15

# Steam fiyatı bu kadar dakika önbellekte tutulur.
CACHE_MINUTES = 15

# Skinport'tan tahmin edilen fiyat daha kısa tutulur ki Steam erken yeniden denensin.
ESTIMATE_CACHE_MINUTES = 5

# Steam yanıt vermezse bu kadar saatten yeni gerçek Steam fiyatı tahmine tercih edilir.
KEEP_STEAM_HOURS = 6

# Arka plan turu ~16 dakikada bir döner; bundan eski fiyat listede "eski" sayılır.
DISPLAY_STALE_MINUTES = 30

# Steam istekleri arası en az süre ve sınır/bağlantı hatasından sonraki mola (saniye).
STEAM_GAP_SECONDS = 2
STEAM_COOLDOWN_SECONDS = 60

# Steam'de fiyatı bulunmayan skinler 6 saatte bir kontrol edilsin.
NO_MARKET_RECHECK_HOURS = 6

# Genel bakış (overview) ayarları.
OVERVIEW_STALE_DAYS = 30
OVERVIEW_SPARK_POINTS = 60
# Dönem başından önceki son gerçek kayıt bundan eskiyse fiyat taşınmaz (veri boşluğu).
OVERVIEW_GAP_DAYS = 60

# Aşınma karşılaştırma, döviz ve envanter ayarları.
WEAR_ORDER = [
    "Factory New",
    "Minimal Wear",
    "Field-Tested",
    "Well-Worn",
    "Battle-Scarred",
]


WEAR_SHORT = {
    "Factory New": "FN",
    "Minimal Wear": "MW",
    "Field-Tested": "FT",
    "Well-Worn": "WW",
    "Battle-Scarred": "BS",
}


WEAR_CACHE_HOURS = 12


FX_CACHE_MINUTES = 60


STEAM_SELLER_FEE_DIVISOR = 1.15   # Steam ~%15 kesinti: satıcıya fiyat / 1.15 kalır.
