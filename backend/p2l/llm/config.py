"""Central provider / model configuration for Prompt2Learn.ai.

This module is the single source of truth for:

* which LLM provider (``gemini`` / ``claude`` / ``openai``) to use, and
* which concrete model IDs handle each *role* in the pipeline
  (script generation, Manim animation code, repair, and fallback).

Model IDs are intentionally **not** hard-coded across the codebase. They are
read from environment variables with safe defaults so operators can swap in real
model names (for example the exact Gemini 3.6 Flash identifier) without code
changes.

No secrets are stored or logged here; API keys are only read from the
environment on demand.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional, Sequence
from p2l.llm.pricing import (  # noqa: F401  (moved; re-exported for callers/tests)
    MODEL_PRICING_RATES,
    calculate_llm_cost,
    calculate_llm_cost_or_none,
    calculate_tts_cost,
    pricing_for_model,
)
from p2l.core.env import (  # noqa: F401  (moved; re-exported for callers/tests)
    _env,
    _env_bool,
    _env_float,
    _env_int,
)
from p2l.llm.retry_policy import (  # noqa: F401  (moved; re-exported for callers/tests)
    RetryPolicy,
    get_retry_policy,
)
from p2l.core.visual_config import (  # noqa: F401  (moved; re-exported for callers/tests)
    DEFAULT_GLOBAL_VISUAL_STYLE,
    VisualConfig,
    get_visual_config,
)

# Shared user-input contract. The frontend mirrors this value, while the API
# remains the authoritative boundary for clients that do not use the UI.
MAX_TOPIC_CHARS = 2000

# Studio and API defaults (a request that omits these fields gets them).
DEFAULT_MODEL = "flash-lite-medium"
DEFAULT_DURATION_SECONDS = 120


# --------------------------------------------------------------------------- #
# Model catalog: the only models a user can pick
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class ModelSpec:
    """One selectable model: provider, concrete id and reasoning level."""

    provider: str
    model: str
    effort: str  # Gemini thinking level or OpenAI reasoning_effort
    label: str


FLASH_LITE_MODEL = "gemini-3.5-flash-lite"

# Single-model routes: one model runs every stage.
SINGLE_MODELS = {
    "flash-lite-medium": ModelSpec("gemini", FLASH_LITE_MODEL, "medium", "Gemini 3.5 Flash Lite Medium"),
    "flash-lite-high": ModelSpec("gemini", FLASH_LITE_MODEL, "high", "Gemini 3.5 Flash Lite High"),
    "sol-low": ModelSpec("openai", "openai/gpt-6.2-sol", "low", "GPT-6.2 Sol Low"),
    "terra-low": ModelSpec("openai", "openai/gpt-6.1-terra", "low", "GPT-6.1 Terra Low"),
    "luna-low": ModelSpec("openai", "openai/gpt-6-luna", "low", "GPT-6 Luna Low"),
    "luna-medium": ModelSpec("openai", "openai/gpt-6-luna", "medium", "GPT-6 Luna Medium"),
}

# Hybrid: one model writes the script and storyboard, another writes and
# repairs the scene code. The level is fixed per model (not user-selectable).
HYBRID_UI_VALUE = "hybrid"
HYBRID_MODELS = {
    "flash-lite": ModelSpec("gemini", FLASH_LITE_MODEL, "medium", "Gemini 3.5 Flash Lite"),
    "terra": ModelSpec("openai", "openai/gpt-6.1-terra", "low", "GPT-6.1 Terra"),
    "sol": ModelSpec("openai", "openai/gpt-6.2-sol", "low", "GPT-6.2 Sol"),
    "luna": ModelSpec("openai", "openai/gpt-6-luna", "low", "GPT-6 Luna"),
}

DEFAULT_CLAUDE_MODEL = "claude-sonnet-4-5"
DEFAULT_OPENAI_MODEL = "gpt-4.1"


class ProviderUnavailableError(RuntimeError):
    """Raised when no API key is available for any usable provider."""


class UnknownModelError(ProviderUnavailableError):
    """The requested model value is not one of the supported choices."""


def hybrid_value(story: str, coder: str) -> str:
    """Compose the persisted selection string for a hybrid pick."""
    return f"{HYBRID_UI_VALUE}:{story}+{coder}"


def parse_hybrid(pref: str) -> tuple[str, str]:
    """Split ``hybrid:<story>+<coder>`` and validate both parts."""
    head, _, rest = (pref or "").partition(":")
    story, _, coder = rest.partition("+")
    if head != HYBRID_UI_VALUE or story not in HYBRID_MODELS or coder not in HYBRID_MODELS:
        raise UnknownModelError(
            "Hybrid needs a story model and a coder model, each one of: "
            + ", ".join(HYBRID_MODELS)
        )
    return story, coder


def supported_model_values() -> list[str]:
    return [*SINGLE_MODELS, HYBRID_UI_VALUE]


@dataclass(frozen=True)
class ModelRoles:
    """Concrete model IDs for each pipeline role for a single provider.

    ``storyboard`` defaults to the empty string so existing constructors keep
    working; :meth:`for_role` falls back to the animation model when unset, i.e.
    the strongest configured model drives the visual-direction pass.
    """

    provider: str
    script: str
    animation: str
    repair: str
    fallback: Optional[str]
    storyboard: str = ""
    script_effort: str = ""
    storyboard_effort: str = ""
    animation_effort: str = ""
    repair_effort: str = ""

    def for_role(self, role: str) -> str:
        """Return the model ID for ``role`` (script/animation/repair/storyboard)."""
        if role == "storyboard":
            return self.storyboard or self.animation
        return {
            "script": self.script,
            "animation": self.animation,
            "repair": self.repair,
        }.get(role, self.script)

    def effort_for(self, role: str) -> str:
        """Return a provider reasoning effort when the selected API supports it."""
        if role == "storyboard":
            return self.storyboard_effort or self.animation_effort
        return {
            "script": self.script_effort,
            "animation": self.animation_effort,
            "repair": self.repair_effort,
        }.get(role, self.script_effort)


def gemini_api_key() -> Optional[str]:
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")


def claude_api_key() -> Optional[str]:
    return os.getenv("CLAUDE_API_KEY") or os.getenv("ANTHROPIC_API_KEY")


def openai_api_key() -> Optional[str]:
    return os.getenv("OPENAI_API_KEY")


def openai_base_url() -> Optional[str]:
    return os.getenv("OPENAI_BASE_URL")


def deepseek_api_key() -> Optional[str]:
    return os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")


def deepseek_base_url() -> Optional[str]:
    return os.getenv("DEEPSEEK_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://ai-gateway.vercel.sh/v1"


_PLACEHOLDER_MODELS = {
    "placeholder", "your-model-here", "your_model_here", "<your-model>",
    "todo", "none", "null", "invalid", "change_me", "your-api-key",
}


def validate_animation_model(roles: ModelRoles) -> None:
    """Validate that the configured animation model is non-empty and not a placeholder.

    Raises:
        ProviderUnavailableError: if the animation model is empty, placeholder, or unsupported.
    """
    model = (roles.animation or "").strip().lower()
    if not model or model in _PLACEHOLDER_MODELS or any(p in model for p in ("your-model", "placeholder")):
        raise ProviderUnavailableError(
            f"Configured animation model '{roles.animation}' is empty, placeholder, or unsupported. "
            "Please set a valid GEMINI_ANIMATION_MODEL in environment."
        )


def _roles_for(spec: ModelSpec) -> ModelRoles:
    """One model, one reasoning level, for every pipeline role."""
    return ModelRoles(
        provider=spec.provider, script=spec.model, storyboard=spec.model,
        animation=spec.model, repair=spec.model, fallback=None,
        script_effort=spec.effort, storyboard_effort=spec.effort,
        animation_effort=spec.effort, repair_effort=spec.effort,
    )


def _require_key(spec: ModelSpec) -> None:
    if spec.provider == "gemini" and not gemini_api_key():
        raise ProviderUnavailableError(
            f"{spec.label} selected but GEMINI_API_KEY/GOOGLE_API_KEY is not configured."
        )
    if spec.provider == "openai" and not openai_api_key():
        raise ProviderUnavailableError(f"{spec.label} selected but OPENAI_API_KEY is not configured.")


def story_roles_for(pref: str) -> Optional[ModelRoles]:
    """Roles for the script and storyboard when a hybrid splits them from the coder.

    Returns ``None`` for single-model picks (one service runs everything).
    """
    pref = (pref or "").strip().lower()
    if not pref.startswith(HYBRID_UI_VALUE + ":"):
        return None
    story, _coder = parse_hybrid(pref)
    return _roles_for(HYBRID_MODELS[story])


def resolve_model_roles(provider_preference: str = DEFAULT_MODEL) -> ModelRoles:
    """Resolve a supported model value to the roles that write the scene code.

    ``flash-lite-medium`` and friends run every stage on one model.
    ``hybrid:<story>+<coder>`` returns the coder's roles; the story model is
    available from :func:`story_roles_for`.

    Raises:
        UnknownModelError: the value is not a supported choice.
        ProviderUnavailableError: a needed API key is missing.
    """
    pref = (provider_preference or DEFAULT_MODEL).strip().lower()
    if pref in SINGLE_MODELS:
        spec = SINGLE_MODELS[pref]
        _require_key(spec)
        roles = _roles_for(spec)
    elif pref.startswith(HYBRID_UI_VALUE + ":"):
        story, coder = parse_hybrid(pref)
        _require_key(HYBRID_MODELS[story])
        _require_key(HYBRID_MODELS[coder])
        roles = _roles_for(HYBRID_MODELS[coder])
    else:
        raise UnknownModelError(
            f"Model '{provider_preference}' is not supported. Choose one of: "
            + ", ".join(supported_model_values())
        )
    validate_animation_model(roles)
    return roles


# --------------------------------------------------------------------------- #
# Canonical per-job model selection (strict / no-fallback enforcement)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ModelSelection:
    """The authoritative, per-job record of what the user selected.

    Created once at job creation and reused for *every* LLM stage, including
    after the scene-review ``/api/generate/continue`` resume, so a job can
    never drift onto a different model partway through. ``roles`` are the
    scene-code roles; ``story_roles`` is set only for a hybrid whose story
    model differs from its coder.
    """

    ui_value: str
    provider: str
    roles: ModelRoles
    strict: bool = True
    story_roles: Optional[ModelRoles] = None

    @property
    def model(self) -> str:
        """The model that writes the script (story model for a hybrid)."""
        return (self.story_roles or self.roles).script

    @property
    def is_hybrid(self) -> bool:
        return self.story_roles is not None

    @property
    def is_split(self) -> bool:
        """True when script/storyboard run on a different service than scenes."""
        sr = self.story_roles
        return sr is not None and (
            sr.provider != self.roles.provider or sr.script != self.roles.animation
            or sr.script_effort != self.roles.animation_effort
        )

    @property
    def display_model(self) -> str:
        if self.ui_value in SINGLE_MODELS:
            return SINGLE_MODELS[self.ui_value].label
        if self.is_hybrid:
            story, coder = parse_hybrid(self.ui_value)
            return f"Hybrid: {HYBRID_MODELS[story].label} + {HYBRID_MODELS[coder].label}"
        return self.model

    def model_for(self, role: str) -> str:
        if role in ("script", "storyboard") and self.story_roles is not None:
            return self.story_roles.for_role(role)
        return self.roles.for_role(role)

    def effort_for(self, role: str) -> str:
        if role in ("script", "storyboard") and self.story_roles is not None:
            return self.story_roles.effort_for(role)
        return self.roles.effort_for(role)

    def audit(self) -> dict:
        """Safe, loggable routing record (contains no secrets)."""
        roles = ("script", "storyboard", "animation", "repair")
        return {
            "ui_selection": self.ui_value,
            "provider": self.provider,
            "routing_mode": "hybrid" if self.is_hybrid else "strict",
            "strict_model": self.strict,
            "fallback_enabled": False,
            "fallback_model": None,
            "models": {role: self.model_for(role) for role in roles},
            "reasoning_effort": {
                role: self.effort_for(role) for role in roles if self.effort_for(role)
            },
        }


def resolve_model_selection(provider_preference: str = DEFAULT_MODEL) -> ModelSelection:
    """Resolve the UI preference into the canonical per-job selection record."""
    pref = (provider_preference or DEFAULT_MODEL).strip().lower()
    roles = resolve_model_roles(pref)
    return ModelSelection(
        ui_value=pref, provider=roles.provider, roles=roles, strict=True,
        story_roles=story_roles_for(pref),
    )


# --------------------------------------------------------------------------- #
# Visual-direction / visual-QA configuration
# --------------------------------------------------------------------------- #


