"""Provider-specific model id mapping."""

from __future__ import annotations


def provider_model_id(provider: str, model: str) -> str:
    """Return the ID the provider's own API expects (drop a routing prefix)."""
    prefix = f"{provider}/"
    if provider in {"openai", "deepseek"} and model and model.startswith(prefix):
        return model[len(prefix):]
    return model
