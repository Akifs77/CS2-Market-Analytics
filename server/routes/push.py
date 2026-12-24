"""Anlık bildirim (Web Push) uç noktaları. Ayrıntı: server/push.py"""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, Field

from .. import deploy, push, push_store
from ..schemas import Price, SkinRef

router = APIRouter()

_sync_limiter = deploy.RateLimiter(40)       # IP başına 10 dakikada
_test_limiter = deploy.RateLimiter(4)


class SubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=10, max_length=100)


class Subscription(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)
    keys: SubscriptionKeys


class PushAlert(SkinRef):
    id: int | str
    condition: str = Field(pattern="^(above|below)$")
    target_price: Price
    is_active: int = 1
    paused: bool = False         # kullanıcı durdurdu (is_active 0 tetiklenmiş de olabilir)


class SyncBody(BaseModel):
    subscription: Subscription
    alerts: list[PushAlert] | None = Field(default=None, max_length=push.MAX_ALERTS)
    # Boşsa kayıtlı olan kalır: sw.js aboneliği yenilerken kipi ve dili bilmez.
    mode: str | None = Field(default=None, pattern="^(browser|server)$")
    lang: str | None = Field(default=None, pattern="^(tr|en)$")
    old_endpoint: str | None = Field(default=None, max_length=1000)


class EndpointBody(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)
    lang: str = Field(default="tr", pattern="^(tr|en)$")


def _limit(limiter, request: Request):
    if deploy.PUBLIC_MODE and not limiter.allow(deploy.client_ip(request)):
        raise HTTPException(429, "Çok fazla istek, biraz sonra tekrar dene. / Too many requests.")


def _keys() -> dict | None:
    """Kalıcı anahtara ulaşılamıyorsa None: geçici bir anahtarla abone olunmasın."""
    try:
        return push.vapid_keys()
    except Exception as error:
        print(f"Web Push: anahtar okunamadı ({type(error).__name__}).")
        return None


@router.get("/push/config")
def push_config():
    if not push.enabled():
        return {"enabled": False}
    keys = _keys()
    if keys is None:
        return {"enabled": False}
    return {"enabled": True, "public_key": keys["public"], "interval": push.interval()}


@router.post("/push/sync")
def push_sync(body: SyncBody, request: Request, tasks: BackgroundTasks):
    """Aboneliği ve (tarayıcı modunda) aktif alarmları kaydeder."""
    if not push.enabled():
        raise HTTPException(503, "Anlık bildirimler kapalı.")
    _limit(_sync_limiter, request)
    keys = _keys()
    if keys is None:
        raise HTTPException(503, "Bildirimler şu an kullanılamıyor, biraz sonra tekrar dene. / Try again soon.")
    mode = body.mode
    if deploy.PUBLIC_MODE and not deploy.is_admin(request):
        mode = "browser"           # sunucudaki ortak alarmlar herkese açık değil
    try:
        result = push.subscribe(
            body.subscription.endpoint, body.subscription.keys.p256dh, body.subscription.keys.auth,
            mode=mode, lang=body.lang, old_endpoint=body.old_endpoint,
            alerts=None if body.alerts is None or mode == "server"
            else [a.model_dump() for a in body.alerts],
        )
    except ValueError:
        raise HTTPException(400, "Geçersiz bildirim aboneliği. / Invalid push subscription.")
    tasks.add_task(push_store.sync, 0)       # cevap beklemesin; meşgulse düzenli tur yazar
    return {"ok": True, **result, "public_key": keys["public"]}


@router.post("/push/unsubscribe")
def push_unsubscribe(body: EndpointBody, request: Request, tasks: BackgroundTasks):
    _limit(_sync_limiter, request)
    tasks.add_task(push_store.sync, 0)
    return {"ok": True, "removed": push.unsubscribe(body.endpoint)}


@router.post("/push/test")
def push_test(body: EndpointBody, request: Request):
    """Kayıtlı aboneliğe deneme bildirimi (sadece kayıtlı adreslere)."""
    _limit(_test_limiter, request)
    sub = push.get_subscription(body.endpoint)
    if sub is None:
        raise HTTPException(404, "Abonelik bulunamadı. / Subscription not found.")
    status = push.send(sub, push.test_message(body.lang), ttl=600)
    return {"ok": 200 <= status < 300, "status": status}
