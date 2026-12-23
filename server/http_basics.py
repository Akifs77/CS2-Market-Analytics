"""Bütün uygulama için ortak HTTP davranışı: HEAD istekleri ve hatalı istek cevabı."""

from __future__ import annotations

import math

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class HeadSupport:
    """HEAD isteğini GET gibi işler, gövdeyi göndermeden başlıkları döndürür.

    FastAPI GET adreslerine HEAD'i kendiliğinden eklemez; / ve /skin/... 405
    dönüyordu. Cevabın durum kodu ve başlıkları GET ile aynıdır."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "HEAD":
            await self.app(scope, receive, send)
            return

        async def send_headers_only(message):
            if message["type"] == "http.response.body":
                message = {**message, "body": b""}
            await send(message)

        await self.app({**scope, "method": "GET"}, receive, send_headers_only)


def _finite(value):
    """JSON'a yazılamayan sonsuz / NaN sayıları metne çevirir."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """422 cevabı. Gönderilen değer (`input`) geri yazılmaz: cevap büyümesin,
    şifre gibi alanlar görünmesin. 1e999 gibi sayılar JSON'a yazılamayıp 500'e
    dönüşmesin diye metne çevrilir."""
    errors = [{k: v for k, v in e.items() if k in ("type", "loc", "msg", "ctx")}
              for e in error.errors()[:20]]
    return JSONResponse({"detail": _finite(jsonable_encoder(errors))}, status_code=422)
