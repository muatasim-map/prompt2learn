"""Tests for provider configuration helpers (model routing is in test_model_catalog)."""

import pytest

from p2l.llm import config
from p2l.llm.config import ProviderUnavailableError, resolve_model_roles


def test_no_keys_raises(monkeypatch):
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(ProviderUnavailableError):
        resolve_model_roles(config.DEFAULT_MODEL)


def test_retry_policy_from_env(monkeypatch):
    monkeypatch.setenv("GEMINI_RETRY_ATTEMPTS", "7")
    monkeypatch.setenv("GEMINI_COOLDOWN_SECONDS", "120")
    monkeypatch.setenv("GEMINI_MAX_CONCURRENCY", "5")
    policy = config.get_retry_policy()
    assert policy.attempts == 7
    assert policy.cooldown_seconds == 120
    assert policy.max_concurrency == 5
