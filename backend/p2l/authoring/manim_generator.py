"""Manim code generation + REPL-style repair.

Generates Manim ``Scene`` code for each fragment via the centralized
:class:`~llm_service.LLMService` using the *animation* role (a high-quality
model such as Gemini 3.6 Flash) and repairs compilation failures using the
*repair* role. All responses are validated with the :class:`~schemas.ManimCode`
model before being written to disk.

Navigation:
- scene/context prompt composition lives above ``_build_generation_prompt``;
- pure teaching and timing rules live in :mod:`manim_prompt_policy`;
- ``generate_manim_code`` is the generation interface;
- ``revise_manim_code_for_motion`` and ``fix_manim_code`` are repair paths.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from dotenv import load_dotenv

from p2l.core.console_io import safe_print
from p2l.core.domain_guidance import (
    build_a_level_math_section,
    build_a_level_physics_section,
    build_domain_repair_section,
    build_domain_section,
    build_topic_visual_guidance,
    normalize_tags,
)
from p2l.llm.llm_service import LLMError, LLMService, StatusCallback
from p2l.core.learning_profiles import build_manim_guidance, normalize_curriculum_profile
from p2l.core.language_config import build_language_prompt_guidance, language_profile, normalize_language
from p2l.authoring.camera_presets import resolve_camera_policy, parse_camera_preset_from_plan, CAMERA_PRESETS
from p2l.authoring.manim_prompt_policy import (
    build_core_reasoning_contract as _core_reasoning_contract,
    build_motion_contract as _motion_contract,
)
from p2l.authoring.repair_quality import assess_repair
from p2l.authoring.style_enforcer import palette_prompt_lines
from p2l.authoring.visual_recipe_catalog import build_visual_recipe_section
from p2l.core.schemas import (
    ManimCode,
    ScriptValidationError,
    extract_manim_candidate_from_text,
    parse_manim_code,
    parse_manim_code_from_text,
)
from p2l.authoring.generation_prompts import (  # noqa: F401  (moved; re-exported for callers/tests)
    _ANIMATION_VOCABULARY,
    _COLOR_DIRECTION,
    _COMPACT_VISUAL_FINISH_PASS,
    _DIMENSIONALITY,
    _DIMENSIONALITY_2D,
    _FIX_SYSTEM,
    _GEN_SYSTEM,
    _IMPLEMENTATION_CONTRACT,
    _NARRATIVE_ROLE_NOTES,
    _ON_SCREEN_TEXT_RULES,
    _SCENE_CRAFT,
    _TASK_AND_PRIORITIES,
    _THREED_RECIPE,
    _TOPIC_CONTEXT_KEYS,
    _TWOFIVED_NOTE,
    _VISUAL_FINISH_PASS,
    _VISUAL_QUALITY_RULES,
    _WORKED_PROBLEM_STAGING,
    _build_generation_prompt,
    _camera_contract,
    _camera_motion_requested,
    _camera_policy_kind,
    _camera_technical_rules,
    _class_restriction,
    _context_section,
    _dimension_of,
    _dimension_section,
    _format_beats,
    _narrative_role_section,
    _scene_kind_section,
    _semantic_color_section,
    _structured_math_contract,
    _topic_guidance_block,
    _visual_direction_section,
    resolve_domain_tags,
    structured_math_requirements,
)
from p2l.authoring.repair_prompts import (  # noqa: F401  (moved; re-exported for callers/tests)
    _build_fix_prompt,
    _repair_camera_contract,
    _repair_error_guidance,
)

load_dotenv()


def _inject_visual_primitives_import(code: str) -> str:
    """Add the project's helper import after Manim imports, once."""
    if "from visual_primitives import" in code:
        return code
    lines = code.splitlines()
    insert_at = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("from manim import") or stripped == "import manim":
            insert_at = idx + 1
            break
    lines.insert(insert_at, "from visual_primitives import *")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Tool-calling generation (scene_tools + llm_tools)
# --------------------------------------------------------------------------- #
TOOL_PROVIDERS = frozenset({"gemini", "openai", "deepseek", "deepseek-v4", "claude"})
TOOL_MAX_ROUNDS = 5

_GEN_SYSTEM_TOOLS = (
    "You are an expert Manim Community Edition (v0.19.1) animator who designs "
    "educational explanations in the spirit of 3Blue1Brown: the visual carries the "
    "teaching, ideas evolve continuously on screen, and objects transform into one "
    "another rather than being deleted and rebuilt. You write clean, correct, "
    "runnable Python and you check it with the tools before you submit. Use "
    "self.camera.frame only in MovingCameraScene. NEVER use MathTex, Tex, or any "
    "LaTeX-based rendering."
)

# Scene-independent guidance. Sent in the system prompt (identical for every
# scene of every job) so providers can cache it; the user prompt keeps only
# this scene's brief. Fixed order keeps the cached prefix stable.
_STATIC_SECTIONS = (
    "_TASK_AND_PRIORITIES", "_IMPLEMENTATION_CONTRACT", "_VISUAL_FINISH_PASS", "_COMPACT_VISUAL_FINISH_PASS",
    "_SCENE_CRAFT", "_ANIMATION_VOCABULARY", "_COLOR_DIRECTION",
    "_ON_SCREEN_TEXT_RULES", "_VISUAL_QUALITY_RULES",
)


def tool_calling_enabled(provider: str) -> bool:
    """Native tool calling for scene code (P2L_TOOL_CALLING=0 turns it off)."""
    import os

    return os.getenv("P2L_TOOL_CALLING", "1").strip() != "0" and provider in TOOL_PROVIDERS


def split_static_sections(prompt: str) -> tuple[str, str]:
    """Move scene-independent blocks out of ``prompt``: (static_text, scene_brief)."""
    blocks = []
    for name in _STATIC_SECTIONS:
        block = globals()[name]
        if block in prompt:
            prompt = prompt.replace(block, "", 1)
            blocks.append(block)
    return "\n\n".join(blocks), re.sub(r"\n{3,}", "\n\n", prompt)


def build_tool_prompts(prompt: str, rounds: int = TOOL_MAX_ROUNDS) -> tuple[str, str]:
    """(system, user) for the tool loop from a one-shot generation prompt."""
    from p2l.authoring.scene_tools import TOOL_INSTRUCTIONS

    static, brief = split_static_sections(prompt)
    cut = brief.find("SILENT PREFLIGHT")
    if cut != -1:
        brief = brief[:cut]
    brief = brief.rstrip() + "\n\n" + TOOL_INSTRUCTIONS.format(rounds=rounds)
    return f"{_GEN_SYSTEM_TOOLS}\n\n{static}", brief


def _generate_with_tools(
    service: LLMService, prompt: str, index: int, provider: str, client: Any,
    tool_workdir: str, audio_duration: Optional[float], storyboard_entry: Optional[dict],
    max_rounds: int = TOOL_MAX_ROUNDS,
) -> tuple[Optional[dict], dict]:
    """Run the bounded tool loop. Returns (result or None, loop summary)."""
    from pathlib import Path
    from p2l.authoring.scene_tools import TOOL_SPECS, SceneToolbox

    toolbox = SceneToolbox(Path(tool_workdir), index, audio_duration,
                           must_show=(storyboard_entry or {}).get("must_show"))
    system, user = build_tool_prompts(prompt, max_rounds)
    loop = service.run_tools(
        role="animation", system=system, prompt=user, provider=provider,
        tools=TOOL_SPECS, execute=toolbox.execute, terminal_tool="submit",
        max_rounds=max_rounds, client=client,
    )
    summary = {
        "stop_reason": loop.stop_reason, "rounds": loop.rounds, "calls": loop.calls,
        "probes": toolbox.probes, "model": loop.model, "error": loop.error,
        "input_tokens": loop.input_tokens, "output_tokens": loop.output_tokens,
    }
    chosen = toolbox.last_submit
    if chosen is None and loop.stop_reason in ("max_rounds", "no_tool_call") and toolbox.best_compiled:
        # Out of rounds but a compiled version exists: keep it rather than
        # paying for a one-shot generation from scratch.
        chosen = toolbox.best_compiled
        summary["used"] = "best_compiled"
    if chosen is None:
        return None, summary
    return {
        "content": chosen["content"],
        "class_name": chosen["class_name"],
        "model": loop.model,
        "used_fallback": False,
        "fallback_reason": None,
        "error_category": None,
        "raw_received": True,
        "tools_checked": True,
        "tool_loop": summary,
        "ending_objects": toolbox.ending_summary(),
    }, summary


def generate_manim_code(
    service: LLMService,
    text: str,
    animation: str,
    index: int,
    provider: str,
    client: Any = None,
    previous_context: Optional[dict] = None,
    audio_duration: Optional[float] = None,
    chapter: Optional[str] = None,
    objective: Optional[str] = None,
    explanation: Optional[str] = None,
    storyboard_entry: Optional[dict] = None,
    global_style: Optional[str] = None,
    ledger_summary: Optional[str] = None,
    regen_feedback: Optional[str] = None,
    status: StatusCallback = None,
    explanation_mode: str = "general",
    curriculum_profile: str = "general",
    language: str = "en",
    tool_workdir: Optional[str] = None,
    tool_max_rounds: Optional[int] = None,
    tool_only: bool = False,
) -> Optional[dict]:
    """Generate validated Manim code for one scene, directed by the storyboard.

    ``tool_max_rounds`` shortens the tool budget; ``tool_only`` skips the
    one-shot fallback when the loop fails so a caller can hand the scene to a
    stronger model instead (GemTerra's Gemini tier).

    With ``tool_workdir`` (a directory holding visual_primitives.py) and a
    provider that supports it, the model first gets the scene tools
    (dry_run / check_layout / check_timing / submit). If that loop fails for
    any reason the one-shot JSON flow below runs exactly as before.

    Returns a dict with ``'content'`` and ``'class_name'`` on success, or a dict with
    ``content=''`` and error metadata (``error_category``, ``error_message``, ``model``,
    ``validation_errors``) on failure.
    """
    prompt = _build_generation_prompt(
        text, animation, previous_context, audio_duration, chapter, objective, explanation,
        storyboard_entry=storyboard_entry, global_style=global_style,
        ledger_summary=ledger_summary, regen_feedback=regen_feedback,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        language=language,
    )
    last_model = getattr(service.roles, "animation", "unknown") if hasattr(service, "roles") else "unknown"

    tool_summary = None
    if tool_workdir and tool_calling_enabled(provider) and hasattr(service, "run_tools"):
        try:
            tooled, tool_summary = _generate_with_tools(
                service, prompt, index, provider, client, tool_workdir,
                audio_duration, storyboard_entry,
                max_rounds=tool_max_rounds or TOOL_MAX_ROUNDS,
            )
        except Exception as exc:  # the tool path must never cost the scene
            tooled, tool_summary = None, {"stop_reason": "error", "error": str(exc)[:300]}
        if tooled:
            safe_print(f"[OK] Scene {index}: tool loop submitted code "
                       f"({tool_summary['rounds']} rounds, {tool_summary['probes']} probes)")
            return tooled
        safe_print(f"[TOOLS] Scene {index}: tool loop ended ({tool_summary.get('stop_reason')}: "
                   f"{tool_summary.get('error') or ''}); using one-shot generation")
        if tool_only:
            return {"content": "", "class_name": f"Scene{index}", "error_category": "tool_loop_failed",
                    "error_message": f"tool loop ended: {tool_summary.get('stop_reason')}",
                    "model": last_model, "used_fallback": False, "fallback_reason": None,
                    "validation_errors": None, "tool_loop": tool_summary}
        if "budget_exceeded" in str(tool_summary.get("error") or "") or "spend cap" in str(tool_summary.get("error") or ""):
            return {"content": "", "class_name": f"Scene{index}", "error_category": "budget_exceeded",
                    "error_message": tool_summary.get("error"), "model": last_model,
                    "used_fallback": False, "fallback_reason": None, "validation_errors": None,
                    "tool_loop": tool_summary}

    # Scene-independent guidance goes in the system prompt (cacheable prefix).
    static_text, prompt = split_static_sections(prompt)
    try:
        result = service.generate(
            role="animation",
            system=f"{_GEN_SYSTEM}\n\n{static_text}" if static_text else _GEN_SYSTEM,
            prompt=prompt,
            provider=provider,
            client=client,
            response_schema=ManimCode,
        )
        last_model = result.model
    except LLMError as exc:
        safe_print(f"[ERROR] Scene {index} code generation failed ({exc.category}): {exc}")
        return {
            "content": "",
            "class_name": f"Scene{index}",
            "error_category": exc.category,
            "error_message": str(exc),
            "model": exc.model or last_model,
            "used_fallback": False,
            "fallback_reason": None,
            "validation_errors": None,
        }

    try:
        code: ManimCode = parse_manim_code_from_text(result.text)
        safe_print(f"[OK] Manim code validated for scene {index} (model: {result.model})")
        return {
            "content": code.content,
            "class_name": code.class_name,
            "model": result.model,
            "used_fallback": getattr(result, "used_fallback", False),
            "fallback_reason": getattr(result, "fallback_reason", None),
            "error_category": None,
            "raw_received": True,
            "tool_loop": tool_summary,
        }
    except ScriptValidationError as exc:
        safe_print(f"[ERROR] Scene {index} produced invalid Manim code payload: {exc}")
        candidate = extract_manim_candidate_from_text(result.text)
        original_code = candidate.get("content") or result.text
        candidate_class = candidate.get("class_name") or f"Scene{index}"
        if "visual_primitives helper(s) used without import" in str(exc):
            safely_fixed = _inject_visual_primitives_import(original_code)
            try:
                fixed = parse_manim_code({
                    "content": safely_fixed,
                    "class_name": candidate_class,
                })
                safe_print(
                    f"[VALIDATION] Scene {index}: inserted missing "
                    "visual_primitives import without an LLM repair"
                )
                return {
                    "content": fixed.content,
                    "class_name": fixed.class_name,
                    "model": result.model,
                    "used_fallback": getattr(result, "used_fallback", False),
                    "fallback_reason": getattr(result, "fallback_reason", None),
                    "error_category": None,
                    "raw_received": True,
                    "safe_source_fixes": ["visual_primitives_import"],
                }
            except ScriptValidationError:
                pass
        safe_print(f"[VALIDATION] Scene {index} invalid, attempting up to two source repairs")
        # fix_manim_code chains up to two repair calls itself (the second one
        # works on the first repair's output and error), so one call here keeps
        # the total at two.
        repaired = fix_manim_code(
            service=service,
            original_code=original_code,
            error_message=f"Initial source validation failed: {exc}",
            class_name=candidate_class,
            provider=provider,
            client=client,
            storyboard_entry=storyboard_entry,
            status=status,
            curriculum_profile=curriculum_profile,
            language=language,
        )
        if repaired and repaired.get("content"):
            return {
                "content": repaired["content"],
                "class_name": repaired.get("class_name", candidate_class),
                "model": result.model,
                "used_fallback": getattr(result, "used_fallback", False),
                "fallback_reason": getattr(result, "fallback_reason", None),
                "error_category": None,
                "raw_received": True,
                "initial_validation_repaired": True,
                "initial_validation_repair_attempts": repaired.get("attempts", 1),
            }
        return {
            "content": "",
            "class_name": f"Scene{index}",
            "error_category": "invalid_output",
            "error_message": f"Validation failed after two repair attempts: {exc}",
            "raw_received": True,
            "model": result.model,
            "used_fallback": getattr(result, "used_fallback", False),
            "fallback_reason": getattr(result, "fallback_reason", None),
            "validation_errors": str(exc),
        }


_REVISE_SYSTEM = (
    "You are an expert Manim Community Edition (v0.19.1) animator performing a "
    "TARGETED revision on code that already compiles and already works. You make "
    "the one requested improvement and change nothing else — same class name, "
    "same duration, same beats, same teaching. You never rewrite the scene, never "
    "simplify it, and never reduce it to a static diagram. If the requested change "
    "genuinely does not apply, you return the code unchanged. Always respond in "
    "valid JSON format."
)


def revise_manim_code_for_motion(
    service: LLMService,
    original_code: str,
    feedback: str,
    class_name: str,
    provider: str,
    client: Any = None,
    storyboard_entry: Optional[dict] = None,
    status: StatusCallback = None,
    revision_role: str = "repair",
    language: str = "en",
) -> Optional[dict]:
    """Apply ONE targeted motion revision to code that already compiles.

    This is deliberately NOT :func:`fix_manim_code`: there is no traceback and
    nothing is broken. ``feedback`` comes from :mod:`scene_checks` and names the
    specific objects that were discarded instead of transformed.

    ``revision_role`` defaults to ``repair`` for backward compatibility. The
    bounded pre-render quality gates pass ``animation`` so a small local edit
    stays on the scene's selected model; actual compile failures still use the
    stronger repair role.

    Returns ``{'content': str, 'class_name': str}``, or ``None`` if the revision
    failed — in which case the caller MUST keep the original code.
    """
    intent = ""
    if storyboard_entry:
        metaphor = storyboard_entry.get("visual_metaphor") or ""
        motion = storyboard_entry.get("primary_motion") or ""
        transformations = ", ".join(storyboard_entry.get("transformations") or [])
        bits = [b for b in (
            f"Visual metaphor: {metaphor}" if metaphor else "",
            f"Primary motion: {motion}" if motion else "",
            f"Intended transformations: {transformations}" if transformations else "",
        ) if b]
        if bits:
            intent = "\nTHIS SCENE'S INTENT (preserve it):\n- " + "\n- ".join(bits) + "\n"

    topic_guidance_block = _topic_guidance_block(
        (original_code,),
        storyboard_entry,
        heading="TOPIC-SPECIFIC VISUAL CONTRACT (preserve while revising)",
    )

    prompt = f"""{feedback}
{build_language_prompt_guidance(language)}
{intent}
{topic_guidance_block}
CURRENT CODE (compiles correctly — do not break it):
```python
{original_code}
```

Return the full revised scene. Keep the class name `{class_name}`. Change only
what the revision above asks for."""

    try:
        result = service.generate(
            role=revision_role,
            system=_REVISE_SYSTEM,
            prompt=prompt,
            provider=provider,
            client=client,
            response_schema=ManimCode,
        )
    except LLMError as exc:
        safe_print(f"[MOTION] Revision request failed ({exc.category}): {exc}")
        return None

    try:
        code: ManimCode = parse_manim_code_from_text(result.text)
        return {"content": code.content, "class_name": code.class_name}
    except ScriptValidationError as exc:
        safe_print(f"[MOTION] Revision response invalid: {exc}")
        return None


def fix_manim_code(
    service: LLMService,
    original_code: str,
    error_message: str,
    class_name: str,
    provider: str,
    client: Any = None,
    storyboard_entry: Optional[dict] = None,
    status: StatusCallback = None,
    curriculum_profile: str = "general",
    language: str = "en",
) -> Optional[dict]:
    """Repair Manim code that failed to compile.

    ``storyboard_entry`` (optional, backward compatible) supplies the same
    domain routing and scene intent used at generation time so the repair
    preserves the educational visual instead of flattening it.

    Returns ``{'content': str, 'class_name': str}`` or ``None`` if repair failed.
    """
    repair_error = error_message
    # The code the next repair works on. If a repair is itself invalid, the
    # second attempt fixes THAT candidate with ITS error instead of repeating
    # the first request blind (which reproduced the same mistake).
    working_code = original_code
    for quality_attempt in range(2):
        prompt = _build_fix_prompt(
            working_code, repair_error, class_name,
            domain_tags=resolve_domain_tags(storyboard_entry),
            scene_intent=storyboard_entry,
            curriculum_profile=curriculum_profile,
            language=language,
        )
        try:
            result = service.generate(
                role="repair",
                system=_FIX_SYSTEM,
                prompt=prompt,
                provider=provider,
                client=client,
                response_schema=ManimCode,
            )
        except LLMError as exc:
            safe_print(f"[REPL] Fix request failed ({exc.category}): {exc}")
            return None

        try:
            code: ManimCode = parse_manim_code_from_text(result.text)
        except ScriptValidationError as exc:
            safe_print(f"[REPL] Fix response invalid: {exc}")
            candidate = extract_manim_candidate_from_text(result.text).get("content")
            if quality_attempt == 0 and candidate:
                working_code = candidate
                repair_error = (
                    f"{error_message}\n\nYOUR PREVIOUS REPAIR (shown as the source "
                    f"below) is still invalid: {exc}. Fix that exact problem and "
                    "return the complete corrected source."
                )
                continue
            return None

        assessment = assess_repair(
            original_code, code.content, class_name, code.class_name, storyboard_entry
        )
        if assessment.accepted:
            if code.fix_explanation:
                safe_print(f"[REPL] Fix applied: {code.fix_explanation}")
            return {"content": code.content, "class_name": code.class_name,
                    "attempts": quality_attempt + 1}

        safe_print(
            "[REPL] Repair rejected by teaching-preservation gate: "
            + ", ".join(assessment.reasons)
        )
        if quality_attempt == 0:
            repair_error = (
                f"{error_message}\n\nREPAIR ACCEPTANCE FAILED: "
                f"{', '.join(assessment.reasons)}. Keep the original class, scene "
                "base, structured teaching objects, and animation beats. Do not use "
                "fallback classes or placeholder labels."
            )
    return None
