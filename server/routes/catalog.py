"""Hız: skin detay sayfasının özellik kutusu için tek skinlik katalog bilgisi.

Önceden her skin sayfası ByMykel kataloğunun tamamını (sıkıştırılmış ~650 KB,
açılınca birkaç MB) ziyaretçinin tarayıcısına indiriyordu. Artık sunucu
kataloğu günde bir kez indirir, sadece gereken alanları tutar ve sayfaya
tek skinin bilgisini (~1 KB) verir.
"""

from __future__ import annotations

import threading
import time

import requests
from fastapi import APIRouter, HTTPException, Query

from ..market_all import CATALOG_URL, HEADERS

router = APIRouter()

CATALOG_TTL_SECONDS = 24 * 60 * 60
_lock = threading.Lock()
_state = {"at": 0.0, "skins": None}


def _slim(skin: dict) -> dict:
    def names(values):
        return [{"name": v.get("name")} for v in (values or []) if isinstance(v, dict) and v.get("name")]

    rarity = skin.get("rarity") or {}
    return {
        "name": skin.get("name"),
        "min_float": skin.get("min_float"),
        "max_float": skin.get("max_float"),
        "rarity": {"name": rarity.get("name"), "color": rarity.get("color")} if rarity else None,
        "collections": names(skin.get("collections")),
        "crates": names(skin.get("crates")),
        "wears": names(skin.get("wears")),
        "paint_index": skin.get("paint_index"),
        "image": skin.get("image"),
    }


def load_catalog(force: bool = False) -> dict:
    """{küçük harf ad: özet} sözlüğü; günde bir yenilenir."""
    with _lock:
        fresh = _state["skins"] is not None and time.time() - _state["at"] < CATALOG_TTL_SECONDS
        if fresh and not force:
            return _state["skins"]
        response = requests.get(CATALOG_URL, timeout=60, headers={"User-Agent": HEADERS["User-Agent"]})
        response.raise_for_status()
        skins: dict = {}
        for skin in response.json():
            key = (skin.get("name") or "").strip().lower()
            if key and key not in skins:   # Doppler fazları aynı adla tekrar eder
                skins[key] = _slim(skin)
        _state.update(at=time.time(), skins=skins)
        return skins


@router.get("/catalog/skin")
def catalog_skin(name: str = Query(..., min_length=2, max_length=200)):
    try:
        skins = load_catalog()
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"Katalog alınamadı: {error}")
    skin = skins.get(name.strip().lower())
    if skin is None:
        raise HTTPException(status_code=404, detail="Skin katalogda yok.")
    return skin
