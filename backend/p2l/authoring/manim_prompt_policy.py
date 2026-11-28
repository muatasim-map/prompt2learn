"""Pure teaching and timing policy for generated Manim scenes.

This module owns the reasoning rules that turn a narrated scene into a bounded
visual argument. It intentionally knows nothing about LLM providers, response
schemas, retries, files, or rendering. ``manim_generator`` composes this policy
with curriculum and scene context, then handles generation and repair.

Keep this module pure: its two builders should remain deterministic functions of
their arguments so prompt behavior is easy to test without API calls.
"""

from __future__ import annotations

from typing import Optional, Sequence


PROMPT_POLICY_VERSION = "2026-09-insight-engagement-v11"


MATH_DOMAIN_TAGS = frozenset({
    "algebra",
    "calculus",
    "geometry",
    "linear_algebra",
    "probability_statistics",
})


PHYSICS_DOMAIN_TAGS = frozenset({
    "mechanics",
    "waves",
    "electricity",
    "magnetism",
    "optics",
    "thermal",
    "quantum_nuclear",
    "astrophysics",
})


def _complexity_scope(duration: float) -> str:
    """Return the maximum conceptual object budget for a scene duration."""
    if duration <= 8:
        return "one visual system and at most 3 core teaching objects"
    if duration <= 15:
        return "one visual system and at most 4 core teaching objects"
    return "one visual system and at most 5 core teaching objects"


def build_core_reasoning_contract(
    audio_duration: Optional[float],
    domain_tags: Optional[Sequence[str]] = None,
) -> str:
    """Build the decision protocol that precedes Manim implementation."""
    duration = float(audio_duration) if audio_duration and audio_duration > 0 else 7.0
    scope = _complexity_scope(duration)

    normalized_tags = set(domain_tags or ())
    math_gate = ""
    if MATH_DOMAIN_TAGS.intersection(normalized_tags):
        probability_rule = ""
        if "probability_statistics" in normalized_tags:
            probability_rule = (
                " Keep probability regions, sample spaces, frequencies, and "
                "distribution parameters consistent."
            )
        math_gate = f"""
- Mathematics: keep notation and domains (including domain restrictions), sign conventions, axis scales,
  coordinate systems, transformations, and invariants consistent. Preserve the
  identity and position of important expressions through each derivation step;
  connect symbolic claims to their graphical or geometric meaning and spot-check any plotted or computed value.{probability_rule}"""

    physics_gate = ""
    if PHYSICS_DOMAIN_TAGS.intersection(normalized_tags):
        physics_gate = """
- Physics: establish the physical system, relevant bodies, reference frame,
  assumptions, sign convention, and governing law before animating. Keep vector
  directions, units and dimensions, scales, and conservation laws consistent.
  Distinguish a conceptual model from a physically literal representation.
  Animate cause and effect explicitly: force to acceleration, field to motion,
  parameter change to graph response, or energy transfer to system-state change.
  Action-reaction forces belong on different bodies, never one free-body diagram."""

    return f"""CORE GENERATION CONTRACT (reason silently before writing code)
0. TEACHING-FIRST CINEMATIC STANDARD
- Cinematic means directed attention and timed evidence, not spectacle.
- Ask what the learner understands because it exists or moves; if there is no
  precise answer, delete it.
- Use one chain: question -> setup -> intervention -> observed consequence -> inference.
  Show evidence before its label or conclusion.
- Atmosphere may support hierarchy but cannot count as a teaching beat.
1. CLAIM-TO-VISUAL EVIDENCE MAP
- Break the narration into claims. For each claim choose the visible cause, change, comparison, measurement, or invariant that makes it understandable.
  Do not merely decorate or restate the claim. Merge claims that share one
  visual beat; omit details that do not advance the learning objective.
2. FRAME AND STATE PLAN
- Decide opening state, ending state, and stable regions before coding. Persistent identity per concept. Group in VGroup and arrange groups before positioning the group. Reframe before adding regions.
- Ownership: After Transform(source, target), source remains the live object. After ReplacementTransform(source, target), target is the live object.
  Never animate the same mobject twice inside one self.play; chain its changes into one .animate expression.
3. TIMELINE LEDGER
- Assign each beat start, end, lead action. For duration arithmetic, one self.play(...) contributes elapsed time once: prefer outer run_time per play and do not sum parallel child animations. Verify ledger against audio.
4. SUBJECT CORRECTNESS GATES
- Apply only the routed subject rules below; do not invent specialist notation,
  apparatus, forces, or equations for a general scene.
{math_gate}
{physics_gate}
5. COMPLEXITY BUDGET AND CAMERA PRESETS
- For this {duration:.2f}s scene use {scope}: one focal idea, one dominant motion. 2D is the default; use 3D/camera motion only when spatial structure explains.
- Select a camera preset (focus_restore, follow_process, reveal_relationship, inspect_orbit, settle_for_conclusion, overview_zoom_in, side_by_side_pan, depth_layer_shift) rather than arbitrary camera code. Name focal object, state purpose, preserve objects during reframing, and end stationary.
- Use two-panel compositor (build_two_panel_layout) only when comparison requires it. Avoid panels/camera motion without explanatory value.
- Reuse mobjects. Avoid dense meshes, per-frame object creation, and unexplanatory motion. Updaters must be narrow and clear every updater after beat.
6. RENDER-EFFICIENT IMPLEMENTATION
- Prefer discrete object-preserving transforms for setup/change/comparison beats.
  For a genuinely continuous dependency, precompute static geometry once and
  update only the smallest dependent mobject; never construct Text, Axes,
  Surface, or a whole VGroup inside an updater/always_redraw callback.
- Keep at most one reactive mobject family and stop it immediately after its
  teaching beat. Use bounded samples and meshes; do not recreate identical
  curves, grids, labels, or guides in multiple states.
- Plain Text changing into closely related text uses TransformMatchingShapes;
  unrelated text uses a clean crossfade. Never point-interpolate different Text
  strings with Transform or ReplacementTransform.
- Keep typography renderable and readable: font_size >= 22, at most 6 Text
  mobjects in the whole scene, and fewer simultaneously visible. Prefer a
  geometric cue, color correspondence, or moving value over another sentence.
7. END-STATE TEST
- The ending must visibly resolve the learning objective while retaining just
  enough of the reasoning trail for the conclusion to be understood."""


def build_motion_contract(audio_duration: Optional[float]) -> str:
    """Build purposeful progression and exact elapsed-time guidance."""
    if audio_duration and audio_duration > 0:
        duration = float(audio_duration)
        beats = max(3, int(round(duration / 2.5)))
        last_beat = max(1.0, duration - 1.5)
        length_line = (
            f"- This scene is EXACTLY {duration:.2f}s. Plan {beats} meaningful visual "
            f"beats spread across it, with the LAST beat starting no later than "
            f"~{last_beat:.1f}s.\n"
            f"- TIME BUDGET (use the TIMELINE LEDGER): total the effective elapsed duration "
            f"of each self.play once, plus intentional self.wait() calls. Parallel animations "
            f"inside one play overlap; do NOT add their child run_time values together. The "
            f"ledger MUST equal {duration:.2f}s, give or take 0.3s. Close a shortfall with another "
            f"meaningful beat, never a long final wait."
        )
    else:
        length_line = (
            "- Plan at least 3 meaningful visual beats spread evenly across "
            "the scene, with run_time totalling the scene's real length."
        )

    return f"""PURPOSEFUL VISUAL PROGRESSION
{length_line}
- Structure: OPENING STATE -> MEANINGFUL TRANSFORMATIONS -> CLEAN ENDING STATE.
  Align each narration claim with a visible change every 2-3 seconds. run_time
  is usually 1.5-4s; OVERLAP related animations in one self.play. Continuous
  does NOT mean frantic, and purposeful pacing still needs breathing room.
- VARY THE RHYTHM: not every beat gets the same run_time — that is what makes a
  scene mechanical. Mix quicker builds (0.5-0.8s) for scaffolding with a
  slower, deliberate reveal (1.5-3s) for the step carrying the idea.
- MOTION HIERARCHY: a beat has a LEAD and a SUPPORTING cast. Give them
  DIFFERENT run_time values in the same self.play — lead slower, labels and
  guides quicker. One thing leads the eye.
- LAND, DON'T STOP DEAD: the most important arrival may use a gentle
  overshoot/settle (rate_functions.ease_out_back, or scale 0.98 -> 1.0). Use it
  on that one arrival, not on everything.
- Scale lag_ratio to the COUNT of items: 2-4 items 0.25-0.35, 8+ items 0.1-0.15.
  A LaggedStart tuned for three items looks broken when handed twelve.
- HOLD THE KEY MOMENT with one deliberate self.wait(0.6-1.0) after the central
  reveal. The distinction: a HOLD follows a meaningful reveal and gives time to
  read it, whereas a FROZEN TAIL is time left over because the animation ran
  out. A scene usually has exactly ONE such hold. Do NOT insert self.wait()
  between beats merely as spacing.
- FORBIDDEN: a long frozen ending, a static text slide, or finishing early and
  padding dead air.
- FINAL self.wait() (after the last animation) must be <= 0.5s; this does not forbid the mid-scene key-moment hold.
  Do NOT pad the END with a long self.wait() to reach the target duration — add a beat instead.
- REFRAME, DON'T PILE UP: when the frame is getting full, shift/scale the
  existing elements to make room, then bring the new object into the space you
  opened. This is the preferred way to avoid overlap.
- MOTION MUST DO EXPLANATORY WORK: process -> flow; relationship -> connect;
  comparison -> align/morph; derivation -> TransformFromCopy; quantity ->
  proportional change. If you cannot say what a movement teaches, delete it."""


__all__ = [
    "MATH_DOMAIN_TAGS",
    "PHYSICS_DOMAIN_TAGS",
    "PROMPT_POLICY_VERSION",
    "build_core_reasoning_contract",
    "build_motion_contract",
]
