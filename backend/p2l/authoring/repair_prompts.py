"""Prompt builders for compile-error repair of an existing scene."""

from __future__ import annotations
from typing import Optional
from p2l.core.domain_guidance import build_a_level_math_section, build_a_level_physics_section, build_domain_repair_section, normalize_tags
from p2l.core.learning_profiles import normalize_curriculum_profile
from p2l.core.language_config import build_language_prompt_guidance
from p2l.authoring.visual_recipe_catalog import build_visual_recipe_section
from p2l.authoring.generation_prompts import _NARRATIVE_ROLE_NOTES, _camera_policy_kind, _dimension_of, _format_beats, _structured_math_contract, _topic_guidance_block


def _repair_camera_contract(
    current_code: str,
    scene_intent: Optional[dict],
) -> str:
    """Mirror generation camera policy without changing an existing scene base."""
    if scene_intent:
        dimension = _dimension_of(scene_intent)
        policy = _camera_policy_kind(dimension, scene_intent)
    elif "MovingCameraScene" in current_code:
        policy = "moving_2d"
    elif "ThreeDScene" in current_code:
        policy = "moving_3d" if "move_camera" in current_code else "fixed_3d"
    else:
        policy = "fixed_2d"

    invariant = (
        "Keep the same base class: a Scene stays a Scene; a MovingCameraScene stays "
        "a MovingCameraScene; a ThreeDScene stays a ThreeDScene."
    )
    if policy == "moving_2d":
        return (
            f"{invariant}\n"
            "The planned 2D camera move is part of the explanation: preserve "
            "self.camera.frame.animate, its saved state, the focal object, safe padding, "
            "and rate_func=ease_in_out_sine. Preserve exact restoration with "
            "Restore(self.camera.frame), when present. Keep it a camera-only beat with "
            "a brief source hold and destination settle; do not add extra camera moves."
        )
    if policy == "moving_3d":
        return (
            f"{invariant}\n"
            "Preserve at most ONE justified move_camera reorientation and the spatial "
            "orientation cues. Keep it a camera-only beat with a brief source hold, "
            "rate_func=ease_in_out_sine, and a stable destination settle. Never use "
            "self.camera.frame or ambient camera rotation."
        )
    if policy == "fixed_3d":
        return (
            f"{invariant}\n"
            "Preserve ONE fixed camera orientation. DO NOT use self.camera.frame, "
            "move_camera, or ambient camera rotation."
        )
    return (
        f"{invariant}\n"
        "Preserve the fixed 2D camera. DO NOT use self.camera.frame; repair the "
        "objects rather than introducing camera motion."
    )


def _repair_error_guidance(error_message: str) -> str:
    """Return only the known fix relevant to this compile failure.

    The old repair prompt sent a catalog of every historical error on every
    retry. Routing one exact hint keeps the repair model focused and removes a
    large fixed token cost from the slow path.
    """
    error = (error_message or "").lower()
    hints = []

    def add_if(tokens, guidance):
        if any(token in error for token in tokens):
            hints.append(guidance)

    add_if(("np.pi", "has no attribute 'pi'"),
           "Replace np.PI with Manim's PI (or numpy's lowercase np.pi).")
    add_if(("axis_color",),
           "Delete axis_color; use axis_config={'color': ...} or set_color afterward.")
    add_if(("include_axes", "include_numbers", "n_points", "num_tips",
            "derivative_line_color", "rx_range", "about_edge", "stroke_width",
            "unexpected keyword argument 'x_range'"),
           "Delete the rejected keyword; do not guess a replacement constructor keyword.")
    add_if(("transparent",),
           "TRANSPARENT is unavailable; use fill_opacity=0 or stroke_opacity=0.")
    add_if(("cyan", "amber", "magenta", "lime", "orange_d", "silver", "gray"),
           "Use a verified Manim color such as TEAL_C, BLUE_D, GOLD_A, PINK, ORANGE, or a #RRGGBB string.")
    add_if(("name 'right'", 'name "right"'),
           "Use the uppercase Manim direction constant RIGHT.")
    add_if(("list' object has no attribute 'add", 'list" object has no attribute "add'),
           "Use list.append(item), or create a set only when uniqueness is required.")
    add_if(("ease_out_cubic", "ease_in_cubic", "ease_in_out_cubic"),
           "Qualify easing through rate_functions, e.g. rate_functions.ease_out_cubic.")
    add_if(("make_box", "checkmark", "math_label", "fraction_label", "radical_label",
            "vector_label", "matrix_label", "numeric_readout", "visual_primitives"),
           "Import the existing helper with `from visual_primitives import *`; do not recreate it. "
           "Use matrix_label(rows, color=..., font_size=..., gap=...) and "
           "fraction_label(numerator, denominator, color=..., font_size=..., gap=...); "
           "do not invent label_text, left_bracket, entries, or rows= keywords.")
    add_if(("imagemobject", "svgmobject"),
           "Remove the external file dependency and rebuild the same visual from Manim geometry.")
    add_if(("add_coordinate_labels",), "Replace add_coordinate_labels with add_coordinates.")
    add_if(("scale_in_place",), "Replace scale_in_place with .scale(...).")
    add_if(("clone",), "Use mobject.copy() instead of the unsupported .clone() method.")
    add_if(("linalg_norm",), "Use numpy.linalg.norm(...), not the nonexistent numpy.linalg_norm(...).")
    add_if(("make_smooth_cubic",), "Use VMobject.set_points_smoothly(...) or set_points_as_corners(...); make_smooth_cubic is not a Manim Community API.")
    add_if(("indexerror", "list index out of range"), "Do not assume a group has a child at that index; preserve the visible object and use a named mobject or a checked child index.")
    add_if(("but 3 were given", "takes 2 positional arguments"), "Use the verified constructor signature with named start/end points and remove the extra positional argument; do not guess a new API.")
    add_if(("nameerror", "is not defined"),
           "Define each referenced mobject before its first use; preserve the existing object identity across transforms.")
    add_if(("index 0 is out of bounds", "source mobject's points were emptied"),
           "Do not nest a Transform source inside its target. Cache geometry before the transform or use an independent copy in the target.")
    add_if(("invalid syntax", "unexpected character after line continuation"),
           "Remove LaTeX/backslash syntax from Text and rewrite the expression as plain typed maths.")
    add_if(("timeout", "compilation exceeded"),
           "Reduce to one small reactive family, shorten sweeps, and cap Surface resolution at (12, 12).")

    if not hints:
        hints.append(
            "Fix the exact final exception and failing line. Remove an unsupported "
            "argument or replace the failing construct with the nearest verified API; "
            "do not make unrelated changes."
        )
    return "12a. ERROR-SPECIFIC FIX:\n    " + "\n    ".join(hints)


def _build_fix_prompt(
    current_code: str,
    error_message: str,
    class_name: str,
    domain_tags: Optional[list] = None,
    scene_intent: Optional[dict] = None,
    curriculum_profile: str = "general",
    language: str = "en",
) -> str:
    """Repair prompt, carrying the SAME domain routing the scene was generated with.

    Without it a repair sees only code and a traceback, and the cheapest way to
    make a broken domain visual compile is to delete the domain visual. The
    scene's guidance and intent are what make "preserve the explanation"
    actionable rather than aspirational.
    """
    intent_block = ""
    if scene_intent:
        goal = scene_intent.get("learning_goal") or scene_intent.get("key_concept")
        metaphor = scene_intent.get("visual_metaphor")
        motion = scene_intent.get("primary_motion")
        role = scene_intent.get("narrative_role") or "standalone"
        continuity = scene_intent.get("continuity_mode") or "varied"
        lines = [f"- {k}: {v}" for k, v in (
            ("Learning goal", goal), ("Visual metaphor", metaphor),
            ("Primary motion", motion)) if v]
        for label, value in (
            ("Opening state", scene_intent.get("opening_state")),
            ("Ending state", scene_intent.get("ending_state")),
            ("Dimension", scene_intent.get("dimension")),
            ("Camera plan", scene_intent.get("camera_plan")),
        ):
            if value:
                lines.append(f"- {label}: {value}")
        beats = scene_intent.get("visual_beats") or []
        if beats:
            lines.append("- Successful timed visual beats to preserve:\n" + _format_beats(beats))
        if role != "standalone":
            role_note = _NARRATIVE_ROLE_NOTES.get(role)
            if role_note:
                lines.append(f"- Narrative role ({role}): {role_note}")
        if continuity == "cumulative":
            lines.append(
                "- Continuity mode: cumulative — this scene is part of ONE evolving "
                "visual world; keep carrying/transforming the same objects, do not "
                "reset to a fresh unrelated visual just to fix the error"
            )
        if (scene_intent.get("scene_kind") or "explanation") == "worked_problem":
            lines.append(
                "- Scene kind: WORKED PROBLEM — this scene stages a calculation "
                "(given -> asked -> choose -> substitute -> solve -> answer). KEEP "
                "the diagram on screen, KEEP the numbers transforming from the "
                "diagram into the equation (TransformFromCopy), and KEEP the answer "
                "returning to the diagram with its units. Flattening the working "
                "into a static wall of algebra, or dropping the diagram, is a "
                "FAILED repair even if it compiles. The equation on screen is "
                "REQUIRED here and is not a 'text slide'."
            )
        colors = scene_intent.get("semantic_colors") or []
        color_pairs = [f"{c['concept']}={c['color']}" for c in colors
                      if isinstance(c, dict) and c.get("concept") and c.get("color")]
        if color_pairs:
            lines.append(f"- Semantic colors to keep using: {', '.join(color_pairs)}")
        if lines:
            intent_block = (
                "\nWHAT THIS SCENE IS TEACHING (preserve this — it is the point of the scene):\n"
                + "\n".join(lines) + "\n"
            )

    domain_block = ""
    if domain_tags and normalize_tags(domain_tags) != ["general"]:
        domain_block = (
            "\n" + build_domain_repair_section(domain_tags)
            + "\n\nUse the guidance above to keep the repaired scene FAITHFUL to its "
              "subject — it is the same guidance the scene was written against.\n"
        )

    # A compile TIMEOUT is not a code error — the generic "fix the error" framing
    # below leads the model to make arbitrary unrelated edits, since nothing is
    # actually broken syntactically. Give it the real, actionable cause instead:
    # a render that is too slow, almost always excess 3D mesh density.
    a_level_math_block = build_a_level_math_section(
        (scene_intent or {}).get("a_level_math_topic")
    )
    if a_level_math_block:
        a_level_math_block = (
            "\n" + a_level_math_block
            + "\nPreserve this exact syllabus skill while repairing the code.\n"
        )

    a_level_physics_block = ""
    if normalize_curriculum_profile(curriculum_profile) == "aqa_a_level_physics":
        a_level_physics_block = build_a_level_physics_section(
            (scene_intent or {}).get("a_level_physics_topic")
        )
    if a_level_physics_block:
        a_level_physics_block = (
            "\n" + a_level_physics_block
            + "\nPreserve this exact AQA Physics topic and physical meaning while repairing the code.\n"
        )

    if "Timeout: compilation exceeded" in (error_message or ""):
        timeout_block = """
THIS IS A RENDER-SPEED TIMEOUT, NOT A CODE ERROR (the code is syntactically fine
— it is simply too slow to render within the time budget). Do NOT make unrelated
edits. Reduce render cost with ONE of, in order of preference:
1. If this is a ThreeDScene: cut every Surface(...) resolution to (12, 12) or
   lower (a high resolution like (32, 32)+ multiplies quad count and is the
   single most common cause of a 3D timeout on this renderer).
2. Reduce the number of distinct 3D solids on screen at once, or simplify their
   geometry (fewer Cube/Sphere/Surface instances, smaller Line3D groups).
3. If the scene's spatial structure is not actually essential to the concept,
   convert it to the flat/layered 2.5D equivalent (set_z_index + scale/opacity)
   described in the DIMENSION guidance below — this is the most reliable fix
   when 3D was not truly necessary for this concept.
Keep every other line of the code, the teaching intent, and the visual beats
unchanged — this is a performance fix, not a rewrite.
"""
    else:
        timeout_block = ""

    repair_camera_rules = _repair_camera_contract(current_code, scene_intent)
    repair_error_guidance = _repair_error_guidance(error_message)
    language_guidance = build_language_prompt_guidance(language)
    topic_guidance_block = _topic_guidance_block(
        (current_code,),
        scene_intent,
        heading="TOPIC-SPECIFIC VISUAL CONTRACT (preserve while repairing)",
    )
    structured_math_block = _structured_math_contract(
        current_code, scene_intent
    )
    visual_recipe_section = build_visual_recipe_section(
        current_code, scene_intent, domain_tags
    )
    engagement_repair_rule = ""
    if scene_intent and (
        (scene_intent.get("narrative_role") or "standalone") != "standalone"
        or scene_intent.get("visual_beats")
    ):
        engagement_repair_rule = (
            "- Preserve any prediction, delayed reveal, insight hold, and visual "
            "callback already encoded in the storyboard; do not reveal the "
            "conclusion earlier.\n"
        )

    return f"""The following Manim code failed to compile with an error. Please fix the code.
{intent_block}{domain_block}{a_level_math_block}{a_level_physics_block}{timeout_block}
{language_guidance}
{topic_guidance_block}
{visual_recipe_section}
{structured_math_block}

CURRENT CODE:
```python
{current_code}
```

ERROR MESSAGE:
```
{error_message}
```

PRESERVE THE LESSON — this is a REPAIR, not a rewrite:
1. Make the SMALLEST technical fix that resolves the error.
2. KEEP the lesson goal, the visual metaphor, the object relationships, the
   intended visual beats, AND the scene's dimensionality choice (2D / 2.5D layered
   / true 3D). Keep every transformation, flow and continuous motion that was valid.
2b. Preserve visual finish: background treatment, semantic colors, stroke/fill hierarchy,
   depth, negative space, and equation motion; remove only a broken finish construct.
3. DO NOT "fix" the error by deleting the animation. Collapsing the scene into a
   static text slide, a generic rectangle/card layout, or an unrelated
   box-and-arrow diagram counts as a FAILED repair even if it compiles.
4. If one construct is genuinely broken, replace it with the nearest equivalent
   that preserves the same meaning and motion — do not drop the beat entirely.
   Do NOT downgrade a ThreeDScene to flat 2D unless the 3D itself is what broke.

TEACHING-FIRST REPAIR GATE:
- Preserve the cause-to-effect evidence chain and the order in which the learner
  sees setup, change, consequence, and inference.
{engagement_repair_rule}- A replacement construct must still make the same relationship observable.
- Do not compensate for a technical simplification with decorative effects or camera motion.
- The repaired ending must still visibly answer the learning objective.

TECHNICAL RULES:
5. Keep the exact class name `{class_name}`.
6. {repair_camera_rules}
7. NEVER create empty Text or Paragraph objects
8. NEVER use MathTex, Tex, or LaTeX. Convert equations/symbols to Text or the
   existing lightweight math helpers; preserve a valid formula's structure and role.
   If the structured-math contract above applies, replace any hand-built primary
   matrix/fraction layout with the named helper instead of merely resizing it.
9. Built-in color variants (BLUE_D, TEAL_C, GOLD_A, ...) and hex codes are allowed.
10. Allowed animations: Write, Create, DrawBorderThenFill, FadeIn/FadeOut (incl.
    shift=), GrowFromCenter, Transform, ReplacementTransform, TransformFromCopy,
    AnimationGroup, LaggedStart, Succession, Indicate, Circumscribe, Flash,
    ShowPassingFlash, GrowArrow, MoveAlongPath, Rotate, and .animate.
11. A SINGLE ValueTracker driving a FEW always_redraw() mobjects is allowed (see
    CONTROLLED CONTINUOUS MOTION in the vocabulary) — if the scene already uses
    this pattern correctly, PRESERVE it; do not flatten it to static geometry
    just because a tracker is present. Only remove it if the tracker/redraw
    itself is the broken part (e.g. a raw add_updater, a callback, more than
    one tracker, or a lambda referencing something other than one tracker's
    .get_value()) — in that case replace with the narrow verified pattern or a
    discrete Transform/MoveAlongPath equivalent, never delete the relationship
    outright. DO NOT introduce raw add_updater, callbacks, event handlers,
    external assets, or any untested API.
12. If the error is "object has no attribute X" or "unexpected keyword argument
    X", the previous attempt INVENTED an API that does not exist. Replace it with
    a construct you are certain of — do not guess a second name. For Axes, the
    real methods are: plot, plot_parametric_curve, c2p, p2c, i2gp, get_area,
    get_riemann_rectangles, get_graph_label, get_axis_labels, get_vertical_line,
    get_secant_slope_group. For an unknown kwarg, drop it and set the property
    after construction instead.
12b. `DashedCircle` does not exist; replace it with
    `DashedVMobject(Circle(...))`. `CurvedArrow` must receive both start_point
    and end_point, either as its first two positional arguments or as named
    arguments.
{repair_error_guidance}
13. Verified 3D API (if this is a ThreeDScene): set_camera_orientation(phi=,theta=),
    move_camera(phi=,theta=,run_time=) only when rule 6 preserves a planned single
    reorientation, ThreeDAxes, axes.c2p(x,y,z), Line3D (prefer over Arrow3D), Cube,
    Sphere, Surface, Rotate(obj, angle=, axis=). No ambient rotation, no updaters.
    For 3D text use plain Text + self.add_fixed_in_frame_mobjects(label).

RESPONSE FORMAT (JSON):
{{
  "content": "complete fixed Python code here",
  "class_name": "{class_name}",
  "fix_explanation": "brief explanation of what was fixed"
}}

Respond ONLY with valid JSON."""
