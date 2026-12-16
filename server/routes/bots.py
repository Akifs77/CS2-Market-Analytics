"""Telegram / Discord bot uç noktaları (server/bots.py)."""

import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse

from .. import bots

router = APIRouter()

MAX_BODY = 64 * 1024


@router.get("/bot/status")
def bot_status():
    """Sitedeki "Telegram / Discord" bağlantıları için: hangi bot açık, adresleri."""
    return bots.status()


@router.post("/bot/telegram", include_in_schema=False)
async def telegram_webhook(request: Request, background: BackgroundTasks):
    if not bots.verify_telegram(request.headers.get("x-telegram-bot-api-secret-token")):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    body = await request.body()
    if len(body) > MAX_BODY:
        return {"ok": True}
    try:
        update = json.loads(body)
    except ValueError:
        return {"ok": True}
    if isinstance(update, dict):
        # Telegram'a hemen 200 dön; cevap mesajı arkadan gönderilir.
        background.add_task(asyncio.to_thread, bots.handle_telegram_update, update)
    return {"ok": True}


@router.post("/bot/discord", include_in_schema=False)
async def discord_interactions(request: Request):
    body = await request.body()
    if len(body) > MAX_BODY or not bots.verify_discord(
            request.headers.get("x-signature-ed25519"), request.headers.get("x-signature-timestamp"), body):
        return JSONResponse({"detail": "invalid request signature"}, status_code=401)
    try:
        interaction = json.loads(body)
    except ValueError:
        return JSONResponse({"detail": "bad json"}, status_code=400)
    result = await asyncio.to_thread(bots.handle_discord, interaction)
    return JSONResponse(result)
