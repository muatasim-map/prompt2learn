"""Make LaTeX-backed Manim classes render without a LaTeX installation.

P2L's render environment has no LaTeX. Prompts forbid ``MathTex``/``Tex``, but
models still reach them directly or indirectly (``Axes.get_axis_labels("x",
"y")``, ``NumberLine(include_numbers=True)``, ``DecimalNumber``, ``Brace``
labels). Each of those crashed the render with ``FileNotFoundError`` and no
model repair could fix a missing binary (job 69c21633, scene 6).

P2L has ONE rendering contract: no LaTeX, everywhere. :func:`install` swaps
those classes for a Pango ``Text`` fallback even where LaTeX exists (the
Docker image), so a scene looks the same in dev and production and
multilingual labels keep working. It is loaded only inside the Manim render
subprocess (see ``sitecustomize.py`` and ``concat_video._manim_env``).

Behaviour (agreed contract):
- Each MathTex/Tex string, and each ``{{...}}`` group, is its own sub-object
  laid out in a row, so ``set_color_by_tex``/``get_part_by_tex`` and
  ``TransformMatchingTex`` act on parts.
- Default sizes by role when the model sets none: equations 48, axis labels
  32, brace labels 30, tick numbers and DecimalNumber 26. A size the model
  passes always wins.
"""

from __future__ import annotations

import re
import shutil
import sys

_INSTALLED = False

_TEX_SYMBOLS = {
    r"\cdot": "·", r"\times": "×", r"\div": "÷", r"\pm": "±", r"\mp": "∓",
    r"\leq": "≤", r"\le": "≤", r"\geq": "≥", r"\ge": "≥", r"\neq": "≠",
    r"\approx": "≈", r"\equiv": "≡", r"\propto": "∝", r"\infty": "∞",
    r"\rightarrow": "→", r"\to": "→", r"\leftarrow": "←", r"\Rightarrow": "⇒",
    r"\degree": "°", r"\circ": "°", r"\partial": "∂", r"\nabla": "∇",
    r"\sum": "Σ", r"\int": "∫", r"\prod": "Π", r"\sqrt": "√", r"\dots": "…",
    r"\ldots": "…", r"\cdots": "⋯", r"\angle": "∠", r"\triangle": "△",
    r"\perp": "⊥", r"\parallel": "∥", r"\in": "∈", r"\Delta": "Δ",
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ",
    r"\epsilon": "ε", r"\theta": "θ", r"\lambda": "λ", r"\mu": "μ",
    r"\pi": "π", r"\rho": "ρ", r"\sigma": "σ", r"\tau": "τ", r"\phi": "φ",
    r"\omega": "ω", r"\Omega": "Ω", r"\Sigma": "Σ", r"\Phi": "Φ",
    r"\%": "%", r"\$": "$", r"\,": " ", r"\;": " ", r"\quad": "  ", r"\!": "",
}
_SUPERSCRIPT = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
_SUBSCRIPT = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
_TEXT_KWARGS = {
    "color", "font_size", "fill_color", "fill_opacity", "stroke_color",
    "stroke_width", "stroke_opacity", "font", "weight", "slant",
    "should_center", "z_index", "line_spacing", "disable_ligatures",
}


def tex_to_unicode(tex: str) -> str:
    """Best-effort conversion of simple TeX to readable Unicode text."""
    s = str(tex).replace("$", "")
    s = re.sub(r"\^\s*(?:\{\s*\\circ\s*\}|\\circ)", "°", s)
    s = re.sub(r"\\(?:text|mathrm|mathbf|textbf|mathit|operatorname)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", s)
    s = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", s)
    for key in sorted(_TEX_SYMBOLS, key=len, reverse=True):
        s = s.replace(key, _TEX_SYMBOLS[key])
    s = re.sub(r"\^\{([^{}]*)\}", lambda m: m.group(1).translate(_SUPERSCRIPT), s)
    s = re.sub(r"\^(\w)", lambda m: m.group(1).translate(_SUPERSCRIPT), s)
    s = re.sub(r"_\{([^{}]*)\}", lambda m: m.group(1).translate(_SUBSCRIPT), s)
    s = re.sub(r"_(\d)", lambda m: m.group(1).translate(_SUBSCRIPT), s)
    s = re.sub(r"\\left|\\right|\\displaystyle", "", s)
    s = re.sub(r"\\[a-zA-Z]+", "", s)  # drop any remaining commands
    s = s.replace("{", "").replace("}", "").replace("\\\\", " ")
    return re.sub(r"\s+", " ", s).strip() or " "


def latex_available() -> bool:
    return any(shutil.which(name) for name in ("latex", "pdflatex", "xelatex", "lualatex"))


EQUATION_FONT_SIZE = 48
AXIS_LABEL_FONT_SIZE = 32
BRACE_LABEL_FONT_SIZE = 30
NUMBER_FONT_SIZE = 26
_DOUBLE_BRACE = re.compile(r"\{\{(.*?)\}\}")


def split_tex_parts(tex_strings) -> list[str]:
    """Split MathTex args into parts, isolating Manim's ``{{...}}`` groups."""
    parts: list[str] = []
    for tex in tex_strings:
        tex = str(tex)
        pos = 0
        for match in _DOUBLE_BRACE.finditer(tex):
            if tex[pos:match.start()].strip():
                parts.append(tex[pos:match.start()])
            parts.append(match.group(1))
            pos = match.end()
        if tex[pos:].strip() or not parts:
            parts.append(tex[pos:])
    return parts or [""]


def install(force: bool = True) -> bool:
    """Patch Manim's TeX classes with the Text fallback. Returns True if patched.

    ``force`` defaults to True (one no-LaTeX contract). ``force=False`` keeps
    real LaTeX where it is installed.
    """
    global _INSTALLED
    if _INSTALLED:
        return True
    if not force and latex_available():
        return False

    import manim
    from manim.constants import RIGHT
    from manim.mobject.text import tex_mobject
    from manim.mobject.text.text_mobject import Text
    from manim.mobject.types.vectorized_mobject import VGroup, VMobject

    originals = {
        tex_mobject.MathTex, tex_mobject.Tex, tex_mobject.SingleStringMathTex,
    }

    class _TexPart(Text):
        def __init__(self, tex: str, **text_kwargs):
            self.tex_string = tex
            super().__init__(tex_to_unicode(tex), **text_kwargs)

    class _TextTex(VMobject):
        """MathTex/Tex stand-in: one Text sub-object per string, in a row.

        A VMobject (not a VGroup), like real MathTex: TransformMatchingTex
        recurses into VGroups and would otherwise match individual glyphs.
        """

        default_font_size = EQUATION_FONT_SIZE

        def __init__(self, *tex_strings, font_size=None, color=None,
                     tex_to_color_map=None, arg_separator=None, **kwargs):
            size = float(font_size) if font_size is not None else float(self.default_font_size)
            text_kwargs = {k: v for k, v in kwargs.items() if k in _TEXT_KWARGS - {"font_size", "color"}}
            if color is not None:
                text_kwargs["color"] = color
            self.tex_strings = split_tex_parts(tex_strings)
            self.tex_string = " ".join(self.tex_strings)
            parts = [_TexPart(t, font_size=size, **text_kwargs) for t in self.tex_strings]
            super().__init__()
            self.add(*parts)
            if len(parts) > 1:
                self.arrange(RIGHT, buff=0.12 * size / EQUATION_FONT_SIZE)
            self._font_size = size
            self._initial_height = max(self.height, 1e-6)
            for tex, tex_color in (tex_to_color_map or {}).items():
                self.set_color_by_tex(tex, tex_color)

        @property
        def font_size(self) -> float:
            return self.height / self._initial_height * self._font_size

        @font_size.setter
        def font_size(self, value: float) -> None:
            current = self.font_size
            if value > 0 and current > 0:
                self.scale(value / current)

        def get_parts_by_tex(self, tex, substring=True, case_sensitive=True):
            def matches(part):
                a, b = (str(tex), part.tex_string)
                if not case_sensitive:
                    a, b = a.lower(), b.lower()
                return a in b if substring else a == b
            return VGroup(*[p for p in self.submobjects if matches(p)])

        def get_part_by_tex(self, tex, **kwargs):
            found = self.get_parts_by_tex(tex, **kwargs)
            return found[0] if len(found) else None

        def set_color_by_tex(self, tex, color, **kwargs):
            for part in self.get_parts_by_tex(tex, **kwargs):
                part.set_color(color)
            return self

        def set_color_by_tex_to_color_map(self, texs_to_color_map, **kwargs):
            for tex, color in texs_to_color_map.items():
                self.set_color_by_tex(tex, color, **kwargs)
            return self

        def index_of_part(self, part):
            return self.submobjects.index(part) if part in self.submobjects else -1

        def index_of_part_by_tex(self, tex, **kwargs):
            part = self.get_part_by_tex(tex, **kwargs)
            return self.index_of_part(part) if part is not None else -1

        def sort_alphabetically(self):
            self.submobjects.sort(key=lambda m: m.tex_string)

    def _sized(name, size):
        return type(name, (_TextTex,), {"default_font_size": size})

    names = {"MathTex": _TextTex, "Tex": _TextTex, "SingleStringMathTex": _TextTex}
    # Swap module-level references so internal callers and `from manim import *`
    # get the fallback.
    for mod_name, module in list(sys.modules.items()):
        if not (mod_name == "manim" or mod_name.startswith("manim.")) or module is None:
            continue
        for attr, replacement in names.items():
            if getattr(module, attr, None) in originals:
                setattr(module, attr, replacement)

    # Role sizes. Brace.get_tex/get_text build labels via the brace module's names.
    from manim.mobject.svg import brace as brace_module
    brace_label_cls = _sized("BraceLabelText", BRACE_LABEL_FONT_SIZE)
    brace_module.MathTex = brace_label_cls
    brace_module.Tex = brace_label_cls
    axis_label_cls = _sized("AxisLabelText", AXIS_LABEL_FONT_SIZE)

    from manim.mobject.graphing.number_line import NumberLine
    from manim.mobject.text.numbers import DecimalNumber

    def _wrap(cls, defaults):
        original_init = cls.__init__

        def __init__(self, *args, **kwargs):
            for key, value in defaults.items():
                if key.endswith("_constructor") or key == "mob_class":
                    if kwargs.get(key) in originals or key not in kwargs:
                        kwargs[key] = value
                else:
                    kwargs.setdefault(key, value)
            original_init(self, *args, **kwargs)

        cls.__init__ = __init__

    # NumberLine: axis/number-line labels 32; its tick numbers (DecimalNumber
    # built with NumberLine.font_size) 26.
    _wrap(NumberLine, {"label_constructor": axis_label_cls, "font_size": NUMBER_FONT_SIZE})
    _wrap(DecimalNumber, {"mob_class": _TextTex, "font_size": NUMBER_FONT_SIZE})
    _wrap(brace_module.BraceLabel, {"label_constructor": brace_label_cls,
                                    "font_size": BRACE_LABEL_FONT_SIZE})
    manim.P2L_NO_LATEX_FALLBACK = True
    _INSTALLED = True
    return True
