"""Small, verified construction recipes for recurring teaching visuals.

Recipes are prompt guidance, not templates injected into generated code.  Each
scene receives at most one relevant pattern so the animation model retains room
to compose a lesson around its own storyboard direction.
"""

from __future__ import annotations

from typing import Iterable, Optional


def _context(scene_text: object, storyboard_entry: Optional[dict]) -> str:
    entry = storyboard_entry or {}
    values = [scene_text]
    values.extend(entry.get(key, "") for key in (
        "learning_goal", "key_concept", "visual_metaphor", "primary_motion",
        "primary_objects", "on_screen_text",
    ))
    return " ".join(str(value or "") for value in values).lower()


def select_visual_recipe(
    scene_text: object,
    storyboard_entry: Optional[dict] = None,
    domain_tags: Optional[Iterable[str]] = None,
) -> Optional[str]:
    text = _context(scene_text, storyboard_entry)
    tags = {str(tag).lower() for tag in (domain_tags or [])}
    if any(token in text for token in (
        "two-panel", "two panel", "side-by-side", "side by side",
        "compare panels", "input and output", "equation and diagram",
        "before and after", "left and right panel",
    )):
        return "two_panel_comparison"
    if any(token in text for token in ("cramer", "determinant", "matrix", "ax=b")):
        return "structured_matrix"
    if any(token in text for token in (
        "complex plane", "complex number", "real and imaginary", "modulus",
        "argument of z", "multiply complex", "argand diagram",
    )):
        return "complex_plane"
    if any(token in text for token in (
        "bar chart", "line chart", "histogram", "scatter plot",
        "data visualization", "distribution chart", "frequency chart",
    )):
        return "chart"
    if any(token in text for token in (
        "graph transformation", "transform the graph", "translate graph",
        "stretch graph", "reflect graph", "phase shift", "function transformation",
    )):
        return "graph_transform"
    if any(token in text for token in (
        "tube fitting", "tubing fitting", "compression fitting",
        "front ferrule", "rear ferrule", "two-ferrule", "double ferrule",
    )):
        return "tube_fitting_cutaway"
    if "valve" in text or any(token in text for token in ("fluid flow", "pipe flow")):
        return "valve_flow"
    if "electricity" in tags or any(token in text for token in ("circuit", "current", "voltage", "resistor")):
        return "circuit"
    if "waves" in tags or any(token in text for token in ("wave", "wavelength", "amplitude", "oscillation")):
        return "wave_graph"
    if "mechanics" in tags or any(token in text for token in ("force", "free-body", "acceleration", "velocity vector")):
        return "force_vector"
    if "calculus" in tags or any(token in text for token in ("tangent", "gradient", "derivative", "function graph")):
        return "graph_tangent"
    return None


_RECIPES = {
    "structured_matrix": """VERIFIED VISUAL RECIPE — STRUCTURED MATRIX / DETERMINANT
- Import `from visual_primitives import *`. Build matrices only with
  `matrix_label([['a', 'b'], ['c', 'd']], color=..., font_size=..., gap=...)`.
- Build quotients only with `fraction_label('Dx', 'D', color=..., font_size=...)`.
- To explain column replacement, create a changed matrix with the same helper,
  then use `Transform(original_matrix, changed_matrix)`. To highlight a cell,
  use `SurroundingRectangle(matrix.cells[index], ...)`; never use `.rows`,
  `.columns`, `.entries`, bracket Text glyphs, or a hand-made table.
- Pair determinant algebra with a NumberPlane/parallelogram only when it makes
  the area or line-intersection meaning visible.
""",
    "graph_tangent": """VERIFIED VISUAL RECIPE — GRAPH AND TANGENT
- Use `Axes(x_range=..., y_range=..., x_length=..., y_length=..., axis_config=...)`
  and `axes.plot(lambda x: ..., x_range=...)`. Place objects with `axes.c2p(...)`.
- Show the graph first, then reveal one point, a short secant/tangent, and a
  readable value or slope label. Keep the axes and curve persistent while the
  point or tangent changes; do not access a nonexistent `axes.grid` attribute.
- Use one purposeful Transform or MoveAlongPath, not a static graph plus prose.
""",
    "complex_plane": """VERIFIED VISUAL RECIPE — COMPLEX PLANE
- Import `from visual_systems import complex_point_data, build_complex_plane`.
  Build the real/imaginary axes, one vector, and optional projection guides
  from the same complex value so the geometry and labels cannot drift apart.
- Show the point, real component, imaginary component, modulus, and argument
  only when each one advances the teaching objective. Keep the vector attached
  to the origin and transform it for multiplication/rotation instead of
  deleting the plane and drawing an unrelated replacement.
- Stay in 2D. Use a small `ValueTracker` only for a genuinely explanatory
  rotation or scale sweep; do not add ambient camera rotation or dense point
  clouds.
""",
    "chart": """VERIFIED VISUAL RECIPE — BOUNDED CHART COMPOSER
- Import `from visual_systems import build_chart_data, build_bar_chart, build_line_chart` and
  validate the small dataset before constructing geometry. Keep at most 8
  categories and 2 aligned series; use the returned scale so zero, signs,
  units, and relative magnitudes remain honest.
- Build one stable `ChartData` object and one chart group. Reveal bars or lines
  in data order, then transform only the values that the narration compares;
  do not rebuild the axes or make a separate chart for every sentence.
- Keep category labels, values, and units distinct. Use `Text` for short labels
  and let the voice explain context; never replace a measured relationship with
  decorative percentages or unsupported metrics.
""",
    "graph_transform": """VERIFIED VISUAL RECIPE — GRAPH TRANSFORMATION
- Import `from visual_systems import build_graph_pair, transformed_function`.
  Plot the source and transformed functions on one stable `Axes` instance with
  an explicit domain; use `g(x) = sy*f((x-tx)/sx)+ty` so each shift, stretch,
  reflection, and vertical change is mathematically auditable.
- Keep the source curve dimly visible while the target curve changes. Animate
  one parameter at a time and connect it to the visible point/graph response;
  preserve both curves and the axes across the comparison.
- Use a continuous tracker only for a parameter sweep that teaches the
  transformation. Otherwise use a short, object-preserving Transform and a
  settled comparison frame.
""",
    "force_vector": """VERIFIED VISUAL RECIPE — FORCE / VECTOR DIAGRAM
- Establish the body and reference axes first. Draw each force with
  `Arrow(start=..., end=..., color=..., buff=0)` and place its short label next
  to the arrowhead. Keep forces attached to the body they act on.
- Change one causal quantity at a time: force arrow -> acceleration arrow ->
  motion/graph response. Never put an action-reaction pair on one body.
""",
    "circuit": """VERIFIED VISUAL RECIPE — CIRCUIT AND CURRENT
- Build the circuit from `Line`, `Circle`, `Rectangle`, and short `Text` labels;
  group its wires/components with `VGroup`. Use `Arrow` or a moving dot only to
  make current direction visible after the closed path is established.
- Keep voltage, current, and component labels separate and stable. A parameter
  change should visibly change the circuit state or a linked readout/graph.
""",
    "wave_graph": """VERIFIED VISUAL RECIPE — WAVE MOTION
- Use `Axes` plus `axes.plot(lambda x: np.sin(x), ...)` after `import numpy as np`.
  Mark amplitude and wavelength with `DashedLine`/`Line` and short labels.
- Animate phase or one highlighted point only when it explains propagation;
  preserve the axes and reference equilibrium line across the comparison.
""",
    "valve_flow": """VERIFIED VISUAL RECIPE — VALVE / FLOW
- Build a pipe from two thick `Line` objects, its housing from a
  `RoundedRectangle`, and the valve element from a `Circle`/`Rectangle` group.
- Use 2–4 `Arrow` flow indicators. Rotate the valve element to show open,
  partial, or closed states, then change the flow arrows to show the consequence.
  Keep the apparatus on screen while the state changes.
""",
    "tube_fitting_cutaway": """VERIFIED VISUAL RECIPE — TUBE-FITTING CUTAWAY
- In true 3D, keep one stable assembly axis and preserve the same named tube,
  body, nut, front ferrule, rear ferrule, stop, and thread cues across exploded,
  insertion, pull-up, and inspection states. Move parts along the axis; do not
  rebuild the assembly from unrelated geometry between steps.
- Use at most one low-resolution `Surface` as translucent enclosing geometry.
  Keep internal parts opaque and high-contrast. Use a few static
  `ParametricFunction` loops/helixes and short `Line3D` profile cues for rings,
  ferrules, and bounded helical thread cues; do not build a dense threaded mesh.
- Without supplied thread dimensions, the helix is representative. Never claim
  inspection-grade CAD, exact engagement, or metrology accuracy. Use detail to
  clarify order and contact, not to imply unsupported tolerances.
- Stage only one mechanism change per beat: full insertion to the stop, external
  nut travel, internal ferrule seating/grip, then the approved inspection point.
  Hold the final verification view with a stationary camera.
""",
    "two_panel_comparison": """VERIFIED VISUAL RECIPE — TWO-PANEL COMPOSITOR
- Import `from visual_systems import build_two_panel_layout, focus_panel, restore_panel_focus, link_panel_objects`.
- Use `layout = build_two_panel_layout(orientation='left_right'|'top_bottom', panel_a_title=..., panel_b_title=...)`
  for side-by-side comparison. Exactly two panels in 16:9 safe frame.
- Place panel content inside layout.panel_a.content or layout.panel_b.content.
- Focus one panel with `focus_panel(layout, 0|1)` and restore with `restore_panel_focus(layout)`.
- Use `link_panel_objects(source, target)` when transforming an object between panels to preserve object identity.
- Avoid panels when a single focused representation teaches better.
""",
}


def build_visual_recipe_section(
    scene_text: object,
    storyboard_entry: Optional[dict] = None,
    domain_tags: Optional[Iterable[str]] = None,
) -> str:
    """Return one concise prompt section, or an empty string when none fits."""
    recipe = select_visual_recipe(scene_text, storyboard_entry, domain_tags)
    return _RECIPES.get(recipe, "")
