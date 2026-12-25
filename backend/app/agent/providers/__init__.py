"""LLM provider factory keeping provider configuration separate from business logic."""

from __future__ import annotations

from app.agent.providers.base import LLMProvider
from app.agent.providers.gemini import GeminiProvider
from app.core.config import Settings
from app.core.exceptions import DomainError


def create_llm_provider(settings: Settings) -> LLMProvider:
    provider = settings.llm_provider.strip().lower()
    if provider == "gemini":
        return GeminiProvider(
            api_key=settings.gemini_api_key,
            model=settings.llm_model,
            temperature=settings.llm_temperature,
        )
    raise DomainError(
        f"Unsupported LLM_PROVIDER '{settings.llm_provider}'. Supported providers: gemini.",
        code="UNSUPPORTED_LLM_PROVIDER",
        status_code=500,
    )
