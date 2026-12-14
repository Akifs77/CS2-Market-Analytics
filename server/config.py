"""Uygulama genelindeki sabitler ve ayarlar."""

import os
from pathlib import Path

# Proje kök klasörü (main.py'nin bulunduğu yer).
BASE_DIR = Path(__file__).resolve().parent.parent

# Veritabanı varsayılan olarak proje kökündeki market.db.
# Testler veya farklı bir kurulum için CS2_DB_PATH ortam değişkeniyle değiştirilebilir.
DB_PATH = Path(os.environ.get("CS2_DB_PATH", BASE_DIR / "market.db"))

# Steam fiyatı bu kadar dakika önbellekte tutulur.
CACHE_MINUTES = 15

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
