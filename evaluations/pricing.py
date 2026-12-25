"""Transparent, configurable LLM token cost estimator (never fabricates unknown/non-live costs)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelRateCard:
    input_per_million_usd: float
    output_per_million_usd: float
    note: str


# Standard published Google AI Studio paid-tier reference rates (USD per 1M tokens).
# Update if billing tier or pricing changes. Unknown models return None instead of guessing.
MODEL_RATES_USD: dict[str, ModelRateCard] = {
    "gemini-2.5-flash": ModelRateCard(
        input_per_million_usd=0.30,
        output_per_million_usd=2.50,
        note="Reference published rate; verify current Gemini API billing page.",
    ),
    "gemini-2.0-flash": ModelRateCard(
        input_per_million_usd=0.10,
        output_per_million_usd=0.40,
        note="Reference published rate; verify current Gemini API billing page.",
    ),
    "gemini-2.5-pro": ModelRateCard(
        input_per_million_usd=1.25,
        output_per_million_usd=10.00,
        note="Reference published rate; verify current Gemini API billing page.",
    ),
}


def estimate_cost_usd(
    *,
    model: str,
    tokens_in: int | None,
    tokens_out: int | None,
    is_live_llm: bool,
) -> float | None:
    """Return estimated USD cost for a real live LLM call, or None when not applicable."""
    if not is_live_llm or tokens_in is None or tokens_out is None:
        return None
    rate = MODEL_RATES_USD.get(model.strip().lower())
    if rate is None:
        return None
    cost = (tokens_in / 1_000_000.0) * rate.input_per_million_usd + (
        tokens_out / 1_000_000.0
    ) * rate.output_per_million_usd
    return round(cost, 8)
