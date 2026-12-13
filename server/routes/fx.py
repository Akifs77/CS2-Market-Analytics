"""USD/TRY kuru."""

from fastapi import APIRouter, HTTPException
from datetime import datetime, timezone
import requests
import time as _time


from ..config import FX_CACHE_MINUTES
from ..db import get_connection
from ..pricing import _hours_since

router = APIRouter()


# ---------- 4) USD/TRY kuru ----------


_fx_memory = {}


def _fetch_usdtry():
    sources = [
        ("frankfurter.app", "https://api.frankfurter.app/latest?from=USD&to=TRY",
         lambda d: d["rates"]["TRY"]),
        ("open.er-api.com", "https://open.er-api.com/v6/latest/USD",
         lambda d: d["rates"]["TRY"]),
    ]
    last_error = None
    for name, url, pick in sources:
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            rate = float(pick(response.json()))
            if rate > 0:
                return rate, name
        except Exception as error:
            last_error = error
    raise RuntimeError(f"Kur alınamadı: {last_error}")


FX_RETRY_SECONDS = 300
_fx_failed_at = [-1e9]


@router.get("/fx/usdtry")
def get_usdtry():
    cached = _fx_memory.get("USDTRY")
    if cached and _hours_since(cached["fetched_at"]) is not None \
            and _hours_since(cached["fetched_at"]) * 60 < FX_CACHE_MINUTES:
        return {**cached, "cached": True, "stale": False}

    try:
        # Hız: kur servisi az önce cevap vermediyse her ziyarette tekrar
        # 10+10 sn beklemek yerine 5 dk boyunca son kayıtlı kur kullanılır.
        if _time.monotonic() - _fx_failed_at[0] < FX_RETRY_SECONDS:
            raise RuntimeError("Kur servisi az önce cevap vermedi.")
        try:
            rate, source = _fetch_usdtry()
        except Exception:
            _fx_failed_at[0] = _time.monotonic()
            raise
        now_text = datetime.now(timezone.utc).isoformat()
        result = {"pair": "USDTRY", "rate": round(rate, 4), "source": source, "fetched_at": now_text}
        _fx_memory["USDTRY"] = result
        with get_connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO fx_cache (pair, rate, source, fetched_at) VALUES (?, ?, ?, ?)",
                ("USDTRY", rate, source, now_text)
            )
        return {**result, "cached": False, "stale": False}
    except Exception as error:
        with get_connection() as conn:
            row = conn.execute("SELECT * FROM fx_cache WHERE pair = 'USDTRY'").fetchone()
        if row:
            return {
                "pair": "USDTRY", "rate": row["rate"], "source": row["source"],
                "fetched_at": row["fetched_at"], "cached": True, "stale": True,
                "message": "Kur servisine ulaşılamadı; son kayıtlı kur kullanılıyor.",
            }
        raise HTTPException(status_code=502, detail=str(error))
