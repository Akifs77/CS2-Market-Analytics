"""Envanter (alış fiyatı, kâr/zarar) uç noktaları."""

from fastapi import APIRouter, HTTPException
from datetime import date, datetime, timedelta, timezone

import analysis

from ..config import STEAM_SELLER_FEE_DIVISOR
from ..db import get_connection, load_item_series
from ..pricing import current_item_price
from ..schemas import InventoryCreate

router = APIRouter()


def _inventory_row(conn, row_id):
    return conn.execute("""
        SELECT inventory.*, items.name AS item_name, items.wear AS wear,
               items.image_url AS image_url
        FROM inventory JOIN items ON items.id = inventory.item_id
        WHERE inventory.id = ?
    """, (row_id,)).fetchone()


@router.get("/inventory")
def get_inventory():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT inventory.*, items.name AS item_name, items.wear AS wear,
                   items.image_url AS image_url
            FROM inventory JOIN items ON items.id = inventory.item_id
            ORDER BY inventory.created_at DESC, inventory.id DESC
        """).fetchall()

    return evaluate_inventory([dict(row) for row in rows])


def evaluate_inventory(rows):
    """Envanter satırlarını güncel fiyatla değerlendirir.
    Herkese açık modda satırlar ziyaretçinin tarayıcısından gelir."""

    price_cache = {}
    entries = []
    total_cost = total_value = 0.0
    priced_cost = 0.0
    missing_prices = 0

    for row in rows:
        item_id = row["item_id"]
        if item_id not in price_cache:
            price_cache[item_id] = current_item_price(item_id)
        current = price_cache[item_id]

        qty = int(row["quantity"])
        cost = float(row["buy_price"]) * qty
        total_cost += cost

        value = current * qty if current else None
        if value is not None:
            total_value += value
            priced_cost += cost
        else:
            missing_prices += 1

        pnl = value - cost if value is not None else None
        net_value = value / STEAM_SELLER_FEE_DIVISOR if value is not None else None

        entries.append({
            **row,
            "current_price": round(current, 2) if current else None,
            "cost": round(cost, 2),
            "value": round(value, 2) if value is not None else None,
            "pnl": round(pnl, 2) if pnl is not None else None,
            "pnl_percent": round(pnl / cost * 100, 2) if pnl is not None and cost else None,
            "net_value_after_fee": round(net_value, 2) if net_value is not None else None,
            "net_pnl_after_fee": round(net_value - cost, 2) if net_value is not None else None,
        })

    total_pnl = total_value - priced_cost
    net_total = total_value / STEAM_SELLER_FEE_DIVISOR

    return {
        "entries": entries,
        "summary": {
            "positions": len(entries),
            "units": sum(int(e["quantity"]) for e in entries),
            "total_cost": round(total_cost, 2),
            "total_value": round(total_value, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_percent": round(total_pnl / priced_cost * 100, 2) if priced_cost else None,
            "net_value_after_fee": round(net_total, 2),
            "net_pnl_after_fee": round(net_total - priced_cost, 2),
            "missing_prices": missing_prices,
            "fee_note": "Steam satışta yaklaşık %15 kesinti alır; 'net' değerler bunu düşer.",
        },
    }


# --------------------------------------------------
# ENVANTER DEĞERİ ZAMAN İÇİNDE
# --------------------------------------------------

HISTORY_MAX_DAYS = 730


def _held_from(row) -> date | None:
    """Skinin envantere girdiği gün: alış tarihi, yoksa kayıt tarihi."""
    for key in ("buy_date", "created_at"):
        value = row.get(key)
        if value:
            parsed = analysis._to_date(value)
            if parsed:
                return parsed
    return None


def inventory_value_history(rows, days: int = 90, today: date | None = None) -> dict:
    """Envanterin günlük değeri, maliyeti ve kâr/zararı.

    Her gün, o gün elde olan kayıtlar (alış tarihi <= gün) o günün
    fiyatıyla değerlenir. Fiyat olmayan günlerde bir önceki fiyat
    kullanılır; skinin ilk fiyatından önceki günler değere katılmaz.
    """

    days = max(7, min(int(days), HISTORY_MAX_DAYS))
    today = today or datetime.now(timezone.utc).date()
    window_start = today - timedelta(days=days - 1)

    prices = {}
    for item_id in {int(row["item_id"]) for row in rows}:
        try:
            _, series = load_item_series(item_id)
        except HTTPException:
            continue
        prices[item_id] = dict(analysis.regularize(series))

    holdings = []
    for row in rows:
        item_id = int(row["item_id"])
        if item_id not in prices or not prices[item_id]:
            continue
        holdings.append({
            "item_id": item_id,
            "qty": int(row["quantity"]),
            "cost": float(row["buy_price"]) * int(row["quantity"]),
            "from": _held_from(row),
            "first": min(prices[item_id]),
            "last": max(prices[item_id]),
        })

    if not holdings:
        return {"days": days, "points": [], "summary": None}

    # Grafik en erken alıştan başlar (pencere içinde kalarak).
    starts = [h["from"] for h in holdings if h["from"]]
    start = max(window_start, min(starts)) if starts and len(starts) == len(holdings) else window_start
    start = min(start, today)

    points = []
    current = start
    while current <= today:
        value = cost = 0.0
        held = 0
        for h in holdings:
            if h["from"] and h["from"] > current:
                continue
            if current < h["first"]:
                continue
            day = min(current, h["last"])
            price = prices[h["item_id"]].get(day)
            if price is None:
                continue
            value += price * h["qty"]
            cost += h["cost"]
            held += h["qty"]
        points.append({
            "date": current.isoformat(),
            "value": round(value, 2),
            "cost": round(cost, 2),
            "pnl": round(value - cost, 2),
            "units": held,
        })
        current += timedelta(days=1)

    valued = [p for p in points if p["units"]]
    summary = None
    if valued:
        first, last = valued[0], valued[-1]
        peak = max(valued, key=lambda p: p["value"])
        low = min(valued, key=lambda p: p["value"])
        change = last["value"] - first["value"]
        summary = {
            "start_date": first["date"],
            "start_value": first["value"],
            "end_value": last["value"],
            "change": round(change, 2),
            "change_percent": round(change / first["value"] * 100, 2) if first["value"] else None,
            # Yeni alışlar değeri artırır; kâr/zarar değişimi bunu hariç tutar.
            "start_pnl": first["pnl"],
            "end_pnl": last["pnl"],
            "pnl_change": round(last["pnl"] - first["pnl"], 2),
            "peak_value": peak["value"],
            "peak_date": peak["date"],
            "low_value": low["value"],
            "low_date": low["date"],
        }

    return {"days": days, "points": points, "summary": summary}


@router.get("/inventory/history")
def get_inventory_history(days: int = 90):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM inventory").fetchall()
    return inventory_value_history([dict(row) for row in rows], days)


@router.post("/inventory")
def add_inventory(entry: InventoryCreate):
    with get_connection() as conn:
        if conn.execute("SELECT id FROM items WHERE id = ?", (entry.item_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Skin bulunamadı. Önce takip listesine ekle.")
        cursor = conn.execute("""
            INSERT INTO inventory (item_id, quantity, buy_price, buy_date, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            entry.item_id, entry.quantity, entry.buy_price,
            entry.buy_date or None, (entry.note or "").strip() or None,
            datetime.now(timezone.utc).isoformat(),
        ))
        row = _inventory_row(conn, cursor.lastrowid)
    return dict(row)


@router.put("/inventory/{entry_id}")
def update_inventory(entry_id: int, entry: InventoryCreate):
    with get_connection() as conn:
        if conn.execute("SELECT id FROM inventory WHERE id = ?", (entry_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Envanter kaydı bulunamadı.")
        conn.execute("""
            UPDATE inventory SET item_id = ?, quantity = ?, buy_price = ?, buy_date = ?, note = ?
            WHERE id = ?
        """, (
            entry.item_id, entry.quantity, entry.buy_price,
            entry.buy_date or None, (entry.note or "").strip() or None, entry_id,
        ))
        row = _inventory_row(conn, entry_id)
    return dict(row)


@router.delete("/inventory/{entry_id}")
def delete_inventory(entry_id: int):
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM inventory WHERE id = ?", (entry_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Envanter kaydı bulunamadı.")
    return {"success": True, "message": "Envanter kaydı silindi."}
