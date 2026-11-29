"""Deterministic visual-style enforcement for generated scene source.

Runs on every scene's code before it is rendered, so the look of a video never
depends on a model remembering a rule:

* the canvas is always pure black (any background assignment is rewritten);
* every colour is one of the 22 palette colours in ``visual_primitives``:
  off-palette hex strings and Manim built-in colour names are snapped to the
  nearest palette colour (pure black stays black).

Only colour *values* change. Animations, timing, objects and layout are never
touched. Pure function, never raises: on a tokenize problem the code is
returned unchanged.
"""

from __future__ import annotations

import io
import re
import tokenize
from functools import lru_cache
from typing import Dict, Iterable, List, Tuple

from p2l_runtime.visual_primitives import AXIS_COLOR, DEFAULT_SCENE_BACKGROUND, PALETTE_HEX, TEXT_COLOR

BLACK_HEX = "#000000"
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")

# Names that already mean the right thing, or are not hues at all.
_KEEP_NAMES = {"BLACK", "WHITE", "LOGO_BLACK", "LOGO_WHITE", "PURE_RED", "PURE_GREEN", "PURE_BLUE"}
_KEEP_NAMES_FORCED = {"WHITE": TEXT_COLOR}


def _rgb(hex_code: str) -> Tuple[int, int, int]:
    h = hex_code.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _distance(a: Tuple[int, int, int], b: Tuple[int, int, int]) -> float:
    # "Redmean" weighted distance: cheap and close to perceived difference.
    rmean = (a[0] + b[0]) / 2
    dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return ((2 + rmean / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rmean) / 256) * db * db) ** 0.5


_PALETTE_SET = {c.upper() for c in PALETTE_HEX}
_CANDIDATES = [(c, _rgb(c)) for c in PALETTE_HEX] + [(BLACK_HEX, (0, 0, 0))]


def nearest_palette_color(hex_code: str) -> str:
    """Return the palette colour closest to ``hex_code`` (black stays black)."""
    if hex_code.upper() in _PALETTE_SET:
        return hex_code
    rgb = _rgb(hex_code)
    if rgb == (0, 0, 0):
        return BLACK_HEX
    if max(rgb) >= 235 and min(rgb) >= 225:  # white-ish -> text white
        return TEXT_COLOR
    if max(rgb) - min(rgb) < 18 and 60 < max(rgb) < 200:  # neutral grey
        return AXIS_COLOR
    return min(_CANDIDATES, key=lambda c: _distance(rgb, c[1]))[0]


_INVENTED_COLORS = {
    "CYAN": "#00FFFF", "AMBER": "#FFBF00", "MAGENTA": "#FF00FF", "LIME": "#BFFF00",
}
_SHADE_RE = re.compile(r"^([A-Z]+)_[A-F]$")


def _with_invented_colors(names: Dict[str, str]) -> Dict[str, str]:
    """Add names models invent (``ORANGE_D``, ``CYAN``) so they snap instead of failing.

    A shade such as ``ORANGE_D`` maps to its base colour ``ORANGE``; a few
    common non-Manim names map to a fixed hex. Real Manim names are untouched.
    """
    out = dict(names)
    for name, hex_code in _INVENTED_COLORS.items():
        out.setdefault(name, hex_code)
    return out


def invented_shade_base(name: str, names: Dict[str, str]):
    """Base colour name for an invented shade like ``ORANGE_D``, else ``None``."""
    m = _SHADE_RE.match(name)
    if m and name not in names and m.group(1) in names:
        return m.group(1)
    return None


def _manim_color_names() -> Dict[str, str]:
    """Map every Manim built-in colour name to its hex value."""
    try:
        from manim.utils.color import manim_colors
    except Exception:
        return {}
    out = {}
    for name in dir(manim_colors):
        if not name.isupper():
            continue
        value = getattr(manim_colors, name)
        to_hex = getattr(value, "to_hex", None)
        if callable(to_hex):
            try:
                out[name] = to_hex()[:7]
            except Exception:
                continue
    return out


def _locally_bound_names(code: str) -> set:
    names = set()
    for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]*)\s*=", code, re.M):
        names.add(m.group(1))
    return names


_BG_PATTERNS = [
    # self.camera.background_color = X  /  config.background_color = X
    (re.compile(r"^(\s*)((?:self\.)?camera\.background_color|config\.background_color)\s*=[^\n]*", re.M),
     lambda m: f'{m.group(1)}{m.group(2)} = "{BLACK_HEX}"'),
    # set_scene_background(self, color) -> set_scene_background(self)
    (re.compile(r"set_scene_background\(\s*self\s*,[^)]*\)"), lambda m: "set_scene_background(self)"),
]


def enforce_black_background(code: str) -> Tuple[str, int]:
    """Rewrite every background assignment to pure black. Returns (code, changes)."""
    changes = 0
    for pattern, repl in _BG_PATTERNS:
        code, n = pattern.subn(repl, code)
        changes += n
    return code, changes


def snap_colors(code: str) -> Tuple[str, List[Tuple[str, str]]]:
    """Snap off-palette colours to the palette. Returns (code, [(old, new)])."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return code, []
    names = _with_invented_colors(_manim_color_names())
    bound = _locally_bound_names(code)
    for tok in tokens:
        if tok.type == tokenize.NAME:
            base = invented_shade_base(tok.string, names)
            if base:
                names[tok.string] = names[base]
    lines = code.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    edits: List[Tuple[int, int, str]] = []
    swaps: List[Tuple[str, str]] = []
    prev = None
    for tok in tokens:
        start = offsets[tok.start[0] - 1] + tok.start[1]
        end = offsets[tok.end[0] - 1] + tok.end[1]
        if tok.type == tokenize.STRING:
            body = tok.string
            quote = body[-1]
            inner = body.strip("'\"")
            if _HEX_RE.match(inner) and body[0] in "'\"":
                new = nearest_palette_color(inner)
                if new.upper() != inner.upper():
                    edits.append((start, end, f"{quote}{new}{quote}"))
                    swaps.append((inner, new))
        elif (tok.type == tokenize.NAME and tok.string in names and tok.string not in bound
              and not (prev is not None and prev.string == ".")):
            if tok.string in _KEEP_NAMES and tok.string not in _KEEP_NAMES_FORCED:
                pass
            else:
                new = _KEEP_NAMES_FORCED.get(tok.string) or nearest_palette_color(names[tok.string])
                if new != BLACK_HEX:
                    edits.append((start, end, f'ManimColor("{new}")'))
                    swaps.append((tok.string, new))
        if tok.type not in (tokenize.NL, tokenize.COMMENT):
            prev = tok
    for start, end, text in reversed(edits):
        code = code[:start] + text + code[end:]
    return code, swaps


_TEXT_CALL_RE = re.compile(r"\b(?:Text|Paragraph|MarkupText|math_label|MathLabel)\s*\(")
_DEEP_COLOR_RE = re.compile(r"(color\s*=\s*)(?:[A-Z][A-Z0-9_]*_DEEP|ManimColor\(\s*['\"](#[0-9a-fA-F]{6})['\"]\s*\)|['\"](#[0-9a-fA-F]{6})['\"])")
_SET_OPACITY_RE = re.compile(r"\.set_opacity\(\s*(0?\.\d+)\s*\)")
_FONT_SIZE_RE = re.compile(r"font_size\s*=\s*(\d+)")
MIN_TEXT_LUMINANCE = 0.45
MIN_TEXT_OPACITY = 0.75
BIG_TEXT_SIZE = 60                 # decorative glyphs (a big "?") may stay faint


def _luminance(hex_code: str) -> float:
    r, g, b = _rgb(hex_code)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def brighten_dim_text(code: str) -> Tuple[str, List[str]]:
    """Make small text readable on black: no deep/dark text colour, no faint opacity.

    Works line by line on Text/Paragraph/MarkupText/math_label creations. Large
    decorative glyphs (font_size >= 60) are left alone. Returns (code, notes).
    """
    notes: List[str] = []
    out = []
    for line in code.splitlines(keepends=True):
        if _TEXT_CALL_RE.search(line):
            size = _FONT_SIZE_RE.search(line)
            if not (size and int(size.group(1)) >= BIG_TEXT_SIZE):
                def _color(m):
                    hex_code = m.group(2) or m.group(3)
                    if hex_code and _luminance(hex_code) >= MIN_TEXT_LUMINANCE:
                        return m.group(0)
                    notes.append(f"text colour {hex_code or 'DEEP'} -> TEXT_COLOR")
                    return f'{m.group(1)}TEXT_COLOR'

                def _opacity(m):
                    if float(m.group(1)) >= MIN_TEXT_OPACITY:
                        return m.group(0)
                    notes.append(f"text opacity {m.group(1)} -> {MIN_TEXT_OPACITY}")
                    return f".set_opacity({MIN_TEXT_OPACITY})"

                line = _DEEP_COLOR_RE.sub(_color, line)
                line = _SET_OPACITY_RE.sub(_opacity, line)
        out.append(line)
    return "".join(out), notes


def enforce_style(code: str) -> Tuple[str, dict]:
    """Apply black background and palette snapping. Returns (code, report)."""
    if not code:
        return code, {"background_rewrites": 0, "color_swaps": []}
    try:
        code, bg_changes = enforce_black_background(code)
        code, swaps = snap_colors(code)
        code, dim_notes = brighten_dim_text(code)
    except Exception:  # pragma: no cover - style must never cost a scene
        return code, {"background_rewrites": 0, "color_swaps": [], "error": True}
    return code, {"background_rewrites": bg_changes, "color_swaps": swaps, "dim_text_fixes": dim_notes}


def palette_prompt_lines(families: Iterable = None) -> str:
    """Human-readable palette table for prompts (role, names, hex, meaning)."""
    from p2l_runtime.visual_primitives import COLOR_FAMILIES

    rows = []
    for role, (bright, deep, meaning) in COLOR_FAMILIES.items():
        const = {"subject2": "SUBJECT_2", "subject3": "SUBJECT_3"}.get(role, role.upper())
        rows.append(f"- {const} {bright}/{deep}: {meaning}")
    rows.append(f"- TEXT_COLOR {TEXT_COLOR}: text; AXIS_COLOR {AXIS_COLOR}: axes, grids, guides")
    return "\n".join(rows)


__all__ = [
    "DEFAULT_SCENE_BACKGROUND", "enforce_black_background", "enforce_style",
    "brighten_dim_text", "nearest_palette_color", "palette_prompt_lines", "snap_colors",
]
