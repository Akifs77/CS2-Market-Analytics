"""Takip listesinde olmayan skinlerin fiyatı (Skinport tablosu).

Alarm ve envanter kayıtları skini iki yoldan biriyle gösterir:
  item_id            takip listesindeki skin (Steam fiyatı ya da tahmini)
  market_hash_name   herhangi bir skin; fiyatı Skinport'tan gelir
"""

from . import market_all
from .db import get_connection
from .skinport_fallback import MARKET_MAX_AGE_HOURS

MAX_NAME = 120                 # en uzun gerçek ad 61 harf
SKINPORT_FEE = 0.08            # ai_cevap.py ve sitedeki hesaplayıcılarla aynı


def ready() -> bool:
    """Skinport tablosu bellekte mi? (İlk açılışta henüz olmayabilir.)"""
    try:
        market_all._load_index()
    except Exception as error:
        print(f"Skin fiyatları okunamadı: {error}")
        return False
    return bool(market_all._state.get("by_name"))


def rows(names) -> dict:
    """{market_hash_name: satır}; tabloda olmayan adlar sonuçta yer almaz."""
    names = {n for n in names if n}
    if not names or not ready():
        return {}
    table = market_all._state["by_name"]
    return {name: table[name] for name in names if name in table}


def fresh() -> bool:
    """Tablo alarm tetikleyecek kadar yeni mi? Günler öncesinin fiyatıyla bildirim gitmesin."""
    with get_connection() as conn:
        age = market_all._age_minutes(market_all._meta_get(conn, "market_fetched_at"))
    return age is not None and age <= MARKET_MAX_AGE_HOURS * 60


def price(row) -> float | None:
    value = (row or {}).get("price")
    return float(value) if value and float(value) > 0 else None
