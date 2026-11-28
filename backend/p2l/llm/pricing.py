"""Per-model token prices and cost calculation (LLM and TTS)."""

from __future__ import annotations
from typing import Optional


# Rate pricing table ($ USD per 1M tokens / 1k characters)
MODEL_PRICING_RATES = {
    # Gemini models (per 1,000,000 tokens)
    "gemini-3.5-flash-lite": {"input_per_1m": 0.075, "output_per_1m": 0.30},
    "gemini-3.5-flash": {"input_per_1m": 0.15, "output_per_1m": 0.60},
    "gemini-3.6-flash": {"input_per_1m": 0.15, "output_per_1m": 0.60},
    "gemini-3.1-flash": {"input_per_1m": 0.15, "output_per_1m": 0.60},
    "gemini-3.1-pro": {"input_per_1m": 1.25, "output_per_1m": 5.00},
    "gemini-1.5-pro": {"input_per_1m": 1.25, "output_per_1m": 5.00},
    "gemini-2.0-flash": {"input_per_1m": 0.10, "output_per_1m": 0.40},
    # OpenAI models
    "gpt-4.1": {"input_per_1m": 2.50, "output_per_1m": 10.00},
    "gpt-4o": {"input_per_1m": 2.50, "output_per_1m": 10.00},
    "gpt-4o-mini": {"input_per_1m": 0.15, "output_per_1m": 0.60},
    # Standard API rates (OpenAI pricing page, checked 2026-11-28). Reasoning
    # tokens bill as output. Batch/background tiers are cheaper but not used.
    "gpt-6-luna": {"input_per_1m": 0.10, "output_per_1m": 0.50},
    "gpt-6.1-terra": {"input_per_1m": 1.00, "output_per_1m": 5.00},
    "gpt-6.2-sol": {"input_per_1m": 2.00, "output_per_1m": 10.00},
    # DeepSeek models
    "deepseek-v4": {"input_per_1m": 0.14, "output_per_1m": 0.28},
    "deepseek/deepseek-chat": {"input_per_1m": 0.14, "output_per_1m": 0.28},
    "deepseek-chat": {"input_per_1m": 0.14, "output_per_1m": 0.28},
    "deepseek-v4-max": {"input_per_1m": 0.55, "output_per_1m": 2.19},
    "deepseek-v4-high": {"input_per_1m": 0.14, "output_per_1m": 0.28},
    "deepseek/deepseek-r1": {"input_per_1m": 0.55, "output_per_1m": 2.19},
    "deepseek-reasoner": {"input_per_1m": 0.55, "output_per_1m": 2.19},
    # Claude models
    "claude-sonnet-4-5": {"input_per_1m": 3.00, "output_per_1m": 15.00},
    "claude-3-5-sonnet": {"input_per_1m": 3.00, "output_per_1m": 15.00},
    # TTS providers (per 1,000 characters)
    "openai-tts": {"per_1k_chars": 0.015},
    "edge-tts": {"per_1k_chars": 0.000},
}


def pricing_for_model(model_name: str) -> Optional[dict]:
    """Return per-1M rates for a model, or None when the price is unknown.

    Accepts routing-style IDs ("openai/gpt-6.2-sol"). Unknown models are NOT
    priced at some other model's rate: that silently made Terra/Sol look free.
    """
    name = (model_name or "").strip()
    return (MODEL_PRICING_RATES.get(name)
            or MODEL_PRICING_RATES.get(name.split("/", 1)[-1]))


def calculate_llm_cost_or_none(model_name: str, input_tokens: int, output_tokens: int) -> Optional[float]:
    """Estimated USD cost, or None when the model has no known price."""
    rates = pricing_for_model(model_name)
    if rates is None:
        return None
    input_cost = (input_tokens / 1_000_000) * rates.get("input_per_1m", 0.0)
    output_cost = (output_tokens / 1_000_000) * rates.get("output_per_1m", 0.0)
    return round(input_cost + output_cost, 6)


def calculate_llm_cost(model_name: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated USD cost; unknown models fall back to Flash-Lite rates.

    Kept for callers that need a number. Prefer ``calculate_llm_cost_or_none``
    where an unknown price must be reported as unknown.
    """
    cost = calculate_llm_cost_or_none(model_name, input_tokens, output_tokens)
    if cost is not None:
        return cost
    return calculate_llm_cost_or_none("gemini-3.5-flash-lite", input_tokens, output_tokens)


def calculate_tts_cost(provider_name: str, char_count: int) -> float:
    """Calculate estimated USD cost for TTS audio generation."""
    rates = MODEL_PRICING_RATES.get(provider_name, {"per_1k_chars": 0.0})
    return round((char_count / 1_000) * rates.get("per_1k_chars", 0.0), 6)
