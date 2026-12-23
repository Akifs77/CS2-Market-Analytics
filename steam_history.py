"""
Steam Community Market fiyat geçmişini veritabanına aktarır.

Steam'in pricehistory servisi her skin için piyasaya çıktığı günden bu yana
günlük medyan satış fiyatını ve satış adedini verir (son ~30 gün saatlik).
Bu servis yalnızca Steam'e giriş yapmış bir hesapla çalışır, bu yüzden
kendi tarayıcındaki "steamLoginSecure" çerezine ihtiyaç var.

Kurulum:
  1. Bu dosyanın yanına ".env" adında bir dosya oluştur.
  2. İçine tek satır yaz:  STEAM_LOGIN_SECURE=buraya_cerez_degeri
  3. Çalıştır:  python steam_history.py          (tüm skinler)
               python steam_history.py 2 4      (sadece ID 2 ve 4)

Çerez senin Steam oturumundur: kimseyle paylaşma, .env dosyasını
hiçbir yere yükleme.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "market.db"
ENV_PATH = BASE_DIR / ".env"

PRICEHISTORY_URL = "https://steamcommunity.com/market/pricehistory/"
REQUEST_DELAY_SECONDS = 4
SOURCE_NAME = "steam_history"


class SteamHistoryError(Exception):
    """Kullanıcıya gösterilebilecek Türkçe hata mesajı taşır."""


# --------------------------------------------------
# AYARLAR
# --------------------------------------------------

def load_cookie() -> str | None:
    """Çerezi önce ortam değişkeninden, yoksa .env dosyasından okur."""

    value = os.environ.get("STEAM_LOGIN_SECURE")

    if not value and ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("STEAM_LOGIN_SECURE="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                break

    if value:
        # Kopyalarken gelen boşluk, tırnak ya da sondaki virgülü temizle.
        value = value.strip().strip('"').strip("'").rstrip(",").strip()

    return value or None


def has_cookie() -> bool:
    return load_cookie() is not None


# --------------------------------------------------
# VERİTABANI
# --------------------------------------------------

def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_daily (
            item_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            price REAL NOT NULL,
            volume INTEGER,
            source TEXT NOT NULL,
            imported_at TEXT NOT NULL,
            PRIMARY KEY (item_id, date),
            FOREIGN KEY (item_id) REFERENCES items(id)
        )
    """)


def last_import_time(conn: sqlite3.Connection, item_id: int):
    row = conn.execute(
        "SELECT MAX(imported_at) FROM price_daily WHERE item_id = ?",
        (item_id,)
    ).fetchone()

    if not row or not row[0]:
        return None

    try:
        return datetime.fromisoformat(row[0])
    except ValueError:
        return None


# --------------------------------------------------
# STEAM
# --------------------------------------------------

def fetch_price_history(market_hash_name: str, cookie: str) -> dict:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/155.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://steamcommunity.com/market/",
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": f"steamLoginSecure={cookie}",
    }

    params = {
        "country": "US",
        "currency": 1,
        "appid": 730,
        "market_hash_name": market_hash_name,
    }

    for attempt in range(2):
        try:
            response = requests.get(
                PRICEHISTORY_URL,
                params=params,
                headers=headers,
                timeout=30,
            )
        except requests.exceptions.RequestException as error:
            raise SteamHistoryError(f"Steam'e bağlanılamadı: {error}")

        if response.status_code == 429 and attempt == 0:
            print("  Steam istekleri sınırladı, 60 sn bekleniyor...")
            time.sleep(60)
            continue

        if response.status_code in (400, 401, 403):
            raise SteamHistoryError(
                f"Steam isteği reddetti (HTTP {response.status_code}, yanıt: "
                f"{response.text[:60]!r}). Çerez geçersiz ya da yanlış "
                "siteden alınmış olabilir: steamLoginSecure değerini "
                "store.steampowered.com'dan değil steamcommunity.com'dan al."
            )

        if response.status_code == 429:
            raise SteamHistoryError(
                "Steam istekleri sınırlıyor. Biraz bekleyip tekrar dene."
            )

        if response.status_code != 200:
            raise SteamHistoryError(
                f"Steam beklenmeyen yanıt verdi (HTTP {response.status_code})."
            )

        try:
            data = response.json()
        except ValueError:
            raise SteamHistoryError(
                "Steam JSON yerine sayfa döndürdü; büyük ihtimalle çerez "
                "geçersiz. Yeni steamLoginSecure değerini .env'ye yaz."
            )

        if not data or not data.get("success"):
            raise SteamHistoryError(
                "Steam bu skin için geçmiş vermedi (isim yanlış ya da "
                "markette hiç satılmamış olabilir)."
            )

        return data

    raise SteamHistoryError("Steam yanıt vermedi.")


def parse_steam_date(text: str) -> datetime:
    # Örnek: "Mar 27 2014 01: +0"
    cleaned = text.split(":")[0].strip()
    return datetime.strptime(cleaned, "%b %d %Y %H").replace(
        tzinfo=timezone.utc
    )


def aggregate_daily(prices: list) -> list[dict]:
    """Saatlik/günlük Steam kayıtlarını UTC gününe göre birleştirir.

    Fiyat: satış adediyle ağırlıklı ortalama medyan fiyat.
    Hacim: o günün toplam satış adedi.
    """

    buckets = defaultdict(lambda: [0.0, 0, []])

    for entry in prices:
        try:
            moment = parse_steam_date(entry[0])
            price = float(entry[1])
            volume = int(str(entry[2]).replace(",", "") or 0)
        except (ValueError, TypeError, IndexError):
            continue

        if price <= 0:
            continue

        bucket = buckets[moment.date().isoformat()]
        bucket[0] += price * max(volume, 0)
        bucket[1] += max(volume, 0)
        bucket[2].append(price)

    result = []

    for day in sorted(buckets):
        weighted_sum, volume, raw_prices = buckets[day]

        if volume > 0:
            price = weighted_sum / volume
        else:
            price = sum(raw_prices) / len(raw_prices)

        result.append({
            "date": day,
            "price": round(price, 4),
            "volume": volume,
        })

    return result


def is_usd(data: dict) -> bool:
    prefix = (data.get("price_prefix") or "").strip()
    suffix = (data.get("price_suffix") or "").strip()
    return prefix == "$" and suffix in ("", "USD")


# --------------------------------------------------
# AKTARMA
# --------------------------------------------------

def import_item(conn: sqlite3.Connection, item_id: int,
                market_hash_name: str, cookie: str) -> dict:
    data = fetch_price_history(market_hash_name, cookie)

    if not is_usd(data):
        raise SteamHistoryError(
            "Steam fiyatları USD dışında bir para biriminde döndü "
            f"(önek '{data.get('price_prefix')}', sonek "
            f"'{data.get('price_suffix')}'). Site USD ile çalıştığı için "
            "aktarılmadı."
        )

    daily = aggregate_daily(data.get("prices") or [])
    now_text = datetime.now(timezone.utc).isoformat()

    ensure_table(conn)

    conn.executemany("""
        INSERT INTO price_daily (item_id, date, price, volume, source, imported_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_id, date) DO UPDATE SET
            price = excluded.price,
            volume = excluded.volume,
            source = excluded.source,
            imported_at = excluded.imported_at
    """, [
        (item_id, row["date"], row["price"], row["volume"],
         SOURCE_NAME, now_text)
        for row in daily
    ])

    conn.commit()

    return {
        "item_id": item_id,
        "days": len(daily),
        "first_date": daily[0]["date"] if daily else None,
        "last_date": daily[-1]["date"] if daily else None,
    }


def import_items(item_ids: list[int] | None = None,
                 db_path: Path = DB_PATH,
                 skip_if_imported_within_hours: float | None = None,
                 log=print) -> list[dict]:
    cookie = load_cookie()

    if not cookie:
        raise SteamHistoryError(
            "STEAM_LOGIN_SECURE bulunamadı. Bu dosyanın yanındaki .env "
            "dosyasına STEAM_LOGIN_SECURE=... satırını ekle."
        )

    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    ensure_table(conn)

    try:
        query = "SELECT id, name, market_hash_name FROM items"
        params: tuple = ()

        if item_ids:
            marks = ",".join("?" for _ in item_ids)
            query += f" WHERE id IN ({marks})"
            params = tuple(item_ids)

        items = conn.execute(query + " ORDER BY id", params).fetchall()
        results = []
        requested = 0

        for item in items:
            name = item["market_hash_name"] or item["name"]

            if skip_if_imported_within_hours is not None:
                last = last_import_time(conn, item["id"])
                if last is not None:
                    age_hours = (
                        datetime.now(timezone.utc) - last
                    ).total_seconds() / 3600
                    if age_hours < skip_if_imported_within_hours:
                        continue

            if requested > 0:
                time.sleep(REQUEST_DELAY_SECONDS)
            requested += 1

            log(f"[{item['id']}] {name} aktarılıyor...")

            try:
                summary = import_item(conn, item["id"], name, cookie)
                summary["ok"] = True
                log(
                    f"  {summary['days']} gün aktarıldı "
                    f"({summary['first_date']} → {summary['last_date']})"
                )
            except SteamHistoryError as error:
                summary = {"item_id": item["id"], "ok": False,
                           "error": str(error)}
                log(f"  Atlandı: {error}")

                # Çerez sorunuysa diğer skinleri denemenin anlamı yok.
                if "çerez" in str(error).lower():
                    results.append(summary)
                    break

            results.append(summary)

        return results

    finally:
        conn.close()


if __name__ == "__main__":
    ids = [int(arg) for arg in sys.argv[1:] if arg.isdigit()]

    try:
        outcome = import_items(ids or None)
    except SteamHistoryError as error:
        print("HATA:", error)
        sys.exit(1)

    ok = sum(1 for row in outcome if row.get("ok"))
    print(f"\nBitti: {ok}/{len(outcome)} skin aktarıldı.")
