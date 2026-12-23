"""Aynı skinin farklı aşınma seviyelerini karşılaştırma."""

from fastapi import APIRouter, HTTPException, Request
from datetime import datetime, timezone, timedelta
import re
import math

import steam_history

from ..config import WEAR_CACHE_HOURS, WEAR_ORDER, WEAR_SHORT
from .. import deploy
from ..db import get_connection
from ..pricing import _hours_since, get_steam_price, one_fetch, parse_price
from ..schemas import ItemId

router = APIRouter()

# Steam'e ulaşılamadığında (canlı sunucuda sık olur) her ziyarette 5 isteği
# yeniden denemek sayfayı ~10 sn bekletiyor ve sunucuyu yoruyordu: hata
# sonucu da bir süre önbellekte tutulur.
WEAR_ERROR_RETRY_MINUTES = 30
MAX_COMPARE_DAYS = 7300


# ---------- 2) Wear karşılaştırması ----------


def _wear_base_name(item_row):
    name = item_row["name"] or ""
    # "AK-47 | Redline (Field-Tested)" gibi isimlerden wear'i at.
    return re.sub(r"\s*\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$", "", name).strip()


def _mark_error(base_name: str, wear: str) -> None:
    """Hata durumunu yaz; varsa eski fiyat ve geçmiş bilgisi korunur."""
    now_text = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        updated = conn.execute(
            "UPDATE wear_meta SET fetched_at = ?, status = 'error' WHERE base_name = ? AND wear = ?",
            (now_text, base_name, wear),
        ).rowcount
        if not updated:
            conn.execute("""
                INSERT INTO wear_meta
                (base_name, wear, fetched_at, status, current_price, volume, has_history)
                VALUES (?, ?, ?, 'error', NULL, NULL, 0)
            """, (base_name, wear, now_text))


def _refresh_wear(base_name: str, wear: str, cookie: str | None):
    market_hash_name = f"{base_name} ({wear})"
    now_text = datetime.now(timezone.utc).isoformat()

    if cookie:
        try:
            data = steam_history.fetch_price_history(market_hash_name, cookie)
            daily = steam_history.aggregate_daily(data.get("prices") or [])
            if not steam_history.is_usd(data):
                raise steam_history.SteamHistoryError("USD dışı para birimi")
        except steam_history.SteamHistoryError as error:
            text = str(error)
            status = "no_market" if "geçmiş vermedi" in text else "error"
            with get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO wear_meta
                    (base_name, wear, fetched_at, status, current_price, volume, has_history)
                    VALUES (?, ?, ?, ?, NULL, NULL, 0)
                """, (base_name, wear, now_text, status))
            if "çerez" in text.lower():
                raise
            return

        with get_connection() as conn:
            conn.executemany("""
                INSERT OR REPLACE INTO wear_daily (base_name, wear, date, price, volume)
                VALUES (?, ?, ?, ?, ?)
            """, [(base_name, wear, r["date"], r["price"], r["volume"]) for r in daily])
            last = daily[-1] if daily else None
            conn.execute("""
                INSERT OR REPLACE INTO wear_meta
                (base_name, wear, fetched_at, status, current_price, volume, has_history)
                VALUES (?, ?, ?, ?, ?, ?, 1)
            """, (
                base_name, wear, now_text, "ok" if daily else "no_market",
                last["price"] if last else None,
                last["volume"] if last else None,
            ))
        return

    # Çerez yoksa: yalnızca güncel fiyat (priceoverview).
    try:
        data = get_steam_price(market_hash_name)
        price = parse_price(data["lowest_price"]) if data.get("lowest_price") else None
        volume = int(str(data.get("volume") or "0").replace(",", "") or 0)
        status = "ok" if price else "no_market"
    except HTTPException as error:
        price, volume = None, None
        status = "no_market" if "alınamadı" in str(error.detail) else "error"
    except Exception:
        price, volume = None, None
        status = "error"

    if status == "error":
        _mark_error(base_name, wear)
        return

    with get_connection() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO wear_meta
            (base_name, wear, fetched_at, status, current_price, volume, has_history)
            VALUES (?, ?, ?, ?, ?, ?, 0)
        """, (base_name, wear, now_text, status, price, volume))


def _refresh_missing_wears(base_name: str, refresh: bool) -> list[str]:
    """Eskiyen aşınma fiyatlarını Steam'den yeniler; hata metinlerini döndürür."""

    cookie = steam_history.load_cookie()
    requested = 0
    errors = []
    steam_down = False

    for wear in WEAR_ORDER:
        with get_connection() as conn:
            meta = conn.execute(
                "SELECT * FROM wear_meta WHERE base_name = ? AND wear = ?",
                (base_name, wear)
            ).fetchone()

        age = _hours_since(meta["fetched_at"]) if meta else None
        needs_upgrade = bool(cookie) and meta is not None and not meta["has_history"] \
            and meta["status"] != "no_market"
        if meta is not None and meta["status"] == "error":
            fresh = age is not None and age * 60 < WEAR_ERROR_RETRY_MINUTES
        else:
            fresh = age is not None and age < WEAR_CACHE_HOURS

        if fresh and not refresh and not needs_upgrade:
            continue

        if steam_down:
            # Bu istekte Steam zaten hata verdi: diğer aşınmalar için tekrar deneme,
            # onları da hata olarak işaretle (bir sonraki ziyaret de beklemesin).
            _mark_error(base_name, wear)
            continue

        if requested > 0 and cookie:
            # Çerezli geçmiş istekleri arasında bekle; çerezsiz fiyat isteklerini
            # pricing.get_steam_price zaten aralıklandırıyor (iki kez beklemeyelim).
            import time as _time
            _time.sleep(steam_history.REQUEST_DELAY_SECONDS)
        requested += 1

        try:
            _refresh_wear(base_name, wear, cookie)
        except steam_history.SteamHistoryError as error:
            errors.append(str(error))
            cookie = None   # Çerez geçersiz: kalanlar için güncel fiyata düş.
            _refresh_wear(base_name, wear, None)

        with get_connection() as conn:
            row = conn.execute(
                "SELECT status FROM wear_meta WHERE base_name = ? AND wear = ?", (base_name, wear)
            ).fetchone()
        if row is not None and row["status"] == "error":
            steam_down = True

    return errors


@router.get("/items/{item_id}/wear-compare")
def wear_compare(request: Request, item_id: ItemId, days: int = 365, refresh: bool = False):
    """Aynı skinin tüm wear seviyelerinin fiyatlarını karşılaştırır."""

    # Sınırsız gün sayısı tarih hesabını taşırıp 500 veriyordu. Steam pazarı
    # 2012'de açıldı: 20 yıl bütün geçmişi kapsar.
    days = min(max(days, 1), MAX_COMPARE_DAYS)

    # Herkese açık sitede zorla yenileme sadece yöneticiye açık
    # (yoksa ?refresh=1 ile her istekte Steam'e 5 sorgu attırılabiliyordu).
    if deploy.PUBLIC_MODE and not deploy.is_admin(request):
        refresh = False

    with get_connection() as conn:
        item = conn.execute(
            "SELECT id, name, wear FROM items WHERE id = ?", (item_id,)
        ).fetchone()

    if item is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")

    base_name = _wear_base_name(item)
    # Aynı skini aynı anda açan ziyaretçiler Steam'e tek tur istek attırır.
    with one_fetch(f"wear:{base_name}", wait=30):
        errors = _refresh_missing_wears(base_name, refresh)

    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()

    wears = []
    with get_connection() as conn:
        tracked = {
            row["wear"]: row["id"]
            for row in conn.execute(
                "SELECT id, wear FROM items WHERE name = ? OR name LIKE ?",
                (base_name, base_name + " (%")
            ).fetchall()
            if row["wear"]
        }

        for wear in WEAR_ORDER:
            meta = conn.execute(
                "SELECT * FROM wear_meta WHERE base_name = ? AND wear = ?",
                (base_name, wear)
            ).fetchone()
            if meta is None or meta["status"] == "no_market":
                continue

            rows = conn.execute("""
                SELECT date, price, volume FROM wear_daily
                WHERE base_name = ? AND wear = ? AND date >= ?
                ORDER BY date
            """, (base_name, wear, cutoff)).fetchall()

            series = [{"date": r["date"], "price": round(r["price"], 2)} for r in rows]
            # Uzun dönemlerde haftalık örnekle (grafik hafif kalsın).
            if len(series) > 400:
                step = math.ceil(len(series) / 400)
                series = series[::step] + ([series[-1]] if (len(series) - 1) % step else [])

            current = meta["current_price"]
            if current is None and series:
                current = series[-1]["price"]

            volume_30 = None
            if rows:
                recent = [r["volume"] or 0 for r in rows[-30:]]
                volume_30 = round(sum(recent) / max(len(recent), 1), 1)

            first = series[0]["price"] if series else None
            wears.append({
                "wear": wear,
                "short": WEAR_SHORT[wear],
                "current_price": round(current, 2) if current else None,
                "avg_daily_volume_30d": volume_30 if volume_30 is not None else meta["volume"],
                "period_change_percent": (
                    round((current / first - 1) * 100, 2) if current and first else None
                ),
                "status": meta["status"],
                "fetched_at": meta["fetched_at"],
                "tracked_item_id": tracked.get(wear),
                "is_current": wear == item["wear"],
                "series": series,
            })

    cheapest = min((w for w in wears if w["current_price"]), key=lambda w: w["current_price"], default=None)
    for w in wears:
        if cheapest and w["current_price"]:
            w["premium_vs_cheapest_percent"] = round(
                (w["current_price"] / cheapest["current_price"] - 1) * 100, 1
            )

    has_history = any(w["series"] for w in wears)
    all_failed = bool(wears) and all(w["status"] == "error" and not w["current_price"] for w in wears)
    if all_failed:
        errors.append("Steam'e ulaşılamadı; biraz sonra tekrar dene.")

    return {
        "item_id": item_id,
        "base_name": base_name,
        "days": days,
        "has_history": has_history,
        "wears": wears,
        "message": (
            "Wear geçmişleri Steam'den alındı."
            if has_history else
            "Yalnızca güncel fiyatlar gösteriliyor."
            if deploy.PUBLIC_MODE else
            "Yalnızca güncel fiyatlar gösteriliyor. Geçmiş grafiği için .env "
            "dosyasında STEAM_LOGIN_SECURE gerekli."
        ),
        "errors": errors,
    }
