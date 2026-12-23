"""Steam fiyatı çekme, önbellek, günlük kayıt ve alarm kontrolü."""

from contextlib import contextmanager

from fastapi import HTTPException
from datetime import datetime, timezone, timedelta
import requests
import re
import math
import threading
import time


from .config import (
    CACHE_MINUTES,
    ESTIMATE_CACHE_MINUTES,
    NO_MARKET_RECHECK_HOURS,
    STEAM_COOLDOWN_SECONDS,
    STEAM_GAP_SECONDS,
)
from .db import get_connection


# --------------------------------------------------
# STEAM MARKET BAĞLANTISI
# --------------------------------------------------


_steam_lock = threading.Lock()
_steam_gate = {"next": 0.0, "blocked_until": 0.0}
STEAM_MAX_WAIT_SECONDS = 10

_fetch_locks: dict[str, list] = {}       # ad -> [kilit, kullanan sayısı]


@contextmanager
def one_fetch(name: str, wait: float = 15):
    """Aynı bilgiyi aynı anda isteyenlerden yalnızca biri Steam'e gider.

    Diğerleri bekler ve sonra önbelleğe yeniden bakar. Süre dolarsa yine de
    devam edilir (kilit yalnızca gereksiz isteği önler)."""
    with _steam_lock:
        entry = _fetch_locks.setdefault(name, [threading.Lock(), 0])
        entry[1] += 1
    got = entry[0].acquire(timeout=wait)
    try:
        yield
    finally:
        if got:
            entry[0].release()
        with _steam_lock:
            entry[1] -= 1
            if entry[1] == 0:
                _fetch_locks.pop(name, None)


def _wait_for_steam_slot():
    """Steam isteklerini aralıklandırır; mola sürüyorsa hiç istek atmaz."""

    with _steam_lock:
        now = time.monotonic()
        slot = max(now, _steam_gate["next"])
        if now < _steam_gate["blocked_until"] or slot - now > STEAM_MAX_WAIT_SECONDS:
            raise HTTPException(
                status_code=503,
                detail="Steam istekleri sınırlandırıyor."
            )
        _steam_gate["next"] = slot + STEAM_GAP_SECONDS

    if slot > now:
        time.sleep(slot - now)


def _start_steam_cooldown():
    with _steam_lock:
        _steam_gate["blocked_until"] = time.monotonic() + STEAM_COOLDOWN_SECONDS


def get_steam_price(market_hash_name: str):

    _wait_for_steam_slot()

    url = "https://steamcommunity.com/market/priceoverview/"

    params = {
        "country": "US",
        "currency": 1,
        "appid": 730,
        "market_hash_name": market_hash_name
    }

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/155.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://steamcommunity.com/market/",
        "Accept-Language": "en-US,en;q=0.9"
    }

    try:
        response = requests.get(
            url,
            params=params,
            headers=headers,
            timeout=20
        )

        if response.status_code != 200:
            print("Steam fiyat cevabı:", response.status_code)

        if response.status_code == 429:
            _start_steam_cooldown()
            raise HTTPException(
                status_code=503,
                detail="Steam istekleri sınırlandırıyor."
            )

        response.raise_for_status()

        data = response.json()

        if not isinstance(data, dict) or not data.get("success"):
            raise HTTPException(
                status_code=502,
                detail="Steam fiyat verisi alınamadı."
            )

        return data

    except requests.exceptions.Timeout:
        _start_steam_cooldown()
        raise HTTPException(
            status_code=504,
            detail="Steam bağlantısı zaman aşımına uğradı."
        )

    except requests.exceptions.RequestException as error:
        if isinstance(error, requests.exceptions.ConnectionError):
            _start_steam_cooldown()
        raise HTTPException(
            status_code=502,
            detail=f"Steam bağlantı hatası: {str(error)}"
        )


def save_daily_price(
    item_id: int,
    price: float,
    recorded_at: str = None,
    source: str = None
):
    """Her skin için UTC gününde tek bir fiyat kaydı tutar.

    source='skinport' tahmindir ve o günün gerçek Steam fiyatının üzerine yazmaz."""

    try:
        price = float(price)

        if not math.isfinite(price) or price <= 0:
            return

    except (ValueError, TypeError):
        return

    if recorded_at is None:
        record_time = datetime.now(timezone.utc)

    else:
        try:
            record_time = datetime.fromisoformat(recorded_at)

        except (TypeError, ValueError):
            record_time = datetime.now(timezone.utc)

    if record_time.tzinfo is None:
        record_time = record_time.replace(
            tzinfo=timezone.utc
        )
    else:
        record_time = record_time.astimezone(
            timezone.utc
        )

    day_key = record_time.date().isoformat()

    with get_connection() as conn:

        existing = conn.execute("""
            SELECT id, source FROM price_history
            WHERE item_id = ?
              AND substr(recorded_at, 1, 10) = ?
            ORDER BY recorded_at DESC, id DESC
            LIMIT 1
        """, (item_id, day_key)).fetchone()

        if existing:

            if source and not existing["source"]:
                return

            conn.execute("""
                UPDATE price_history
                SET recorded_at = ?, price = ?, source = ?
                WHERE id = ?
            """, (
                record_time.isoformat(),
                price,
                source,
                existing["id"]
            ))

        else:

            conn.execute("""
                INSERT INTO price_history (
                    item_id,
                    recorded_at,
                    price,
                    source
                )
                VALUES (?, ?, ?, ?)
            """, (
                item_id,
                record_time.isoformat(),
                price,
                source
            ))


def parse_price(price_text: str):

    cleaned = re.sub(
        r"[^0-9.,]",
        "",
        price_text
    )

    cleaned = cleaned.replace(",", "")

    try:
        return float(cleaned)

    except ValueError:
        raise HTTPException(
            status_code=502,
            detail="Steam fiyatı sayıya çevrilemedi"
        )


# --------------------------------------------------
# PRICE ALERT KONTROL SİSTEMİ
# --------------------------------------------------


def check_price_alerts(item_id: int, current_price: float):

    now_text = datetime.now(timezone.utc).isoformat()

    with get_connection() as conn:

        item = conn.execute("""
            SELECT name
            FROM items
            WHERE id = ?
        """, (item_id,)).fetchone()

        if item is None:
            return []

        item_name = item["name"]

        alerts = conn.execute("""
            SELECT *
            FROM price_alerts
            WHERE item_id = ?
              AND is_active = 1
        """, (item_id,)).fetchall()

        triggered_alerts = []
        triggered_entries = []

        for alert in alerts:

            target_price = float(alert["target_price"])
            condition = alert["condition"]

            should_trigger = False

            if condition == "below" and current_price <= target_price:
                should_trigger = True

            elif condition == "above" and current_price >= target_price:
                should_trigger = True

            if should_trigger:

                # Alarmı pasif hale getir ve tetiklenme
                # zamanını/fiyatını kaydet.
                conn.execute("""
                    UPDATE price_alerts
                    SET is_active = 0,
                        triggered_at = ?,
                        triggered_price = ?
                    WHERE id = ?
                      AND is_active = 1
                """, (
                    now_text,
                    current_price,
                    alert["id"]
                ))

                # Kalıcı bildirim geçmişine ekle.
                # alert_id UNIQUE olduğu için aynı alarm
                # ikinci kez geçmişe eklenemez.
                conn.execute("""
                    INSERT OR IGNORE INTO notification_history (
                        alert_id,
                        item_id,
                        item_name,
                        condition,
                        target_price,
                        triggered_price,
                        triggered_at,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    alert["id"],
                    item_id,
                    item_name,
                    condition,
                    target_price,
                    current_price,
                    now_text,
                    now_text
                ))

                triggered_alerts.append(alert["id"])
                triggered_entries.append({
                    "alert_id": alert["id"], "item_id": item_id, "item_name": item_name,
                    "condition": condition, "target_price": target_price,
                    "triggered_price": current_price, "triggered_at": now_text,
                })

                print(
                    f"PRICE ALERT TETİKLENDİ: "
                    f"Alert #{alert['id']} - "
                    f"Item #{item_id} - "
                    f"${current_price}"
                )

    if triggered_entries:
        # Telefon/masaüstü bildirimi (uygulama kapalıyken de) — server/push.py
        try:
            from .push import notify_server_alerts_async
            notify_server_alerts_async(triggered_entries)
        except Exception as error:
            print(f"Web Push bildirimi atlanamadı: {error}")

    return triggered_alerts


# --------------------------------------------------
# STEAM CACHE SİSTEMİ
# --------------------------------------------------


def _skinport_has_price(item_id: int) -> bool:
    from . import skinport_fallback      # döngüsel içe aktarmayı önlemek için burada

    with get_connection() as conn:
        item = conn.execute("SELECT name, market_hash_name FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        return False
    row = skinport_fallback._market_row(item["market_hash_name"] or f"{item['name']} (Field-Tested)")
    return bool(row and row.get("price"))


def get_cached_steam_price(item_id: int):

    with get_connection() as conn:
        row = conn.execute("""
            SELECT *
            FROM steam_cache
            WHERE item_id = ?
        """, (item_id,)).fetchone()

    if row is None:
        return None
    from_skinport = "source" in row.keys() and row["source"] == "skinport"

    try:
        fetched_at = datetime.fromisoformat(row["fetched_at"])
    except (ValueError, TypeError):
        return None

    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    else:
        fetched_at = fetched_at.astimezone(timezone.utc)

    age = datetime.now(timezone.utc) - fetched_at

    # Gelecek tarihli veya geçersiz cache kullanma.
    if age < timedelta(0):
        return None

    has_price = (
        row["lowest_price"] is not None
        and str(row["lowest_price"]).strip() != ""
    )

    # Steam fiyatı 15 dakika, tahmin 5 dakika, fiyatsız kayıt 6 saat geçerli.
    cache_duration = (
        timedelta(minutes=ESTIMATE_CACHE_MINUTES if from_skinport else CACHE_MINUTES)
        if has_price
        else timedelta(hours=NO_MARKET_RECHECK_HOURS)
    )

    # "Steam'de yok" kaydı, Skinport fiyatı sonradan geldiyse 6 saat beklemesin.
    if not has_price and _skinport_has_price(item_id):
        return None

    if age < cache_duration:
        extra = {}
        if from_skinport:
            try:
                with get_connection() as conn2:
                    r = conn2.execute(
                        "SELECT ratio FROM skinport_ratio WHERE item_id = ?",
                        (item_id,)).fetchone()
                ratio = float(r["ratio"]) if r and r["ratio"] else 1.0
                price = float(str(row["lowest_price"]).replace("$", "").replace(",", ""))
                extra = {"skinport_price": round(price / ratio, 2),
                         "steam_ratio": round(ratio, 3)}
            except Exception:
                extra = {}
        return {
            **extra,
            "success": True,
            "lowest_price": row["lowest_price"],
            "median_price": row["median_price"],
            "volume": row["volume"],
            "cached": True,
            "stale": False,
            "source": "skinport_estimate" if from_skinport else "steam_cache",
            "fetched_at": row["fetched_at"],
            "message": (
                "Steam fiyatı alınamadı; bu fiyat Skinport'tan tahmin edildi."
                if from_skinport else
                "Steam fiyatı cache üzerinden gösteriliyor."
                if has_price
                else "Steam'de fiyat bulunamadı. "
                     "Yeniden kontrol zamanı bekleniyor."
            )
        }

    return None


def _hours_since(text):
    try:
        moment = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - moment).total_seconds() / 3600


def current_item_price(item_id: int):
    """Bilinen en güncel fiyat: Steam cache > son günlük kayıt > items.price."""

    with get_connection() as conn:
        cache = conn.execute(
            "SELECT lowest_price FROM steam_cache WHERE item_id = ?",
            (item_id,)
        ).fetchone()

        if cache and cache["lowest_price"]:
            try:
                value = parse_price(str(cache["lowest_price"]))
                if value > 0:
                    return value
            except HTTPException:
                pass

        live = conn.execute("""
            SELECT price FROM price_history
            WHERE item_id = ? ORDER BY recorded_at DESC, id DESC LIMIT 1
        """, (item_id,)).fetchone()
        daily = conn.execute("""
            SELECT price FROM price_daily
            WHERE item_id = ? ORDER BY date DESC LIMIT 1
        """, (item_id,)).fetchone()
        item = conn.execute(
            "SELECT price FROM items WHERE id = ?", (item_id,)
        ).fetchone()

    for row in (live, daily, item):
        if row and row["price"] and float(row["price"]) > 0:
            return float(row["price"])

    return None
