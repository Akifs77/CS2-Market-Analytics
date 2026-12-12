"""Arka planda çalışan fiyat güncelleyici, geçmiş aktarıcı ve alarm izleyici."""

from datetime import datetime, timezone, timedelta
import asyncio

import steam_history

from . import config
from .config import NO_MARKET_RECHECK_HOURS
from .db import get_connection
from .routes.items import steam_price


# --------------------------------------------------
# OTOMATİK STEAM FİYAT GÜNCELLEME SİSTEMİ
# --------------------------------------------------


async def automatic_price_updater():

    print("Otomatik fiyat takip sistemi hazır.")

    await asyncio.sleep(60)

    while True:

        try:
            print("Fiyat güncelleme döngüsü başladı.")

            with get_connection() as conn:
                items = conn.execute("""
                    SELECT
                        items.id,
                        items.name,
                        items.market_hash_name,
                        steam_cache.fetched_at,
                        steam_cache.lowest_price
                    FROM items
                    LEFT JOIN steam_cache
                        ON items.id = steam_cache.item_id
                    ORDER BY items.id
                """).fetchall()

            if not items:
                print("Takip edilecek skin bulunamadı.")
                await asyncio.sleep(30 * 60)
                continue

            rate_limited = False

            for index, item in enumerate(items):

                item_id = item["id"]
                item_name = item["name"]
                market_hash_name = (
                    item["market_hash_name"] or "Varsayılan isim"
                )

                try:

                    # Fiyat bulunamayan kayıtları 6 saat boyunca atla.
                    fetched_at_text = item["fetched_at"]
                    cached_price = item["lowest_price"]

                    has_cached_price = (
                        cached_price is not None
                        and str(cached_price).strip() != ""
                    )

                    if fetched_at_text and not has_cached_price:

                        try:
                            fetched_at = datetime.fromisoformat(
                                fetched_at_text
                            )

                            if fetched_at.tzinfo is None:
                                fetched_at = fetched_at.replace(
                                    tzinfo=timezone.utc
                                )
                            else:
                                fetched_at = fetched_at.astimezone(
                                    timezone.utc
                                )

                            age = (
                                datetime.now(timezone.utc) - fetched_at
                            )

                            if (
                                age >= timedelta(0)
                                and age < timedelta(
                                    hours=NO_MARKET_RECHECK_HOURS
                                )
                            ):

                                remaining = (
                                    timedelta(
                                        hours=NO_MARKET_RECHECK_HOURS
                                    ) - age
                                )

                                print(
                                    f"Negatif cache aktif: "
                                    f"ID={item_id} | {item_name} | "
                                    f"Tekrar kontrol: "
                                    f"{remaining.total_seconds() / 3600:.1f} saat"
                                )

                                continue

                        except (ValueError, TypeError):
                            pass

                    # Normal fiyat kontrolü
                    result = await asyncio.to_thread(
                        steam_price,
                        item_id
                    )

                    source = result.get("source")

                    if source == "skinport_estimate":
                        print(
                            f"Steam yok, Skinport'tan hesaplandı: "
                            f"ID={item_id} | {item_name}"
                        )
                        # Steam zaten yanıt vermiyor: kalanları beklemeden geç.
                        continue

                    if source in (
                        "database_fallback",
                        "old_cache"
                    ):

                        print(
                            f"Steam erişim sorunu: "
                            f"ID={item_id} | {item_name} | "
                            f"{market_hash_name}"
                        )

                        rate_limited = True
                        break

                    elif source == "no_market_data":

                        print(
                            f"Fiyat verisi bulunamadı: "
                            f"ID={item_id} | {item_name} | "
                            f"{market_hash_name}"
                        )

                    else:

                        print(
                            f"Fiyat kontrol edildi: "
                            f"ID={item_id} | {item_name} | "
                            f"{market_hash_name} | "
                            f"Kaynak={source}"
                        )

                except Exception as error:

                    print(
                        f"Fiyat güncelleme hatası: "
                        f"ID={item_id} | {item_name} - {error}"
                    )

                    rate_limited = True
                    break

                if index < len(items) - 1:
                    await asyncio.sleep(30)

            if rate_limited:

                print(
                    "Steam erişim sorunu. "
                    "60 dakika bekleniyor."
                )

                await asyncio.sleep(60 * 60)

            else:

                print(
                    "Tüm skinler kontrol edildi. "
                    "Sonraki döngü 30 dakika sonra başlayacak."
                )

                await asyncio.sleep(30 * 60)

        except asyncio.CancelledError:
            print("Otomatik fiyat takip sistemi durduruldu.")
            raise

        except Exception as error:

            print(
                f"Otomatik takip sisteminde beklenmeyen hata: {error}"
            )

            print("5 dakika sonra tekrar denenecek.")
            await asyncio.sleep(5 * 60)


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
                        "SELECT DISTINCT item_id FROM price_alerts WHERE is_active = 1"
                    )
                ]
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
