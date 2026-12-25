"""Genie AI Agent orchestrator: bounded tool loop, confirmation guards & SSE event stream."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.orm import Session

from app.agent.conversation import ConversationManager
from app.agent.memory import PreferenceMemoryManager
from app.agent.prompts.system import PROMPT_VERSION, build_system_prompt
from app.agent.providers.base import LLMMessage, LLMProvider, ToolResultMessage
from app.agent.sanitizer import redact_secrets
from app.agent.tool_registry import GenieToolRegistry
from app.core.config import Settings
from app.core.exceptions import DomainError
from app.core.security import UserContext
from app.services.profile_service import ProfileService

_NEGATION_RE = re.compile(
    r"\b(no|nope|don't|do not|cancel|wait|stop|never|hold on|actually)\b",
    re.IGNORECASE,
)
_AFFIRMATIVE_RE = re.compile(
    r"^\s*(yes|yep|yeah|confirm|confirmed|ok|okay|sure|go ahead|place it|place the order|proceed)\b",
    re.IGNORECASE,
)


def is_explicit_confirmation(user_message: str) -> bool:
    """Conservatively detect explicit user confirmation without negations."""
    text = user_message.strip()
    if not text or _NEGATION_RE.search(text):
        return False
    return bool(_AFFIRMATIVE_RE.search(text))


def format_sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _chunk_text(text: str, chunk_size: int = 48) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


class GenieOrchestrator:
    """Runs one conversational turn with bounded tool calls and deterministic safety gates."""

    def __init__(
        self,
        *,
        session: Session,
        settings: Settings,
        provider: LLMProvider,
    ) -> None:
        self.session = session
        self.settings = settings
        self.provider = provider
        self.conversations = ConversationManager(session)
        self.memory = PreferenceMemoryManager(session)
        self.registry = GenieToolRegistry(session, settings)

    async def stream_turn(
        self,
        *,
        user_ctx: UserContext,
        user_message: str,
        conversation_id: uuid.UUID | None = None,
    ) -> AsyncIterator[str]:
        start_total = time.perf_counter()
        user_text = user_message.strip()
        if not user_text:
            yield format_sse_event(
                "error",
                {"code": "EMPTY_MESSAGE", "message": "Message must not be empty."},
            )
            return

        # 1. Load or create user-owned conversation.
        if conversation_id is None:
            convo = self.conversations.create_conversation(
                user_id=user_ctx.user_id,
                title=user_text[:60],
            )
        else:
            convo = self.conversations.get_conversation(
                user_id=user_ctx.user_id,
                conversation_id=conversation_id,
            )

        yield format_sse_event(
            "session",
            {
                "conversation_id": str(convo.id),
                "provider": self.provider.provider_name,
                "model": self.provider.model_name,
                "prompt_version": PROMPT_VERSION,
            },
        )

        prior_confirmation_id = self.conversations.find_latest_preview_confirmation_id(
            user_id=user_ctx.user_id,
            conversation_id=convo.id,
        )
        user_confirmed_this_turn = is_explicit_confirmation(user_text)

        # Build history BEFORE saving current user message, then append current message cleanly.
        history = self.conversations.to_llm_history(
            user_id=user_ctx.user_id,
            conversation_id=convo.id,
        )
        self.conversations.append_message(
            user_id=user_ctx.user_id,
            conversation_id=convo.id,
            role="user",
            content=user_text,
        )
        history.append(LLMMessage(role="user", content=user_text))

        # 2. Assemble modular system prompt from authoritative safety profile + soft memory.
        profile = ProfileService(self.session).get_profile(user_id=user_ctx.user_id)
        profile_dict = {
            "diet": profile.diet,
            "allergens": list(profile.allergens or []),
            "default_city": profile.default_city,
            "default_budget": profile.default_budget,
        }
        prefs = self.memory.get_preferences(user_id=user_ctx.user_id)
        system_prompt = build_system_prompt(profile=profile_dict, preferences=prefs)
        tools = self.registry.definitions()

        # 3. Bounded tool-calling loop.
        total_tokens_in = 0
        total_tokens_out = 0
        total_tokens = 0
        tool_call_count = 0
        preview_emitted_this_turn = False
        final_text = ""

        try:
            for _iteration in range(self.settings.agent_max_iterations):
                llm_resp = await self.provider.generate(
                    history,
                    system_prompt=system_prompt,
                    tools=tools,
                )
                total_tokens_in += llm_resp.usage.tokens_in
                total_tokens_out += llm_resp.usage.tokens_out
                total_tokens += llm_resp.usage.total_tokens

                if not llm_resp.tool_calls:
                    final_text = redact_secrets(llm_resp.text)
                    break

                # Persist assistant tool-call turn.
                tc_dicts = [
                    {"id": tc.id, "name": tc.name, "arguments": dict(tc.arguments)}
                    for tc in llm_resp.tool_calls
                ]
                self.conversations.append_message(
                    user_id=user_ctx.user_id,
                    conversation_id=convo.id,
                    role="assistant",
                    content=redact_secrets(llm_resp.text),
                    tool_calls=tc_dicts,
                    tokens_in=llm_resp.usage.tokens_in,
                    tokens_out=llm_resp.usage.tokens_out,
                    latency_ms=llm_resp.latency_ms,
                )
                history.append(
                    LLMMessage(
                        role="assistant",
                        content=llm_resp.text,
                        tool_calls=llm_resp.tool_calls,
                    )
                )

                tool_results: list[ToolResultMessage] = []
                for tc in llm_resp.tool_calls:
                    tool_call_count += 1
                    yield format_sse_event(
                        "tool_call",
                        {
                            "call_id": tc.id,
                            "name": tc.name,
                            "arguments": dict(tc.arguments),
                        },
                    )

                    # Deterministic explicit confirmation guard for place_order:
                    if tc.name == "place_order":
                        if preview_emitted_this_turn or not prior_confirmation_id:
                            res_output = {
                                "error": {
                                    "code": "EXPLICIT_CONFIRMATION_REQUIRED",
                                    "message": (
                                        "Cannot place an order in the same turn as preview_order. "
                                        "Show the order preview and wait for explicit YES confirmation."
                                    ),
                                }
                            }
                            result_msg = ToolResultMessage(
                                call_id=tc.id, name=tc.name, content=res_output, is_error=True
                            )
                            self.conversations.append_message(
                                user_id=user_ctx.user_id,
                                conversation_id=convo.id,
                                role="tool",
                                tool_name=tc.name,
                                tool_result={"call_id": tc.id, "output": res_output, "is_error": True},
                            )
                            yield format_sse_event(
                                "tool_result",
                                {
                                    "call_id": tc.id,
                                    "name": tc.name,
                                    "is_error": True,
                                    "error_code": "EXPLICIT_CONFIRMATION_REQUIRED",
                                    "untrusted_content_warning": False,
                                },
                            )
                            tool_results.append(result_msg)
                            continue
                        if not user_confirmed_this_turn:
                            res_output = {
                                "error": {
                                    "code": "EXPLICIT_CONFIRMATION_REQUIRED",
                                    "message": (
                                        "User has not explicitly confirmed placing the order yet. "
                                        "Ask the user to confirm with 'Yes' before calling place_order."
                                    ),
                                }
                            }
                            result_msg = ToolResultMessage(
                                call_id=tc.id, name=tc.name, content=res_output, is_error=True
                            )
                            self.conversations.append_message(
                                user_id=user_ctx.user_id,
                                conversation_id=convo.id,
                                role="tool",
                                tool_name=tc.name,
                                tool_result={"call_id": tc.id, "output": res_output, "is_error": True},
                            )
                            yield format_sse_event(
                                "tool_result",
                                {
                                    "call_id": tc.id,
                                    "name": tc.name,
                                    "is_error": True,
                                    "error_code": "EXPLICIT_CONFIRMATION_REQUIRED",
                                    "untrusted_content_warning": False,
                                },
                            )
                            tool_results.append(result_msg)
                            continue

                    exec_result = self.registry.execute(
                        user_ctx=user_ctx,
                        tool_name=tc.name,
                        raw_arguments=dict(tc.arguments),
                    )
                    if tc.name == "preview_order" and not exec_result.is_error:
                        preview_emitted_this_turn = True

                    self.conversations.append_message(
                        user_id=user_ctx.user_id,
                        conversation_id=convo.id,
                        role="tool",
                        tool_name=tc.name,
                        tool_result={
                            "call_id": tc.id,
                            "output": exec_result.output,
                            "is_error": exec_result.is_error,
                        },
                    )
                    yield format_sse_event(
                        "tool_result",
                        {
                            "call_id": tc.id,
                            "name": tc.name,
                            "is_error": exec_result.is_error,
                            "error_code": exec_result.error_code,
                            "untrusted_content_warning": exec_result.untrusted_content_warning,
                        },
                    )
                    if exec_result.event_hint and not exec_result.is_error:
                        yield format_sse_event(exec_result.event_hint, exec_result.output)

                    tool_results.append(
                        ToolResultMessage(
                            call_id=tc.id,
                            name=tc.name,
                            content=exec_result.output,
                            is_error=exec_result.is_error,
                        )
                    )

                history.append(LLMMessage(role="tool", tool_results=tuple(tool_results)))
            else:
                final_text = (
                    "I reached the maximum number of tool steps for this request. "
                    "Please rephrase or narrow down what you'd like to order."
                )
                yield format_sse_event(
                    "error",
                    {
                        "code": "MAX_TOOL_ITERATIONS",
                        "message": f"Stopped after {self.settings.agent_max_iterations} iterations.",
                    },
                )
        except DomainError as exc:
            yield format_sse_event(
                "error",
                {"code": exc.code, "message": redact_secrets(exc.message)},
            )
            return

        total_latency_ms = round((time.perf_counter() - start_total) * 1000)
        self.conversations.append_message(
            user_id=user_ctx.user_id,
            conversation_id=convo.id,
            role="assistant",
            content=final_text,
            tokens_in=total_tokens_in,
            tokens_out=total_tokens_out,
            latency_ms=total_latency_ms,
        )

        for chunk in _chunk_text(final_text):
            yield format_sse_event("token", {"text": chunk})

        yield format_sse_event(
            "done",
            {
                "conversation_id": str(convo.id),
                "tool_call_count": tool_call_count,
                "tokens_in": total_tokens_in,
                "tokens_out": total_tokens_out,
                "total_tokens": total_tokens,
                "latency_ms": total_latency_ms,
                "provider": self.provider.provider_name,
                "model": self.provider.model_name,
                "prompt_version": PROMPT_VERSION,
            },
        )
