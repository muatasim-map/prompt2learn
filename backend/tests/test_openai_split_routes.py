import re
import sys
from pathlib import Path

import pytest


from p2l.llm import config
from p2l.llm.config import (
    OPENAI_SPLIT_CHOICES, calculate_llm_cost, calculate_llm_cost_or_none,
    resolve_model_roles, resolve_model_selection,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")


def test_solterra_sol_plans_terra_codes_and_repairs():
    roles = resolve_model_roles("solterra")
    assert roles.provider == "openai"
    assert roles.for_role("script") == roles.for_role("storyboard") == "openai/gpt-6.2-sol"
    assert roles.for_role("animation") == roles.for_role("repair") == "openai/gpt-6.1-terra"
    assert all(roles.effort_for(r) == "low" for r in ("script", "storyboard", "animation", "repair"))
    assert roles.fallback is None


def test_terrasol_terra_plans_sol_codes_and_repairs():
    roles = resolve_model_roles("terrasol")
    assert roles.for_role("script") == roles.for_role("storyboard") == "openai/gpt-6.1-terra"
    assert roles.for_role("animation") == roles.for_role("repair") == "openai/gpt-6.2-sol"


def test_split_routes_are_explicit_strict_selections():
    for name in OPENAI_SPLIT_CHOICES:
        selection = resolve_model_selection(name)
        assert selection.strict and selection.ui_value == name
        assert selection.display_model == OPENAI_SPLIT_CHOICES[name]["label"]


def test_split_routes_require_openai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(config, "openai_api_key", lambda: None)
    with pytest.raises(config.ProviderUnavailableError):
        resolve_model_roles("solterra")


def test_studio_lists_both_routes_and_describes_them():
    options = (ROOT.parent / "frontend/src/config/options.ts").read_text(encoding="utf-8")
    for name, label in (("solterra", "SolTerra"), ("terrasol", "TerraSol")):
        assert f'value: "{name}", label: "{label}"' in options
        assert "description:" in options.split(f'value: "{name}"')[1].split("},")[0]


def test_openai_rates_match_published_standard_pricing():
    # 1M in + 1M out: Terra 1+5, Sol 2+10, Luna 0.10+0.50 (routing prefix ok).
    assert calculate_llm_cost_or_none("openai/gpt-6.1-terra", 1_000_000, 1_000_000) == 6.0
    assert calculate_llm_cost_or_none("gpt-6.2-sol", 1_000_000, 1_000_000) == 12.0
    assert calculate_llm_cost_or_none("openai/gpt-6-luna", 1_000_000, 1_000_000) == 0.6


def test_unknown_model_price_is_unknown_not_flash_lite():
    assert calculate_llm_cost_or_none("openai/some-new-model", 1_000_000, 1_000_000) is None
    # the legacy helper still returns a number for callers that need one
    assert calculate_llm_cost("openai/some-new-model", 1_000_000, 1_000_000) > 0
