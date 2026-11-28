"""Static (AST) checks on generated Manim scene code, run BEFORE rendering.

The animation prompt asks, at length, for objects to be *carried forward and
transformed* rather than deleted and rebuilt. Measured across 645 generated
scenes on disk, that instruction is ignored most of the time: ~69% of scenes use
``FadeIn``, ~47% use ``FadeOut``, but only ~10% use ``ReplacementTransform`` and
~13% ``TransformFromCopy`` — 60% contain no morph verb at all.

Prose has demonstrably failed to move that number, so this module turns the
preference into a deterministic gate. It is intentionally cheap and pure: no
LLM, no rendering, no I/O — just an AST walk — so it can run on every scene and
be unit-tested directly.

Findings are ADVISORY. A flagged scene is still perfectly renderable; the caller
may spend at most one targeted revision on it and must ship the original if that
revision fails. Nothing here ever rejects a scene outright.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Set

# Verbs that carry an existing mobject forward into a new form. Kept as a module
# constant so the gate can be tuned without touching the walker.
#
# NOTE: bare ``.animate`` is deliberately EXCLUDED. It mutates an object in
# place (shift/scale/set_opacity) and is near-universal in generated scenes, so
# counting it would make the check fire almost never — which is precisely the
# blind spot this module exists to close.
MORPH_VERBS: Set[str] = {
    "Transform",
    "ReplacementTransform",
    "TransformFromCopy",
    "TransformMatchingShapes",
    "TransformMatchingTex",
    "MoveAlongPath",
    "always_redraw",
}

# A scene needs at least this many FadeOut calls before "no morph" reads as
# delete-and-rebuild rather than a simple scene that legitimately has little to
# transform. One closing FadeOut is normal and healthy.
MIN_FADEOUTS_FOR_FLAG = 2

FLAG_NO_MORPH = "no_morph_delete_and_rebuild"
FLAG_ENTRANCE_ONLY = "entrance_only_static_tail"
FLAG_TEXT_MORPH = "text_to_text_morph"
FLAG_SMALL_TEXT = "text_below_minimum_size"
FLAG_LONG_TEXT = "excessive_on_screen_text"
FLAG_TEXT_DENSITY = "too_many_text_mobjects"
FLAG_MANUAL_MATH_LAYOUT = "manual_structured_math_layout"

MIN_READABLE_FONT_SIZE = 22
MAX_TEXT_LITERAL_CHARS = 120
MAX_TEXT_MOBJECTS = 6
MIN_STATIC_TAIL_SECONDS = 2.0
TEXT_MOBJECTS: Set[str] = {"Text", "Paragraph", "MarkupText", "MathTex", "Tex"}
ENTRANCE_VERBS: Set[str] = {
    "FadeIn", "Create", "Write", "DrawBorderThenFill", "GrowFromCenter",
}
MEANINGFUL_MOTION_METHODS: Set[str] = {
    "Transform", "ReplacementTransform", "TransformFromCopy",
    "TransformMatchingShapes", "TransformMatchingTex", "MoveAlongPath",
    "always_redraw", "Indicate", "Circumscribe", "Flash",
    "ShowPassingFlash", "GrowArrow", "Rotate",
}

# Morphs that interpolate one mobject's points into another's. Applied to two
# Text objects with different strings, Manim pairs glyphs by index and tweens
# between unrelated letterforms, so the middle of the animation is an unreadable
# overprinted smear. Measured across the 13-run benchmark this appeared in every
# run containing an equation scene, and because scenes also freeze on their
# final state the smear is frequently what the viewer stares at: one scene held
# a garbled frame for 5 of its 9 seconds.
#
# NOTE both names are listed deliberately. ReplacementTransform is NOT a fix for
# this — it has identical interpolation behaviour and merely swaps which object
# survives.
POINT_INTERPOLATING_MORPHS: Set[str] = {"Transform", "ReplacementTransform"}

# Mobjects whose rendered form is glyphs. TransformMatchingTex would be the
# normal escape hatch but LaTeX is not installed in this environment, so the
# supported answers are a cut (FadeOut + FadeIn) or TransformMatchingShapes.
GLYPH_MOBJECTS: Set[str] = {"Text", "Paragraph", "MarkupText"}

_GROUP_MOBJECTS: Set[str] = {"VGroup", "Group", "VDict"}


@dataclass(frozen=True)
class SceneCodeFacts:
    """What the AST walk found in one generated scene (pure data)."""

    morph_verbs_used: List[str] = field(default_factory=list)
    fadeout_count: int = 0
    fadein_count: int = 0
    # Names passed as the first argument to FadeOut(...), where recoverable.
    # These are the objects the scene throws away, and are what a targeted
    # revision message should name.
    discarded_names: List[str] = field(default_factory=list)
    play_call_count: int = 0
    meaningful_play_count: int = 0
    entrance_play_count: int = 0
    has_post_entrance_change: bool = False
    trailing_wait_seconds: Optional[float] = None
    parse_error: Optional[str] = None
    # (verb, left, right) for every point-interpolating morph between two
    # glyph-bearing mobjects — the unreadable-smear pattern.
    text_morphs: List[tuple] = field(default_factory=list)
    text_mobject_count: int = 0
    small_text_sizes: List[float] = field(default_factory=list)
    long_text_literals: List[str] = field(default_factory=list)
    structured_math_flags: List[str] = field(default_factory=list)

    @property
    def uses_any_morph(self) -> bool:
        return bool(self.morph_verbs_used)

    @property
    def has_text_morph(self) -> bool:
        return bool(self.text_morphs)

    @property
    def static_quality_flags(self) -> List[str]:
        flags: List[str] = []
        if self.small_text_sizes:
            flags.append(FLAG_SMALL_TEXT)
        if self.long_text_literals:
            flags.append(FLAG_LONG_TEXT)
        if self.text_mobject_count > MAX_TEXT_MOBJECTS:
            flags.append(FLAG_TEXT_DENSITY)
        flags.extend(flag for flag in self.structured_math_flags if flag not in flags)
        return flags


def _callee_name(node: ast.Call) -> Optional[str]:
    """Best-effort name of the thing being called (``Foo(..)``/``a.Foo(..)``)."""
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _first_arg_name(node: ast.Call) -> Optional[str]:
    """Readable identifier for a call's first positional argument, if simple."""
    if not node.args:
        return None
    arg = node.args[0]
    if isinstance(arg, ast.Name):
        return arg.id
    # FadeOut(self.title) / FadeOut(group[0]) -> "title" / "group"
    if isinstance(arg, ast.Attribute):
        return arg.attr
    if isinstance(arg, ast.Subscript) and isinstance(arg.value, ast.Name):
        return arg.value.id
    return None


def _string_literal(node: ast.AST) -> Optional[str]:
    """The literal str a node evaluates to, when that is knowable statically."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    # Text('a' + 'b') / implicit concatenation of adjacent literals.
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _string_literal(node.left)
        right = _string_literal(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        left = _string_literal(node.left)
        right = _string_literal(node.right)
        if left is not None and isinstance(node.right, ast.Constant):
            if isinstance(node.right.value, int) and 0 <= node.right.value <= 1000:
                return left * node.right.value
        if right is not None and isinstance(node.left, ast.Constant):
            if isinstance(node.left.value, int) and 0 <= node.left.value <= 1000:
                return right * node.left.value
    return None


def _numeric_literal(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    return None


def _unwrap_chained(node: ast.AST) -> ast.AST:
    """Peel builder-style method chains back to the constructing call.

    Generated code overwhelmingly writes ``VGroup(...).arrange(DOWN)`` or
    ``Text('x').next_to(y)``, so the assigned value is a call on an Attribute
    and the constructor name is buried one or more levels down.
    """
    seen = 0
    while (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
           and seen < 10):
        node = node.func.value
        seen += 1
    return node


def _glyph_text_of(node: ast.AST) -> Optional[str]:
    """The rendered string of a glyph mobject, when statically knowable.

    ``None`` means "not knowable", never "not a glyph mobject" — use
    :func:`_is_glyph_expr` for that question.
    """
    node = _unwrap_chained(node)
    if not isinstance(node, ast.Call):
        return None
    name = _callee_name(node)
    if name in GLYPH_MOBJECTS:
        return _string_literal(node.args[0]) if node.args else None
    if name in _GROUP_MOBJECTS:
        parts = [_glyph_text_of(a) for a in node.args if _is_glyph_expr(a)]
        if parts and all(p is not None for p in parts):
            return " ".join(parts)
    return None


def _is_glyph_expr(node: ast.AST) -> bool:
    """Whether this expression builds something whose visual form is glyphs.

    A group counts when text is the MAJORITY of its children: a
    ``VGroup(Rectangle, Text, Text)`` card smears its two labels under a point
    interpolation exactly as a pure text group does, while a diagram like
    ``VGroup(Axes, Text)`` is half text at most and is left alone — morphing
    those is legitimate and common.
    """
    node = _unwrap_chained(node)
    if not isinstance(node, ast.Call):
        return False
    name = _callee_name(node)
    if name in GLYPH_MOBJECTS:
        return True
    if name in _GROUP_MOBJECTS and node.args:
        glyphs = sum(1 for a in node.args if _is_glyph_expr(a))
        return glyphs * 2 > len(node.args)
    return False


class _SceneVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.morph: List[str] = []
        self.fadeouts = 0
        self.fadeins = 0
        self.discarded: List[str] = []
        self.plays = 0
        self.meaningful_plays = 0
        self.entrance_plays = 0
        self.has_post_entrance_change = False
        self.saw_entrance = False
        self.trailing_wait_seconds: Optional[float] = None
        # name -> statically-known string content (or None when unknowable).
        # Populated as assignments are walked; a morph can only reference a
        # variable that was assigned earlier in the source, so one pass suffices.
        self.glyph_vars: dict = {}
        self.text_morphs: List[tuple] = []
        self.text_mobject_count = 0
        self.small_text_sizes: List[float] = []
        self.long_text_literals: List[str] = []

    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: N802 (ast API)
        if _is_glyph_expr(node.value):
            content = _glyph_text_of(node.value)
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.glyph_vars[target.id] = content
        self.generic_visit(node)

    def _resolve_glyph(self, node: ast.AST):
        """(is_glyph, known_text, label) for one morph argument."""
        if isinstance(node, ast.Name):
            if node.id in self.glyph_vars:
                return True, self.glyph_vars[node.id], node.id
            return False, None, node.id
        # eq_group[4] — one element of a text group is itself text, and its
        # content is not knowable statically, so it is treated as differing.
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            base = node.value.id
            if base in self.glyph_vars:
                return True, None, f"{base}[...]"
            return False, None, base
        if _is_glyph_expr(node):
            return True, _glyph_text_of(node), "Text(...)"
        return False, None, None

    def _check_text_morph(self, node: ast.Call, verb: str) -> None:
        if len(node.args) < 2:
            return
        left_is, left_txt, left_lbl = self._resolve_glyph(node.args[0])
        right_is, right_txt, right_lbl = self._resolve_glyph(node.args[1])
        if not (left_is and right_is):
            return
        # Morphing a string into an identical string is a no-op visually and
        # harmless — only differing (or unknown) content smears.
        if left_txt is not None and right_txt is not None and left_txt == right_txt:
            return
        self.text_morphs.append((verb, left_lbl, right_lbl))

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802 (ast API)
        name = _callee_name(node)
        if name:
            is_animate_method = (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "animate"
            )
            if name in ENTRANCE_VERBS:
                self.entrance_plays += 1
                self.saw_entrance = True
                self.trailing_wait_seconds = None
            elif name in MEANINGFUL_MOTION_METHODS or is_animate_method:
                self.meaningful_plays += 1
                if self.saw_entrance:
                    self.has_post_entrance_change = True
                self.trailing_wait_seconds = None
            elif name == "wait":
                value = _numeric_literal(node.args[0]) if node.args else None
                self.trailing_wait_seconds = value
            elif name not in TEXT_MOBJECTS and name not in _GROUP_MOBJECTS:
                # Any later visual call means the immediately preceding wait
                # was not a frozen tail. Constructors are ignored because
                # they commonly occur before the next self.play.
                if self.trailing_wait_seconds is not None:
                    self.trailing_wait_seconds = None
            if name in TEXT_MOBJECTS:
                self.text_mobject_count += 1
                if node.args:
                    literal = _string_literal(node.args[0])
                    if literal is not None and len(literal) > MAX_TEXT_LITERAL_CHARS:
                        self.long_text_literals.append(literal[:80])
                for keyword in node.keywords:
                    if keyword.arg == "font_size":
                        size = _numeric_literal(keyword.value)
                        if size is not None and size < MIN_READABLE_FONT_SIZE:
                            self.small_text_sizes.append(size)
            if name in POINT_INTERPOLATING_MORPHS:
                self._check_text_morph(node, name)
            if name in MORPH_VERBS and name not in self.morph:
                self.morph.append(name)
            elif name == "FadeOut":
                self.fadeouts += 1
                ident = _first_arg_name(node)
                if ident and ident not in self.discarded:
                    self.discarded.append(ident)
            elif name == "FadeIn":
                self.fadeins += 1
            elif name == "play":
                self.plays += 1
        self.generic_visit(node)


def _text_literals(code: str) -> List[str]:
    """Return literal strings passed to glyph constructors, best effort."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    values: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _callee_name(node) in GLYPH_MOBJECTS:
            if node.args:
                value = _string_literal(node.args[0])
                if value is not None:
                    values.append(value)
    return values


def structured_math_flags(
    code: str, *, requires_matrix: bool = False, requires_fraction: bool = False,
) -> List[str]:
    """Find primary matrix/fraction layouts that ignored the shared primitives."""
    if not (requires_matrix or requires_fraction):
        return []
    lower = code.lower()
    literals = _text_literals(code)
    flags: List[str] = []
    if requires_matrix and "matrix_label" not in lower:
        # A matrix-intent scene must have one structured object even when the
        # model avoided literal brackets.  This catches the common Text-per-cell
        # fallback without rejecting unrelated graph/geometry code.
        flags.append(FLAG_MANUAL_MATH_LAYOUT)
    if requires_fraction and "fraction_label" not in lower:
        if any("/" in value or "÷" in value for value in literals) or requires_matrix:
            if FLAG_MANUAL_MATH_LAYOUT not in flags:
                flags.append(FLAG_MANUAL_MATH_LAYOUT)
    return flags


def build_structured_math_feedback(flags: Sequence[str]) -> str:
    """Create a precise repair instruction for a failed structured-math check."""
    if FLAG_MANUAL_MATH_LAYOUT not in flags:
        return ""
    return (
        "STRUCTURED MATH REVISION — this scene's matrix/fraction teaching intent "
        "was rendered as hand-built Text/bracket geometry. Import `visual_primitives` "
        "and use `matrix_label(...)` for every primary matrix or determinant and "
        "`fraction_label(...)` for every displayed quotient. Keep surrounding "
        "labels and the existing timing/teaching beats; do not use LaTeX or turn "
        "the scene into a static text slide."
    )


def analyze_scene_code(
    code: str, *, requires_matrix: bool = False, requires_fraction: bool = False,
) -> SceneCodeFacts:
    """Extract morph/fade facts from Manim source (pure, never raises)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        # Unparseable code is the compile loop's problem, not ours. Report it
        # as a fact and let the caller skip the motion gate entirely.
        return SceneCodeFacts(parse_error=str(exc))

    visitor = _SceneVisitor()
    visitor.visit(tree)
    math_flags = structured_math_flags(
        code, requires_matrix=requires_matrix, requires_fraction=requires_fraction
    )
    return SceneCodeFacts(
        morph_verbs_used=visitor.morph,
        fadeout_count=visitor.fadeouts,
        fadein_count=visitor.fadeins,
        discarded_names=visitor.discarded,
        play_call_count=visitor.plays,
        meaningful_play_count=visitor.meaningful_plays,
        entrance_play_count=visitor.entrance_plays,
        has_post_entrance_change=visitor.has_post_entrance_change,
        trailing_wait_seconds=visitor.trailing_wait_seconds,
        text_morphs=visitor.text_morphs,
        text_mobject_count=visitor.text_mobject_count,
        small_text_sizes=visitor.small_text_sizes,
        long_text_literals=visitor.long_text_literals,
        structured_math_flags=math_flags,
    )


def build_text_morph_feedback(facts: SceneCodeFacts) -> str:
    """Targeted instruction to replace glyph-smearing morphs with a clean cut."""
    pairs = facts.text_morphs[:3]
    listed = "\n".join(
        f"- {verb}({left}, {right})" for verb, left, right in pairs
    )
    more = ""
    if len(facts.text_morphs) > len(pairs):
        more = f"\n(and {len(facts.text_morphs) - len(pairs)} more like it)"

    return (
        "TEXT MORPH REVISION — this scene morphs one piece of text directly "
        "into different text:\n"
        f"{listed}{more}\n\n"
        "Manim interpolates the two mobjects point by point, pairing glyphs by "
        "index, so the middle of that animation is an unreadable smear of "
        "overlapping letterforms — and because the scene then holds its final "
        "state, the smear is often what the viewer looks at longest.\n\n"
        "Replace EACH of those calls with one of these, and change nothing "
        "else:\n"
        "- FadeOut(old) followed by FadeIn(new) — or both inside one "
        "AnimationGroup for a crossfade. This is the safe default.\n"
        "- TransformMatchingShapes(old, new) ONLY when the two strings share "
        "most of their characters (e.g. adding a term to an equation), so the "
        "shared glyphs genuinely travel.\n"
        "- If the point is that one value becomes another, keep the label "
        "static and animate only the part that changes.\n\n"
        "Do NOT swap Transform for ReplacementTransform — they interpolate "
        "identically and produce the same smear. Do not use MathTex or Tex "
        "(LaTeX is not installed). Preserve the class name, the run_times, the "
        "total duration and every other beat."
    )


def needs_motion_revision(facts: SceneCodeFacts) -> bool:
    """Whether this scene looks like delete-and-rebuild rather than transformation.

    Deliberately conservative — it fires only on the unambiguous pattern (no
    morph verb anywhere AND repeated discarding), so a legitimately simple
    scene is not dragged into a needless extra LLM round-trip.
    """
    if facts.parse_error:
        return False
    if facts.uses_any_morph:
        return False
    if facts.fadeout_count >= MIN_FADEOUTS_FOR_FLAG:
        return True
    return (
        facts.entrance_play_count > 0
        and not facts.has_post_entrance_change
        and (facts.trailing_wait_seconds or 0.0) > MIN_STATIC_TAIL_SECONDS
    )


def build_motion_feedback(facts: SceneCodeFacts) -> str:
    """One specific, actionable instruction for the revision pass.

    Names the actual discarded objects rather than restating the general rule —
    the general rule is already in the generation prompt and did not work.
    """
    if (
        facts.entrance_play_count > 0
        and not facts.has_post_entrance_change
        and facts.fadeout_count < MIN_FADEOUTS_FOR_FLAG
    ):
        return (
            "MOTION REVISION — this scene introduces its objects but performs no "
            "later explanatory change before a long static tail. Preserve the "
            "objects, class, duration, narration alignment, and successful layout. "
            "Add the missing storyboard transformation using the existing objects; "
            "do not add decorative camera movement, new concepts, or a long final wait."
        )

    named: Sequence[str] = facts.discarded_names[:3]
    if named:
        objects = ", ".join(f"`{n}`" for n in named)
        subject = (
            f"This scene calls FadeOut on {objects} and then builds replacements "
            f"from scratch."
        )
    else:
        subject = (
            f"This scene calls FadeOut {facts.fadeout_count} times and then builds "
            f"replacements from scratch."
        )

    return (
        "MOTION REVISION — the scene compiles, but it deletes and rebuilds "
        "instead of transforming.\n"
        f"{subject} It uses no Transform, ReplacementTransform, "
        "TransformFromCopy, MoveAlongPath or always_redraw anywhere, so the "
        "viewer sees a slideshow of unrelated frames rather than one idea "
        "evolving.\n\n"
        "Make this ONE change and keep everything else intact:\n"
        "- Pick the object above that is conceptually the SAME thing as what "
        "replaces it, and connect them with ReplacementTransform (or "
        "TransformFromCopy if the original should stay on screen).\n"
        "- Delete the FadeOut/re-create pair for that object only.\n"
        "- Preserve the scene's total duration, its class name, its other "
        "beats, and every existing run_time. Do not restructure the scene, do "
        "not add new concepts, and do not turn it into a static diagram.\n"
        "If NO two objects genuinely represent the same thing, return the code "
        "unchanged — a forced transform between unrelated shapes is worse than "
        "a clean cut."
    )


def check_scene_motion(code: str) -> Optional[str]:
    """Convenience wrapper: feedback string if a revision is warranted, else None."""
    facts = analyze_scene_code(code)
    if needs_motion_revision(facts):
        return build_motion_feedback(facts)
    return None
