"""Unit tests for LLMProvider interface, GeminiProvider adapter, prompt builder & confirmation parser."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agent.orchestrator import is_explicit_confirmation
from app.agent.prompts.system import PROMPT_VERSION, build_system_prompt
from app.agent.providers import create_llm_provider
from app.agent.providers.base import LLMMessage, ToolDefinition
from app.agent.providers.gemini import GeminiProvider, parse_gemini_response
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
