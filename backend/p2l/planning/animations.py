"""Script/scene generation.

Builds the educational-script prompt, calls the LLM through the centralized
:class:`~llm_service.LLMService` (Gemini reliability, provider routing), and
validates every response with the Pydantic :class:`~schemas.VideoScript` model
before it is allowed downstream. On a validation failure exactly one controlled
repair request is issued using the current provider; if that also fails, a clear
error is raised so the job fails safely rather than rendering garbage.
"""

from __future__ import annotations

import json
import re
from typing import Any, List, Optional

from dotenv import load_dotenv

from p2l.core.domain_guidance import (
    build_subject_visual_planning_guidance,
    build_topic_visual_guidance,
)
from p2l.llm.llm_service import LLMService, StatusCallback
from p2l.core.learning_profiles import build_script_guidance
from p2l.core.language_config import (
    build_language_prompt_guidance,
    build_narration_tone_guidance,
    normalize_language,
    speech_words_per_second,
)
from p2l.core.schemas import (
    TTS_WORDS_PER_SECOND,
    Scene,
    ScriptValidationError,
    VideoScript,
    estimate_narration_seconds,
    narration_word_count,
    parse_script_from_text,
)

load_dotenv()

_SYSTEM_INSTRUCTION = (
    "You are an expert educational scriptwriter and visual-explanation planner. "
    "Every spoken claim must be teachable through visible evidence. You always respond "
    "in valid JSON format without additional text. IMPORTANT: Match the language "
    "of the requested language exactly; never infer or switch languages from the topic."
)


# A scene of ~9s is a good pedagogical beat: long enough to show a real
# transformation, short enough to hold attention.
_SECONDS_PER_SCENE = 9.0


def _speech_rate_multiplier(tts_rate: Optional[str]) -> float:
    """Convert the UI's Edge-TTS rate string (for example ``+10%``) safely."""
    match = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)%?\s*", str(tts_rate or ""))
    if not match:
        return 1.0
    return max(0.5, min(1.5, 1.0 + float(match.group(1)) / 100.0))


def _duration_profile(
    target_duration: int,
    language: str = "en",
    tts_rate: Optional[str] = None,
) -> dict:
    """Derive scene/word budgets from the requested duration.

    Video length is decided *entirely* by how much narration the model writes,
    so the budget is expressed in WORDS. Models reason poorly about "seconds of
    speech" but reliably about word counts, and the previous wording ("MAXIMUM
    120 seconds") read as a ceiling, pushing the model to under-deliver — a 120s
    request produced 58s of narration.
    """
    target = max(10, int(target_duration or 60))
    language = normalize_language(language)
    wps = speech_words_per_second(language) * _speech_rate_multiplier(tts_rate)

    scenes = max(3, min(22, round(target / _SECONDS_PER_SCENE)))
    lo_scenes = max(3, scenes - 1)
    hi_scenes = min(25, scenes + 2)

    per_scene_seconds = target / scenes
    words = round(per_scene_seconds * wps)
    lo_words = max(12, words - 4)
    hi_words = words + 5

    total_words = round(target * wps)
    chapters = max(2, min(5, round(scenes / 2.5)))

    return {
        "scene_count": f"exactly {lo_scenes}-{hi_scenes} scenes",
        "chapters": f"~{chapters} logical chapters",
        "per_scene": f"approximately {per_scene_seconds:.0f} seconds",
        "time_rest": f"as close as possible to {target} seconds",
        "words_per_scene": f"{lo_words}-{hi_words} words",
        "total_words": total_words,
        "words_per_second": wps,
        "language": language,
        "target_seconds": target,
        "scenes_target": scenes,
    }


def _build_prompt(
    topic_name: str,
    target_duration: int,
    explanation_mode: str = "general",
    curriculum_profile: str = "general",
    language: str = "en",
    tts_rate: Optional[str] = None,
    json_object: bool = False,
) -> str:
    language = normalize_language(language)
    p = _duration_profile(target_duration, language, tts_rate)
    profile_guidance = build_script_guidance(explanation_mode, curriculum_profile)
    language_guidance = build_language_prompt_guidance(language)
    narration_tone_guidance = build_narration_tone_guidance(language)
    topic_guidance = build_topic_visual_guidance(topic_name)
    subject_visual_guidance = build_subject_visual_planning_guidance()
    json_format = (
        'Respond ONLY with a valid JSON object: {"scenes": [ ... ]}, where every item in "scenes" has this structure:'
        if json_object else
        'Respond ONLY with a valid JSON array, where each element has this structure:'
    )
    return f"""Develop an educational script for this topic: {topic_name}

{profile_guidance}

{language_guidance}

{narration_tone_guidance}

{topic_guidance}

{subject_visual_guidance}

TEACHING-FIRST CINEMATIC EXPLAINER:
- Cinematic means the learner's attention is deliberately guided from question,
  to visible evidence, to conclusion. It does not mean adding more effects or 3D.
- Every proposed object, movement, transition, or camera idea must reveal a
  relationship, preserve continuity, expose cause and effect, or support a
  comparison or measurement. If it does none of these, it does not earn a place in the scene.
- Let the animation reveal the evidence before narration names the conclusion.
  Decorative motion cannot substitute for a visible explanatory step.

INSTRUCTIONS:
- Build an accurate explanation in which every scene has ONE clear learning objective
  and ONE dominant visual system (for example one graph, construction, physical
  system, mapping, or evolving derivation).
- Divide the script into logical scenes/fragments ({p['scene_count']})
- Group the scenes into {p['chapters']} (e.g. "Chapter 1: Introduction", "Chapter 2: The Core Concept", "Chapter 3: Real-World Example/Summary")
- For each scene, provide:
  1. The chapter title it belongs to
  2. The script text (narration) - concise within the required word budget;
     concise means no filler, not fewer words than the duration requires
  3. A detailed description of the Manim animation that should accompany that text
  4. A clear learning objective for this scene
  5. A brief educational explanation of the core concept shown in this scene
- Avoid using commercial logos (like ChatGPT, OpenAI, etc.)
- I DON'T want Python Manim code, just the description of what you want to visualize
- Animations should be specific and detailed so they can be implemented in Manim

LESSON STRUCTURE (follow this arc across the scenes):
- HOOK: open with the concrete problem or question this topic answers (never a generic
  "Welcome to..." or "In this video we will...").
- INTUITION: the plain-language mental model before any formalism.
- MECHANISM: how it actually works, step by step.
- EXAMPLE / APPLICATION: one concrete worked case or real use.
- RECAP: the single most important takeaway (only if the duration allows).

NARRATION QUALITY (this is spoken aloud — write for the ear):
- Give each scene ONE clear learning goal and ONE main idea. Never cram several ideas
  into a single scene.
- Use clear, natural, accurate educational language. Be specific and concrete.
- REMOVE: filler, hedging, vague claims, marketing tone, generic intros/outros, and any
  restatement of what a previous scene already said.
- Do NOT repeat the same sentence or idea in two scenes.
- Preserve exact factual meaning and correct mathematical/technical terminology.
- NEVER invent facts, numbers, citations, or claims you are not certain of.
- Keep terminology and capitalization consistent across the whole video (same concept =
  same word every time).

NARRATION LENGTH (must match real speech pace of ~2.6 words/second):
- Each scene's "text" must fill that scene's share of the total duration at about
  2.6 spoken words per second. Short, complete sentences, but enough of them.

VISUAL/NARRATION ALIGNMENT:
- Convert every substantive narration claim into visible evidence. Every narration
  sentence must correspond to something the viewer can SEE happening:
  a reveal, a transformation, a comparison, a movement, or a value updating.
- Do not narrate a concept that is not on screen at that moment.
- The "animation" field must describe visible, progressive change — not a static picture.
- For MATHS or PHYSICS topics, make the "animation" field describe the SPECIFIC
  visual reasoning, not a vague picture: e.g. "a tangent line sliding along the curve
  as its gradient is read off", "the unit square transforming under the matrix",
  "force arrows resolving into components", "two waves adding into their sum",
  "a Riemann sum refining as the rectangles get thinner". Name the concrete objects
  (axes, vectors, arrows, curve, grid) and how they move or change.

LANGUAGE REQUIREMENT:
- The script, chapters, objectives, explanations, and animations MUST use the selected language above
- Do not detect language from the topic and do not switch languages
- Write real Unicode characters directly (accents, Greek letters, arrows, math symbols).
  Never emit escaped or corrupted encodings.

CRITICAL LENGTH BUDGET (this decides the final video length — get it right):
- The finished video must run {p['time_rest']}. This is a TARGET to HIT, not a
  ceiling to stay under. A video that is too SHORT is a FAILURE.
- Produce {p['scene_count']}.
- Each scene should play for {p['per_scene']}.
- WORD BUDGET (most important): each scene's "text" must contain
  {p['words_per_scene']}. Narration is spoken at about 2.6 words per second, so
  fewer words = a shorter video than requested.
- The whole script should total roughly {p['total_words']} words across all scenes.
- Write 2-3 complete, substantive sentences per scene — enough to genuinely
  explain the idea, never one short clause.
- SELF-CHECK BEFORE ANSWERING: add up the words in every "text" field. If the
  total is under {round(p['total_words'] * 0.92)}, lengthen the shortest scenes
  with a concrete example, a consequence or a check of the idea until it reaches
  about {p['total_words']}. Do not pad with repetition.
- Do NOT pad with filler or repetition to reach the count: add real explanatory
  content, concrete detail, or a worked step.

OUTPUT FORMAT (JSON):
{json_format}
{{
  "chapter": "Chapter title (e.g., Chapter 1: Introduction)",
  "text": "script text for this scene (BRIEF, 2-3 sentences maximum)",
  "animation": "detailed description of the specific animation for this fragment",
  "objective": "specific pedagogical learning objective of this scene",
  "explanation": "educational conceptual explanation of what is shown/taught in this scene"
}}

IMPORTANT: Respond ONLY with the JSON array, without any additional text before or after."""


def _build_repair_prompt(
    topic_name: str,
    target_duration: int,
    raw_output: str,
    error: str,
    explanation_mode: str = "general",
    curriculum_profile: str = "general",
    language: str = "en",
    tts_rate: Optional[str] = None,
    json_object: bool = False,
) -> str:
    truncated = raw_output[:2000]
    profile_guidance = build_script_guidance(explanation_mode, curriculum_profile)
    language_guidance = build_language_prompt_guidance(language)
    narration_tone_guidance = build_narration_tone_guidance(language)
    topic_guidance = build_topic_visual_guidance(topic_name)
    subject_visual_guidance = build_subject_visual_planning_guidance()
    output_shape = 'a JSON object with a "scenes" array' if json_object else 'a JSON array of scene objects'
    return f"""Your previous response was NOT valid according to the required schema.

VALIDATION ERROR:
{error}

Your previous (invalid) output was:
{truncated}

Please regenerate a CORRECT educational script for the topic: {topic_name}

{profile_guidance}

{language_guidance}

{narration_tone_guidance}

{topic_guidance}

{subject_visual_guidance}

REQUIREMENTS (all fields are REQUIRED and must be non-empty strings):
- "chapter", "text", "animation", "objective", "explanation"
- Preserve every valid scene and valid field from the previous output; repair only
  missing, malformed, or contradictory content.
- Restore the original visual/narration alignment: every substantive claim needs
  visible evidence in the "animation" field, with one learning objective and one
  dominant visual system per scene.
- Preserve the teaching-first cinematic evidence chain: deliberate attention,
  visible cause and effect, and an earned conclusion. Do not add effects or 3D
  merely to make a repaired scene look more impressive.
- Respect the same duration and word budget as the original request. Do not shorten
  the lesson while repairing its schema, and do not pad it with filler.
- Respond ONLY with {output_shape}, nothing else.
- Keep it to {_duration_profile(target_duration, language, tts_rate)['scene_count']}.
- Match the selected language, not the language detector or topic spelling."""


def estimate_script_seconds(
    scenes: List[dict], language: str = "en", tts_rate: Optional[str] = None,
) -> float:
    """Estimated spoken length of a whole script, at typical TTS pace."""
    return sum(
        estimate_narration_seconds(
            s.get("text", ""),
            wps=speech_words_per_second(language) * _speech_rate_multiplier(tts_rate),
        )
        for s in scenes
    )


def validate_duration_seconds(
    estimated: float,
    target_duration: int,
    min_ratio: float = 0.92,
    max_ratio: float = 1.05,
    source: str = "Script",
    language: str = "en",
) -> float:
    """Return a measured duration or reject a material target mismatch."""
    target = max(10, int(target_duration or 60))
    ratio = estimated / target
    if min_ratio <= ratio <= max_ratio:
        return estimated
    low = round(target * min_ratio)
    high = round(target * max_ratio)
    correction = "shorten" if estimated > target else "expand"
    raise ScriptValidationError(
        f"{source} duration does not match the requested video length: "
        f"estimated {estimated:.0f}s for a {target}s request "
        f"(acceptable range {low}-{high}s). Regenerate and {correction} the "
        f"narration before rendering (language: {normalize_language(language)})."
    )


def validate_script_duration(
    scenes: List[dict],
    target_duration: int,
    min_ratio: float = 0.92,
    max_ratio: float = 1.05,
    language: str = "en",
    tts_rate: Optional[str] = None,
) -> float:
    """Return estimated script duration or reject a material mismatch."""
    return validate_duration_seconds(
        estimate_script_seconds(scenes, language, tts_rate),
        target_duration,
        min_ratio,
        max_ratio,
        source="Script",
        language=language,
    )


def _build_length_repair_prompt(
    topic_name: str,
    target_duration: int,
    scenes: List[dict],
    estimated: float,
    explanation_mode: str = "general",
    curriculum_profile: str = "general",
    language: str = "en",
    tts_rate: Optional[str] = None,
    json_object: bool = False,
) -> str:
    """Ask for a longer/shorter script, keeping the existing structure intact."""
    language = normalize_language(language)
    p = _duration_profile(target_duration, language, tts_rate)
    direction = "TOO SHORT" if estimated < target_duration else "TOO LONG"
    verb = ("EXPAND the narration" if estimated < target_duration
            else "TIGHTEN the narration")
    # Three-minute scripts commonly exceed the old 6 KB limit. Truncating the
    # current script made the length repair omit its later scenes.
    current = json.dumps(scenes, ensure_ascii=False, indent=1)[:20000]
    profile_guidance = build_script_guidance(
        explanation_mode,
        curriculum_profile,
    )
    language_guidance = build_language_prompt_guidance(language)
    narration_tone_guidance = build_narration_tone_guidance(language)
    topic_guidance = build_topic_visual_guidance(topic_name)
    subject_visual_guidance = build_subject_visual_planning_guidance()

    output_shape = (
        'a JSON object in exactly this form: {"scenes": [ ... ]}'
        if json_object else 'a JSON array of scene objects'
    )

    gap_line = ""
    if estimated < target_duration and scenes:
        counts = [len(str(sc.get("text", "")).split()) for sc in scenes]
        avg = max(10, round(sum(counts) / len(counts)))
        missing = round((target_duration - estimated) * TTS_WORDS_PER_SECOND)
        extra = max(1, round(missing / avg))
        gap_line = (
            f"\nGAP: about {missing} words are missing. Models usually fail to reach the length by "
            f"stretching sentences, so ADD about {extra} new scene(s) of roughly {avg} words each "
            f"(a new example, a consequence, a misconception or a recap), keep every existing "
            f"scene, and return {len(scenes) + extra} scenes in total.\n"
        )

    return f"""Your script for "{topic_name}" is {direction}.

MEASURED: about {estimated:.0f} seconds of narration.
REQUIRED: about {target_duration} seconds ({p['total_words']} words total).{gap_line}

{profile_guidance}

{language_guidance}

{narration_tone_guidance}

{topic_guidance}

{subject_visual_guidance}

{verb} so the script actually runs ~{target_duration} seconds:
- The narration text fields currently contain {sum(narration_word_count(s.get('text', '')) for s in scenes)} words.
- The corrected narration text fields must contain approximately {p['total_words']} words total.
- Keep the SAME scenes, order, chapters, objectives and animations wherever possible.
- Aim for {p['words_per_scene']} in each scene's "text".
- {'Add real explanatory substance: concrete detail, a worked step, an example, or the "why". Do NOT pad with filler, repetition, or restatement.' if estimated < target_duration else 'Remove filler and repetition first; preserve all factual content and terminology.'}
- Preserve the language, meaning and technical accuracy of the original.
- You may add or merge at most one or two scenes if that genuinely helps
  ({p['scene_count']} total).

CURRENT SCRIPT:
{current}

Respond ONLY with {output_shape}."""


def _enforce_target_duration(
    scenes: List[dict],
    service: LLMService,
    topic_name: str,
    provider: str,
    client: Any,
    target_duration: int,
    status: StatusCallback = None,
    min_ratio: float = 0.92,
    max_ratio: float = 1.05,
    explanation_mode: str = "general",
    curriculum_profile: str = "general",
    language: str = "en",
    tts_rate: Optional[str] = None,
) -> List[dict]:
    """Ensure the script can actually fill the requested duration.

    Video length is set purely by narration length, and nothing previously
    checked it — a 120s request shipped as a 58s video. Make at most two focused
    repair requests, then reject a remaining mismatch before expensive rendering.
    """
    target = int(target_duration or 60)
    language = normalize_language(language)
    deepseek_json_mode = provider == "deepseek"
    estimated = estimate_script_seconds(scenes, language, tts_rate)
    ratio = estimated / target if target else 1.0
    print(f"[LENGTH] Script ~{estimated:.0f}s vs target {target}s ({ratio:.0%})")

    if min_ratio <= ratio <= max_ratio:
        return scenes

    if status:
        try:
            status({
                "stage": "script_length",
                "estimated_seconds": round(estimated, 1),
                "target_seconds": target,
                "note": (f"script is ~{estimated:.0f}s for a {target}s request; "
                         "asking the model to resize the narration"),
            })
        except Exception:
            pass

    current = scenes
    current_estimated = estimated
    print(f"[LENGTH] Outside tolerance — up to two repairs to reach ~{target}s")
    for attempt in range(1, 3):
        try:
            repair = service.generate(
                role="repair",
                system=_SYSTEM_INSTRUCTION,
                prompt=_build_length_repair_prompt(
                    topic_name,
                    target,
                    current,
                    current_estimated,
                    explanation_mode=explanation_mode,
                    curriculum_profile=curriculum_profile,
                    language=language,
                    tts_rate=tts_rate,
                    json_object=deepseek_json_mode,
                ),
                provider=provider,
                client=client,
                response_schema=dict if deepseek_json_mode else list[Scene],
            )
            resized = parse_script_from_text(repair.text).as_scene_dicts()
        except Exception as exc:
            print(f"[LENGTH] Resize attempt {attempt} failed: {exc}")
            break

        new_estimated = estimate_script_seconds(resized, language, tts_rate)
        if abs(new_estimated - target) < abs(current_estimated - target):
            print(
                f"[OK] Script resize {attempt}: ~{current_estimated:.0f}s -> "
                f"~{new_estimated:.0f}s ({len(resized)} scenes)"
            )
            current = resized
            current_estimated = new_estimated
            if min_ratio <= current_estimated / target <= max_ratio:
                return current
        else:
            print(
                f"[LENGTH] Resize attempt {attempt} did not improve "
                f"(~{new_estimated:.0f}s)"
            )

    validate_script_duration(
        current, target, min_ratio, max_ratio, language=language, tts_rate=tts_rate,
    )
    return current  # pragma: no cover


def generate_script(
    service: LLMService,
    topic_name: str,
    provider: str,
    client: Any = None,
    target_duration: int = 60,
    status: StatusCallback = None,
    explanation_mode: str = "general",
    curriculum_profile: str = "general",
    language: str = "en",
    tts_rate: Optional[str] = None,
) -> List[dict]:
    """Generate and validate an educational script.

    Returns:
        A list of validated scene dicts (JSON-serializable) ready for the review
        UI, TTS and Manim generation.

    Raises:
        ScriptValidationError: if the provider output cannot be validated even
            after one repair attempt.
        llm_service.LLMError: if generation fails at the provider level.
    """
    target_duration = int(target_duration or 60)
    language = normalize_language(language)
    deepseek_json_mode = provider == "deepseek"
    prompt = _build_prompt(
        topic_name,
        target_duration,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        language=language,
        tts_rate=tts_rate,
        json_object=deepseek_json_mode,
    )

    result = service.generate(
        role="script",
        system=_SYSTEM_INSTRUCTION,
        prompt=prompt,
        provider=provider,
        client=client,
        response_schema=dict if deepseek_json_mode else list[Scene],
    )

    try:
        script: VideoScript = parse_script_from_text(result.text)
        print(f"[OK] Script validated: {len(script.scenes)} scenes (model: {result.model})")
        return script.as_scene_dicts()
    except ScriptValidationError as first_error:
        print(f"[VALIDATION] Script invalid, attempting one repair: {first_error}")
        validation_error = str(first_error)

    # One controlled repair attempt using the current provider/repair model.
    repair_prompt = _build_repair_prompt(
        topic_name,
        target_duration,
        result.text,
        validation_error,
        explanation_mode=explanation_mode,
        curriculum_profile=curriculum_profile,
        language=language,
        tts_rate=tts_rate,
        json_object=deepseek_json_mode,
    )
    repair_result = service.generate(
        role="repair",
        system=_SYSTEM_INSTRUCTION,
        prompt=repair_prompt,
        provider=provider,
        client=client,
        response_schema=dict if deepseek_json_mode else list[Scene],
    )
    try:
        script = parse_script_from_text(repair_result.text)
        print(f"[OK] Script repaired and validated: {len(script.scenes)} scenes")
        return script.as_scene_dicts()
    except ScriptValidationError as repair_error:
        raise ScriptValidationError(
            f"Script generation could not satisfy the duration contract: {repair_error}"
        ) from repair_error
