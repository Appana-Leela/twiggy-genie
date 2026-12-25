"""Genie AI Agent SSE chat, conversation history, and preference memory REST routes."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.agent.conversation import ConversationManager
from app.agent.memory import PreferenceMemoryManager
from app.agent.orchestrator import GenieOrchestrator
from app.agent.providers import create_llm_provider
from app.api.dependencies.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import UserContext

router = APIRouter(prefix="/api/genie", tags=["genie"])


class GenieChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None


class ConversationSummary(BaseModel):
    id: uuid.UUID
    title: str
    is_active: bool
    created_at: Any
    updated_at: Any


class MessageSchema(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    tool_name: str | None = None
    tool_result: dict[str, Any] | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int | None = None
    created_at: Any


class ConversationDetail(BaseModel):
    conversation: ConversationSummary
    messages: list[MessageSchema]


class PreferenceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., min_length=1, max_length=80)
    value: Any


@router.post("/chat", summary="Stream Genie AI ordering response via SSE")
async def genie_chat(
    payload: GenieChatRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    provider = create_llm_provider(settings)
    orchestrator = GenieOrchestrator(session=session, settings=settings, provider=provider)
    return StreamingResponse(
        orchestrator.stream_turn(
            user_ctx=current_user,
            user_message=payload.message,
            conversation_id=payload.conversation_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> list[ConversationSummary]:
    rows = ConversationManager(session).list_conversations(user_id=current_user.user_id)
    return [
        ConversationSummary(
            id=r.id,
            title=r.title,
            is_active=r.is_active,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> ConversationDetail:
    mgr = ConversationManager(session)
    convo = mgr.get_conversation(user_id=current_user.user_id, conversation_id=conversation_id)
    msgs = mgr.list_messages(user_id=current_user.user_id, conversation_id=conversation_id)
    return ConversationDetail(
        conversation=ConversationSummary(
            id=convo.id,
            title=convo.title,
            is_active=convo.is_active,
            created_at=convo.created_at,
            updated_at=convo.updated_at,
        ),
        messages=[
            MessageSchema(
                id=m.id,
                role=m.role,
                content=m.content,
                tool_calls=m.tool_calls,
                tool_name=m.tool_name,
                tool_result=m.tool_result,
                tokens_in=m.tokens_in,
                tokens_out=m.tokens_out,
                latency_ms=m.latency_ms,
                created_at=m.created_at,
            )
            for m in msgs
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> Response:
    ConversationManager(session).delete_conversation(
        user_id=current_user.user_id,
        conversation_id=conversation_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/preferences", response_model=dict[str, Any])
def get_preferences(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    return PreferenceMemoryManager(session).get_preferences(user_id=current_user.user_id)


@router.put("/preferences", response_model=dict[str, Any])
def update_preference(
    payload: PreferenceUpdateRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    mgr = PreferenceMemoryManager(session)
    mgr.set_preference(user_id=current_user.user_id, key=payload.key, value=payload.value)
    return mgr.get_preferences(user_id=current_user.user_id)
