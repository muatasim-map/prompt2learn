"""Small, deterministic policies used by the scene renderer.

This module deliberately contains no provider calls, job orchestration, or
filesystem ownership.  It owns the decisions that are easy to reason about in
isolation: compile-error classification, emergency fallback selection, visual
repair feedback, timing QA, and the guaranteed-safe fallback card source.

``video_generator`` keeps compatibility facades for the historical private
helper names, so this extraction does not change the rendering workflow or
test seams.  The emergency source is topic-aware: valve/fluid lessons get a
small cross-section instead of a generic glass card.
"""

from __future__ import annotations

import json
from typing import Optional

from p2l.rendering import scene_checks
from p2l.quality import visual_qa
from p2l.core.domain_guidance import is_valve_or_fluid_topic
from p2l.core.language_config import language_profile


ACTIONABLE_VISUAL_FLAGS = frozenset({
    visual_qa.FLAG_LONG_STATIC_RUN,
    visual_qa.FLAG_NO_CHANGE,
    visual_qa.FLAG_EDGE_CLIP,
    scene_checks.FLAG_SMALL_TEXT,
    scene_checks.FLAG_TEXT_DENSITY,
    scene_checks.FLAG_MANUAL_MATH_LAYOUT,
})


# Flags that always trigger the one bounded visual repair (see visual_repair_reason).
_ALWAYS_REPAIR_FLAGS = frozenset({visual_qa.FLAG_NO_CHANGE, visual_qa.FLAG_EDGE_CLIP})


def is_timeout_error(compile_error: Optional[str]) -> bool:
    """Detect the compile-timeout message emitted by ``compile_video``."""
    return bool(compile_error) and "Timeout: compilation exceeded" in compile_error


def should_use_fallback_card(compile_error: Optional[str]) -> bool:
    """Use the bounded fallback after the normal compile loop is exhausted.

    The caller invokes this only after generated code and its permitted repair
    attempts have failed.  At that point a lightweight, narration-synchronised
    teaching card preserves the complete lesson instead of discarding every
    successfully rendered scene.
    """
    return bool(compile_error)


def should_cache_rendered_scene(class_name: str) -> bool:
    """Keep emergency recovery artifacts local to their job and retry."""
    return not str(class_name or "").startswith("Fallback")


def compile_error_signature(compile_error: Optional[str]) -> str:
    """Return a stable final-line signature for repeated-failure detection."""
    if not compile_error:
        return ""
    lines = [line.strip() for line in str(compile_error).splitlines() if line.strip()]
    return lines[-1] if lines else ""


def apply_static_code_flags(
    report: dict, code: str, scene_intent: Optional[dict] = None,
) -> None:
    """Attach cheap, deterministic typography/composition findings to QA."""
    try:
        matrix_required = fraction_required = False
        if scene_intent:
            # Local import avoids making the low-level policy depend on prompt
            # construction at module import time.
            from p2l.authoring.generation_prompts import structured_math_requirements
            matrix_required, fraction_required = structured_math_requirements(
                scene_intent, scene_intent
            )
        facts = scene_checks.analyze_scene_code(
            code,
            requires_matrix=matrix_required,
            requires_fraction=fraction_required,
        )
        flags = facts.static_quality_flags
        report.setdefault("flags", []).extend(
            flag for flag in flags if flag not in report["flags"]
        )
        report["static_code_quality"] = {
            "text_mobject_count": facts.text_mobject_count,
            "small_text_sizes": facts.small_text_sizes,
            "long_text_count": len(facts.long_text_literals),
            "flags": flags,
            "structured_math_flags": facts.structured_math_flags,
        }
    except Exception as exc:  # advisory QA must never fail a job
        print(f"[STATICQA] skipped: {exc}")


def visual_repair_reason(
    report: dict, audio_duration: float, *, allow_advisory: bool = False,
):
    """Return ``(reason, feedback)`` for actionable scene-QA findings."""
    if report.get("blank"):
        return (
            "the rendered frame was blank or near-empty",
            "The rendered frame was blank or near-empty. Ensure clearly visible, "
            "well-framed content and meaningful motion.",
        )
    # A malformed primary equation/matrix is a teaching failure, not merely a
    # cosmetic advisory. Repair it even when optional visual-QA repairs are off.
    if scene_checks.FLAG_MANUAL_MATH_LAYOUT in (report.get("flags") or []):
        return (
            "the primary structured math object was hand-built",
            scene_checks.build_structured_math_feedback(
                [scene_checks.FLAG_MANUAL_MATH_LAYOUT]
            ),
        )
    # A scene that barely changes, or sits on the frame edge, is visibly flawed
    # (a near-empty slide, cropped content), so repair it even when optional
    # advisory repairs are off. One bounded attempt, as for any visual repair.
    firm = set(report.get("flags") or []) & _ALWAYS_REPAIR_FLAGS
    if firm:
        problems, fixes = [], []
        if visual_qa.FLAG_NO_CHANGE in firm:
            problems.append("insufficient meaningful visual change")
            fixes.append("use persistent-object transformations or focused emphasis so something "
                         "changes every 2-4 seconds")
        if visual_qa.FLAG_EDGE_CLIP in firm:
            problems.append("content too close to the frame edge")
            fixes.append("recompose and scale content inside safe frame margins")
        return (
            ", ".join(problems),
            "Visual QA found " + "; ".join(problems) + ". Fix only these issues: " + "; ".join(fixes)
            + ". Preserve the explanation, duration, semantic colors, and narration order.",
        )
    if not allow_advisory:
        return None
    if report.get("static_end_padding"):
        pad = float(report.get("pad_seconds", 0.0))
        anim = float(report.get("animation_seconds", 0.0))
        return (
            f"the animation froze for {pad:.1f}s at the end",
            f"The animation filled only {anim:.1f}s of the required "
            f"{audio_duration:.1f}s, leaving a frozen final frame for {pad:.1f}s. "
            "Spread meaningful visual beats across the full narration, with a "
            "change every 2-4 seconds. Do not use a long self.wait().",
        )

    actionable = set(report.get("flags") or []) & ACTIONABLE_VISUAL_FLAGS
    if not actionable:
        return None

    problems, fixes = [], []
    if visual_qa.FLAG_LONG_STATIC_RUN in actionable:
        problems.append("a long static passage")
        fixes.append("add restrained visual progression during the static passage")
    if visual_qa.FLAG_NO_CHANGE in actionable:
        problems.append("insufficient meaningful visual change")
        fixes.append("use persistent-object transformations or focused emphasis")
    if scene_checks.FLAG_SMALL_TEXT in actionable:
        problems.append("font size below the readability minimum")
        fixes.append("increase the affected font size and simplify nearby content")
    if scene_checks.FLAG_TEXT_DENSITY in actionable:
        problems.append("too many text objects")
        fixes.append("reduce text objects and reveal only the current teaching point")
    if scene_checks.FLAG_MANUAL_MATH_LAYOUT in actionable:
        problems.append("a structured matrix or fraction was hand-built")
        fixes.append(
            "use visual_primitives.matrix_label/fraction_label for the primary math object"
        )
    if visual_qa.FLAG_EDGE_CLIP in actionable:
        problems.append("content too close to the frame edge")
        fixes.append("recompose and scale content inside safe frame margins")

    structured_feedback = scene_checks.build_structured_math_feedback(actionable)
    feedback = (
        ", ".join(problems),
        "Visual QA found " + "; ".join(problems) + ". Fix only these issues: "
        + "; ".join(fixes)
        + ". Preserve the explanation, duration, semantic colors, and narration order.",
    )
    if structured_feedback:
        return feedback[0], structured_feedback
    return feedback


def generate_fallback_card_code(
    scene_index: int, storyboard_entry: Optional[dict], duration: float,
    language: str = "en",
    scene: Optional[dict] = None,
) -> tuple[str, str]:
    """Generate a deterministic, low-risk fallback scene for broken source.

    Reviewed scene data is the learner-facing source of truth.  Storyboard
    data is useful only as a secondary fallback because it may contain terse
    planning language rather than the selected lesson language.  A recognized
    valve/fluid topic receives a diagrammatic fallback that keeps the apparatus
    visible and animated; all other topics retain the stable card contract.
    """
    reviewed = scene or {}
    planned = storyboard_entry or {}
    topic_context = " ".join(
        str(value or "")
        for source in (reviewed, planned)
        for value in source.values()
        if isinstance(value, (str, int, float))
    )
    if is_valve_or_fluid_topic(topic_context):
        return _generate_valve_fallback_code(
            scene_index, reviewed, planned, duration, language,
        )

    title_text = reviewed.get("chapter") or planned.get("chapter") or f"Scene {scene_index}"
    profile = language_profile(language)
    title_clean = title_text.replace("'", "\\'").replace('"', '\\"').replace("\n", " ")

    obj_text = (
        reviewed.get("objective")
        or reviewed.get("text")
        or planned.get("objective")
        or planned.get("text")
        or "Key Conceptual Point"
    )
    obj_clean = obj_text.replace("'", "\\'").replace('"', '\\"').replace("\n", " ")

    class_name = f"FallbackCardScene{scene_index}"
    dur = max(3.0, float(duration or 6.0))

    code = f'''from manim import *

class {class_name}(Scene):
    def construct(self):
        glow = Circle(radius=3.5, color=BLUE_E, fill_opacity=0.1, stroke_opacity=0)
        self.add(glow)

        card = RoundedRectangle(corner_radius=0.2, width=10.0, height=4.5, color=BLUE_C)
        card.set_fill(color="#060810", opacity=0.85)
        card.set_stroke(width=3)

        title = Text("{title_clean[:50]}", font="{profile.font}", font_size=32, color=WHITE)
        title.next_to(card.get_top(), DOWN, buff=0.4)

        line = Line(start=card.get_left() + RIGHT*0.5, end=card.get_right() + LEFT*0.5, color=BLUE_D, stroke_width=1.5)
        line.next_to(title, DOWN, buff=0.3)

        body = Text("{obj_clean[:90]}", font="{profile.font}", font_size=24, color=LIGHT_GREY, line_spacing=1.2)
        body.next_to(line, DOWN, buff=0.4)

        group = VGroup(card, title, line, body)
        group.move_to(ORIGIN)

        self.play(FadeIn(group, scale=0.95), run_time=1.2)
        self.play(glow.animate.scale(1.15), run_time=max(1.0, {dur:.2f} - 1.7))
        self.play(FadeOut(group, scale=0.95), run_time=0.5)
'''
    return code, class_name


def _generate_valve_fallback_code(
    scene_index: int,
    reviewed: dict,
    planned: dict,
    duration: float,
    language: str,
) -> tuple[str, str]:
    """Return a small, animated valve cross-section for emergency recovery.

    A failed valve scene should still teach the apparatus.  This deliberately
    uses only reliable 2D primitives and a few object-preserving animations;
    it is not a second generation path or a fluid simulation.
    """
    context = " ".join(
        str(value or "")
        for source in (reviewed, planned)
        for value in source.values()
        if isinstance(value, (str, int, float))
    ).lower()
    if any(token in context for token in ("closed", "shut", "stop", "90")):
        state = "closed"
    elif any(token in context for token in ("partial", "restrict", "45", "narrow")):
        state = "partial"
    else:
        state = "open"

    title_text = reviewed.get("chapter") or planned.get("chapter") or "Valve flow"
    title_clean = str(title_text).replace("'", "\\'").replace('"', '\\"').replace("\n", " ")
    profile = language_profile(language)
    class_name = f"FallbackValveScene{scene_index}"
    rotate_angle = {"open": "0", "partial": "PI / 4", "closed": "PI / 2"}[state]
    flow_color = "BLUE_C" if state == "open" else "YELLOW_C" if state == "partial" else "RED_C"
    flow_opacity = "1.0" if state != "closed" else "0.55"
    code = f'''from manim import *

class {class_name}(Scene):
    def construct(self):
        pipe_top = Line(LEFT * 6 + UP * 1.25, RIGHT * 6 + UP * 1.25, color=GREY_B, stroke_width=6)
        pipe_bottom = Line(LEFT * 6 + DOWN * 1.25, RIGHT * 6 + DOWN * 1.25, color=GREY_B, stroke_width=6)
        housing = RoundedRectangle(width=3.2, height=2.8, corner_radius=0.35,
                                   color=GREY_A, fill_color=GREY_E, fill_opacity=0.25)
        ball = Circle(radius=1.05, color=GREY_A, fill_color=GREY_B, fill_opacity=0.95)
        bore = Rectangle(width=1.9, height=0.5, color=BLUE_A, fill_color=BLUE_C,
                         fill_opacity=0.9, stroke_width=2)
        assembly = VGroup(ball, bore)
        flow = VGroup(*[
            Arrow(LEFT * 5.5 + UP * y, LEFT * 3.3 + UP * y,
                  color={flow_color}, stroke_width=4, buff=0, tip_length=0.16)
            for y in (-0.75, -0.25, 0.25, 0.75)
        ])
        flow.set_opacity({flow_opacity})
        title = Text('{title_clean[:50]}', font='{profile.font}', font_size=30, color=WHITE)
        title.to_edge(UP, buff=0.45)
        self.play(Create(VGroup(pipe_top, pipe_bottom, housing)), Write(title), run_time=1.0)
        self.play(FadeIn(assembly), FadeIn(flow), run_time=1.0)
        self.play(assembly.animate.rotate({rotate_angle}, about_point=ORIGIN), run_time=2.0)
'''
    if state == "closed":
        code += """        self.play(flow.animate.set_color(RED_C).shift(RIGHT * 0.65), run_time=1.8)
        self.play(Indicate(ball, color=RED_C), run_time=1.2)
        self.play(flow.animate.set_opacity(0.22), run_time=1.3)
"""
    elif state == "partial":
        code += """        self.play(flow.animate.set_color(YELLOW_C).shift(RIGHT * 0.75), run_time=1.8)
        self.play(Indicate(bore, color=YELLOW_C), run_time=1.2)
        self.play(flow.animate.shift(RIGHT * 0.55), run_time=1.4)
"""
    else:
        code += """        self.play(flow.animate.shift(RIGHT * 1.1), run_time=1.8)
        self.play(flow.animate.shift(LEFT * 0.9), run_time=1.6)
        self.play(Indicate(bore, color=BLUE_C), run_time=1.2)
"""
    return code, class_name


def apply_timing_flags(ws, index, report: dict, audio_duration, vcfg) -> None:
    """Fold the duration-sync sidecar into the scene QA report."""
    try:
        path = ws.scene_timing(index)
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return

    pad = float(data.get("pad_seconds") or 0.0)
    anim = float(data.get("animation_seconds") or 0.0)
    target = float(data.get("target_seconds") or (audio_duration or 0.0))
    report["pad_seconds"] = round(pad, 2)
    report["animation_seconds"] = round(anim, 2)
    report["target_seconds"] = round(target, 2)

    max_pad = getattr(vcfg, "max_tail_pad_seconds", 0.75)
    if pad > max_pad:
        report["static_end_padding"] = True
        report.setdefault("flags", []).append(visual_qa.FLAG_STATIC_END_PADDING)
    if target > 0 and anim < target * 0.6:
        report.setdefault("flags", []).append(visual_qa.FLAG_AV_DRIFT)
    report["flags"] = sorted(set(report.get("flags", [])))
