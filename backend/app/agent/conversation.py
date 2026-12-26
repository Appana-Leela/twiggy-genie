"""Persistent, explicit user_id-scoped conversation & message manager for Genie."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agent.providers.base import LLMMessage, ToolCallRequest, ToolResultMessage
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation, Message


class ConversationManager:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_conversation(self, *, user_id: uuid.UUID, title: str = "New Order Chat") -> Conversation:
        convo = Conversation(user_id=user_id, title=title[:200], is_active=True)
        self.session.add(convo)
        self.session.commit()
        self.session.refresh(convo)
        return convo

    def get_conversation(self, *, user_id: uuid.UUID, conversation_id: uuid.UUID) -> Conversation:
        convo = self.session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if convo is None:
            raise NotFoundError("Conversation not found.", code="CONVERSATION_NOT_FOUND")
        return convo

    def list_conversations(self, *, user_id: uuid.UUID) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
        )
        return list(self.session.scalars(stmt).all())

    def delete_conversation(self, *, user_id: uuid.UUID, conversation_id: uuid.UUID) -> None:
        result = self.session.execute(
            delete(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if not result.rowcount:
            raise NotFoundError("Conversation not found.", code="CONVERSATION_NOT_FOUND")
        self.session.commit()

    def list_messages(self, *, user_id: uuid.UUID, conversation_id: uuid.UUID) -> list[Message]:
        # Verify ownership first (explicit user_id scoping).
        self.get_conversation(user_id=user_id, conversation_id=conversation_id)
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.user_id == user_id)
            .order_by(Message.created_at.asc())
        )
        return list(self.session.scalars(stmt).all())

    def append_message(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        role: str,
        content: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
        tool_name: str | None = None,
        tool_result: dict[str, Any] | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        latency_ms: int | None = None,
    ) -> Message:
        msg = Message(
            conversation_id=conversation_id,
            user_id=user_id,
            role=role,
            content=content,
            tool_calls=tool_calls,
            tool_name=tool_name,
            tool_result=tool_result,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
        )
        self.session.add(msg)
        self.session.commit()
        self.session.refresh(msg)
        return msg

    def to_llm_history(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        limit: int = 24,
    ) -> list[LLMMessage]:
        """Build turn-aligned LLM history with grouped tool results.

        Invariants:
        1. Consecutive `tool` rows following an `assistant` tool-call message are grouped
           into a single `LLMMessage(role="tool", tool_results=(...))`.
        2. History truncation (`limit`) ONLY cuts at clean `user`-turn boundaries so a
           tool-call/tool-response exchange is never split in half.
        3. Orphan leading tool responses (without a preceding assistant tool call) and
           unpaired assistant tool calls (without matching tool responses) are omitted.
        """
        rows = self.list_messages(user_id=user_id, conversation_id=conversation_id)
        turns: list[list[Message]] = []
        for row in rows:
            if row.role == "user" or not turns:
                turns.append([row])
            else:
                turns[-1].append(row)

        if limit > 0 and len(rows) > limit:
            selected_turns: list[list[Message]] = []
            msg_count = 0
            for turn in reversed(turns):
                if selected_turns and msg_count + len(turn) > limit:
                    break
                selected_turns.append(turn)
                msg_count += len(turn)
            selected_turns.reverse()
            recent = [m for turn in selected_turns for m in turn]
        else:
            recent = list(rows)

        history: list[LLMMessage] = []
        pending_tool_results: list[ToolResultMessage] = []
        has_preceding_tool_calls = False

        def _flush_tools() -> None:
            nonlocal pending_tool_results, has_preceding_tool_calls
            if has_preceding_tool_calls and history and history[-1].tool_calls:
                expected_count = len(history[-1].tool_calls)
                if len(pending_tool_results) == expected_count:
                    history.append(LLMMessage(role="tool", tool_results=tuple(pending_tool_results)))
                else:
                    # Drop incomplete/orphaned tool-call exchange so Gemini never rejects history.
                    history.pop()
            pending_tool_results = []
            has_preceding_tool_calls = False

        for row in recent:
            if row.role == "tool":
                if has_preceding_tool_calls:
                    pending_tool_results.append(
                        ToolResultMessage(
                            call_id=str((row.tool_result or {}).get("call_id", "")),
                            name=row.tool_name or "",
                            content=dict((row.tool_result or {}).get("output") or {}),
                            is_error=bool((row.tool_result or {}).get("is_error", False)),
                        )
                    )
                continue

            _flush_tools()
            if history and history[-1].role == "assistant" and history[-1].tool_calls:
                # Never leave an unpaired assistant tool-call turn without tool responses.
                history.pop()

            if row.role == "user":
                history.append(LLMMessage(role="user", content=row.content))
            elif row.role == "assistant":
                tcs = tuple(
                    ToolCallRequest(
                        id=str(tc.get("id", "")),
                        name=str(tc.get("name", "")),
                        arguments=dict(tc.get("arguments") or {}),
                    )
                    for tc in (row.tool_calls or [])
                )
                history.append(LLMMessage(role="assistant", content=row.content, tool_calls=tcs))
                has_preceding_tool_calls = bool(tcs)

        _flush_tools()
        if history and history[-1].role == "assistant" and history[-1].tool_calls:
            history.pop()
        return history

    def find_latest_preview_confirmation_id(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> str | None:
        """Return confirmation_id from the most recent prior preview_order tool message."""
        rows = self.list_messages(user_id=user_id, conversation_id=conversation_id)
        for row in reversed(rows):
            if row.role == "tool" and row.tool_name == "preview_order":
                result_wrap = row.tool_result or {}
                if not result_wrap.get("is_error"):
                    out = result_wrap.get("output") or {}
                    cid = out.get("confirmation_id")
                    if isinstance(cid, str) and cid:
                        return cid
        return None
