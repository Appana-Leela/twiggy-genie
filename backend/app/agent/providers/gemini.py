"""Google Gemini concrete adapter using the official `google-genai` SDK."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import anyio
from google import genai
from google.genai import types

from app.agent.providers.base import (
    LLMMessage,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    ToolCallRequest,
    ToolDefinition,
)
from app.agent.sanitizer import redact_secrets
from app.core.exceptions import DomainError

logger = logging.getLogger("twiggy_genie.agent.gemini")


def _to_gemini_contents(messages: list[LLMMessage]) -> list[types.Content]:
    """Serialize normalized messages into strict Gemini-valid Content sequences."""
    contents: list[types.Content] = []
    pending_fn_responses: list[types.Part] = []
    prev_was_fn_call = False

    def _flush_fn_responses() -> None:
        nonlocal pending_fn_responses, prev_was_fn_call
        if pending_fn_responses and prev_was_fn_call:
            contents.append(types.Content(role="user", parts=pending_fn_responses))
        pending_fn_responses = []
        prev_was_fn_call = False

    for msg in messages:
        if msg.role == "tool":
            if not prev_was_fn_call:
                continue
            for tr in msg.tool_results:
                pending_fn_responses.append(
                    types.Part.from_function_response(
                        name=tr.name,
                        response={"result": tr.content, "is_error": tr.is_error},
                    )
                )
            continue

        _flush_fn_responses()

        if msg.role == "user":
            contents.append(
                types.Content(role="user", parts=[types.Part.from_text(text=msg.content)])
            )
            prev_was_fn_call = False
        elif msg.role == "assistant":
            parts: list[types.Part] = []
            if msg.content:
                parts.append(types.Part.from_text(text=msg.content))
            for tc in msg.tool_calls:
                parts.append(types.Part.from_function_call(name=tc.name, args=dict(tc.arguments)))
            if parts:
                contents.append(types.Content(role="model", parts=parts))
                prev_was_fn_call = bool(msg.tool_calls)

    _flush_fn_responses()
    return contents


def _to_gemini_tools(tools: list[ToolDefinition]) -> list[types.Tool]:
    if not tools:
        return []
    declarations = [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=tool.parameters_schema,
        )
        for tool in tools
    ]
    return [types.Tool(function_declarations=declarations)]


def parse_gemini_response(
    raw: Any,
    *,
    provider_name: str,
    model_name: str,
    latency_ms: int,
) -> LLMResponse:
    """Extract normalized text, tool calls, and token usage from a Gemini response."""
    text_parts: list[str] = []
    tool_calls: list[ToolCallRequest] = []
    finish_reason: str | None = None

    candidates = getattr(raw, "candidates", None) or []
    if candidates:
        first = candidates[0]
        fr = getattr(first, "finish_reason", None)
        finish_reason = str(fr) if fr is not None else None
        content = getattr(first, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            fc = getattr(part, "function_call", None)
            if fc is not None and getattr(fc, "name", None):
                args_raw = getattr(fc, "args", None) or {}
                call_id = getattr(fc, "id", None) or f"call_{uuid.uuid4().hex[:12]}"
                tool_calls.append(
                    ToolCallRequest(
                        id=str(call_id),
                        name=str(fc.name),
                        arguments=dict(args_raw),
                    )
                )
            elif getattr(part, "text", None):
                text_parts.append(str(part.text))

    usage_meta = getattr(raw, "usage_metadata", None)
    tokens_in = int(getattr(usage_meta, "prompt_token_count", 0) or 0)
    tokens_out = int(getattr(usage_meta, "candidates_token_count", 0) or 0)
    total_tokens = int(getattr(usage_meta, "total_token_count", 0) or (tokens_in + tokens_out))

    return LLMResponse(
        text="".join(text_parts).strip(),
        tool_calls=tuple(tool_calls),
        usage=LLMUsage(tokens_in=tokens_in, tokens_out=tokens_out, total_tokens=total_tokens),
        latency_ms=latency_ms,
        provider=provider_name,
        model=model_name,
        finish_reason=finish_reason,
    )


class GeminiProvider(LLMProvider):
    """Google Gemini adapter with manual tool-calling control (never auto-executes tools)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-2.5-flash",
        temperature: float = 0.2,
        client: Any | None = None,
    ) -> None:
        if client is None and not api_key.strip():
            raise DomainError(
                "GEMINI_API_KEY is not configured.",
                code="LLM_NOT_CONFIGURED",
                status_code=503,
            )
        self._model = model
        self._temperature = temperature
        self._client = client if client is not None else genai.Client(api_key=api_key.strip())

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str,
        tools: list[ToolDefinition],
    ) -> LLMResponse:
        contents = _to_gemini_contents(messages)
        gemini_tools = _to_gemini_tools(tools)
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=gemini_tools or None,
            temperature=self._temperature,
            # Keep ALL tool execution under Twiggy Genie's deterministic safety boundary.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

        start = time.perf_counter()

        def _call() -> Any:
            return self._client.models.generate_content(
                model=self._model,
                contents=contents,
                config=config,
            )

        try:
            raw = await anyio.to_thread.run_sync(_call)
        except DomainError:
            raise
        except Exception as exc:  # noqa: BLE001 - prevent API key or SDK trace leakage
            logger.warning("Gemini API call failed: %s", type(exc).__name__)
            raise DomainError(
                f"LLM provider error ({type(exc).__name__}): {redact_secrets(str(exc))[:200]}",
                code="LLM_PROVIDER_ERROR",
                status_code=502,
            ) from None

        latency_ms = round((time.perf_counter() - start) * 1000)
        return parse_gemini_response(
            raw,
            provider_name=self.provider_name,
            model_name=self.model_name,
            latency_ms=latency_ms,
        )
