"""Envanter (alış fiyatı, kâr/zarar) uç noktaları."""

from fastapi import APIRouter, HTTPException
from datetime import datetime, timezone


from ..config import STEAM_SELLER_FEE_DIVISOR
from ..db import get_connection
from ..pricing import current_item_price
from ..schemas import InventoryCreate, ItemId
from ..skin_prices import SKINPORT_FEE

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
    Herkese açık modda satırlar ziyaretçinin tarayıcısından gelir.
    Takip edilmeyen skinin fiyatı satırda hazırdır (skinport_price) ve
    satış kesintisi de Skinport'unkidir."""

    price_cache = {}
    entries = []
    total_cost = total_value = net_total = 0.0
    priced_cost = 0.0
    missing_prices = 0

    for row in rows:
        item_id = row["item_id"]
        on_skinport = "skinport_price" in row
        if on_skinport:
            current = row["skinport_price"]
        else:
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
        net_value = None
        if value is not None:
            net_value = value * (1 - SKINPORT_FEE) if on_skinport else value / STEAM_SELLER_FEE_DIVISOR
            net_total += net_value

        entries.append({
            **{key: val for key, val in row.items() if key != "skinport_price"},
            "price_source": "skinport" if on_skinport else "tracked",
            "current_price": round(current, 2) if current else None,
            "cost": round(cost, 2),
            "value": round(value, 2) if value is not None else None,
            "pnl": round(pnl, 2) if pnl is not None else None,
            "pnl_percent": round(pnl / cost * 100, 2) if pnl is not None and cost else None,
            "net_value_after_fee": round(net_value, 2) if net_value is not None else None,
            "net_pnl_after_fee": round(net_value - cost, 2) if net_value is not None else None,
        })

    total_pnl = total_value - priced_cost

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
            "fee_note": "Steam fiyat ÷ 1,15 öder, Skinport %8 kesinti alır; 'net' değerler bunu düşer.",
        },
    }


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
def update_inventory(entry_id: ItemId, entry: InventoryCreate):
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
def delete_inventory(entry_id: ItemId):
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM inventory WHERE id = ?", (entry_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Envanter kaydı bulunamadı.")
    return {"success": True, "message": "Envanter kaydı silindi."}
