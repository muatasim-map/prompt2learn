"""Job orchestration for the Prompt2Learn.ai pipeline.

Coordinates: provider/model routing (:mod:`config`), reliable LLM calls
(:mod:`llm_service`), Pydantic-validated scripts (:mod:`schemas`), per-job asset
isolation (:mod:`media_paths`), and FFmpeg-based assembly + FFprobe validation
(:mod:`ffmpeg_utils`). Jobs run in background threads; state and durable
manifest snapshots are owned by :mod:`job_store`, while measured cost and
quality summaries are owned by :mod:`job_analytics`.

Navigation:
- provider construction and job-state compatibility imports are near the top;
- ``generate_script_workflow`` owns the review-stage hand-off;
- scene generation, compilation and QA helpers form the rendering section;
- ``generate_rendering_workflow`` coordinates those helpers;
- stable entry points used by Flask are grouped at the bottom.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import anthropic
import openai
from dotenv import load_dotenv

from p2l.planning import animations
from p2l.quality.delivery_quality import evaluate_delivery_quality
from p2l.core import domain_guidance
from p2l.authoring import manim_generator
from p2l.rendering import scene_checks
from p2l.planning import storyboard as storyboard_mod
from p2l.rendering import scene_render_policy as render_policy
from p2l.rendering.render_scheduler import RenderScheduler
from p2l.quality import visual_qa
from p2l.core.app_build import BUILD_ID as APP_BUILD_ID
from p2l.media.cache_keys import (
    compute_scene_cache_key as _compute_scene_cache_key_impl,
    compute_script_cache_key as _compute_script_cache_key_impl,
)
from p2l.rendering.concat_video import (
    compile_video,
    concatenate_videos,
    merge_video_and_audio,
    sanitize_filename,
)
from p2l.llm.config import (
    ProviderUnavailableError,
    calculate_llm_cost_or_none,
    claude_api_key,
    deepseek_api_key,
    deepseek_base_url,
    deepgem_storyboard_roles,
    GEMTERRA_FAST_TOOL_ROUNDS,
    GEMTERRA_UI_VALUE,
    get_retry_policy,
    get_visual_config,
    hybrid_scene_roles,
    openai_api_key,
    resolve_model_roles,
    resolve_model_selection,
    route_hybrid_scenes,
    validate_animation_model,
)
from p2l.rendering.ffmpeg_utils import FFmpegError, validate_output
from p2l.quality.job_analytics import (
    aggregate_cost_report as _aggregate_cost_report,
    write_job_log as _write_job_log,
    write_job_summary as _write_job_summary,
)
from p2l.jobs.job_store import (
    JobCancelled,
    jobs,
    raise_if_cancelled as _raise_if_cancelled,
    persist_job_manifest as _persist_job_manifest,
    public_job_snapshot as _public_job_snapshot,
    record_cache_result as _record_cache_result,
    restore_job_from_manifest as _restore_job_from_manifest,
    update_job_status,
)
from p2l.llm.llm_service import LLMError, LLMService
from p2l.core.learning_profiles import (
    build_manim_guidance,
    normalize_curriculum_profile,
    normalize_explanation_mode,
)
from p2l.core.language_config import normalize_language, normalize_manim_font_names
from p2l.media.media_paths import (
    CACHE_VERSION,
    PROJECT_ROOT,
    SCENE_CACHE_DIR,
    SCRIPT_CACHE_DIR,
    JobWorkspace,
    ensure_base_dirs,
)
from p2l.authoring.manim_prompt_policy import PROMPT_POLICY_VERSION
from p2l.core.schemas import (
    ScriptValidationError,
    parse_script,
    parse_storyboard,
    repair_mojibake,
    validate_target_duration,
)
from p2l.rendering.manim_preflight import preflight_manim_source
from p2l.authoring.style_enforcer import enforce_style
from p2l.media.tts_generator import generate_complete_audio
from p2l.media.subtitle_generator import write_srt
from p2l.planning.visual_ledger import LedgerEntry, VisualLedger
from p2l.jobs.duration_sync import (  # noqa: F401  (moved; re-exported for callers/tests)
    _cap_terminal_wait,
    _locate_construct_method,
    append_duration_sync,
)
from p2l.jobs.spend import (  # noqa: F401  (moved; re-exported for callers/tests)
    _job_budget_message,
    _job_spend,
    _job_spend_lock,
    _job_spend_usd,
    _record_job_spend,
    job_cost_cap_usd,
)
from p2l.jobs.scene_helpers import (  # noqa: F401  (moved; re-exported for callers/tests)
    _apply_static_code_flags,
    _apply_timing_flags,
    _compile_error_signature,
    _generate_fallback_card_code,
    _is_timeout_error,
    _load_recovery_storyboard,
    _next_previous_context,
    _scene_qa,
    _should_use_fallback_card,
    _visual_repair_reason,
    build_provider_client,
    normalize_topic_text,
)

load_dotenv()

_scene_retry_lock = threading.RLock()


# --------------------------------------------------------------------------- #
# Provider clients
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# Job state and analytics
# --------------------------------------------------------------------------- #

# Imported from ``job_store`` and ``job_analytics`` above. Aliases preserve the
# historical names used by orchestration and existing tests while ownership is
# localized in the focused modules.


def _job_selection(job_id: str, llm_provider: str):
    """Resolve (once) and persist the canonical model selection for a job.

    Created at the script stage and reused verbatim by the rendering workflow
    after ``/api/generate/continue`` so a job can never drift onto a different
    model or provider partway through.
    """
    job = jobs.setdefault(job_id, {})
    selection = job.get("_model_selection")
    if selection is None:
        selection = resolve_model_selection(llm_provider)
        job["_model_selection"] = selection
        audit = selection.audit()
        audit["app_build"] = APP_BUILD_ID
        job["model_audit"] = audit
        update_job_status(job_id, meta={
            "app_build": APP_BUILD_ID,
            "provider": selection.provider,
            "selected_model": selection.display_model,
            "strict_model": selection.strict,
            "script_model": selection.model_for("script"),
            "storyboard_model": selection.model_for("storyboard"),
            "animation_model": selection.model_for("animation"),
            "repair_model": selection.model_for("repair"),
            "fallback_model": audit["fallback_model"],
            "fallback_enabled": audit["fallback_enabled"],
        })
        _write_job_log(job_id, "model_routing", audit)
    return selection


# A timed-out scene gets one repair, not two (see the compile loop for the
# measured recovery rate that sets this).
_MAX_TIMEOUT_REPAIRS = 1

# Sent INSTEAD of relying on the generic repair rules when a scene times out.
# The generic prompt already says "cut always_redraw / shorten sweeps" and was
# ignored on 9 of 12 timeouts, so this states the cost model explicitly and
# asks for a specific structural change rather than a fix.
_TIMEOUT_REPAIR_DIRECTIVE = """THIS SCENE DID NOT CRASH — IT WAS TOO EXPENSIVE TO RENDER IN TIME.
There is nothing to "fix": the code is probably valid. It must be made CHEAPER.
Rewrite it so the same idea is taught with far less per-frame computation:
- Remove EVERY always_redraw. If a value must visibly change, use a handful of
  discrete Transform / ReplacementTransform steps instead of continuous redraw.
- Remove every ValueTracker unless exactly one remains and it drives exactly one
  simple geometric mobject (never a Text, never a VGroup rebuilt each frame).
- A Text or DecimalNumber rebuilt every frame costs more than the whole rest of
  the scene. Replace it with 2-3 static labels shown in sequence.
- Any Surface: resolution=(12, 12) at most. Any Sphere/Cube: keep the default.
- Cap every sweep or continuous motion at ~3 seconds of run_time.
- Reduce the number of simultaneously animated mobjects; LaggedStart over 20+
  items is expensive, use a representative 5-8.
Keep the same class name, the same teaching point, and roughly the same total
duration. A slightly simpler animation that renders is worth far more than a
richer one that never appears in the video."""


def _make_llm_status(job_id: str, scene: Optional[int] = None):
    """Return a status sink that records safe LLM reliability metadata.

    Also logs a "llm_usage" job-log event for every SUCCESSFUL call (real
    token counts from the provider's own response — see LLMService.generate).
    This is the source of truth the completion-time cost audit reads back;
    written per-call rather than accumulated in-memory because a job spans TWO
    separate LLMService instances (script stage, then the render/continue
    stage) that share no process state.
    """

    def sink(event: dict) -> None:
        if event.get("usage"):
            usage_meta = {
                "provider": event.get("provider"),
                "model": event.get("model"),
                "role": event.get("role"),
                "input_tokens": event.get("input_tokens", 0),
                "output_tokens": event.get("output_tokens", 0),
                "reasoning_tokens": event.get("reasoning_tokens", 0),
                "finish_reason": event.get("finish_reason"),
            }
            if scene is not None:
                usage_meta["scene"] = scene
            if event.get("tool_round"):
                usage_meta["tool_round"] = event.get("tool_round")
            _write_job_log(job_id, "llm_usage", usage_meta)
            _record_job_spend(job_id, event)
            return

        if event.get("tool_call"):
            tool_meta = {"tool": event.get("tool_call"), "model": event.get("model"),
                         "role": event.get("role"), "result": (event.get("note") or "")[:200]}
            if scene is not None:
                tool_meta["scene"] = scene
            _write_job_log(job_id, "tool_call", tool_meta)
            update_job_status(job_id, message=(
                f"[INFO] [TOOLS] Scene {scene}: {event.get('note')}" if scene is not None
                else f"[INFO] [TOOLS] {event.get('note')}"))
            return

        if event.get("request_started") or event.get("request_completed"):
            state = "started" if event.get("request_started") else "completed"
            request_meta = {
                "provider": event.get("provider"),
                "model": event.get("model"),
                "role": event.get("role"),
                "state": state,
                "elapsed_seconds": event.get("elapsed_seconds"),
                "finish_reason": event.get("finish_reason"),
            }
            if scene is not None:
                request_meta["scene"] = scene
            _write_job_log(job_id, "llm_request", request_meta)
            update_job_status(
                job_id,
                meta={"provider_request": request_meta},
                message=(
                    f"[INFO] [LLM] {event.get('note')}"
                    if event.get("note") else None
                ),
            )
            return

        meta = {}
        for key in ("provider", "model", "role", "error_category"):
            if key in event:
                meta[key] = event[key]
        if scene is not None:
            meta["scene"] = scene
        if event.get("fallback"):
            meta["fallback_model"] = event.get("model")
            meta["fallback_reason"] = event.get("fallback_reason")
        if event.get("cooldown"):
            meta["cooldown"] = True
            meta["cooldown_seconds"] = event.get("cooldown_seconds")
        note = event.get("note")
        # Only surface notable events to the log message; routine "using X" is
        # recorded to metadata but not spammed to the progress log.
        surface = bool(event.get("fallback") or event.get("cooldown") or event.get("error_category"))
        update_job_status(
            job_id,
            meta=meta or None,
            message=(f"[model] {note}" if (note and surface) else None),
        )

    def _budget_or_cancel():
        _raise_if_cancelled(job_id)
        return _job_budget_message(job_id)

    sink.budget_exceeded = _budget_or_cancel
    return sink


# (job_id, scene index) -> measured objects on screen at the scene's end.
_measured_endings: dict = {}


# --------------------------------------------------------------------------- #
# Code post-processing
# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# Workflow: script generation
# --------------------------------------------------------------------------- #


def compute_scene_cache_key(
    text, animation, index, previous_context, provider, model, audio_duration,
    chapter=None, objective=None, explanation=None, visual_key=None,
    explanation_mode="general", curriculum_profile="general",
    render_quality=None, language="en",
) -> str:
    """Compatibility facade that preserves the existing policy seam."""
    return _compute_scene_cache_key_impl(
        text=text,
        animation=animation,
        index=index,
        previous_context=previous_context,
        provider=provider,
        model=model,
        audio_duration=audio_duration,
        chapter=chapter,
        objective=objective,
        explanation=explanation,
        visual_key=visual_key,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        render_quality=render_quality,
        language=normalize_language(language),
        cache_version=CACHE_VERSION,
        prompt_policy_version=PROMPT_POLICY_VERSION,
    )


def _compute_script_cache_key(
    topic: str,
    provider: str,
    model: str,
    target_duration: int,
    explanation_mode: str,
    curriculum_profile: str,
    language: str = "en",
    tts_rate: str = "",
) -> str:
    """Compatibility facade for the historical private helper."""
    return _compute_script_cache_key_impl(
        topic=topic,
        provider=provider,
        model=model,
        target_duration=target_duration,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        language=normalize_language(language),
        tts_rate=tts_rate,
        cache_version=CACHE_VERSION,
        prompt_policy_version=PROMPT_POLICY_VERSION,
    )


def generate_script_workflow(
    job_id, topic, enable_tts, llm_provider, tts_provider=None, tts_voice=None,
    tts_rate=None, bypass_cache=False, bypass_scene_cache=False, target_duration=60,
    explanation_mode="general", curriculum_profile="general", language="en",
):
    """Background worker: generate + validate the script, then await review."""
    try:
        ensure_base_dirs()
        JobWorkspace(job_id).create()
        language = normalize_language(language)
        target_duration = validate_target_duration(target_duration)
        script_tts_rate = tts_rate if (tts_provider or "edge").strip().lower() in ("edge", "auto") else None

        update_job_status(job_id, status="running", progress=5, current_step="script",
                          message="Setting up LLM client...")

        try:
            selection = _job_selection(job_id, llm_provider)
        except ProviderUnavailableError as exc:
            update_job_status(job_id, status="failed", error=str(exc),
                              error_category="unavailable_model", message=f"Error: {exc}")
            return
        roles = selection.roles
        provider = selection.provider

        status_sink = _make_llm_status(job_id)
        service = LLMService(roles, policy=get_retry_policy(), status=status_sink,
                             strict=selection.strict)
        client = build_provider_client(provider)

        if getattr(selection, "ui_value", "") in ("terragem", "solgem"):
            roles = deepgem_storyboard_roles()
            provider = "gemini"
            service = LLMService(roles, policy=get_retry_policy(), status=status_sink, strict=True)
            client = build_provider_client(provider)

        # Script cache (content-addressed, versioned).
        script_cache_key = _compute_script_cache_key(
            topic=topic,
            provider=provider,
            model=roles.script,
            target_duration=target_duration,
            explanation_mode=explanation_mode,
            curriculum_profile=curriculum_profile,
            language=language,
            tts_rate=script_tts_rate or "",
        )
        cached_script_json = SCRIPT_CACHE_DIR / f"{script_cache_key}.json"

        video_data = None
        cache_enabled = os.getenv("SCRIPT_CACHE_ENABLED", "true").lower() == "true"
        if cache_enabled and not bypass_cache and not bypass_scene_cache and cached_script_json.exists():
            try:
                with open(cached_script_json, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                # Re-validate schema before trusting cached content. Target
                # duration is a planning preference, not a rejection criterion.
                video_data = parse_script(cached).as_scene_dicts()
                update_job_status(job_id, meta={"cache": "hit"},
                                  message=f"Reused cached script (key {script_cache_key[:8]})")
                _record_cache_result(job_id, "script", True)
            except Exception as exc:
                print(f"  [WARNING] Ignoring invalid cached script: {exc}")
                video_data = None

        if not video_data:
            _record_cache_result(job_id, "script", False)
            update_job_status(job_id, progress=10, current_step="script",
                              meta={"cache": "miss"},
                              message=f"Generating script with {provider} ({roles.script})...")
            video_data = animations.generate_script(
                service=service, topic_name=topic, provider=provider,
                client=client, target_duration=target_duration, status=status_sink,
                explanation_mode=explanation_mode,
                curriculum_profile=curriculum_profile,
                language=language,
                tts_rate=script_tts_rate,
            )
            # Length gate: job 69c21633 got 489 words (~180s of speech) for a
            # 120s request because nothing resized the script. Up to two cheap
            # resize calls; if they cannot reach 92-105% the original script is
            # kept for review, never failed.
            before = animations.estimate_script_seconds(video_data, language, script_tts_rate)
            try:
                video_data = animations._enforce_target_duration(
                    video_data, service, topic, provider, client, target_duration,
                    status=status_sink, explanation_mode=explanation_mode,
                    curriculum_profile=curriculum_profile, language=language,
                    tts_rate=script_tts_rate,
                )
            except ScriptValidationError as length_exc:
                update_job_status(job_id, message=(
                    f"[WARN] [SCRIPT] Kept the script at ~{before:.0f}s for a {target_duration}s "
                    f"target; resize did not reach range ({str(length_exc)[:120]})"))
            after = animations.estimate_script_seconds(video_data, language, script_tts_rate)
            _write_job_log(job_id, "script_length", {
                "target_seconds": target_duration, "estimated_before": round(before, 1),
                "estimated_after": round(after, 1), "scenes": len(video_data),
            })
            try:
                SCRIPT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                with open(cached_script_json, "w", encoding="utf-8") as f:
                    json.dump(video_data, f, ensure_ascii=False, indent=2)
            except Exception as exc:
                print(f"  [WARNING] Failed to store script cache: {exc}")

        jobs.setdefault(job_id, {})["video_data"] = video_data
        update_job_status(job_id, status="awaiting_review", progress=25, current_step="script",
                          meta={"total_scenes": len(video_data)},
                          message="Script generated. Awaiting review and editing.")

    except (LLMError, ScriptValidationError) as exc:
        _fail_script_stage(job_id, llm_provider, exc)
    except Exception as exc:
        _fail_script_stage(job_id, llm_provider, exc)


def _fail_script_stage(job_id: str, llm_provider: str, exc: BaseException) -> None:
    """Fail the script stage with precise, actionable, secret-free diagnostics.

    Replaces the old generic "Could not generate script" with the selected
    model, stage, attempt/retry state, error category and the job log path.
    """
    job = jobs.get(job_id, {})
    selection = job.get("_model_selection")
    meta = job.get("metadata", {}) or {}
    category = getattr(exc, "category", None) or "invalid_output"
    model = getattr(exc, "model", None) or meta.get("script_model") or "unknown"
    provider = (selection.provider if selection else meta.get("provider")) or "unknown"
    strict = bool(selection.strict) if selection else False
    attempt = meta.get("attempt")
    ws = JobWorkspace(job_id)

    detail = {
        "job_id": job_id,
        "stage": "script_generation",
        "provider": provider,
        "model": model,
        "ui_selection": llm_provider,
        "strict_model": strict,
        "attempt": attempt,
        "max_attempts": meta.get("max_attempts"),
        "cooldown": meta.get("cooldown", False),
        "error_category": category,
        "error": str(exc)[:600],
        "log_file": str(ws.log_file()),
    }
    _write_job_log(job_id, "script_failed", detail)

    msg = (
        f"Script generation failed [{category}] using {provider}/{model}"
        + (f" after {attempt} attempt(s)" if attempt else "")
        + (" (strict mode: no fallback was used)" if strict else "")
        + f". Reason: {str(exc)[:220]}. Logs: {ws.log_file()}"
    )
    update_job_status(job_id, status="failed", error=msg, error_category=category,
                      meta={"failure": detail}, message=msg)


# --------------------------------------------------------------------------- #
# Workflow: rendering
# --------------------------------------------------------------------------- #


def _measure_core_prompt_chars() -> int:
    """Size of the always-on prompt core (everything except the routed slices).

    Computed once at import from a bare 'general' 2D prompt, so the per-scene
    audit can report a prompt size without rebuilding the whole prompt.
    """
    try:
        baseline = manim_generator._build_generation_prompt(
            text="", animation="", previous_context=None, audio_duration=None,
            chapter="", objective="", explanation="", storyboard_entry=None,
            global_style="", ledger_summary="",
        )
        routed = (len(domain_guidance.build_domain_section(["general"]))
                  + len(manim_generator._dimension_section("2d")))
        return max(0, len(baseline) - routed)
    except Exception:  # pragma: no cover - never block startup on a metric
        return 0


_CORE_PROMPT_CHARS = _measure_core_prompt_chars()


# Ceiling on the WHOLE compile+repair loop for one scene, regardless of how
# many of its 3 attempts are spent. 3 compile timeouts alone can already reach
# 3x the per-attempt timeout (see resolve_compile_timeout) before any repair
# call is even made, so this is set generously above that worst case rather
# than tightened — the point is a backstop, not a new bottleneck.
_SCENE_COMPILE_BUDGET_SECONDS = 480.0  # 8 minutes, including one timeout repair


def _apply_text_morph_gate(
    *, service, provider, client, job_id, index, total,
    code: str, class_name: str, storyboard_entry: Optional[dict], language: str = "en",
) -> tuple:
    """Spend at most one LLM call replacing glyph-smearing text morphs with a cut.

    ``Transform``/``ReplacementTransform`` between two different Text mobjects
    interpolates glyph outlines pairwise, so the animation passes through — and
    then freezes on — an unreadable overprint. Measured on 937 generated scenes
    this pattern is present in ~10%, and it appeared in every benchmark run that
    contained an equation scene.

    Same contract as :func:`_apply_motion_gate`: returns ``(code, class_name)``,
    keeps the original unless the revision is strictly better, never raises.
    """
    try:
        facts = scene_checks.analyze_scene_code(code)
        if facts.parse_error or not facts.has_text_morph:
            return code, class_name

        pairs = ", ".join(f"{v}({a}->{b})" for v, a, b in facts.text_morphs[:2])
        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "text_morph_gate"},
            message=(f"[WARN] [MANIM] Scene {index}/{total}: text morphs into text "
                     f"({pairs}) — requesting one revision"),
        )

        revised = manim_generator.revise_manim_code_for_motion(
            service=service, original_code=code,
            feedback=scene_checks.build_text_morph_feedback(facts),
            class_name=class_name, provider=provider, client=client,
            storyboard_entry=storyboard_entry,
            status=_make_llm_status(job_id, scene=index),
            revision_role="animation",
            language=language,
        )
        if not revised or not revised.get("content"):
            return code, class_name

        new_code = revised["content"]
        new_facts = scene_checks.analyze_scene_code(new_code)

        # Accept only a strict improvement. A revision that swaps Transform for
        # ReplacementTransform changes nothing visually (identical
        # interpolation), so "fewer text morphs" is the only signal that counts.
        if new_facts.parse_error or len(new_facts.text_morphs) >= len(facts.text_morphs):
            update_job_status(
                job_id, message=(f"[INFO] [MANIM] Scene {index}/{total}: text-morph revision "
                                 f"did not remove the smear, keeping original"),
            )
            return code, class_name

        if new_facts.play_call_count < max(1, facts.play_call_count - 1):
            update_job_status(
                job_id, message=(f"[WARN] [MANIM] Scene {index}/{total}: text-morph revision "
                                 f"dropped animation beats, keeping original"),
            )
            return code, class_name

        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "text_morph_revised"},
            message=(f"[OK] [MANIM] Scene {index}/{total}: text-morph revision applied "
                     f"({len(facts.text_morphs)} -> {len(new_facts.text_morphs)})"),
        )
        _write_job_log(job_id, "text_morph_gate", {
            "scene": index,
            "before": facts.text_morphs,
            "after": new_facts.text_morphs,
            "play_calls": [facts.play_call_count, new_facts.play_call_count],
        })
        return new_code, revised.get("class_name", class_name)

    except Exception as exc:  # pragma: no cover - defensive
        print(f"[TEXTMORPH] gate skipped for scene {index}: {exc}")
        return code, class_name


def _apply_motion_gate(
    *, ws, service, provider, client, job_id, index, total,
    code: str, class_name: str, storyboard_entry: Optional[dict], language: str = "en",
) -> tuple:
    """Spend at most one LLM call turning a delete-and-rebuild scene into a transform.

    Returns ``(code, class_name)`` — the revised pair when the revision succeeded
    and still looks sane, otherwise the originals untouched. This runs BEFORE the
    compile loop, so a revision that breaks the code is still caught and repaired
    by the existing retry logic.

    Never raises: a failure here must not cost a scene that already works.
    """
    try:
        facts = scene_checks.analyze_scene_code(code)
        if not scene_checks.needs_motion_revision(facts):
            return code, class_name

        discarded = ", ".join(facts.discarded_names[:3]) or f"{facts.fadeout_count} objects"
        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "motion_gate"},
            message=(f"[WARN] [MANIM] Scene {index}/{total}: no transform found "
                     f"(discards: {discarded}) — requesting one motion revision"),
        )

        revised = manim_generator.revise_manim_code_for_motion(
            service=service, original_code=code,
            feedback=scene_checks.build_motion_feedback(facts),
            class_name=class_name, provider=provider, client=client,
            storyboard_entry=storyboard_entry,
            status=_make_llm_status(job_id, scene=index),
            revision_role="animation",
            language=language,
        )
        if not revised or not revised.get("content"):
            update_job_status(
                job_id, message=(f"[INFO] [MANIM] Scene {index}/{total}: motion revision "
                                 f"unavailable, keeping original"),
            )
            return code, class_name

        new_code = revised["content"]
        new_facts = scene_checks.analyze_scene_code(new_code)

        # Only accept a revision that actually parses AND actually introduced a
        # morph. The model is explicitly allowed to decline (return unchanged),
        # and a "revision" that just deleted animation is worse than the original.
        if new_facts.parse_error or not new_facts.uses_any_morph:
            update_job_status(
                job_id, message=(f"[INFO] [MANIM] Scene {index}/{total}: revision added no "
                                 f"transform, keeping original"),
            )
            return code, class_name

        if new_facts.play_call_count < max(1, facts.play_call_count - 1):
            update_job_status(
                job_id, message=(f"[WARN] [MANIM] Scene {index}/{total}: revision dropped "
                                 f"animation beats ({facts.play_call_count}->"
                                 f"{new_facts.play_call_count}), keeping original"),
            )
            return code, class_name

        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "motion_revised"},
            message=(f"[OK] [MANIM] Scene {index}/{total}: motion revision applied "
                     f"({'+'.join(new_facts.morph_verbs_used)})"),
        )
        _write_job_log(job_id, "motion_gate", {
            "scene": index,
            "discarded_names": facts.discarded_names,
            "fadeout_count": facts.fadeout_count,
            "morph_verbs_after": new_facts.morph_verbs_used,
        })
        return new_code, revised.get("class_name", class_name)

    except Exception as exc:  # pragma: no cover - defensive
        print(f"[MOTION] gate skipped for scene {index}: {exc}")
        return code, class_name


# Keep the historical private constant available to diagnostics and tests.
_ACTIONABLE_VISUAL_FLAGS = render_policy.ACTIONABLE_VISUAL_FLAGS


def _domain_routing_audit(
    index, storyboard_entry, scene, audio_duration,
    previous_context, global_style, ledger_summary,
    explanation_mode="general", curriculum_profile="general",
) -> dict:
    """Explain (and size) this scene's prompt routing. Never raises.

    Records which guidance modules were injected and why, so a wrongly-routed
    scene can be diagnosed from the job log without re-running generation.
    Contains no secrets: tags, dimension, sizes and a short reason only.
    """
    try:
        tags = manim_generator.resolve_domain_tags(storyboard_entry)
        dimension = (storyboard_entry or {}).get("dimension") or "2d"
        curriculum_key = normalize_curriculum_profile(curriculum_profile)
        math_topic = (storyboard_entry or {}).get("a_level_math_topic")
        physics_topic = (storyboard_entry or {}).get("a_level_physics_topic")
        physics_guidance = ""
        if curriculum_key == "aqa_a_level_physics":
            physics_guidance = domain_guidance.build_a_level_physics_section(
                physics_topic
            )
        # Size the ROUTED parts only. Rebuilding the whole prompt here just to
        # measure it would double prompt-construction work on every scene; the
        # always-on core is a known constant, so the routed slices are what
        # actually explain a scene's prompt size.
        routed_chars = (
            len(domain_guidance.build_domain_section(tags))
            + len(manim_generator._dimension_section(dimension))
            + len(domain_guidance.build_a_level_math_section(math_topic))
            + len(physics_guidance)
            + len(build_manim_guidance(explanation_mode, curriculum_key))
        )
        chars = _CORE_PROMPT_CHARS + routed_chars
        if storyboard_entry is None:
            reason = "no storyboard entry for this scene -> safe 'general' default"
        elif not storyboard_entry.get("primary_domain_tag"):
            reason = "storyboard entry predates domain routing -> safe 'general' default"
        else:
            reason = "tags selected by the storyboard model from this scene's intent"
        injected_modules = list(tags)
        if math_topic:
            injected_modules.append(f"a_level_math:{math_topic}")
        if physics_guidance:
            injected_modules.append(f"a_level_physics:{physics_topic}")
        if curriculum_key != "general":
            injected_modules.append(f"curriculum:{curriculum_key}")
        return {
            "scene": index,
            "primary_domain_tag": tags[0],
            "secondary_domain_tags": tags[1:],
            "a_level_math_topic": math_topic,
            "a_level_physics_topic": physics_topic if physics_guidance else None,
            "dimension": dimension,
            "scene_kind": (storyboard_entry or {}).get("scene_kind") or "explanation",
            "narrative_role": (storyboard_entry or {}).get("narrative_role") or "standalone",
            "injected_modules": injected_modules,
            "prompt_chars": chars,
            "prompt_tokens_estimate": chars // 4,  # ~4 chars/token, rough by design
            "routing_reason": reason,
        }
    except Exception as exc:  # observability must never break a render
        return {
            "scene": index, "primary_domain_tag": "general",
            "secondary_domain_tags": [], "dimension": "2d",
            "a_level_math_topic": None,
            "a_level_physics_topic": None,
            "scene_kind": "explanation", "narrative_role": "standalone",
            "injected_modules": ["general"], "prompt_chars": 0,
            "prompt_tokens_estimate": 0,
            "routing_reason": f"audit failed: {type(exc).__name__}",
        }


def _generate_and_compile(
    ws, service, provider, client, index, total, job_id, scene, audio_duration,
    previous_context, storyboard_entry, global_style, ledger_summary, regen_feedback=None,
    explanation_mode="general", curriculum_profile="general",
    language="en",
    compile_scheduler: Optional[RenderScheduler] = None,
    handover=None,
):
    """Generate Manim code (storyboard-directed) and run the compile-fix REPL.

    ``handover`` is an optional ``(service, provider, client)`` for a stronger
    model (GemTerra: Terra). The first tier gets a short tool budget and no
    one-shot fallback; if it fails to submit, or a compile attempt fails once,
    the scene continues on the handover model.

    Returns ``(video_path or None, code, class_name, failure_info or None)``.
    """
    anim_model = getattr(getattr(service, "roles", None), "animation", None) or provider

    # Continuity: when the previous scene has already been built (scenes run in
    # parallel, so only sometimes), hand over its measured final frame.
    measured_prev = _measured_endings.get((job_id, index - 1))
    if measured_prev and previous_context is not None:
        previous_context = {**previous_context, "ending_objects": measured_prev}

    # Stage 1/6 — request started (exact model is always visible).
    update_job_status(
        job_id, current_step="code",
        meta={"scene": index, "scene_stage": "request_started", "model": anim_model},
        message=f"[INFO] [LLM] Scene {index}/{total}: Generating Manim code via {anim_model}...",
    )
    _write_job_log(job_id, "scene_stage", {
        "scene": index, "stage": "request_started",
        "provider": provider, "model": anim_model,
    })

    # Domain routing audit: why this scene got the guidance it did. Recorded
    # before the request so a failed/hung generation is still explainable.
    routing = _domain_routing_audit(index, storyboard_entry, scene, audio_duration,
                                    previous_context, global_style, ledger_summary,
                                    explanation_mode, curriculum_profile)
    _write_job_log(job_id, "domain_routing", routing)
    update_job_status(
        job_id, meta={"scene": index, "domain_routing": routing},
        message=(f"[INFO] [ROUTE] Scene {index}/{total}: domain={routing['primary_domain_tag']}"
                 + (f" +{'+'.join(routing['secondary_domain_tags'])}"
                    if routing["secondary_domain_tags"] else "")
                 + f", dimension={routing['dimension']}, "
                   f"prompt~{routing['prompt_tokens_estimate']} tokens"),
    )

    def _generate(svc, prov, cli, first_tier):
        return manim_generator.generate_manim_code(
            service=svc, text=scene.get("text", ""), animation=scene.get("animation", ""),
            index=index, provider=prov, client=cli, previous_context=previous_context,
            audio_duration=audio_duration, chapter=scene.get("chapter", ""),
            objective=scene.get("objective", ""), explanation=scene.get("explanation", ""),
            storyboard_entry=storyboard_entry, global_style=global_style,
            ledger_summary=ledger_summary, regen_feedback=regen_feedback,
            status=_make_llm_status(job_id, scene=index),
            explanation_mode=explanation_mode,
            curriculum_profile=curriculum_profile,
            language=language,
            tool_workdir=str(ws.scene_code(index).parent),
            tool_max_rounds=GEMTERRA_FAST_TOOL_ROUNDS if first_tier else None,
            tool_only=first_tier,
        )

    manim_res = _generate(service, provider, client, bool(handover))
    if handover and not (manim_res and manim_res.get("content") and manim_res.get("tools_checked")):
        reason = (manim_res or {}).get("error_message") or "tool loop did not submit checked code"
        service, provider, client = handover
        handover = None
        anim_model = getattr(getattr(service, "roles", None), "animation", None) or provider
        _write_job_log(job_id, "tier_handover", {"scene": index, "stage": "generation",
                                                 "reason": str(reason)[:200], "to": anim_model})
        update_job_status(
            job_id, meta={"scene": index, "handover_model": anim_model},
            message=(f"[INFO] [HANDOVER] Scene {index}/{total}: first tier did not finish "
                     f"({str(reason)[:80]}); continuing on {anim_model}"),
        )
        manim_res = _generate(service, provider, client, False)
    if manim_res and manim_res.get("tool_loop"):
        loop = manim_res["tool_loop"]
        _write_job_log(job_id, "tool_loop", {"scene": index, **{k: v for k, v in loop.items()}})
        update_job_status(
            job_id, meta={"scene": index, "tool_loop": {k: loop.get(k) for k in ("stop_reason", "rounds", "probes")}},
            message=(f"[INFO] [TOOLS] Scene {index}/{total}: {loop.get('stop_reason')} after "
                     f"{loop.get('rounds')} round(s), {loop.get('probes')} probe(s)"
                     + ("" if manim_res.get("tools_checked") else " -> one-shot fallback")),
        )
    if manim_res and manim_res.get("raw_received"):
        # Stage 2/6 — response received.
        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "response_received"},
            message=f"[INFO] [LLM] Scene {index}/{total}: Response received from {anim_model}",
        )
    if not manim_res or not manim_res.get("content"):
        err_cat = manim_res.get("error_category") if manim_res else "invalid_output"
        err_msg = manim_res.get("error_message") if manim_res else "Manim code generation produced no code"
        model_name = manim_res.get("model") if manim_res else getattr(getattr(service, "roles", None), "animation", provider)
        val_errors = manim_res.get("validation_errors") if manim_res else None

        failure_info = {
            "scene": index,
            "stage": "manim_llm_generation",
            "provider": provider,
            "model": model_name,
            "error_category": err_cat,
            "error_message": err_msg,
            "validation_errors": val_errors,
            "fallback_used": manim_res.get("used_fallback", False) if manim_res else False,
            "fallback_reason": manim_res.get("fallback_reason") if manim_res else None,
            "job_log_path": f"/media/jobs/{job_id}/logs/job.log",
            "strict_model": getattr(service, "strict", False),
        }
        _write_job_log(job_id, "scene_failed", failure_info)
        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "failed"},
            message=(f"[ERR] [LLM] Scene {index}/{total}: Failed at manim_llm_generation "
                     f"[{err_cat}] model={model_name}: {str(err_msg)[:160]}"),
        )
        return None, "", f"Scene{index}", failure_info

    current_code = manim_res.get("content", "")
    current_class = manim_res.get("class_name", f"Scene{index}")
    if manim_res.get("ending_objects"):
        _measured_endings[(job_id, index)] = manim_res["ending_objects"]
    code_path = ws.scene_code(index)
    video_path = None
    compile_error = None

    # Stage 3/6 — validated.
    update_job_status(
        job_id, meta={"scene": index, "scene_stage": "validated"},
        message=f"[OK] [MANIM] Scene {index}/{total}: Code validated (class: {current_class})",
    )

    # --- Motion gate (static, pre-render) --------------------------------- #
    # The generation prompt asks at length for objects to be transformed rather
    # than deleted and rebuilt, but measured output ignores it in ~60% of
    # scenes. This turns that preference into a deterministic check and spends
    # AT MOST ONE extra LLM call on it. Purely additive: any failure here
    # leaves the original (already valid) code untouched.
    # Tool-checked code already got motion and text-smear feedback from
    # check_layout, so the separate revision calls would be paid twice.
    tools_checked = bool(manim_res.get("tools_checked"))
    if not tools_checked:
        current_code, current_class = _apply_motion_gate(
            ws=ws, service=service, provider=provider, client=client,
            job_id=job_id, index=index, total=total,
            code=current_code, class_name=current_class,
            storyboard_entry=storyboard_entry,
            language=language,
        )

        # Runs AFTER the motion gate on purpose: that gate's whole job is to ADD
        # morphs, and the cheapest morph for the model to add is exactly the
        # Text->Text one that smears. Checking second means a smear introduced by
        # the motion revision is still caught.
        current_code, current_class = _apply_text_morph_gate(
            service=service, provider=provider, client=client,
            job_id=job_id, index=index, total=total,
            code=current_code, class_name=current_class,
            storyboard_entry=storyboard_entry,
            language=language,
        )
    current_code = normalize_manim_font_names(current_code, language)

    # Fast static preflight catches high-confidence API hallucinations before a
    # native Manim process is launched. Give the existing repair path one focused
    # chance, then let the bounded fallback policy handle anything unresolved.
    preflight = preflight_manim_source(current_code, current_class)
    if not preflight["ok"]:
        diagnostic_text = "; ".join(
            f"line {item['line']}: {item['message']} ({item['hint']})"
            for item in preflight["diagnostics"][:5]
        )
        update_job_status(
            job_id,
            meta={"scene": index, "scene_stage": "preflight_failed", "preflight": preflight},
            message=(f"[WARN] [PREFLIGHT] Scene {index}/{total}: {diagnostic_text[:240]}"),
        )
        repaired = manim_generator.fix_manim_code(
            service=service,
            original_code=current_code,
            error_message=("Static Manim preflight failed before rendering. " + diagnostic_text),
            class_name=current_class,
            provider=provider,
            client=client,
            storyboard_entry=storyboard_entry,
            status=_make_llm_status(job_id, scene=index),
            curriculum_profile=curriculum_profile,
            language=language,
        )
        if repaired and repaired.get("content"):
            current_code = normalize_manim_font_names(repaired["content"], language)
            current_class = repaired.get("class_name", current_class)
            preflight = preflight_manim_source(current_code, current_class)
        if not preflight["ok"]:
            failure_info = {
                "scene": index,
                "stage": "manim_preflight",
                "error_category": "invalid_manim_api",
                "error_message": diagnostic_text,
                "preflight": preflight,
                "provider": provider,
                "model": anim_model,
                "job_log_path": f"/media/jobs/{job_id}/logs/job.log",
            }
            update_job_status(
                job_id,
                meta={"scene": index, "scene_stage": "preflight_failed"},
                message=(f"[ERR] [PREFLIGHT] Scene {index}/{total}: repair did not produce "
                         "renderable Manim source"),
            )
            return None, current_code, current_class, failure_info

    # Hard wall-clock ceiling for this scene's whole compile+repair loop,
    # independent of attempt count. A 60-minute Windows TCP-hang incident (fixed
    # separately via an HTTP timeout on the Gemini client) showed that bounding
    # attempts alone doesn't bound wall time if any single call can stall.
    scene_deadline = time.time() + _SCENE_COMPILE_BUDGET_SECONDS
    timeout_repairs_used = 0
    previous_error_signature = ""

    for iteration in range(3):
        _raise_if_cancelled(job_id)
        if time.time() > scene_deadline:
            update_job_status(
                job_id, message=(f"[WARN] [REPL] Scene {index}/{total}: wall-clock budget "
                                 f"({_SCENE_COMPILE_BUDGET_SECONDS:.0f}s) exceeded, stopping retries"),
            )
            compile_error = compile_error or "scene compile budget exceeded"
            break
        timing_path = ws.scene_timing(index)
        try:
            timing_path.unlink()  # stale timing must not leak across attempts
        except OSError:
            pass
        # Black canvas + palette colours, enforced on every attempt (repairs
        # included). Changes colour values only, never motion or timing.
        current_code, style_report = enforce_style(current_code)
        if style_report.get("background_rewrites") or style_report.get("color_swaps") or style_report.get("dim_text_fixes"):
            _write_job_log(job_id, "style_enforced", {
                "scene": index, "attempt": iteration + 1,
                "background_rewrites": style_report.get("background_rewrites", 0),
                "color_swaps": style_report.get("color_swaps", [])[:20],
                "dim_text_fixes": style_report.get("dim_text_fixes", [])[:20],
            })
        synced = append_duration_sync(current_code, audio_duration, timing_path)
        code_path.write_text(synced, encoding="utf-8")
        # Stage 4/6 — source written.
        update_job_status(
            job_id, meta={"scene": index, "scene_stage": "source_written"},
            message=f"[INFO] [MANIM] Scene {index}/{total}: Source written -> {code_path.name}",
        )
        # Stage 5/6 — compiling.
        update_job_status(
            job_id,
            current_step="code",
            meta={"scene": index, "scene_stage": "compiling"},
            message=f"[INFO] [RENDER] Scene {index}/{total}: Compiling animation to MP4 (attempt {iteration + 1}/3)...",
        )
        # Per-scene media_dir: isolates Manim's content-hashed texts/images cache
        # so scenes can never clobber each other's cache entries.
        t_start = time.time()
        scene_is_3d = (storyboard_entry or {}).get("dimension") == "3d"
        compile_operation = lambda: compile_video(
            code_path, current_class, ws.scene_media_dir(index), is_3d=scene_is_3d,
        )
        compile_kind = "primary" if iteration == 0 else "repair"
        if compile_scheduler:
            video_path, compile_error = compile_scheduler.compile(
                index, compile_kind, compile_operation,
            )
        else:
            video_path, compile_error = compile_operation()
        t_elapsed = time.time() - t_start

        if video_path and os.path.exists(video_path):
            v_size_mb = os.path.getsize(video_path) / (1024.0 * 1024.0)
            _write_job_log(job_id, "render_attempt", {
                "scene": index, "attempt": iteration + 1, "ok": True,
                "seconds": round(t_elapsed, 2), "size_mb": round(v_size_mb, 3),
                "class_name": current_class, "is_3d": scene_is_3d,
            })
            update_job_status(
                job_id, meta={"scene": index, "scene_stage": "compiled"},
                message=f"[OK] [RENDER] Scene {index}/{total}: Compiled MP4 in {t_elapsed:.1f}s (size: {v_size_mb:.2f} MB, attempt {iteration + 1})",
            )
            print(f"[REPL] Scene {index} compiled on iteration {iteration + 1}")
            break
        # Failure: record the attempt with the error CLASS separated from the
        # message, so repair-loop effectiveness can be analysed per error type
        # rather than by grepping truncated human strings.
        err_line = str(compile_error).strip().splitlines()[-1] if compile_error else "Unknown render error"
        error_signature = _compile_error_signature(compile_error)
        repeated_failure = bool(
            error_signature and error_signature == previous_error_signature
        )
        previous_error_signature = error_signature
        _write_job_log(job_id, "render_attempt", {
            "scene": index, "attempt": iteration + 1, "ok": False,
            "seconds": round(t_elapsed, 2),
            "error_type": err_line.split(":", 1)[0].strip()[:80],
            "error_message": err_line[:500],
            "class_name": current_class, "is_3d": scene_is_3d,
            "will_repair": bool(
                compile_error and iteration < 2 and not repeated_failure
            ),
        })
        if repeated_failure:
            update_job_status(
                job_id,
                message=(
                    f"[WARN] [REPL] Scene {index}/{total}: repair reproduced the "
                    f"same failure ({err_line[:120]}); ending repair attempts"
                ),
            )
            break
        # A timeout is not an ordinary error. Measured over 13 benchmark runs:
        # of 12 scenes that timed out once, 9 timed out again and 8 timed out a
        # third time — the generic repair recovered only 3 of 12 while burning
        # 34 of the 58 wasted timeout-minutes on attempts 2 and 3. So a timeout
        # gets exactly ONE repair, and that repair is a hard simplification
        # order rather than the general "fix the error" prompt.
        is_timeout = _is_timeout_error(compile_error)
        if is_timeout:
            timeout_repairs_used += 1
        timed_out_again = is_timeout and timeout_repairs_used > _MAX_TIMEOUT_REPAIRS
        if timed_out_again:
            update_job_status(
                job_id,
                message=(f"[WARN] [REPL] Scene {index}/{total}: timed out again after "
                         f"simplification — not retrying (repair recovers ~25% of timeouts)"),
            )
            break

        if compile_error and iteration < 2:
            err_short = err_line[:120]
            update_job_status(
                job_id, message=f"[WARN] [REPL] Scene {index}/{total}: Attempt {iteration + 1} failed ({err_short})"
            )
            if handover:
                service, provider, client = handover
                handover = None
                anim_model = getattr(getattr(service, "roles", None), "animation", None) or provider
                _write_job_log(job_id, "tier_handover", {"scene": index, "stage": "compile",
                                                         "reason": err_short, "to": anim_model})
                update_job_status(
                    job_id, meta={"scene": index, "handover_model": anim_model},
                    message=(f"[INFO] [HANDOVER] Scene {index}/{total}: compile failed on the "
                             f"first tier; repairing with {anim_model}"),
                )
            repair_error = compile_error
            if is_timeout:
                repair_error = f"{compile_error}\n\n{_TIMEOUT_REPAIR_DIRECTIVE}"
                update_job_status(
                    job_id,
                    message=(f"[INFO] [REPL] Scene {index}/{total}: timeout — requesting a "
                             f"static-geometry rewrite (one attempt only)"),
                )
            fixed = manim_generator.fix_manim_code(
                service=service, original_code=current_code, error_message=repair_error,
                class_name=current_class, provider=provider, client=client,
                storyboard_entry=storyboard_entry,
                status=_make_llm_status(job_id, scene=index),
                curriculum_profile=curriculum_profile,
                language=language,
            )
            if not fixed:
                break
            current_code = normalize_manim_font_names(
                fixed.get("content", ""), language,
            )
            current_class = fixed.get("class_name", current_class)
            code_lines = len(current_code.splitlines())
            update_job_status(
                job_id, message=f"[INFO] [REPL] Scene {index}/{total}: Repair patch applied -> class: {current_class} ({code_lines} lines)"
            )
        else:
            break

    # Once generated code and its bounded repair attempts are exhausted, use a
    # deterministic lightweight animation. This keeps the narration and the
    # other successful scenes deliverable without another model call or another
    # complex render attempt.
    if (
        not (video_path and os.path.exists(video_path))
        and _should_use_fallback_card(compile_error)
    ):
        fb_code, fb_class = _generate_fallback_card_code(
            index, storyboard_entry, audio_duration or 6.0, language, scene=scene,
        )
        # A planning card is an internal placeholder, not lesson footage.
        if not fb_class.startswith("FallbackCardScene"):
            print(f"[FALLBACK] Scene {index} failed compilation after retries. Rendering a bounded teaching fallback...")
            update_job_status(
                job_id, message=f"[WARN] [FALLBACK] Scene {index}/{total}: Rendering a bounded teaching fallback..."
            )
            synced_fb = append_duration_sync(fb_code, audio_duration, ws.scene_timing(index))
            code_path.write_text(synced_fb, encoding="utf-8")
            fallback_operation = lambda: compile_video(
                code_path, fb_class, ws.scene_media_dir(index), is_3d=False,
            )
            if compile_scheduler:
                video_path, fb_err = compile_scheduler.compile(
                    index, "fallback", fallback_operation,
                )
            else:
                video_path, fb_err = fallback_operation()
            if video_path and os.path.exists(video_path):
                current_code = fb_code
                current_class = fb_class
                update_job_status(
                    job_id, meta={"scene": index, "scene_stage": "fallback_card_compiled"},
                    message=f"[OK] [FALLBACK] Scene {index}/{total}: Teaching diagram compiled safely (audio synced)",
                )
                compile_error = None

    if not (video_path and os.path.exists(video_path)):
        failure_info = {
            "scene": index,
            "stage": "compilation",
            "provider": provider,
            "model": manim_res.get("model", getattr(getattr(service, "roles", None), "animation", provider)),
            "error_category": "render_failed",
            "error_message": f"Compilation failed: {compile_error or 'Unknown error'}",
            "validation_errors": None,
            "fallback_used": manim_res.get("used_fallback", False),
            "fallback_reason": manim_res.get("fallback_reason"),
            "job_log_path": f"/media/jobs/{job_id}/logs/scene_{index}_error.json",
        }
        return None, current_code, current_class, failure_info

    return video_path, current_code, current_class, None


def _finalize_visual_qa(ws, job_id, qa_reports, scene_thumbs, vcfg, sb):
    """Finalize QA artifacts and return the advisory delivery-quality decision."""
    delivery_quality = evaluate_delivery_quality(qa_reports)
    if not vcfg.visual_qa_enabled and not vcfg.contact_sheet_enabled:
        return delivery_quality

    ordered_indices = sorted(scene_thumbs.keys())
    ordered_thumbs = [scene_thumbs[i] for i in ordered_indices]
    report_by_index = {r.get("index"): r for r in qa_reports}

    # Near-identical consecutive scenes -> flag the later scene.
    if vcfg.visual_qa_enabled and len(ordered_thumbs) >= 2:
        try:
            for a, b in visual_qa.flag_near_identical_scenes(ordered_thumbs, vcfg):
                later = report_by_index.get(ordered_indices[b])
                if later is not None:
                    later.setdefault("flags", []).append(visual_qa.FLAG_NEAR_IDENTICAL)
                    later["flags"] = sorted(set(later["flags"]))
        except Exception as exc:
            print(f"  [WARNING] Cross-scene QA failed: {exc}")

    # Contact sheet.
    contact_url = None
    if vcfg.contact_sheet_enabled and ordered_thumbs:
        try:
            labels = [f"Scene {i}" for i in ordered_indices]
            if visual_qa.build_contact_sheet(ordered_thumbs, ws.contact_sheet(), cols=3, labels=labels):
                contact_url = f"/media/jobs/{job_id}/qa/contact_sheet.png"
        except Exception as exc:
            print(f"  [WARNING] Contact sheet failed: {exc}")

    # QA report file + safe status metadata.
    flags_by_scene = {r.get("index"): r.get("flags", []) for r in qa_reports if r.get("flags")}
    residual = getattr(sb, "_residual_violations", []) if sb else []
    qa_summary = {
        "scenes": qa_reports,
        "flagged_scenes": flags_by_scene,
        "diversity_notes": residual,
        "contact_sheet": "qa/contact_sheet.png" if contact_url else None,
        "delivery_quality": delivery_quality.as_metadata(),
    }
    try:
        visual_qa.save_qa_report(qa_summary, ws.visual_qa_file())
    except Exception as exc:
        print(f"  [WARNING] Could not save QA report: {exc}")

    # One line per scene carrying the FINAL verdict (cross-scene flags included),
    # so QA outcome sits in the same timeline as the routing decision that
    # produced it — no second file needed to correlate domain against dead air.
    for rep in qa_reports:
        frames = rep.get("frames") or []
        ratios = [f.get("content_ratio") for f in frames if isinstance(f.get("content_ratio"), (int, float))]
        _write_job_log(job_id, "scene_qa", {
            "scene": rep.get("index"),
            "flags": rep.get("flags", []),
            "blank": rep.get("blank", False),
            "longest_static_run_seconds": rep.get("longest_static_run_seconds"),
            "trailing_static_run_seconds": rep.get("trailing_static_run_seconds"),
            "animation_seconds": rep.get("animation_seconds"),
            "target_seconds": rep.get("target_seconds"),
            "pad_seconds": rep.get("pad_seconds"),
            "mean_content_ratio": round(sum(ratios) / len(ratios), 4) if ratios else None,
            "frame_count": len(frames),
        })

    meta = {
        "visual_flags": flags_by_scene,
        "flagged_scene_count": len(flags_by_scene),
        "visual_qa_url": f"/media/jobs/{job_id}/qa/visual_qa.json",
        "delivery_quality": delivery_quality.as_metadata(),
    }
    if contact_url:
        meta["contact_sheet_url"] = contact_url
    msg = (f"Visual QA complete: {len(flags_by_scene)} scene(s) flagged for review"
           if flags_by_scene else "Visual QA complete: no issues flagged")
    update_job_status(job_id, meta=meta, message=msg)
    return delivery_quality


def _render_scene(
    ws, service, provider, client, index, total, scene, previous_context,
    audio_duration, bypass_scene_cache, job_id, provider_model,
    storyboard_entry, global_style, ledger_summary, vcfg,
    explanation_mode="general", curriculum_profile="general",
    language="en",
    escalation_service=None,
    compile_scheduler: Optional[RenderScheduler] = None,
    reuse_job_artifact: bool = False,
    handover=None,
):
    """Generate + compile one scene (storyboard-directed) with QA + one visual repair.

    Returns ``(scene_video_path or None, new_previous_context, qa_report)``.
    """
    visual_key = None
    if storyboard_entry:
        visual_key = json.dumps(storyboard_entry, sort_keys=True, ensure_ascii=False)

    cache_key = compute_scene_cache_key(
        text=scene.get("text", ""), animation=scene.get("animation", ""), index=index,
        previous_context=previous_context, provider=provider, model=provider_model,
        audio_duration=audio_duration, chapter=scene.get("chapter", ""),
        objective=scene.get("objective", ""), explanation=scene.get("explanation", ""),
        visual_key=visual_key,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        language=normalize_language(language),
        render_quality=vcfg.manim_quality,
    )
    cache_mp4 = SCENE_CACHE_DIR / f"{cache_key}.mp4"
    cache_py = SCENE_CACHE_DIR / f"{cache_key}.py"
    cache_json = SCENE_CACHE_DIR / f"{cache_key}.json"
    scene_cache_enabled = os.getenv("SCENE_CACHE_ENABLED", "true").lower() == "true"
    next_ctx = _next_previous_context(scene, storyboard_entry)
    dest = ws.scene_video(index)

    # A recovery may change the active model after a hard provider quota.  The
    # job-local MP4 is still the authoritative successful artifact for scenes
    # already rendered in this job, so reuse it before considering a
    # model-specific shared-cache key.
    if reuse_job_artifact and dest.exists():
        try:
            update_job_status(
                job_id,
                meta={"cache": "job_recovery", "scene": index, "total_scenes": total},
                message=(f"[OK] [CACHE] Scene {index}/{total}: Reused successful "
                         "job artifact during recovery."),
            )
            _record_cache_result(job_id, "scene", True)
            report = _scene_qa(ws, index, str(dest), vcfg, storyboard_entry)
            code_path = ws.scene_code(index)
            if code_path.exists():
                _apply_static_code_flags(
                    report, code_path.read_text(encoding="utf-8"), storyboard_entry
                )
            return str(dest), next_ctx, report
        except Exception as exc:
            print(f"  [WARNING] Failed to reuse scene {index} from job recovery: {exc}")

    # --- cache hit (QA for reporting only; no repair) ------------------- #
    if scene_cache_enabled and not bypass_scene_cache and cache_mp4.exists() and cache_py.exists():
        try:
            shutil.copyfile(cache_mp4, dest)
            update_job_status(job_id, meta={"cache": "hit", "scene": index, "total_scenes": total},
                              message=f"[OK] [CACHE] Scene {index}/{total}: Reused cached video render (key: {cache_key[:8]})")
            _record_cache_result(job_id, "scene", True)
            report = _scene_qa(ws, index, str(dest), vcfg, storyboard_entry)
            _apply_static_code_flags(
                report, cache_py.read_text(encoding="utf-8"), storyboard_entry
            )
            return str(dest), next_ctx, report
        except Exception as exc:
            print(f"  [WARNING] Failed to use cached scene {index}: {exc}")

    _record_cache_result(job_id, "scene", False)
    update_job_status(job_id, meta={"cache": "miss", "scene": index, "total_scenes": total},
                      message=f"→ Scene {index}/{total} (generating storyboard-directed code)")

    _raise_if_cancelled(job_id)
    video_path, code, cls, failure_info = _generate_and_compile(
        ws, service, provider, client, index, total, job_id, scene, audio_duration,
        previous_context, storyboard_entry, global_style, ledger_summary,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        language=language,
        compile_scheduler=compile_scheduler,
        handover=handover,
    )
    if not (video_path and os.path.exists(video_path)):
        if failure_info:
            error_log_file = ws.logs / f"scene_{index}_error.json"
            try:
                error_log_file.parent.mkdir(parents=True, exist_ok=True)
                error_log_file.write_text(json.dumps(failure_info, indent=2), encoding="utf-8")
            except Exception as exc:
                print(f"  [WARNING] Could not write scene error log: {exc}")
        return None, next_ctx, {"index": index, "flags": ["render_failed"], "blank": True, "failure_info": failure_info}

    shutil.copyfile(video_path, dest)
    report = _scene_qa(ws, index, str(dest), vcfg, storyboard_entry)
    _apply_static_code_flags(report, code, storyboard_entry)
    _apply_timing_flags(ws, index, report, audio_duration, vcfg)

    # --- bounded repair for actionable render and static-code QA findings --- #
    allow_advisory = bool(getattr(vcfg, "auto_repair_advisory_qa", False))
    # A fallback is already the bounded recovery result. Never send it through
    # another LLM generation/render cycle merely for advisory aesthetics.
    if cls.startswith("FallbackCardScene"):
        allow_advisory = False
    repair_reason = _visual_repair_reason(
        report, audio_duration, allow_advisory=allow_advisory
    )
    if repair_reason and vcfg.visual_repair_attempts > 0 and vcfg.visual_qa_enabled:
        for attempt in range(vcfg.visual_repair_attempts):
            why, feedback = repair_reason
            repair_generation_service = escalation_service or service
            update_job_status(
                job_id, meta={
                    "scene": index,
                    "visual_repair": attempt + 1,
                    "visual_repair_model": getattr(
                        getattr(repair_generation_service, "roles", None),
                        "animation",
                        provider_model,
                    ),
                },
                message=(f"Scene {index}/{total} — {why}; regenerating with more "
                         f"visual quality (repair {attempt + 1}/{vcfg.visual_repair_attempts})"),
            )
            rp_provider, rp_client = (
                (handover[1], handover[2]) if (handover and escalation_service) else (provider, client)
            )
            rp_video, rp_code, rp_cls, rp_failure = _generate_and_compile(
                ws, repair_generation_service, rp_provider, rp_client, index, total,
                job_id, scene, audio_duration,
                previous_context, storyboard_entry, global_style, ledger_summary,
                regen_feedback=feedback,
                explanation_mode=explanation_mode,
                curriculum_profile=curriculum_profile,
                language=language,
                compile_scheduler=compile_scheduler,
            )
            if rp_video and os.path.exists(rp_video):
                shutil.copyfile(rp_video, dest)
                new_report = _scene_qa(ws, index, str(dest), vcfg, storyboard_entry)
                _apply_static_code_flags(new_report, rp_code, storyboard_entry)
                _apply_timing_flags(ws, index, new_report, audio_duration, vcfg)
                video_path, code, cls, report = rp_video, rp_code, rp_cls, new_report
                repair_reason = _visual_repair_reason(
                    new_report, audio_duration, allow_advisory=allow_advisory
                )
                if not repair_reason:
                    break

    # The final report follows the final render candidate.  A bounded fallback
    # remains playable by design, but final delivery must disclose that it was
    # used instead of silently presenting it as a fully generated scene.
    report["class_name"] = cls
    report["fallback_used"] = cls.startswith("Fallback")

    # --- store to shared scene cache ------------------------------------ #
    if scene_cache_enabled and render_policy.should_cache_rendered_scene(cls):
        try:
            SCENE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dest, cache_mp4)
            cache_py.write_text(code, encoding="utf-8")
            cache_json.write_text(json.dumps({
                "cache_version": CACHE_VERSION, "index": index, "class_name": cls,
                "audio_duration": audio_duration, "provider": provider, "model": provider_model,
                "language": normalize_language(language),
                "render_quality": vcfg.manim_quality,
                "flags": report.get("flags", []),
            }, indent=2), encoding="utf-8")
        except Exception as exc:
            print(f"  [WARNING] Failed to cache scene {index}: {exc}")
    elif cls.startswith("FallbackCardScene"):
        _write_job_log(job_id, "scene_cache_skipped", {
            "scene": index,
            "reason": "emergency_fallback",
        })

    flag_note = f" [{', '.join(report.get('flags', []))}]" if report.get("flags") else ""
    # Completion counterpart to the "request_started" scene_stage event: without
    # it the job log records what every scene was ASKED to do and never whether
    # it succeeded.
    _write_job_log(job_id, "scene_stage", {
        "scene": index, "stage": "rendered", "flags": report.get("flags", []),
        "audio_duration": round(float(audio_duration), 3) if audio_duration else None,
    })
    update_job_status(job_id, meta={"scene": index, "scene_stage": "rendered"},
                      message=f"[OK] [RENDER] Scene {index}/{total}: Rendered successfully{flag_note}")
    return str(dest), next_ctx, report


def generate_rendering_workflow(job_id):
    """Background worker: TTS + Manim + concat + mux + validation."""
    try:
        job = jobs.get(job_id)
        if not job:
            return

        ws = JobWorkspace(job_id).create()
        topic = job.get("topic")
        enable_tts = job.get("enable_tts", True)
        llm_provider = job.get("llm_provider", "auto")
        tts_provider = job.get("tts_provider")
        tts_voice = job.get("tts_voice")
        tts_rate = job.get("tts_rate")
        bypass_cache = job.get("bypass_cache", False)
        bypass_scene_cache = job.get("bypass_scene_cache", False)
        explanation_mode = job.get("explanation_mode", "general")
        curriculum_profile = job.get("curriculum_profile", "general")
        language = normalize_language(job.get("language"))
        video_data = job.get("video_data", [])
        scene_retry_index = (job.get("metadata", {}) or {}).get("scene_retry_index")
        try:
            scene_retry_index = int(scene_retry_index) if scene_retry_index is not None else None
        except (TypeError, ValueError):
            scene_retry_index = None

        target_duration = int(job.get("target_duration", 60) or 60)

        # Re-validate the (possibly user-edited) script before rendering.
        # Target duration guides planning; any valid script may be rendered.
        try:
            video_data = parse_script(video_data).as_scene_dicts()
        except ScriptValidationError as exc:
            update_job_status(job_id, status="failed", error=str(exc),
                              error_category="invalid_output",
                              message=f"Script validation failed: {exc}")
            return

        try:
            # Reuse the SAME canonical selection created at job start so the
            # user's explicit model choice survives the review/continue step.
            selection = _job_selection(job_id, llm_provider)
            roles = selection.roles
            validate_animation_model(roles)
        except ProviderUnavailableError as exc:
            update_job_status(job_id, status="failed", error=str(exc),
                              error_category="unavailable_model",
                              message=f"Configuration error: {exc}")
            return

        provider = selection.provider
        status_sink = _make_llm_status(job_id)
        service = LLMService(roles, policy=get_retry_policy(), status=status_sink,
                             strict=selection.strict)
        client = build_provider_client(provider)
        vcfg = get_visual_config()
        quota_recovery_model = (job.get("metadata", {}) or {}).get("quota_recovery_model")
        if quota_recovery_model:
            roles = resolve_model_roles(quota_recovery_model)
            validate_animation_model(roles)
            service = LLMService(roles, policy=get_retry_policy(), status=status_sink,
                                 strict=False)
            update_job_status(
                job_id,
                meta={"quota_recovery_model": roles.animation},
                message=(
                    f"[INFO] [QUOTA RECOVERY] Reusing successful artifacts; "
                    f"remaining generation uses {roles.animation}."
                ),
            )

        # DeepGem deliberately crosses providers: Gemini owns the structured
        # visual storyboard, while DeepSeek owns scene code. Keep this service
        # separate so the selected scene provider and client never leak into
        # the storyboard request.
        storyboard_service = service
        storyboard_provider = provider
        storyboard_client = client
        storyboard_roles = roles
        if getattr(selection, "ui_value", "") in ("deepgem", "terragem", "solgem"):
            storyboard_roles = deepgem_storyboard_roles()
            storyboard_service = LLMService(
                storyboard_roles,
                policy=get_retry_policy(),
                status=status_sink,
                strict=selection.strict,
            )
            storyboard_provider = storyboard_roles.provider
            storyboard_client = build_provider_client(storyboard_provider)

        # --- Visual direction: storyboard + ledger + primitives ------------ #
        # Copy the optional primitives helper into the job's code dir so
        # generated scenes may `from visual_primitives import *`.
        try:
            shutil.copyfile(Path(__file__).resolve().parents[2] / "p2l_runtime" / "visual_primitives.py",
                            ws.visual_primitives_copy())
        except Exception as exc:
            print(f"  [WARNING] Could not stage visual primitives: {exc}")

        # TTS depends only on the narration text, and the storyboard depends only
        # on the scene list — neither needs the other. Start TTS now so it runs
        # while the storyboard model is thinking; the result is collected below.
        # Identical inputs and outputs, just overlapped instead of back-to-back.
        _tts_pool = None
        _tts_future = None
        _tts_cache_hit_scenes = set()
        if enable_tts:
            update_job_status(job_id, progress=30, current_step="tts",
                              meta={"tts_status": "generating"},
                              message="Generating audio with TTS...")
            _tts_client = openai.OpenAI(api_key=openai_api_key()) if openai_api_key() else None
            _tts_pool = ThreadPoolExecutor(max_workers=1)

            def _tts_progress(progress, message):
                if "[CACHE]" in message and "Reused cached audio" in message:
                    match = re.search(r"Scene\s+(\d+)/", message)
                    if match:
                        _tts_cache_hit_scenes.add(int(match.group(1)))
                    _record_cache_result(job_id, "tts", True)
                elif "[TTS]" in message and "Audio synthesized" in message:
                    _record_cache_result(job_id, "tts", False)
                update_job_status(
                    job_id,
                    progress=progress,
                    message=message,
                    activity_only=True,
                )

            _tts_future = _tts_pool.submit(
                generate_complete_audio,
                client=_tts_client, video_data=video_data,
                output_dir=ws.audio, output_path=ws.final_audio(),
                list_file=ws.audio / "audio_concat.txt",
                tts_provider=tts_provider,
                tts_model=os.getenv("TTS_MODEL", "tts-1"),
                voice=os.getenv("VOICE", "alloy"),
                tts_voice=tts_voice, tts_rate=tts_rate, bypass_cache=bypass_cache,
                language=language,
                status_callback=_tts_progress,
            )

        sb = None
        global_style = vcfg.global_style
        if job.get("retry_count"):
            sb = _load_recovery_storyboard(ws, expected_scene_count=len(video_data))
            if sb is not None:
                update_job_status(
                    job_id,
                    meta={
                        "storyboard": "reused",
                        "storyboard_url": f"/media/jobs/{job_id}/logs/storyboard.json",
                    },
                    message=(
                        f"[OK] [CACHE] Reused saved visual storyboard for "
                        f"{len(sb.scenes)} scenes during recovery."
                    ),
                )

        if sb is None and vcfg.storyboard_enabled:
            update_job_status(job_id, progress=27, current_step="storyboard",
                              meta={"stage": "storyboard", "storyboard_model": storyboard_roles.for_role("storyboard"),
                                    "storyboard_provider": storyboard_provider},
                              message="Directing scenes (visual storyboard)...")
            try:
                sb = storyboard_mod.generate_storyboard(
                    service=storyboard_service, topic=topic, scenes=video_data, provider=storyboard_provider,
                    target_duration=target_duration, global_style=global_style,
                    client=storyboard_client, status=status_sink,
                    explanation_mode=explanation_mode,
                    curriculum_profile=curriculum_profile,
                    language=language,
                )
                storyboard_mod.save_storyboard(sb, ws.storyboard_file())
                residual = getattr(sb, "_residual_violations", [])
                update_job_status(
                    job_id, meta={
                        "storyboard": "ready",
                        "storyboard_url": f"/media/jobs/{job_id}/logs/storyboard.json",
                        "distinct_visual_approaches": len({
                            (s.visual_metaphor or "").strip().lower() for s in sb.scenes}),
                        "diversity_notes": residual,
                        "continuity_mode": getattr(sb, "_continuity_mode", "varied"),
                        "semantic_colors": getattr(sb, "_semantic_colors", []),
                    },
                    message=f"Storyboard ready: {len(sb.scenes)} scenes, "
                            f"{len({(s.visual_metaphor or '').strip().lower() for s in sb.scenes})} distinct approaches, "
                            f"continuity={getattr(sb, '_continuity_mode', 'varied')}",
                )
            except (LLMError, ScriptValidationError) as exc:
                # Visual direction must NEVER be silently dropped — that is a
                # quality regression. Fail loudly with precise diagnostics.
                category = getattr(exc, "category", "invalid_output")
                sb_model = storyboard_roles.for_role("storyboard")
                detail = {
                    "job_id": job_id, "stage": "storyboard",
                    "provider": storyboard_provider, "model": sb_model,
                    "strict_model": selection.strict,
                    "error_category": category, "error": str(exc)[:600],
                    "log_file": str(ws.log_file()),
                }
                _write_job_log(job_id, "storyboard_failed", detail)
                sb_model_name = sb_model if sb_model.startswith(f"{storyboard_provider}/") else f"{storyboard_provider}/{sb_model}"
                msg = (
                    f"Visual storyboard failed [{category}] using {sb_model_name}"
                    + (" (strict mode: no fallback was used)" if selection.strict else "")
                    + f". Reason: {str(exc)[:220]}. "
                    "Set STORYBOARD_ENABLED=false to render without visual direction. "
                    f"Logs: {ws.log_file()}"
                )
                update_job_status(job_id, status="failed", error=msg,
                                  error_category=category,
                                  meta={"storyboard": "failed", "failure": detail},
                                  message=msg)
                # Don't orphan the in-flight TTS worker started above.
                if _tts_pool is not None:
                    _tts_pool.shutdown(wait=True)
                return

        if sb is not None and getattr(sb, "global_style", None):
            gs = sb.global_style
            global_style = (
                f"{global_style}\nPalette: {', '.join(gs.palette) or 'restrained accents'}. "
                f"Typography: {gs.typography}. Pacing: {gs.pacing}. Spacing: {gs.spacing}."
            )

        ledger = VisualLedger()

        # --- TTS (collect the run started before the storyboard) ------------- #
        audio_path = None
        audio_durations = {}
        subtitle_path = None
        if enable_tts:
            try:
                audio_path, audio_durations = _tts_future.result()
            except Exception as exc:
                print(f"  [WARNING] TTS failed: {exc}")
                audio_path, audio_durations = None, {}
            finally:
                _tts_pool.shutdown(wait=True)
            has_audio = bool(audio_path and os.path.exists(audio_path))
            update_job_status(job_id, progress=40, current_step="tts",
                              meta={"tts_status": "ok" if has_audio else "failed"},
                              message="Audio generated" if has_audio else "TTS skipped (failed)")
            if has_audio and audio_durations:
                actual_narration_seconds = sum(audio_durations.values())
                duration_meta = {
                    "actual_narration_seconds": round(actual_narration_seconds, 1),
                    "target_duration": target_duration,
                    "duration_match": True,
                }
                try:
                    animations.validate_duration_seconds(
                        actual_narration_seconds,
                        target_duration,
                        source="Synthesized narration",
                        language=language,
                    )
                except ScriptValidationError:
                    # The chosen duration guides the script prompt, but valid
                    # narration must never be discarded merely for being shorter
                    # or longer. Scene timing follows the measured audio.
                    duration_meta["duration_match"] = False
                    update_job_status(
                        job_id,
                        meta=duration_meta,
                        message=(
                            f"[WARN] [TTS] Narration is {actual_narration_seconds:.1f}s "
                            f"for a {target_duration}s target; rendering to the measured audio duration."
                        ),
                    )
                else:
                    update_job_status(job_id, meta=duration_meta)
                # Real character count for cost reporting: only the scenes TTS
                # actually synthesized (audio_durations' keys), not the full
                # scene list — a scene that failed TTS was never billed.
                synthesized_chars = sum(
                    len(scene.get("text", "")) for i, scene in enumerate(video_data, 1)
                    if i in audio_durations and i not in _tts_cache_hit_scenes
                )
                _write_job_log(job_id, "tts_usage", {
                    "provider": tts_provider or "edge-tts",
                    "language": language,
                    "characters": synthesized_chars,
                    "scenes": len(audio_durations) - len(_tts_cache_hit_scenes),
                    "cache_hits": len(_tts_cache_hit_scenes),
                })
                update_job_status(
                    job_id,
                    meta={"tts_cache_hit_scenes": sorted(_tts_cache_hit_scenes)},
                )
        else:
            update_job_status(job_id, progress=40, current_step="code",
                              meta={"tts_status": "disabled"}, message="Skipping TTS (disabled)")

        # Captions are generated from the validated script, not from a language
        # detector.  Keep the artifact language-specific even when narration is
        # disabled so the review/download workflow remains deterministic.
        try:
            subtitle_path = write_srt(
                video_data,
                audio_durations,
                ws.final / f"subtitles_{language}.srt",
                language=language,
            )
            update_job_status(
                job_id,
                meta={"subtitle_language": language,
                      "subtitle_url": f"/media/jobs/{job_id}/final/{subtitle_path.name}"},
                message=f"[OK] [CAPTIONS] {language} subtitles prepared",
            )
        except Exception as exc:
            print(f"  [WARNING] Subtitle generation failed: {exc}")

        # --- Manim per scene (storyboard-directed) -------------------------- #
        update_job_status(job_id, progress=45, current_step="code",
                          message="Generating storyboard-directed Manim code...")
        total = len(video_data)
        generated_videos = []
        previous_context = None
        qa_reports = []
        scene_thumbs = {}
        scene_failures = []

        # --- Pass 1: resolve everything ORDER-DEPENDENT, up front ----------- #
        # None of this needs an LLM or a render, and all of it is a pure
        # function of the scene list plus the storyboard — both fully known
        # before any scene is built. Hoisting it here is what makes the
        # expensive pass safe to parallelise.
        #
        # previous_context in particular only ever depended on (scene,
        # storyboard_entry) via _next_previous_context, so precomputing the
        # chain reproduces the old sequential threading exactly.
        scene_plans = []
        for index, scene in enumerate(video_data, 1):
            # entry_for() returns None when the storyboard has fewer entries
            # than the (possibly user-edited) scene list — never dereference it
            # blindly, that previously crashed the whole rendering workflow.
            sb_entry = None
            if sb:
                _entry = sb.entry_for(index)
                if _entry is not None:
                    sb_entry = _entry.model_dump()
                    # continuity_mode / semantic_colors are VIDEO-LEVEL decisions
                    # canonicalized once across all scenes (see
                    # storyboard.canonical_continuity_mode) — overwrite this
                    # scene's own values so every scene agrees even if the model
                    # was slightly inconsistent scene-to-scene.
                    sb_entry["continuity_mode"] = getattr(sb, "_continuity_mode", "varied")
                    sb_entry["semantic_colors"] = getattr(sb, "_semantic_colors", [])
                else:
                    _write_job_log(job_id, "storyboard_entry_missing",
                                   {"scene": index, "storyboard_scenes": len(sb.scenes)})

            # Ledger repeat flags must be judged against PRIOR scenes only, so
            # they are resolved here in order rather than inside a worker.
            repeat_flags = []
            if sb_entry:
                if ledger.metaphor_used(sb_entry.get("visual_metaphor", "")):
                    repeat_flags.append(visual_qa.FLAG_REPEAT_METAPHOR)
                if ledger.composition_overused(sb_entry.get("composition", "")):
                    repeat_flags.append(visual_qa.FLAG_REPEAT_LAYOUT)

            scene_plans.append({
                "index": index,
                "scene": scene,
                "sb_entry": sb_entry,
                "previous_context": previous_context,
                "ledger_summary": ledger.compact_summary(),
                "repeat_flags": repeat_flags,
            })

            if sb_entry:
                ledger.record_from_storyboard(sb_entry)
            else:
                ledger.record(LedgerEntry(index=index, metaphor=scene.get("animation", "")[:80]))
            previous_context = _next_previous_context(scene, sb_entry)

        ledger.save(ws.visual_ledger_file())

        # Hybrid Mode makes one deterministic routing decision per storyboard
        # scene. Services are built once per tier before the worker pool starts,
        # so scene workers do not race to create clients or silently drift onto
        # different policies. Explicit single-model selections never enter this
        # branch and retain their existing strict semantics.
        hybrid_services = {}
        tier_clients = {}
        if selection.is_hybrid:
            routes = route_hybrid_scenes([plan["sb_entry"] for plan in scene_plans], selection=selection)
            for plan, route in zip(scene_plans, routes):
                plan["hybrid_route"] = route
                if route.tier not in hybrid_services:
                    hybrid_services[route.tier] = LLMService(
                        hybrid_scene_roles(route, selection=selection),
                        policy=get_retry_policy(),
                        status=status_sink,
                        strict=False,
                    )
                    tier_provider = hybrid_services[route.tier].roles.provider
                    tier_clients[route.tier] = (
                        tier_provider,
                        client if tier_provider == provider else build_provider_client(tier_provider),
                    )
                route_audit = {
                    "scene": plan["index"],
                    "tier": route.tier,
                    "model": route.model,
                    "reason": route.reason,
                    "complexity_score": route.score,
                    "reasoning_effort": route.reasoning_effort,
                }
                _write_job_log(job_id, "hybrid_scene_routing", route_audit)

            visual_count = sum(
                1 for plan in scene_plans
                if plan["hybrid_route"].tier == "visual"
            )
            routing_summary = (
                f"[INFO] [HYBRID] DeepGem routed {visual_count}/{total} scenes to "
                "high reasoning for animation across scenes."
                if getattr(selection, "ui_value", "") == "deepgem"
                else f"[INFO] [HYBRID] GemTerra routed {visual_count}/{total} scenes to Terra; "
                     f"{total - visual_count} text-light scenes start on Gemini."
                if getattr(selection, "ui_value", "") == GEMTERRA_UI_VALUE
                else f"[INFO] [HYBRID] Routed {visual_count}/{total} scenes to "
                     "Gemini 3.6 visual intelligence; remaining scenes use Flash-Lite."
            )
            update_job_status(
                job_id,
                meta={
                    "routing_mode": "hybrid",
                    "hybrid_visual_scenes": visual_count,
                    "hybrid_fast_scenes": total - visual_count,
                },
                message=routing_summary,
            )

        _raise_if_cancelled(job_id)
        # --- Pass 2: build the scenes (optionally concurrently) ------------- #
        completed = {"n": 0}
        workers = min(getattr(vcfg, "render_workers", 1) or 1, max(1, total))

        def _scheduler_event(event: dict) -> None:
            """Persist scheduler decisions without making them workflow-critical."""
            _write_job_log(job_id, "render_scheduler", event)
            if event["event"] == "scheduler_degraded":
                update_job_status(
                    job_id,
                    meta={"render_scheduler": event},
                    message=(
                        f"[WARN] [SCHEDULER] Scene {event['scene']} timed out; "
                        "remaining Manim compiles will run one at a time for stability."
                    ),
                )

        # Code generation remains parallel, while CPU-heavy compilation is
        # admitted here. A timeout switches only this job to conservative
        # serial compilation; the next job starts healthy again.
        render_scheduler = RenderScheduler(
            max_normal_compiles=workers,
            event_sink=_scheduler_event,
        )

        def _run_plan(plan: dict) -> tuple:
            """Build one scene. Pure w.r.t. shared state except status logging."""
            _raise_if_cancelled(job_id)
            idx = plan["index"]
            route = plan.get("hybrid_route")
            scene_service = hybrid_services[route.tier] if route else service
            scene_provider, scene_client = (
                tier_clients.get(route.tier, (provider, client)) if route else (provider, client)
            )
            scene_handover = None
            if route and route.tier == "fast" and getattr(selection, "ui_value", "") == GEMTERRA_UI_VALUE \
                    and "visual" in hybrid_services:
                scene_handover = (hybrid_services["visual"], *tier_clients["visual"])
            scene_model = scene_service.roles.animation
            route_meta = {}
            route_message = f"Processing scene {idx}/{total}..."
            if route:
                route_meta = {
                    "hybrid_tier": route.tier,
                    "hybrid_model": route.model,
                    "hybrid_reason": route.reason,
                    "hybrid_reasoning_effort": route.reasoning_effort,
                }
                route_message = (
                    f"[INFO] [HYBRID] Scene {idx}/{total}: {route.tier} route -> "
                    f"{route.model} ({route.reason})"
                )
            update_job_status(job_id, current_step="code",
                              meta={"scene": idx, "total_scenes": total, **route_meta},
                              message=route_message)
            scene_video, _ctx, report = _render_scene(
                ws, scene_service, scene_provider, scene_client, idx, total, plan["scene"],
                plan["previous_context"], audio_durations.get(idx),
                bypass_scene_cache if idx != scene_retry_index else True,
                job_id, scene_model,
                plan["sb_entry"], global_style, plan["ledger_summary"], vcfg,
                explanation_mode=explanation_mode,
                curriculum_profile=curriculum_profile,
                language=language,
                escalation_service=(
                    hybrid_services.get("visual")
                    if route and route.tier == "fast"
                    else None
                ),
                handover=scene_handover,
                compile_scheduler=render_scheduler,
                reuse_job_artifact=bool(job.get("retry_count")) or (
                    scene_retry_index is not None and idx != scene_retry_index
                ),
            )
            if plan["repeat_flags"]:
                report.setdefault("flags", []).extend(plan["repeat_flags"])
            report["flags"] = sorted(set(report.get("flags", [])))
            # Progress reflects scenes FINISHED, which under concurrency no
            # longer tracks scene index.
            completed["n"] += 1
            update_job_status(job_id, progress=45 + (completed["n"] / max(1, total)) * 30)
            return idx, scene_video, report

        results = {}
        if workers > 1:
            update_job_status(
                job_id, message=(f"[INFO] [SYSTEM] Building {total} scenes with "
                                 f"{workers} parallel workers..."),
            )
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(_run_plan, p): p["index"] for p in scene_plans}
                for fut in as_completed(futures):
                    idx = futures[fut]
                    try:
                        i, scene_video, report = fut.result()
                    except Exception as exc:  # a worker must never kill the job
                        print(f"  [ERROR] Scene {idx} worker crashed: {exc}")
                        scene_failures.append({
                            "scene": idx, "stage": "render_worker",
                            "error_category": "render_failed",
                            "error_message": f"Worker crashed: {exc}",
                        })
                        continue
                    results[i] = (scene_video, report)
        else:
            for plan in scene_plans:
                if plan["index"] > 1 and service.roles.provider in ("deepseek", "openai") and (os.getenv("OPENAI_BASE_URL") or os.getenv("DEEPSEEK_BASE_URL")):
                    time.sleep(2.5)
                i, scene_video, report = _run_plan(plan)
                results[i] = (scene_video, report)

        scheduler_snapshot = render_scheduler.snapshot()
        update_job_status(
            job_id,
            meta={"render_scheduler": scheduler_snapshot},
        )

        # Reassemble in SCENE ORDER — concatenation order is the video's order,
        # and completion order under concurrency is arbitrary.
        for index in sorted(results):
            scene_video, report = results[index]
            if report.get("failure_info"):
                scene_failures.append(report["failure_info"])
            qa_reports.append(report)
            if ws.scene_thumb(index).exists():
                scene_thumbs[index] = ws.scene_thumb(index)
            if scene_video:
                generated_videos.append(scene_video)

        if scene_failures:
            failure_msgs = [
                f"Scene {f['scene']} ({f['stage']}): "
                f"[{f['error_category']}] {f['error_message']}"
                for f in scene_failures
            ]
            summary = (
                f"Rendering paused: {len(scene_failures)}/{total} scene(s) failed. "
                + "; ".join(failure_msgs)
            )
            update_job_status(
                job_id,
                status="failed",
                error=summary,
                error_category=scene_failures[0]["error_category"],
                meta={
                    "scene_failures": scene_failures,
                    "recovery_available": True,
                    "successful_scene_count": len(generated_videos),
                },
                message=summary,
            )
            return

        if not generated_videos:
            summary = "Rendering failed: no scenes were produced."

            update_job_status(job_id, status="failed", error=summary,
                              error_category="render_failed",
                              meta={"scene_failures": scene_failures},
                              message=summary)
            return

        _raise_if_cancelled(job_id)
        # --- Visual QA aggregation + contact sheet -------------------------- #
        delivery_quality = _finalize_visual_qa(
            ws, job_id, qa_reports, scene_thumbs, vcfg, sb
        )

        # --- Concatenate ---------------------------------------------------- #
        update_job_status(job_id, progress=80, current_step="video",
                          message=f"[INFO] [SYSTEM] Concatenating {len(generated_videos)} scene videos via FFmpeg demuxer...")
        silent = ws.silent_video()
        if not concatenate_videos(generated_videos, silent, ws.concat_list()):
            update_job_status(job_id, status="failed", error="Video concatenation failed",
                              error_category="render_failed",
                              message="[ERR] [SYSTEM] Failed to concatenate scenes. Intermediate assets preserved.")
            return

        # --- Mux ------------------------------------------------------------ #
        final = ws.final_video()
        narration_complete = len(audio_durations) == len(video_data)
        expect_audio = bool(enable_tts and narration_complete and audio_path and os.path.exists(audio_path))
        if enable_tts and not narration_complete:
            update_job_status(
                job_id,
                meta={"tts_status": "partial" if audio_durations else "failed"},
                message="[WARN] [TTS] Narration could not be completed. Delivering the animation without audio.",
            )
        if expect_audio:
            update_job_status(job_id, progress=90, current_step="video",
                              message="[INFO] [SYSTEM] Muxing audio track with video stream...")
            if not merge_video_and_audio(silent, audio_path, final):
                shutil.copyfile(silent, final)
                expect_audio = False
        else:
            shutil.copyfile(silent, final)

        # --- Validate output ------------------------------------------------ #
        update_job_status(job_id, progress=96, current_step="video",
                          message="[INFO] [SYSTEM] Validating final output stream...")
        expected_duration = sum(audio_durations.values()) if expect_audio else None
        ok, reason, info = validate_output(
            final, expect_audio=expect_audio, expected_duration=expected_duration,
        )
        if not ok:
            update_job_status(
                job_id, status="failed", error=f"Output validation failed: {reason}",
                error_category="invalid_output",
                meta={"validation": "failed", "validation_reason": reason},
                message=f"[ERR] [SYSTEM] Final video failed validation: {reason}. Assets preserved for inspection.",
            )
            return

        video_url = f"/media/jobs/{job_id}/final/{final.name}"
        f_size_mb = os.path.getsize(final) / (1024.0 * 1024.0) if final.exists() else 0.0
        dur_str = f"{info.duration:.1f}s" if info else "N/A"
        cost_report = _aggregate_cost_report(job_id, scene_count=len(generated_videos))
        _write_job_summary(
            job_id, topic=topic, scene_count=len(generated_videos),
            output_duration=round(info.duration, 2) if info else None,
            output_size_mb=round(f_size_mb, 2), has_audio=bool(info and info.has_audio),
            cost_report=cost_report,
        )
        update_job_status(
            job_id, status="completed", progress=100, current_step="video",
            meta={"validation": "passed",
                  "output_duration": round(info.duration, 2) if info else None,
                  "output_size_mb": round(f_size_mb, 2),
                  "has_audio": bool(info and info.has_audio),
                  "scene_count": len(generated_videos),
                  "total_cost_usd": cost_report["total_cost_usd"],
                  "total_input_tokens": cost_report["total_input_tokens"],
                  "total_output_tokens": cost_report["total_output_tokens"],
                  "total_tts_characters": cost_report["total_tts_characters"],
                  "language": language,
                  "subtitle_url": (
                      f"/media/jobs/{job_id}/final/{subtitle_path.name}"
                      if subtitle_path else None
                  ),
                  "llm_call_count": cost_report["llm_call_count"],
                  "render_scheduler": scheduler_snapshot,
                  "cost_breakdown": cost_report["cost_breakdown"],
                  "cost_data_source": cost_report["data_source"],
                  "delivery_quality": delivery_quality.as_metadata()},
            message=(
                f"[WARN] [SYSTEM] Workflow complete; visual review recommended for "
                f"scene(s) {', '.join(map(str, sorted(delivery_quality.reasons_by_scene)))}. "
                f"Output: {final.name} (duration: {dur_str}, size: {f_size_mb:.2f} MB)"
                if delivery_quality.review_recommended else
                f"[OK] [SYSTEM] Workflow complete! Output: {final.name} "
                f"(duration: {dur_str}, size: {f_size_mb:.2f} MB)"
            ),
            video_url=video_url,
        )
        if scene_retry_index is not None:
            metadata = jobs[job_id].setdefault("metadata", {})
            metadata.pop("scene_retry_index", None)
            metadata["scene_retry_in_progress"] = False
            metadata["scene_retry_last_completed"] = scene_retry_index
            _persist_job_manifest(job_id)

    except (LLMError, FFmpegError) as exc:
        category = getattr(exc, "category", "render_failed")
        update_job_status(job_id, status="failed", error=str(exc),
                          error_category=category, message=f"Error: {exc}")
    except Exception as exc:
        update_job_status(job_id, status="failed", error=str(exc),
                          error_category="other", message=f"Error: {exc}")

# --------------------------------------------------------------------------- #
# Public entry points (unchanged signatures for main.py compatibility)
# --------------------------------------------------------------------------- #


def start_video_generation(
    topic, enable_tts=True, llm_provider="auto", tts_provider=None, tts_voice=None,
    tts_rate=None, bypass_cache=False, bypass_scene_cache=False, target_duration=60,
    explanation_mode="general", curriculum_profile="general",
    language="en",
):
    """Start script generation in a background thread; returns the job id."""
    topic = normalize_topic_text(topic)
    explanation_mode = normalize_explanation_mode(explanation_mode)
    curriculum_profile = normalize_curriculum_profile(curriculum_profile)
    language = normalize_language(language)
    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "job_id": job_id,
        "topic": topic,
        "status": "queued",
        "progress": 0,
        "current_step": "script",
        "message": "Job queued",
        "enable_tts": enable_tts,
        "llm_provider": llm_provider,
        "tts_provider": tts_provider,
        "tts_voice": tts_voice,
        "tts_rate": tts_rate,
        "bypass_cache": bypass_cache,
        "bypass_scene_cache": bypass_scene_cache,
        "explanation_mode": explanation_mode,
        "curriculum_profile": curriculum_profile,
        "language": language,
        "target_duration": validate_target_duration(target_duration),
        "metadata": {
            "explanation_mode": explanation_mode,
            "curriculum_profile": curriculum_profile,
            "language": language,
        },
        "_stage_started_at": time.time(),
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }
    _persist_job_manifest(job_id)
    threading.Thread(
        target=_run_job_worker,
        name="p2l-generation",
        args=(generate_script_workflow, job_id, job_id, topic, enable_tts, llm_provider, tts_provider, tts_voice,
              tts_rate, bypass_cache, bypass_scene_cache, jobs[job_id]["target_duration"],
              explanation_mode, curriculum_profile, language),
        daemon=True,
    ).start()
    return job_id


def _start_render_thread(job_id: str) -> None:
    (jobs.get(job_id) or {}).pop("_cancel", None)  # a retry starts uncancelled
    threading.Thread(
        target=_run_job_worker, args=(generate_rendering_workflow, job_id, job_id),
        name="p2l-generation", daemon=True,
    ).start()


_active_jobs: set = set()
_active_jobs_lock = threading.Lock()


def _run_job_worker(target, job_id: str, *args) -> None:
    """Run a pipeline worker, track it, and end a cancelled job cleanly."""
    with _active_jobs_lock:
        _active_jobs.add(job_id)
    try:
        target(*args)
    except JobCancelled:
        _mark_cancelled(job_id)
    finally:
        with _active_jobs_lock:
            _active_jobs.discard(job_id)


def _mark_cancelled(job_id: str) -> None:
    update_job_status(
        job_id, status="cancelled",
        message="[WARN] [SYSTEM] Job cancelled. Finished scenes and narration are kept; "
                "use Retry to continue from where it stopped.",
        meta={"cancelled": True, "recovery_available": bool((jobs.get(job_id) or {}).get("video_data"))},
    )
    _persist_job_manifest(job_id)


def cancel_job(job_id: str) -> str:
    """Cancel a job. Returns ``cancelled``, ``cancelling``, ``not_found`` or ``not_cancellable``.

    A running worker stops at its next checkpoint (before the next model call,
    scene or compile attempt), so a scene that is mid-render finishes first.
    A job with no live worker (waiting for review, or orphaned) is cancelled at once.
    """
    job = jobs.get(job_id) or _restore_job_from_manifest(job_id)
    if not job:
        return "not_found"
    if job.get("status") not in {"queued", "running", "awaiting_review"}:
        return "not_cancellable"
    job["_cancel"] = True
    with _active_jobs_lock:
        alive = job_id in _active_jobs
    if not alive:
        _mark_cancelled(job_id)
        return "cancelled"
    update_job_status(job_id, message="[WARN] [SYSTEM] Cancelling… stopping after the current step.")
    _persist_job_manifest(job_id)
    return "cancelling"


def generation_is_active() -> bool:
    return any(worker.name == "p2l-generation" for worker in threading.enumerate())


def continue_video_generation(job_id, video_data):
    """Resume rendering with (possibly edited) validated scene data."""
    job = jobs.get(job_id) or _restore_job_from_manifest(job_id)
    if not job:
        return False
    if job["status"] != "awaiting_review":
        return False

    job["video_data"] = video_data
    job["status"] = "queued"
    job["progress"] = 25
    job["current_step"] = "tts"
    job["message"] = "Rendering pipeline started with custom script"
    job["updated_at"] = datetime.now().isoformat()

    _persist_job_manifest(job_id)
    _start_render_thread(job_id)
    return True


def retry_failed_generation(job_id: str) -> bool:
    """Retry a failed render while forcing reuse of every successful cache entry."""
    job = jobs.get(job_id) or _restore_job_from_manifest(job_id)
    if not job or job.get("status") not in {"failed", "cancelled"} or not job.get("video_data"):
        return False

    previous_error_category = job.get("error_category")
    job["status"] = "queued"
    job["progress"] = 25
    job["current_step"] = "tts"
    job["error"] = None
    job["error_category"] = None
    job["bypass_cache"] = False
    job["bypass_scene_cache"] = False
    job["retry_count"] = int(job.get("retry_count", 0)) + 1
    job["_stage_started_at"] = time.time()
    job["updated_at"] = datetime.now().isoformat()
    metadata = job.setdefault("metadata", {})
    previous_failure = {
        key: metadata.get(key)
        for key in ("failure", "scene_failures", "render_scheduler")
        if metadata.get(key)
    }
    if previous_failure:
        metadata.setdefault("recovery_history", []).append(previous_failure)
    metadata.pop("failure", None)
    metadata.pop("scene_failures", None)
    metadata["recovery"] = "running"
    selected_provider = str(job.get("llm_provider") or "").strip().lower()
    if (
        previous_error_category == "rate_limit"
        and (selected_provider.startswith("gemini") or selected_provider == "hybrid")
    ):
        # A daily Gemini cap cannot clear during a retry. Keep the original
        # selection for the completed artifacts, but use the existing fast tier
        # only for the remaining recovery work so the job can finish today.
        metadata["quota_recovery_model"] = "gemini-3.5-flash-lite"
    else:
        metadata.pop("quota_recovery_model", None)
    update_job_status(
        job_id,
        message=(
            f"[INFO] [SYSTEM] Recovery attempt {job['retry_count']} started; "
            "successful TTS and scene artifacts will be reused."
            + (
                " Gemini daily quota was exhausted, so remaining scene generation "
                "will use Flash-Lite."
                if metadata.get("quota_recovery_model") else ""
            )
        ),
    )
    _start_render_thread(job_id)
    return True


def retry_scene_generation(
    job_id: str,
    scene_index: int,
    visual_direction: Optional[str] = None,
) -> bool:
    """Re-render one failed/flagged scene while reusing sibling artifacts."""
    with _scene_retry_lock:
        job = jobs.get(job_id) or _restore_job_from_manifest(job_id)
        if not job or not isinstance(scene_index, int) or scene_index < 1:
            return False
        scenes = job.get("video_data") or []
        if scene_index > len(scenes):
            return False
        metadata = job.setdefault("metadata", {})
        if metadata.get("scene_retry_in_progress"):
            return False
        failures = metadata.get("scene_failures") or {}
        flags = metadata.get("visual_flags") or {}
        failed_indices = {
            int(item.get("scene"))
            for item in failures
            if isinstance(failures, list)
            and isinstance(item, dict)
            and str(item.get("scene", "")).isdigit()
        }
        eligible = (
            job.get("status") == "failed"
            or scene_index in failed_indices
            or (isinstance(failures, dict) and (
                scene_index in failures or str(scene_index) in failures
            ))
            or (isinstance(flags, dict) and (
                scene_index in flags or str(scene_index) in flags
            ))
        )
        if not eligible:
            return False

        scene = dict(scenes[scene_index - 1])
        if visual_direction and str(visual_direction).strip():
            scene["animation"] = str(visual_direction).strip()
            scenes[scene_index - 1] = scene
            job["video_data"] = scenes
        metadata["scene_retry_index"] = scene_index
        metadata["scene_retry_in_progress"] = True
        attempts = metadata.setdefault("scene_retry_attempts", {})
        attempts[str(scene_index)] = int(attempts.get(str(scene_index), 0)) + 1
        job["status"] = "queued"
        job["progress"] = max(45, float(job.get("progress") or 45))
        job["current_step"] = "code"
        job["error"] = None
        job["error_category"] = None
        job["retry_count"] = int(job.get("retry_count") or 0) + 1
        update_job_status(
            job_id,
            status="queued",
            current_step="code",
            progress=job["progress"],
            meta={
                "scene_retry_index": scene_index,
                "scene_retry_in_progress": True,
            },
            message=(f"[INFO] [SYSTEM] Scene {scene_index} recovery started; "
                     "successful sibling scenes will be reused."),
        )
        _start_render_thread(job_id)
        return True


def get_job_status(job_id):
    """Return the current job state dict (or None)."""
    return jobs.get(job_id) or _restore_job_from_manifest(job_id)
