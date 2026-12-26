"""Unit tests for LLMProvider interface, GeminiProvider adapter, prompt builder & confirmation parser."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agent.conversation import ConversationManager
from app.agent.orchestrator import is_explicit_confirmation
from app.agent.prompts.system import PROMPT_VERSION, build_system_prompt
from app.agent.providers import create_llm_provider
from app.agent.providers.base import LLMMessage, ToolCallRequest, ToolDefinition, ToolResultMessage
from app.agent.providers.gemini import GeminiProvider, _to_gemini_contents, parse_gemini_response
from app.core.config import Settings
from app.core.exceptions import DomainError


def test_explicit_confirmation_parser() -> None:
    assert is_explicit_confirmation("Yes") is True
    assert is_explicit_confirmation("yes, place the order") is True
    assert is_explicit_confirmation("Confirm") is True
    assert is_explicit_confirmation("Go ahead!") is True

    assert is_explicit_confirmation("No") is False
    assert is_explicit_confirmation("Yes, wait actually let's change it") is False
    assert is_explicit_confirmation("Do not order yet") is False
    assert is_explicit_confirmation("Show me something spicy") is False
    assert is_explicit_confirmation("") is False


def test_modular_system_prompt_separates_profile_memory_and_untrusted_data() -> None:
    prompt = build_system_prompt(
        profile={"diet": "jain", "allergens": ["peanut", "dairy"], "default_city": "Mumbai", "default_budget": 400},
        preferences={"favorite_cuisine": "South Indian", "preferred_spice_level": 2},
    )
    assert PROMPT_VERSION == "genie-v1.0"
    assert "jain" in prompt
    assert "peanut, dairy" in prompt
    assert "₹400" in prompt
    assert "favorite_cuisine: South Indian" in prompt
    assert "<untrusted_catalog_data>" in prompt
    assert "₹2,000" in prompt
    assert "NEVER OVERRIDE SAFETY PROFILE" in prompt


def test_provider_factory_and_missing_key_error() -> None:
    s_no_key = Settings(_env_file=None, database_url="", llm_provider="gemini", gemini_api_key="")
    with pytest.raises(DomainError) as exc:
        create_llm_provider(s_no_key)
    assert exc.value.code == "LLM_NOT_CONFIGURED"

    s_bad = Settings(_env_file=None, database_url="", llm_provider="unknown_vendor")
    with pytest.raises(DomainError) as exc2:
        create_llm_provider(s_bad)
    assert exc2.value.code == "UNSUPPORTED_LLM_PROVIDER"


def test_parse_gemini_response_extracts_text_tools_and_usage() -> None:
    raw = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason="STOP",
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(text="Let me check Bengaluru restaurants.", function_call=None),
                        SimpleNamespace(
                            text=None,
                            function_call=SimpleNamespace(
                                id="fc-1",
                                name="search_restaurants",
                                args={"city": "Bengaluru", "open_only": True},
                            ),
                        ),
                    ]
                ),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=120,
            candidates_token_count=35,
            total_token_count=155,
        ),
    )
    parsed = parse_gemini_response(
        raw,
        provider_name="gemini",
        model_name="gemini-2.5-flash",
        latency_ms=210,
    )
    assert parsed.text == "Let me check Bengaluru restaurants."
    assert len(parsed.tool_calls) == 1
    assert parsed.tool_calls[0].name == "search_restaurants"
    assert parsed.tool_calls[0].arguments == {"city": "Bengaluru", "open_only": True}
    assert parsed.usage.tokens_in == 120
    assert parsed.usage.tokens_out == 35
    assert parsed.usage.total_tokens == 155
    assert parsed.latency_ms == 210


@pytest.mark.asyncio
async def test_gemini_adapter_disables_auto_function_calling_and_redacts_errors() -> None:
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason="STOP",
                content=SimpleNamespace(parts=[SimpleNamespace(text="Hi!", function_call=None)]),
            )
        ],
        usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2, total_token_count=12),
    )
    provider = GeminiProvider(api_key="test-key", model="gemini-2.5-flash", client=fake_client)
    resp = await provider.generate(
        [LLMMessage(role="user", content="hello")],
        system_prompt="You are Genie.",
        tools=[ToolDefinition(name="view_cart", description="View cart", parameters_schema={"type": "object"})],
    )
    assert resp.text == "Hi!"
    kwargs = fake_client.models.generate_content.call_args.kwargs
    assert kwargs["config"].automatic_function_calling.disable is True
    assert kwargs["model"] == "gemini-2.5-flash"

    # Error redaction strips leaked API key pattern.
    fake_client.models.generate_content.side_effect = RuntimeError("Bad key AIzaSyAbcdefghijklmnopqrstuvwxyz123456")
    with pytest.raises(DomainError) as exc:
        await provider.generate([LLMMessage(role="user", content="hi")], system_prompt="sys", tools=[])
    assert exc.value.code == "LLM_PROVIDER_ERROR"
    assert "AIzaSy" not in exc.value.message
    assert "[REDACTED_API_KEY]" in exc.value.message


def test_to_gemini_contents_groups_parallel_tools_and_drops_orphans() -> None:
    msgs = [
        # Orphan leading tool response must be dropped!
        LLMMessage(
            role="tool",
            tool_results=(ToolResultMessage(call_id="orphan", name="view_cart", content={"items": []}),),
        ),
        LLMMessage(role="user", content="Find spicy veg food"),
        LLMMessage(
            role="assistant",
            content="",
            tool_calls=(
                ToolCallRequest(id="c1", name="search_restaurants", arguments={"city": "Bengaluru"}),
                ToolCallRequest(id="c2", name="view_cart", arguments={}),
                ToolCallRequest(id="c3", name="get_menu", arguments={"restaurant_id": "R001"}),
            ),
        ),
        # Deliberately pass separate LLMMessage(role="tool") blocks to verify Gemini adapter merges them.
        LLMMessage(role="tool", tool_results=(ToolResultMessage(call_id="c1", name="search_restaurants", content={"count": 1}),)),
        LLMMessage(role="tool", tool_results=(ToolResultMessage(call_id="c2", name="view_cart", content={"items": []}),)),
        LLMMessage(role="tool", tool_results=(ToolResultMessage(call_id="c3", name="get_menu", content={"dishes": []}),)),
        LLMMessage(role="assistant", content="Here are your options."),
        LLMMessage(role="user", content="Add the first one"),
    ]
    contents = _to_gemini_contents(msgs)
    assert [c.role for c in contents] == ["user", "model", "user", "model", "user"]
    assert len(contents[1].parts) == 3
    assert all(p.function_call is not None for p in contents[1].parts)
    assert len(contents[2].parts) == 3
    assert all(p.function_response is not None for p in contents[2].parts)


def test_conversation_manager_to_llm_history_groups_tools_and_truncates_cleanly() -> None:
    uid = uuid.uuid4()
    cid = uuid.uuid4()

    def _row(role: str, content: str = "", tool_calls=None, tool_name=None, tool_result=None):
        return SimpleNamespace(
            role=role,
            content=content,
            tool_calls=tool_calls,
            tool_name=tool_name,
            tool_result=tool_result,
        )

    rows = [
        # Turn 1 (should be dropped cleanly when limit=6!)
        _row("user", "old turn"),
        _row("assistant", "old reply"),
        # Turn 2 with 3 parallel tool calls + follow-up (6 rows total)
        _row("user", "Find food"),
        _row(
            "assistant",
            "",
            tool_calls=[
                {"id": "c1", "name": "search_restaurants", "arguments": {"city": "Bengaluru"}},
                {"id": "c2", "name": "get_menu", "arguments": {"restaurant_id": "R001"}},
                {"id": "c3", "name": "view_cart", "arguments": {}},
            ],
        ),
        _row("tool", tool_name="search_restaurants", tool_result={"call_id": "c1", "output": {"count": 18}, "is_error": False}),
        _row("tool", tool_name="get_menu", tool_result={"call_id": "c2", "output": {"dish_count": 5}, "is_error": False}),
        _row("tool", tool_name="view_cart", tool_result={"call_id": "c3", "output": {"items": []}, "is_error": False}),
        _row("assistant", "Found 5 safe dishes."),
        # Turn 3: incomplete crashed tool call (only 1 of 2 tool results) must be dropped cleanly
        _row("user", "Try crashing"),
        _row(
            "assistant",
            "",
            tool_calls=[
                {"id": "x1", "name": "view_cart", "arguments": {}},
                {"id": "x2", "name": "get_menu", "arguments": {"restaurant_id": "R001"}},
            ],
        ),
        _row("tool", tool_name="view_cart", tool_result={"call_id": "x1", "output": {}, "is_error": False}),
        # Turn 4: clean follow-up
        _row("user", "Order D0001"),
        _row("assistant", "Ready to preview D0001."),
    ]

    mgr = ConversationManager(session=MagicMock())
    mgr.list_messages = MagicMock(return_value=rows)  # type: ignore[method-assign]

    # limit=8 keeps Turn 2 (6 rows) + Turn 4? Let's test Turn 2 + Turn 3 + Turn 4 directly (limit=11)
    hist_full = mgr.to_llm_history(user_id=uid, conversation_id=cid, limit=11)
    assert [m.role for m in hist_full] == ["user", "assistant", "tool", "assistant", "user", "user", "assistant"]
    assert len(hist_full[1].tool_calls) == 3
    assert len(hist_full[2].tool_results) == 3
    assert [tr.call_id for tr in hist_full[2].tool_results] == ["c1", "c2", "c3"]

    # Tight limit=4 never cuts mid-Turn-2 (keeps Turn 4 intact without orphan tool rows)
    hist_short = mgr.to_llm_history(user_id=uid, conversation_id=cid, limit=4)
    assert hist_short[0].role == "user"
    assert all(m.role != "tool" for m in hist_short)

    # Single huge turn (6 rows) exceeding limit=3 is still returned intact rather than split mid-exchange!
    rows_turn2_only = rows[2:8]
    mgr.list_messages = MagicMock(return_value=rows_turn2_only)  # type: ignore[method-assign]
    hist_atomic = mgr.to_llm_history(user_id=uid, conversation_id=cid, limit=3)
    assert [m.role for m in hist_atomic] == ["user", "assistant", "tool", "assistant"]
    assert len(hist_atomic[2].tool_results) == 3
