"""Yapay zeka asistanı (CS2 AI) uç noktaları."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import assistant

router = APIRouter()


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=assistant.MAX_MESSAGE_CHARS)
    item_id: int | None = None
    history: list[ChatTurn] = Field(default_factory=list, max_length=40)
    mode: Literal["auto", "rules"] = "auto"


@router.get("/assistant/status")
def assistant_status():
    """Claude açık mı, hangi model, bugün kaç istek kullanıldı."""
    return assistant.status()


@router.get("/assistant/explain")
def assistant_explain(item_id: int | None = None):
    """Ücretsiz, anında özet (kural motoru). Panel açılınca gösterilir."""
    ctx = assistant.build_context(item_id)
    return {"reply": assistant.rule_reply(ctx, ""), "source": "rules"}


@router.post("/assistant/chat")
def assistant_chat(request: ChatRequest):
    return assistant.chat(
        request.message,
        item_id=request.item_id,
        history=[turn.model_dump() for turn in request.history],
        mode=request.mode,
    )
