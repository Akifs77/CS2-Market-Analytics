"""Arka planda çalışan fiyat güncelleyici, geçmiş aktarıcı ve alarm izleyici."""

import asyncio
import time

import steam_history

from . import alert_store, config, history_store, market_all
from .db import get_connection
from .pricing import _start_steam_cooldown
from .routes.items import steam_price


# --------------------------------------------------
# AÇILIŞ: TAZE PİYASA VERİSİ
# --------------------------------------------------

FIRST_REFRESH_TRIES = 3
FIRST_REFRESH_GAP_SECONDS = market_all.FORCE_MIN_SECONDS + 5     # Skinport iki deneme arası


async def first_market_data(warm_caches):
    """Sunucu yeni açıldıysa elindeki tablo tohumdan, yani günler öncesinden kalmadır.

    Önce kalıcı depodaki son tablo, hemen ardından Skinport'un güncel tablosu
    yüklenir. İlk deneme başarısızsa düzenli turu (15 dk) beklemeden yinelenir."""

    await asyncio.to_thread(history_store.restore_market)
    warm = asyncio.create_task(asyncio.to_thread(warm_caches))

    for attempt in range(FIRST_REFRESH_TRIES):
        if attempt:
            await asyncio.sleep(FIRST_REFRESH_GAP_SECONDS)
        try:
            result = await asyncio.to_thread(market_all.refresh_market)
            if result.get("throttled") or result.get("loading"):
                continue                 # başka bir deneme sürüyor; sonucuna sonra bak
            await asyncio.to_thread(market_all._load_index)
            break
        except Exception as error:
            print(f"Açılışta piyasa verisi alınamadı ({attempt + 1}. deneme): {error}")

    await warm


# --------------------------------------------------
# OTOMATİK STEAM FİYAT GÜNCELLEME SİSTEMİ
# --------------------------------------------------


ITEM_GAP_SECONDS = 30          # iki skin arası
RETRY_WAIT_SECONDS = 6 * 60    # başarısızlar için bekleme (tahmin önbelleğinden uzun olmalı)
MAX_RETRIES = 2
MAX_FAILS_IN_A_ROW = 3         # Steam tamamen kapalıysa turu uzatma
CYCLE_SECONDS = 16 * 60        # Steam önbelleğinden (15 dk) biraz uzun


def _steam_failed(result: dict) -> bool:
    source = result.get("source")
    if source in ("old_cache", "database_fallback"):
        return True
    return (
        source == "skinport_estimate"
        and not result.get("cached")
        and result.get("reason") != "no_listing"
    )


def _price_without_steam(item_id: int) -> None:
    """Steam kapalıyken sıradaki skinin fiyatını Skinport tahminiyle tazeler.

    Mola başlatıldığı için Steam'e istek gitmez; yakın tarihli gerçek fiyat korunur."""
    _start_steam_cooldown()
    steam_price(item_id)


async def _update_pass(item_ids: list[int]) -> list[int]:
    """Skinleri sırayla günceller; Steam'den alınamayanları döndürür."""

    failed = []
    in_a_row = 0

    for index, item_id in enumerate(item_ids):
        result = {}
        try:
            result = await asyncio.to_thread(steam_price, item_id)
            bad = _steam_failed(result)
            print(f"Fiyat kontrol edildi: ID={item_id} | Kaynak={result.get('source')}")
        except Exception as error:
            bad = True
            print(f"Fiyat güncelleme hatası: ID={item_id} - {error}")

        if bad:
            failed.append(item_id)
            in_a_row += 1
            if in_a_row >= MAX_FAILS_IN_A_ROW:
                # Kalanlar da eski fiyatta kalmasın; sonraki denemeye de onlardan başlanır.
                rest = item_ids[index + 1:]
                for other in rest:
                    try:
                        await asyncio.to_thread(_price_without_steam, other)
                    except Exception as error:
                        print(f"Fiyat tahmini hatası: ID={other} - {error}")
                return rest + failed
        else:
            in_a_row = 0

        # Önbellekten gelen cevap Steam'e istek atmadı, beklemeye gerek yok.
        used_steam = bad or not result.get("cached")
        if used_steam and index < len(item_ids) - 1:
            await asyncio.sleep(ITEM_GAP_SECONDS)

    return failed


async def update_prices(item_ids: list[int]) -> list[int]:
    """Bir tur: hepsini dener, başarısız olanları bekleyip yeniden dener."""

    pending = await _update_pass(item_ids)
    for _ in range(MAX_RETRIES):
        if not pending:
            break
        print(f"Steam'den alınamayan {len(pending)} skin yeniden denenecek.")
        await asyncio.sleep(RETRY_WAIT_SECONDS)
        pending = await _update_pass(pending)
    return pending


def _warm_overview() -> None:
    """Pazar sayfasının açılışındaki iki ağır cevabı yeni fiyatlarla hazırlar."""
    from .routes import analytics, forecast
    forecast.get_all_signals.warm()
    analytics.get_market_overview.warm(days=30)


async def automatic_price_updater():

    print("Otomatik fiyat takip sistemi hazır.")

    await asyncio.sleep(60)

    while True:
        started = time.monotonic()

        try:
            with get_connection() as conn:
                ids = [row["id"] for row in conn.execute("SELECT id FROM items ORDER BY id")]
            await update_prices(ids)
            await asyncio.to_thread(_warm_overview)     # ziyaretçi yeni hesabı beklemesin

        except asyncio.CancelledError:
            print("Otomatik fiyat takip sistemi durduruldu.")
            raise

        except Exception as error:
            print(f"Otomatik takip sisteminde beklenmeyen hata: {error}")

        await asyncio.sleep(max(5 * 60, CYCLE_SECONDS - (time.monotonic() - started)))


async def automatic_history_importer():
    """Çerez tanımlıysa Steam geçmişini günde bir tazeler."""

    await asyncio.sleep(90)

    while True:
        try:
            if steam_history.has_cookie():
                print("Steam fiyat geçmişi tazeleniyor...")
                await asyncio.to_thread(
                    steam_history.import_items,
                    None,
                    config.DB_PATH,
                    20
                )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Steam geçmiş aktarım hatası: {error}")

        await asyncio.sleep(6 * 60 * 60)


# ---------- 7) Alarmlı skinleri sık kontrol et ----------


async def automatic_alert_watcher():
    """Aktif alarmı olan skinlerin fiyatını 5 dakikada bir kontrol eder.
    Steam cache 15 dk olduğu için Steam'e en fazla 15 dakikada bir gidilir."""

    await asyncio.sleep(45)

    while True:
        try:
            with get_connection() as conn:
                ids = [
                    row["item_id"] for row in conn.execute(
                        "SELECT DISTINCT item_id FROM price_alerts"
                        " WHERE is_active = 1 AND triggered_at IS NULL"
                    )
                ]
            await asyncio.to_thread(alert_store.check_named)      # takip edilmeyen skinler
            for item_id in ids:
                try:
                    await asyncio.to_thread(steam_price, item_id)
                except Exception as error:
                    print(f"Alarm kontrolü [{item_id}] başarısız: {error}")
                await asyncio.sleep(3)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"Alarm izleyici hatası: {error}")

        await asyncio.sleep(5 * 60)
