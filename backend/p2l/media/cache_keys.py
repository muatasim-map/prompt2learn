"""Stable cache-key construction for generation artifacts.

This module is deliberately pure: it knows how observable generation inputs
identify a reusable artifact, but it does not know how jobs are run, rendered,
or persisted. Keeping this policy separate makes cache changes easier to review
without opening the video orchestration module.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Optional

from p2l.authoring.manim_prompt_policy import PROMPT_POLICY_VERSION
from p2l.media.media_paths import CACHE_VERSION
from p2l.core.language_config import normalize_language


_VALID_RENDER_QUALITIES = {"low", "medium", "high"}


def _stable_digest(payload: dict[str, Any]) -> str:
    """Return the canonical SHA-256 digest used by all generation caches."""
    serialized = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _serialize_previous_context(previous_context: Optional[dict]) -> Optional[dict]:
    """Keep only the previous-scene fields that affect generated output."""
    if not previous_context:
        return None

    return {
        "text": previous_context.get("text"),
        "metaphor": previous_context.get("metaphor"),
        "ending_state": previous_context.get("ending_state"),
    }


def _normalize_render_quality(render_quality: Optional[str]) -> str:
    """Resolve a supported render preset while preserving the low default."""
    effective_quality = str(
        render_quality or os.getenv("MANIM_QUALITY", "low")
    ).strip().lower()
    if effective_quality not in _VALID_RENDER_QUALITIES:
        return "low"
    return effective_quality


def compute_scene_cache_key(
    text,
    animation,
    index,
    previous_context,
    provider,
    model,
    audio_duration,
    chapter=None,
    objective=None,
    explanation=None,
    visual_key=None,
    explanation_mode="general",
    curriculum_profile="general",
    render_quality=None,
    language="en",
    *,
    cache_version: Optional[str] = None,
    prompt_policy_version: Optional[str] = None,
) -> str:
    """Build a deterministic key for a rendered scene and its inputs."""
    return _stable_digest(
        {
            "cache_version": cache_version or CACHE_VERSION,
            "prompt_policy_version": prompt_policy_version or PROMPT_POLICY_VERSION,
            "text": text,
            "animation": animation,
            "index": index,
            "previous_context": _serialize_previous_context(previous_context),
            "provider": provider,
            "model": model,
            "audio_duration": audio_duration,
            "chapter": chapter,
            "objective": objective,
            "explanation": explanation,
            "visual_key": visual_key,
            "explanation_mode": explanation_mode,
            "curriculum_profile": curriculum_profile,
            "render_quality": _normalize_render_quality(render_quality),
            "language": normalize_language(language),
        }
    )


def compute_script_cache_key(
    topic: str,
    provider: str,
    model: str,
    target_duration: int,
    explanation_mode: str,
    curriculum_profile: str,
    language: str = "en",
    tts_rate: str = "",
    *,
    cache_version: Optional[str] = None,
    prompt_policy_version: Optional[str] = None,
) -> str:
    """Build a script key without invalidating unrelated TTS artifacts."""
    return _stable_digest(
        {
            "cache_version": cache_version or CACHE_VERSION,
            "prompt_policy_version": prompt_policy_version or PROMPT_POLICY_VERSION,
            "topic": topic.strip().lower(),
            "provider": provider,
            "model": model,
            "target_duration": target_duration,
            "explanation_mode": explanation_mode,
            "curriculum_profile": curriculum_profile,
            "language": normalize_language(language),
            "tts_rate": str(tts_rate or "").strip(),
        }
    )


def compute_subtitle_cache_key(
    text: str,
    language: str = "en",
    *,
    cache_version: Optional[str] = None,
) -> str:
    """Build a language-isolated key for subtitle/caption text artifacts."""
    return _stable_digest({
        "cache_version": cache_version or CACHE_VERSION,
        "text": text,
        "language": normalize_language(language),
    })


__all__ = [
    "compute_scene_cache_key", "compute_script_cache_key",
    "compute_subtitle_cache_key",
]
