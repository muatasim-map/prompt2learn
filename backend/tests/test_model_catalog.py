"""The model catalog: the only choices a user can make, and what each one runs."""
import pytest

from p2l.llm.config import (
    DEFAULT_MODEL,
    HYBRID_MODELS,
    ProviderUnavailableError,
    SINGLE_MODELS,
    UnknownModelError,
    hybrid_value,
    parse_hybrid,
    resolve_model_roles,
    resolve_model_selection,
    story_roles_for,
    supported_model_values,
)


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")


def test_default_is_flash_lite_medium():
    assert DEFAULT_MODEL == "flash-lite-medium"
    roles = resolve_model_roles(DEFAULT_MODEL)
    assert roles.provider == "gemini"
    assert roles.animation == "gemini-3.5-flash-lite"
    assert roles.effort_for("animation") == "medium"


def test_supported_values_are_exactly_the_requested_models():
    assert supported_model_values() == [
        "flash-lite-medium", "flash-lite-high", "sol-low", "terra-low",
        "luna-low", "luna-medium", "hybrid",
    ]


@pytest.mark.parametrize("value, model, effort", [
    ("flash-lite-medium", "gemini-3.5-flash-lite", "medium"),
    ("flash-lite-high", "gemini-3.5-flash-lite", "high"),
    ("sol-low", "openai/gpt-6.2-sol", "low"),
    ("terra-low", "openai/gpt-6.1-terra", "low"),
    ("luna-low", "openai/gpt-6-luna", "low"),
    ("luna-medium", "openai/gpt-6-luna", "medium"),
])
def test_single_models_run_every_stage_on_one_model(value, model, effort):
    sel = resolve_model_selection(value)
    assert sel.strict and not sel.is_hybrid and not sel.is_split
    for role in ("script", "storyboard", "animation", "repair"):
        assert sel.model_for(role) == model
        assert sel.effort_for(role) == effort


@pytest.mark.parametrize("old", [
    "gemterra", "deepgem", "terragem", "solgem", "solterra", "terrasol", "luna-high",
    "deepseek-flash-high", "terra-medium", "gemini-3.5-flash-lite", "auto", "claude",
])
def test_removed_routes_are_rejected(old):
    with pytest.raises(UnknownModelError):
        resolve_model_selection(old)


def test_hybrid_splits_story_and_coder():
    sel = resolve_model_selection(hybrid_value("flash-lite", "terra"))
    assert sel.is_hybrid and sel.is_split
    assert sel.provider == "openai"  # scene code runs on the coder
    assert sel.model_for("script") == "gemini-3.5-flash-lite"
    assert sel.model_for("storyboard") == "gemini-3.5-flash-lite"
    assert sel.model_for("animation") == "openai/gpt-6.1-terra"
    assert sel.model_for("repair") == "openai/gpt-6.1-terra"
    assert sel.effort_for("script") == "medium"
    assert sel.effort_for("animation") == "low"
    assert story_roles_for(sel.ui_value).provider == "gemini"
    assert "Flash Lite" in sel.display_model and "Terra" in sel.display_model


def test_hybrid_fixed_levels():
    assert {k: v.effort for k, v in HYBRID_MODELS.items()} == {
        "flash-lite": "medium", "terra": "low", "sol": "low", "luna": "low",
    }


def test_hybrid_allows_every_pair():
    for story in HYBRID_MODELS:
        for coder in HYBRID_MODELS:
            sel = resolve_model_selection(hybrid_value(story, coder))
            assert sel.is_hybrid


@pytest.mark.parametrize("bad", ["hybrid", "hybrid:terra", "hybrid:x+terra", "hybrid:terra+gemterra"])
def test_malformed_hybrid_is_rejected(bad):
    with pytest.raises(UnknownModelError):
        parse_hybrid(bad)


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ProviderUnavailableError, match="OPENAI_API_KEY"):
        resolve_model_selection("terra-low")
    with pytest.raises(ProviderUnavailableError, match="GEMINI_API_KEY"):
        resolve_model_selection("flash-lite-high")


def test_catalog_has_one_entry_per_requested_single_model():
    assert len(SINGLE_MODELS) == 6
