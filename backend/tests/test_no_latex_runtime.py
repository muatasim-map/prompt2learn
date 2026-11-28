import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "p2l_runtime"

from p2l_runtime.no_latex_runtime import tex_to_unicode


def test_tex_to_unicode_common_forms():
    assert tex_to_unicode(r"$x^2 + y^{2}$") == "x² + y²"
    assert tex_to_unicode(r"\frac{a}{b}") == "(a)/(b)"
    assert tex_to_unicode(r"120^\circ \times 3") == "120° × 3"
    assert tex_to_unicode(r"\text{Perimeter}") == "Perimeter"
    assert tex_to_unicode("") == " "


def test_render_env_enables_shim():
    from p2l.rendering import concat_video

    assert concat_video._manim_env(SRC)["P2L_NO_LATEX_SHIM"] == "1"


def test_latex_backed_calls_build_without_latex():
    # Job 69c21633 scene 6 crashed on Axes.get_axis_labels("Cell", ...) because
    # MathTex shells out to a LaTeX binary that is not installed. Run isolated
    # so the patch does not leak into other tests.
    code = (
        "import no_latex_runtime\n"
        "assert no_latex_runtime.install(force=True)\n"
        "from manim import *\n"
        "ax = Axes(x_range=[0,3], y_range=[0,3], axis_config={'include_numbers': True})\n"
        "ax.get_axis_labels(x_label='Cell', y_label='P')\n"
        "MathTex(r'\\frac{1}{2}', color=RED).get_part_by_tex('1')\n"
        "Tex('Hello').set_color_by_tex('H', BLUE)\n"
        "DecimalNumber(3.14)\n"
        "NumberLine(x_range=[0, 5], include_numbers=True)\n"
        "print('OK')\n"
    )
    env = dict(os.environ, PYTHONPATH=str(SRC), PATH="")  # PATH="" hides any LaTeX
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env=env, timeout=240)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "OK" in out.stdout


def test_split_tex_parts_honours_double_braces():
    from p2l_runtime.no_latex_runtime import split_tex_parts

    assert split_tex_parts(["a^2", "+", "b^2"]) == ["a^2", "+", "b^2"]
    assert split_tex_parts(["{{x}}^2 + {{y}}"]) == ["x", "^2 + ", "y"]
    assert split_tex_parts([]) == [""]


def test_parts_role_sizes_and_matching_transform():
    code = (
        "import no_latex_runtime\n"
        "assert no_latex_runtime.install()\n"  # always on, even if LaTeX existed
        "from manim import *\n"
        "eq = MathTex('a^2', '+', 'b^2', '=', 'c^2')\n"
        "assert len(eq) == 5 and eq[4].tex_string == 'c^2'\n"
        "eq.set_color_by_tex('c^2', YELLOW)\n"
        "assert eq[4].get_color() == ManimColor(YELLOW) and eq[0].get_color() != ManimColor(YELLOW)\n"
        "assert eq.get_part_by_tex('zzz') is None\n"
        "assert abs(eq.font_size - 48) < 0.5\n"
        "assert abs(MathTex('x', font_size=20).font_size - 20) < 0.5\n"  # model size wins
        "ax = Axes(x_range=[0,3], y_range=[0,3], axis_config={'include_numbers': True})\n"
        "lab = ax.get_axis_labels(x_label='Cell', y_label='P')\n"
        "assert abs(lab[0].font_size - 32) < 0.5, lab[0].font_size\n"
        "assert abs(DecimalNumber(3.14).font_size - 26) < 0.5\n"
        "assert abs(DecimalNumber(3.14, font_size=60).font_size - 60) < 0.5\n"
        "assert abs(BraceLabel(Square(), 'side').label.font_size - 30) < 0.5\n"
        "class S(Scene):\n"
        "    def construct(self):\n"
        "        a = MathTex('a', '+', 'b'); b = MathTex('b', '+', 'a')\n"
        "        self.play(TransformMatchingTex(a, b), run_time=0.1)\n"
        "with tempconfig({'dry_run': True, 'quality': 'low_quality'}):\n"
        "    S().render()\n"
        "print('OK')\n"
    )
    env = dict(os.environ, PYTHONPATH=str(SRC))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env=env, timeout=240)
    assert out.returncode == 0, out.stderr[-2500:]
    assert "OK" in out.stdout
