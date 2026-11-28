"""Low-level, composition-agnostic Manim building blocks.

These are *optional* helpers the animation model MAY import to write cleaner,
safer scenes. They are deliberately primitive (styled text, nodes/edges,
highlights, chips, bars, safe layout + framing, simple transitions) so they
compose into many different scene designs. They are NOT full-scene templates —
there is intentionally no "flowchart scene" or "comparison scene" class here.

This module is copied into each job's ``code/`` directory at render time and is
imported inside the Manim subprocess, so it must depend only on ``manim`` (never
on the application modules).
"""

from __future__ import annotations

import math
import unicodedata
from typing import Optional

from manim import (
    BLACK,
    BLUE,
    DOWN,
    GREEN,
    GREY,
    LEFT,
    ORANGE,
    PURPLE,
    RED,
    RIGHT,
    UP,
    WHITE,
    YELLOW,
    Arrow,
    Circle,
    Create,
    Dot,
    FadeIn,
    FadeOut,
    Line,
    MarkupText,
    ReplacementTransform,
    RoundedRectangle,
    SurroundingRectangle,
    Text,
    VGroup,
    config,
    smooth,
)

# --------------------------------------------------------------------------- #
# Palette — 10 role families (bright for strokes/labels, deep for fills) plus
# white text and grey structure, all tuned for a pure black canvas. A colour
# keeps its meaning in every scene of every video. The runner snaps any other
# colour a scene uses to the nearest of these (see style_enforcer.py).
# --------------------------------------------------------------------------- #
COLOR_FAMILIES = {
    # role: (bright, deep, meaning)
    "subject":   ("#22D3EE", "#0E7490", "the main object being explained"),
    "result":    ("#4ADE80", "#15803D", "result, correct answer, growth"),
    "force":     ("#FB923C", "#C2410C", "force, change, motion, input"),
    "highlight": ("#FACC15", "#A16207", "the single key thing to look at"),
    "warning":   ("#F87171", "#B91C1C", "warning, error, loss, danger"),
    "context":   ("#A78BFA", "#6D28D9", "context, secondary information"),
    "subject2":  ("#F472B6", "#BE185D", "second subject in a comparison"),
    "structure": ("#60A5FA", "#1D4ED8", "structure, depth, containers"),
    "subject3":  ("#2DD4BF", "#0F766E", "third subject or category"),
    "active":    ("#A3E635", "#4D7C0F", "new or currently active state"),
}
TEXT_COLOR = "#F8FAFC"
AXIS_COLOR = "#6B7280"

# Importable role names, e.g. Circle(color=SUBJECT, fill_color=SUBJECT_DEEP).
SUBJECT, SUBJECT_DEEP = COLOR_FAMILIES["subject"][:2]
RESULT, RESULT_DEEP = COLOR_FAMILIES["result"][:2]
FORCE, FORCE_DEEP = COLOR_FAMILIES["force"][:2]
HIGHLIGHT, HIGHLIGHT_DEEP = COLOR_FAMILIES["highlight"][:2]
WARNING, WARNING_DEEP = COLOR_FAMILIES["warning"][:2]
CONTEXT, CONTEXT_DEEP = COLOR_FAMILIES["context"][:2]
SUBJECT_2, SUBJECT_2_DEEP = COLOR_FAMILIES["subject2"][:2]
STRUCTURE, STRUCTURE_DEEP = COLOR_FAMILIES["structure"][:2]
SUBJECT_3, SUBJECT_3_DEEP = COLOR_FAMILIES["subject3"][:2]
ACTIVE, ACTIVE_DEEP = COLOR_FAMILIES["active"][:2]

PALETTE_HEX = tuple(
    [shade for bright, deep, _ in COLOR_FAMILIES.values() for shade in (bright, deep)]
    + [TEXT_COLOR, AXIS_COLOR]
)  # 22 colours

PALETTE = {
    "bg": BLACK,
    "primary": SUBJECT,
    "secondary": RESULT,
    "accent": FORCE,
    "highlight": HIGHLIGHT,
    "danger": WARNING,
    "muted": AXIS_COLOR,
    "text": TEXT_COLOR,
    "alt": CONTEXT,
}

# Pure black, enforced by the runner for every scene.
DEFAULT_SCENE_BACKGROUND = "#000000"

TYPE_SCALE = {
    "hero": 60,
    "title": 48,
    "section": 36,
    "body": 30,
    "label": 26,
    "caption": 22,
}
MIN_READABLE_FONT_SIZE = TYPE_SCALE["caption"]

# Safe drawing area = frame minus a margin so nothing clips off-screen at 1080p.
SAFE_MARGIN = 0.6


def safe_width() -> float:
    return config.frame_width - 2 * SAFE_MARGIN


def safe_height() -> float:
    return config.frame_height - 2 * SAFE_MARGIN


def set_scene_background(scene, color=DEFAULT_SCENE_BACKGROUND):
    """Apply the shared near-black canvas without adding a background mobject."""
    scene.camera.background_color = color
    return scene


def fit_to_frame(mobject, max_width: float | None = None, max_height: float | None = None):
    """Scale ``mobject`` down (never up) so it stays inside the safe area."""
    max_w = max_width if max_width is not None else safe_width()
    max_h = max_height if max_height is not None else safe_height()
    if mobject.width > max_w:
        mobject.scale_to_fit_width(max_w)
    if mobject.height > max_h:
        mobject.scale_to_fit_height(max_h)
    return mobject


# --------------------------------------------------------------------------- #
# Typography
# --------------------------------------------------------------------------- #


def styled_title(text: str, color=WHITE, font_size: int = TYPE_SCALE["title"]):
    """A short, readable title placed toward the top with a safe margin."""
    title = Text(str(text), color=color, font_size=font_size, weight="BOLD")
    fit_to_frame(title, max_width=safe_width())
    title.to_edge(UP, buff=SAFE_MARGIN)
    return title


def body_text(text: str, color=WHITE, font_size: int = TYPE_SCALE["body"]):
    """A single-line body label, auto-fitted to the safe width."""
    label = Text(str(text), color=color, font_size=font_size)
    fit_to_frame(label, max_width=safe_width())
    return label


def caption(text: str, color=GREY, font_size: int = TYPE_SCALE["caption"]):
    """A small caption anchored near the bottom safe margin."""
    cap = Text(str(text), color=color, font_size=font_size)
    fit_to_frame(cap, max_width=safe_width())
    cap.to_edge(DOWN, buff=SAFE_MARGIN)
    return cap


# --------------------------------------------------------------------------- #
# Lightweight mathematical typography
#
# These helpers intentionally use Pango-backed Text/MarkupText and Manim
# geometry rather than a LaTeX installation. Keep multilingual prose and a
# formula in separate mobjects: that avoids unreliable mixed RTL/LTR layout.
# They are small composable building blocks, not a parser or a scene template.
# --------------------------------------------------------------------------- #


def _required_unicode_text(value, field_name: str = "text") -> str:
    """Normalize text once and fail before Pango receives an empty value."""
    normalized = unicodedata.normalize("NFC", str(value)).strip()
    if not normalized:
        raise ValueError(f"{field_name} must be non-empty")
    return normalized


def _positive_finite(value, field_name: str) -> float:
    """Validate geometry values instead of silently changing their meaning."""
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{field_name} must be a positive finite number")
    return number


class MathLabel(Text):
    """Pango-backed, Unicode-normalized mathematical text without LaTeX."""

    def __init__(self, text: str, color=WHITE, font_size: int = TYPE_SCALE["section"],
                 font: Optional[str] = None):
        options = {"color": color, "font_size": font_size}
        if font:
            options["font"] = font
        super().__init__(_required_unicode_text(text, "math label"), **options)
        fit_to_frame(self)


def math_label(text: str, color=WHITE, font_size: int = TYPE_SCALE["section"],
               font: Optional[str] = None):
    """Return a readable Unicode mathematical label (for example ``x² ≤ π``)."""
    return MathLabel(text, color=color, font_size=font_size, font=font)


def markup_math_label(markup: str, color=WHITE, font_size: int = TYPE_SCALE["section"]):
    """Render trusted static Pango markup for simple styled notation.

    Prefer :func:`math_label` for generated expressions. This helper is for
    controlled literals such as ``"H<sub>2</sub>O"``, never unvalidated model
    output.
    """
    safe_markup = _required_unicode_text(markup, "math markup")
    return fit_to_frame(MarkupText(safe_markup, color=color, font_size=font_size))


def fraction_label(numerator: str, denominator: str, color=WHITE,
                   font_size: int = TYPE_SCALE["section"], gap: float = 0.16):
    """Create a structural fraction with independently animatable parts."""
    top = math_label(numerator, color=color, font_size=font_size)
    bottom = math_label(denominator, color=color, font_size=font_size)
    bar_width = max(top.width, bottom.width) + 0.24
    bar = Line(LEFT * bar_width / 2, RIGHT * bar_width / 2, color=color, stroke_width=3)
    top.next_to(bar, UP, buff=gap)
    bottom.next_to(bar, DOWN, buff=gap)
    fraction = VGroup(top, bar, bottom)
    fraction.numerator = top
    fraction.bar = bar
    fraction.denominator = bottom
    return fit_to_frame(fraction)


def radical_label(radicand: str, color=WHITE, font_size: int = TYPE_SCALE["section"], gap: float = 0.08):
    """Create a square-root sign, overbar, and radicand as separate objects."""
    content = math_label(radicand, color=color, font_size=font_size)
    symbol = math_label("√", color=color, font_size=round(font_size * 1.18))
    symbol.next_to(content, LEFT, buff=gap)
    overbar = Line(
        content.get_left() + UP * (content.height / 2 + gap),
        content.get_right() + UP * (content.height / 2 + gap),
        color=color,
        stroke_width=3,
    )
    radical = VGroup(symbol, overbar, content)
    radical.symbol = symbol
    radical.overbar = overbar
    radical.radicand = content
    return fit_to_frame(radical)


def vector_label(label: str, direction=RIGHT, magnitude: float = 2.0, color=BLUE,
                 font_size: int = TYPE_SCALE["label"], components=None):
    """Create an arrow vector with a separate label and optional components."""
    try:
        direction_values = [float(component) for component in direction]
    except (TypeError, ValueError) as exc:
        raise ValueError("vector direction must contain three numbers") from exc
    if len(direction_values) != 3:
        raise ValueError("vector direction must contain three numbers")
    direction_length = math.sqrt(sum(component * component for component in direction_values))
    if not math.isfinite(direction_length) or direction_length == 0:
        raise ValueError("vector direction must be finite and non-zero")
    unit_direction = [component / direction_length for component in direction_values]
    vector_magnitude = _positive_finite(magnitude, "vector magnitude")
    start = [0.0, 0.0, 0.0]
    end = [component * vector_magnitude for component in unit_direction]
    arrow = Arrow(start, end, color=color, buff=0)
    name = math_label(label, color=color, font_size=font_size)
    name.next_to(arrow.get_end(), UP, buff=0.12)
    component_labels = VGroup(*[
        math_label(component, color=WHITE, font_size=round(font_size * 0.82))
        for component in (components or [])
    ])
    if len(component_labels):
        component_labels.arrange(DOWN, aligned_edge=LEFT, buff=0.08)
        component_labels.next_to(arrow, DOWN, buff=0.18)
    vector = VGroup(arrow, name, component_labels)
    vector.arrow = arrow
    vector.label = name
    vector.components = component_labels
    return fit_to_frame(vector)


def matrix_label(rows, color=WHITE, font_size: int = TYPE_SCALE["label"], gap: float = 0.24):
    """Create a compact matrix up to 4×4 with vector-drawn brackets."""
    if not rows or not all(isinstance(row, (list, tuple)) and row for row in rows):
        raise ValueError("matrix_label requires at least one non-empty row")
    row_count = len(rows)
    column_count = len(rows[0])
    if row_count > 4 or column_count > 4:
        raise ValueError("matrix_label supports at most 4 rows and 4 columns")
    if any(len(row) != column_count for row in rows):
        raise ValueError("matrix_label requires rows with equal lengths")

    cells = VGroup(*[
        math_label(value, color=color, font_size=font_size)
        for row in rows for value in row
    ])
    cells.arrange_in_grid(rows=row_count, cols=column_count, buff=gap)

    bracket_bottom = cells.get_bottom()[1] - 0.12
    bracket_top = cells.get_top()[1] + 0.12
    left_x = cells.get_left()[0] - 0.18
    right_x = cells.get_right()[0] + 0.18
    cap_length = 0.16
    left_bracket = VGroup(
        Line([left_x, bracket_bottom, 0], [left_x, bracket_top, 0], color=color),
        Line([left_x, bracket_top, 0], [left_x + cap_length, bracket_top, 0], color=color),
        Line([left_x, bracket_bottom, 0], [left_x + cap_length, bracket_bottom, 0], color=color),
    )
    right_bracket = VGroup(
        Line([right_x, bracket_bottom, 0], [right_x, bracket_top, 0], color=color),
        Line([right_x, bracket_top, 0], [right_x - cap_length, bracket_top, 0], color=color),
        Line([right_x, bracket_bottom, 0], [right_x - cap_length, bracket_bottom, 0], color=color),
    )
    matrix = VGroup(left_bracket, cells, right_bracket)
    matrix.left_bracket = left_bracket
    matrix.cells = cells
    matrix.right_bracket = right_bracket
    return fit_to_frame(matrix)


class NumericReadout(VGroup):
    """A no-LaTeX value readout with a stable unit label.

    Manim Community's ``DecimalNumber`` is Tex-backed in the supported runtime,
    so it is unsuitable for P2L's multilingual, no-LaTeX render contract. Call
    :meth:`set_value` at a deliberate teaching beat; it does not use an updater
    or reconstruct text on every frame.
    """

    def __init__(self, value: float, unit: str, color, font_size: int, decimal_places: int):
        self._value = self._validated_value(value)
        self._unit_text = str(unit)
        self._color = color
        self._font_size = font_size
        self._decimal_places = max(0, int(decimal_places))
        self.number = self._new_number()
        self.unit = math_label(
            self._unit_text,
            color=color,
            font_size=round(font_size * 0.7),
        ) if self._unit_text else VGroup()
        if self._unit_text:
            self.unit.next_to(self.number, RIGHT, buff=0.12)
        super().__init__(self.number, self.unit)
        fit_to_frame(self)

    def _formatted_value(self) -> str:
        return f"{self._value:.{self._decimal_places}f}"

    @staticmethod
    def _validated_value(value: float) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("numeric readout value must be finite")
        return number

    def _new_number(self):
        return math_label(self._formatted_value(), color=self._color, font_size=self._font_size)

    def get_value(self) -> float:
        """Return the numerical state currently shown by this readout."""
        return self._value

    def set_value(self, value: float):
        """Replace only the value glyphs; callers may animate this at a beat."""
        center = self.get_center()
        self._value = self._validated_value(value)
        new_number = self._new_number()
        new_number.move_to(self.number.get_center())
        self.remove(self.number)
        self.add_to_back(new_number)
        self.number = new_number
        if self._unit_text:
            self.unit.next_to(self.number, RIGHT, buff=0.12)
        self.move_to(center)
        return self


def numeric_readout(value: float, unit: str = "", color=WHITE, font_size: int = TYPE_SCALE["section"],
                    decimal_places: int = 0):
    """Create a dynamic numeric label with a separate static unit label."""
    return NumericReadout(value, unit, color, font_size, decimal_places)


def Checkmark(color=GREEN, stroke_width: float = 8):
    """A font-independent check mark built from verified vector primitives."""
    joint = DOWN * 0.25
    short = Line(LEFT * 0.38, joint, color=color, stroke_width=stroke_width)
    long = Line(joint, RIGHT * 0.58 + UP * 0.48,
                color=color, stroke_width=stroke_width)
    return VGroup(short, long)


# --------------------------------------------------------------------------- #
# Nodes / edges (graphs, flows, structures — used freely, not a fixed template)
# --------------------------------------------------------------------------- #


def make_node(label: str, color=BLUE, radius: float = 0.6, text_color=WHITE, font_size: int = 26):
    """A labelled circular node as a VGroup(circle, label)."""
    circle = Circle(radius=radius, color=color, fill_color=color, fill_opacity=0.15, stroke_width=3)
    text = Text(str(label), color=text_color, font_size=font_size)
    if text.width > 2 * radius * 0.85:
        text.scale_to_fit_width(2 * radius * 0.85)
    text.move_to(circle.get_center())
    return VGroup(circle, text)


def make_box(label: str, color=BLUE, width: float = 2.2, height: float = 1.0,
             text_color=WHITE, font_size: int = 26):
    """A labelled rounded box as a VGroup(box, label)."""
    box = RoundedRectangle(corner_radius=0.15, width=width, height=height,
                           color=color, fill_color=color, fill_opacity=0.12, stroke_width=3)
    text = Text(str(label), color=text_color, font_size=font_size)
    if text.width > width * 0.85:
        text.scale_to_fit_width(width * 0.85)
    text.move_to(box.get_center())
    return VGroup(box, text)


def connect(a, b, color=GREY, tip: bool = True, stroke_width: float = 3):
    """A line/arrow from the edge of ``a`` toward the edge of ``b``."""
    start = a.get_center()
    end = b.get_center()
    if tip:
        return Arrow(start=start, end=end, color=color, stroke_width=stroke_width,
                     buff=0.15, max_tip_length_to_length_ratio=0.15)
    return Line(start=start, end=end, color=color, stroke_width=stroke_width, buff=0.15)


# --------------------------------------------------------------------------- #
# Chips / bars (tokens, probabilities, quantities)
# --------------------------------------------------------------------------- #


def token_chip(text: str, color=ORANGE, text_color=WHITE, font_size: int = 24):
    """A small rounded 'token' chip sized to its text."""
    label = Text(str(text), color=text_color, font_size=font_size)
    pad_w, pad_h = 0.35, 0.25
    chip = RoundedRectangle(
        corner_radius=0.12,
        width=max(0.8, label.width + pad_w),
        height=max(0.5, label.height + pad_h),
        color=color, fill_color=color, fill_opacity=0.25, stroke_width=2,
    )
    label.move_to(chip.get_center())
    return VGroup(chip, label)


def prob_bar(value: float, max_value: float = 1.0, color=GREEN, width: float = 4.0,
             height: float = 0.4, track_color=GREY):
    """A horizontal proportion bar: VGroup(track, fill) for value/max_value."""
    frac = 0.0 if max_value <= 0 else max(0.0, min(1.0, value / max_value))
    track = RoundedRectangle(corner_radius=height / 2, width=width, height=height,
                             color=track_color, fill_color=track_color, fill_opacity=0.15,
                             stroke_width=2)
    fill_w = max(0.001, width * frac)
    fill = RoundedRectangle(corner_radius=height / 2, width=fill_w, height=height,
                            color=color, fill_color=color, fill_opacity=0.8, stroke_width=0)
    fill.align_to(track, LEFT)
    return VGroup(track, fill)


# --------------------------------------------------------------------------- #
# Emphasis / layout / transitions
# --------------------------------------------------------------------------- #


def highlight(mobject, color=YELLOW, buff: float = 0.12):
    """A rounded highlight rectangle around ``mobject`` (add + play Create)."""
    return SurroundingRectangle(mobject, color=color, buff=buff, corner_radius=0.1)


def focus_on(scene, target, context, scale_factor: float = 1.06,
             context_opacity: float = 0.28, run_time: float = 0.6):
    """Lead attention calmly by lifting one object and dimming its context."""
    scene.play(
        target.animate.scale(scale_factor).set_opacity(1.0),
        context.animate.set_opacity(context_opacity),
        run_time=run_time,
        rate_func=smooth,
    )
    return target


def restore_focus(scene, target, context, scale_factor: float = 1.06,
                  run_time: float = 0.5):
    """Restore a composition after :func:`focus_on` without removing objects."""
    scene.play(
        target.animate.scale(1.0 / scale_factor),
        context.animate.set_opacity(1.0),
        run_time=run_time,
        rate_func=smooth,
    )
    return target


def row(*mobjects, gap: float = 0.6):
    """Arrange mobjects in a horizontal row and fit to the safe width."""
    group = VGroup(*mobjects).arrange(RIGHT, buff=gap)
    return fit_to_frame(group, max_width=safe_width())


def column(*mobjects, gap: float = 0.5):
    """Arrange mobjects in a vertical column and fit to the safe height."""
    group = VGroup(*mobjects).arrange(DOWN, buff=gap)
    return fit_to_frame(group, max_height=safe_height())


def grid(mobjects, cols: int = 3, gap: float = 0.5):
    """Arrange mobjects in a grid and fit to the safe area."""
    group = VGroup(*mobjects).arrange_in_grid(cols=cols, buff=gap)
    return fit_to_frame(group)


def morph(scene, source, target, run_time: float = 1.0):
    """Transform ``source`` into ``target`` in place (carries an object forward)."""
    scene.play(ReplacementTransform(source, target), run_time=run_time)
    return target


def reveal(scene, *mobjects, run_time: float = 0.8):
    """Fade/create mobjects onto the scene cleanly."""
    scene.play(*[FadeIn(m) for m in mobjects], run_time=run_time)


def clear_scene(scene, run_time: float = 0.6):
    """Fade everything out to reach a clean ending state."""
    if scene.mobjects:
        scene.play(*[FadeOut(m) for m in scene.mobjects], run_time=run_time)


# --------------------------------------------------------------------------- #
# DSA & Code Primitives (IDE Terminal & Data Structure Grid)
# --------------------------------------------------------------------------- #


def make_code_terminal(
    code_lines: list[str],
    title: str = "solution.py",
    width: float = 6.2,
    height: float = 4.6,
    font_size: int = 18,
    bg_color="#0b0f19",
    border_color="#1e293b",
) -> VGroup:
    """Build a Glassmorphic IDE Code Terminal window as a styled VGroup."""
    container = RoundedRectangle(
        corner_radius=0.25, width=width, height=height,
        stroke_color=border_color, stroke_width=2.5,
        fill_color=bg_color, fill_opacity=0.92,
    )
    
    top_y = container.get_top()[1]
    left_x = container.get_left()[0]
    
    dot_red = Dot(color=RED, radius=0.08).move_to([left_x + 0.35, top_y - 0.3, 0])
    dot_yellow = Dot(color=YELLOW, radius=0.08).next_to(dot_red, RIGHT, buff=0.15)
    dot_green = Dot(color=GREEN, radius=0.08).next_to(dot_yellow, RIGHT, buff=0.15)
    
    header_title = Text(str(title), font_size=14, color=GREY)
    header_title.move_to([container.get_center()[0], top_y - 0.3, 0])
    
    header = VGroup(dot_red, dot_yellow, dot_green, header_title)
    
    line_mobjects = []
    start_y = top_y - 0.8
    for i, line_str in enumerate(code_lines):
        txt = Text(str(line_str), font_size=font_size, color=WHITE)
        txt.move_to([left_x + 0.4 + txt.width / 2.0, start_y - (i * 0.45), 0])
        line_mobjects.append(txt)
    
    lines_group = VGroup(*line_mobjects)
    
    term = VGroup(container, header, lines_group)
    term.line_objects = line_mobjects
    term.container = container
    return term


def make_array_grid(
    values: list,
    indices: bool = True,
    width: float = 1.1,
    height: float = 1.1,
    gap: float = 0.15,
    cell_color="#38bdf8",
    bg_color="#0f172a",
) -> VGroup:
    """Build a horizontal 2.5D memory cell grid with index labels."""
    cells = []
    val_texts = []
    idx_labels = []
    
    for i, val in enumerate(values):
        box = RoundedRectangle(
            corner_radius=0.12, width=width, height=height,
            stroke_color=cell_color, stroke_width=2.0,
            fill_color=bg_color, fill_opacity=0.85,
        )
        val_txt = Text(str(val), font_size=24, color=WHITE)
        val_txt.move_to(box.get_center())
        
        cells.append(box)
        val_texts.append(val_txt)
        
        if indices:
            idx_txt = Text(str(i), font_size=16, color=GREY)
            idx_txt.next_to(box, DOWN, buff=0.2)
            idx_labels.append(idx_txt)
            
    grid_group = VGroup()
    for i in range(len(values)):
        if indices:
            unit = VGroup(cells[i], val_texts[i], idx_labels[i])
        else:
            unit = VGroup(cells[i], val_texts[i])
        grid_group.add(unit)
        
    grid_group.arrange(RIGHT, buff=gap)
    grid_group.cells = cells
    grid_group.val_texts = val_texts
    grid_group.idx_labels = idx_labels
    return grid_group


__all__ = [
    "PALETTE", "DEFAULT_SCENE_BACKGROUND", "TYPE_SCALE",
    "COLOR_FAMILIES", "PALETTE_HEX", "TEXT_COLOR", "AXIS_COLOR",
    "SUBJECT", "SUBJECT_DEEP", "RESULT", "RESULT_DEEP", "FORCE", "FORCE_DEEP",
    "HIGHLIGHT", "HIGHLIGHT_DEEP", "WARNING", "WARNING_DEEP",
    "CONTEXT", "CONTEXT_DEEP", "SUBJECT_2", "SUBJECT_2_DEEP",
    "STRUCTURE", "STRUCTURE_DEEP", "SUBJECT_3", "SUBJECT_3_DEEP",
    "ACTIVE", "ACTIVE_DEEP",
    "MIN_READABLE_FONT_SIZE", "SAFE_MARGIN",
    "safe_width", "safe_height", "set_scene_background", "fit_to_frame",
    "styled_title", "body_text", "caption", "MathLabel", "NumericReadout",
    "math_label", "markup_math_label", "fraction_label", "radical_label",
    "vector_label", "matrix_label", "numeric_readout",
    "Checkmark", "make_node", "make_box", "connect",
    "token_chip", "prob_bar", "highlight", "row", "column", "grid",
    "focus_on", "restore_focus", "morph", "reveal", "clear_scene",
    "make_code_terminal", "make_array_grid",
]
