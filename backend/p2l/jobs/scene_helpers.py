"""Small scene-stage helpers: compile error predicates, fallback card, continuity context, QA flags."""

from __future__ import annotations
import json
import os
from typing import Any, Optional
import anthropic
import openai
from p2l.planning import storyboard as storyboard_mod
from p2l.rendering import scene_render_policy as render_policy
from p2l.quality import visual_qa
from p2l.llm.config import claude_api_key, deepseek_api_key, deepseek_base_url, openai_api_key
from p2l.media.media_paths import JobWorkspace
from p2l.core.schemas import ScriptValidationError, parse_storyboard, repair_mojibake


def build_provider_client(provider: str) -> Any:
    """Build a raw SDK client for Claude/OpenAI; Gemini is handled in-service."""
    if provider == "claude":
        return anthropic.Anthropic(api_key=claude_api_key())
    if provider in ("openai", "deepseek"):
        api_key = deepseek_api_key() if provider == "deepseek" else openai_api_key()
        base_url = deepseek_base_url() if provider == "deepseek" else os.getenv("OPENAI_BASE_URL")
        kwargs = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        return openai.OpenAI(**kwargs)
    return None  # gemini: LLMService owns its own client


def _next_previous_context(scene: dict, storyboard_entry: Optional[dict]) -> dict:
    """Build a COMPACT summary of a scene for the next scene's continuity prompt.

    ``ending_state`` prefers the storyboard's OWN ending_state field — what the
    frame actually looks like when the scene stops. It previously fell straight
    through to primary_motion, which describes the scene's *motion*, not its
    final frame; the next scene was therefore told to match a hand-off that had
    never been described. primary_motion/composition remain as fallbacks for
    older stored scenes that predate the ending_state field.
    """
    if storyboard_entry:
        return {
            "text": scene.get("text", ""),
            "metaphor": storyboard_entry.get("visual_metaphor", ""),
            "ending_state": (storyboard_entry.get("ending_state")
                             or storyboard_entry.get("primary_motion")
                             or storyboard_entry.get("composition") or "clean end state"),
            "carry_forward": storyboard_entry.get("continuity_notes") or "",
        }
    return {
        "text": scene.get("text", ""),
        "metaphor": (scene.get("animation", "") or "")[:120],
        "ending_state": "clean end state",
    }


def _load_recovery_storyboard(
    workspace: JobWorkspace,
    expected_scene_count: int,
):
    """Return a prior complete storyboard for a retry, when one is available.

    A retry preserves the reviewed script, so recreating a valid saved
    storyboard would spend an unnecessary provider request and can make the
    visual direction drift.  Scene-count validation is deliberately retained:
    an incomplete or incompatible artifact is never silently reused.
    """
    path = workspace.storyboard_file()
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        board = parse_storyboard(payload)
        violations = storyboard_mod.storyboard_contract_violations(
            board, expected_scene_count
        )
        return None if violations else board
    except (OSError, json.JSONDecodeError, ScriptValidationError) as exc:
        print(f"  [WARNING] Ignoring invalid saved storyboard during recovery: {exc}")
        return None


def _is_timeout_error(compile_error: Optional[str]) -> bool:
    """Compatibility facade for the scene-render policy."""
    return render_policy.is_timeout_error(compile_error)


def _should_use_fallback_card(compile_error: Optional[str]) -> bool:
    """Compatibility facade for the scene-render policy."""
    return render_policy.should_use_fallback_card(compile_error)


def _compile_error_signature(compile_error: Optional[str]) -> str:
    """Compatibility facade for the scene-render policy."""
    return render_policy.compile_error_signature(compile_error)


def _apply_static_code_flags(
    report: dict, code: str, scene_intent: Optional[dict] = None,
) -> None:
    """Compatibility facade for deterministic scene-QA policy."""
    return render_policy.apply_static_code_flags(report, code, scene_intent)


def _visual_repair_reason(
    report: dict, audio_duration: float, *, allow_advisory: bool = False,
):
    """Compatibility facade for visual repair policy."""
    return render_policy.visual_repair_reason(
        report, audio_duration, allow_advisory=allow_advisory
    )


def _generate_fallback_card_code(
    scene_index: int, storyboard_entry: Optional[dict], duration: float,
    language: str = "en",
    scene: Optional[dict] = None,
) -> tuple[str, str]:
    """Compatibility facade for the deterministic fallback scene source."""
    return render_policy.generate_fallback_card_code(
        scene_index, storyboard_entry, duration, language, scene=scene
    )


def _apply_timing_flags(ws, index, report: dict, audio_duration, vcfg) -> None:
    """Compatibility facade for duration-sync QA policy."""
    return render_policy.apply_timing_flags(ws, index, report, audio_duration, vcfg)


def _scene_qa(ws, index, video_path, vcfg, storyboard_entry) -> dict:
    """Run per-scene visual QA (frame extraction + heuristics). Never raises."""
    if not vcfg.visual_qa_enabled:
        return {"index": index, "flags": [], "blank": False, "frames": []}
    try:
        return visual_qa.analyze_scene(
            video_path=video_path, index=index,
            frame_paths_for_index=lambda k: ws.scene_frame(index, k),
            thumb_path=ws.scene_thumb(index), cfg=vcfg, storyboard_entry=storyboard_entry,
        )
    except Exception as exc:  # QA must never break rendering
        print(f"  [WARNING] Visual QA failed for scene {index}: {exc}")
        return {"index": index, "flags": ["qa_error"], "blank": False, "frames": []}


def normalize_topic_text(topic) -> str:
    """Normalize user input once before it reaches prompts, caches, or metadata."""
    return repair_mojibake(str(topic or "").strip())
