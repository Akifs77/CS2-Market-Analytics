"""Yapay zeka asistanı (CS2 AI) uç noktaları."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Query
from pydantic import BaseModel, Field

from .. import ai_anla, assistant
from ..schemas import MAX_ID

router = APIRouter()


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=assistant.MAX_MESSAGE_CHARS)
    item_id: int | None = Field(default=None, ge=-MAX_ID, le=MAX_ID)
    history: list[ChatTurn] = Field(default_factory=list, max_length=40)
    mode: Literal["auto", "rules"] = "rules"   # "auto" (Claude) yalnızca ziyaretçi izin verince istenir
    lang: Literal["tr", "en"] = "tr"
    skin: str | None = Field(default=None, max_length=200)    # piyasa sayfasında açık skin penceresi
    focus: str | None = Field(default=None, max_length=200)   # son konuşulan skin (devam soruları için)
    seen: list[str] = Field(default_factory=list, max_length=300)  # daha önce söylenen bilgi anahtarları
    # skin (bağlam anahtarı) -> o skin için söylenen bilgi anahtarları
    seen_map: dict[str, list[str]] | None = Field(default=None, max_length=30)


@router.get("/assistant/status")
def assistant_status(lang: str = "tr"):
    """Claude açık mı, hangi model, bugün kaç istek kullanıldı."""
    return assistant.status(lang)


@router.get("/assistant/explain")
def assistant_explain(
    background: BackgroundTasks,
    item_id: int | None = Query(None, ge=-MAX_ID, le=MAX_ID),
    lang: str = "tr",
    skin: str | None = Query(None, max_length=200),
):
    """Ücretsiz, anında özet (kural motoru). Panel açılınca gösterilir."""
    background.add_task(ai_anla.warm)      # soru okuyucunun dizini ilk soruyu bekletmesin
    return assistant.explain(item_id, lang, skin)


@router.post("/assistant/chat")
def assistant_chat(request: ChatRequest):
    return assistant.chat(
        request.message,
        item_id=request.item_id,
        history=[turn.model_dump() for turn in request.history],
        mode=request.mode,
        lang=request.lang,
        skin=request.skin,
        focus=request.focus,
        seen=[k[:40] for k in request.seen],
        seen_map=None if request.seen_map is None else {
            str(k)[:200]: [x[:40] for x in v[:300]] for k, v in list(request.seen_map.items())[:30]
        },
    )
