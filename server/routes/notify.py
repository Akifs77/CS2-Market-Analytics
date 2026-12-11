"""Discord / Telegram bildirim kanalı uç noktaları.

Yerel mod: /notify/settings (oku, kaydet) ve /notify/test.
Herkese açık mod: ayarlar ziyaretçinin tarayıcısında durur; tarayıcı
/public/notify/test ve /public/notify/alert ile ayarları gönderir,
sunucu mesajı yazar, gönderir, hiçbir şey saklamaz. Kötüye kullanıma
karşı ziyaretçi başına hız sınırı vardır ve alarm mesajı yalnızca fiyat
gerçekten hedefi geçtiyse gönderilir.
"""

import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import notify
from ..db import get_connection
from ..deploy import client_ip
from ..pricing import current_item_price

router = APIRouter()

PUBLIC_LIMIT = 30                 # 10 dakikada en fazla gönderim
PUBLIC_WINDOW_SECONDS = 10 * 60
_hits: dict[str, deque] = defaultdict(deque)


class ChannelSettings(BaseModel):
    discord_webhook: str | None = Field(default=None, max_length=300)
    telegram_token: str | None = Field(default=None, max_length=100)
    telegram_chat_id: str | None = Field(default=None, max_length=40)
    lang: str | None = Field(default="tr", max_length=5)


class PublicAlert(BaseModel):
    item_id: int = Field(gt=0)
    condition: str = Field(pattern="^(above|below)$")
    target_price: float = Field(gt=0)


class PublicTestRequest(BaseModel):
    settings: ChannelSettings


class PublicAlertRequest(BaseModel):
    settings: ChannelSettings
    alert: PublicAlert


def _clean_or_400(raw: dict) -> dict:
    try:
        return notify.clean_settings(raw)
    except notify.ChannelError as error:
        raise HTTPException(status_code=400, detail=str(error))


def _require_channel(settings: dict) -> None:
    if not notify.active_channels(settings):
        raise HTTPException(status_code=400, detail="Önce en az bir bildirim kanalı ayarla.")


def _rate_limit(request: Request) -> None:
    ip = client_ip(request)
    now = time.monotonic()
    hits = _hits[ip]
    while hits and now - hits[0] > PUBLIC_WINDOW_SECONDS:
        hits.popleft()
    if len(hits) >= PUBLIC_LIMIT:
        raise HTTPException(status_code=429, detail="Çok fazla bildirim isteği. Birkaç dakika sonra tekrar dene.")
    hits.append(now)
    if len(_hits) > 5000:
        for key in list(_hits)[:1000]:
            _hits.pop(key, None)


def _result(results: dict) -> dict:
    return {"ok": all(r["ok"] for r in results.values()), "results": results}


# ---------- yerel mod ----------

@router.get("/notify/settings")
def get_notify_settings():
    return notify.public_view(notify.load_settings())


@router.put("/notify/settings")
def put_notify_settings(body: ChannelSettings):
    try:
        saved = notify.save_settings(body.model_dump())
    except notify.ChannelError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return notify.public_view(saved)


@router.post("/notify/test")
def post_notify_test():
    settings = notify.load_settings()
    _require_channel(settings)
    return _result(notify.send(settings, notify.test_message(settings.get("lang", "tr"))))


# ---------- herkese açık mod (durumsuz) ----------

@router.post("/public/notify/test")
def public_notify_test(body: PublicTestRequest, request: Request):
    settings = _clean_or_400(body.settings.model_dump())
    _require_channel(settings)
    _rate_limit(request)
    return _result(notify.send(settings, notify.test_message(settings["lang"])))


@router.post("/public/notify/alert")
def public_notify_alert(body: PublicAlertRequest, request: Request):
    settings = _clean_or_400(body.settings.model_dump())
    _require_channel(settings)

    with get_connection() as conn:
        item = conn.execute("SELECT name FROM items WHERE id = ?", (body.alert.item_id,)).fetchone()
    if item is None:
        raise HTTPException(status_code=404, detail="Skin bulunamadı.")

    current = current_item_price(body.alert.item_id)
    alert = body.alert
    hit = bool(current) and (
        (alert.condition == "below" and current <= alert.target_price)
        or (alert.condition == "above" and current >= alert.target_price)
    )
    if not hit:
        raise HTTPException(status_code=409, detail="Fiyat hedefe ulaşmadı; bildirim gönderilmedi.")

    _rate_limit(request)
    text = notify.alert_message(item["name"], alert.condition, alert.target_price,
                                round(current, 2), settings["lang"])
    return _result(notify.send(settings, text))
