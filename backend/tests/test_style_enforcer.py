import sys
from pathlib import Path


from p2l.authoring.style_enforcer import enforce_style, nearest_palette_color
from p2l_runtime.visual_primitives import COLOR_FAMILIES, DEFAULT_SCENE_BACKGROUND, PALETTE_HEX


def test_palette_has_22_colours_and_black_canvas():
    assert len(PALETTE_HEX) == 22 and len(set(PALETTE_HEX)) == 22
    assert len(COLOR_FAMILIES) == 10
    assert DEFAULT_SCENE_BACKGROUND == "#000000"


def test_background_assignments_become_pure_black():
    code = (
        "from manim import *\n"
        "class S(Scene):\n"
        "    def construct(self):\n"
        "        self.camera.background_color = \"#1a1a2e\"  # navy\n"
        "        set_scene_background(self, '#07111F')\n"
    )
    out, report = enforce_style(code)
    assert 'self.camera.background_color = "#000000"' in out
    assert "set_scene_background(self)" in out
    assert "1a1a2e" not in out and report["background_rewrites"] == 2
    compile(out, "s", "exec")


def test_off_palette_colours_snap_and_palette_colours_stay():
    code = (
        "from manim import *\n"
        "class S(Scene):\n"
        "    def construct(self):\n"
        "        a = Circle(color=BLUE_E, fill_color='#ff0000')\n"
        "        b = Square(color='#22D3EE')\n"
        "        c = BLUE.interpolate(RED, 0.5)\n"
        "        d = Dot(color=BLACK)\n"
        "        e = self.BLUE if False else 1\n"
    )
    out, report = enforce_style(code)
    assert "'#22D3EE'" in out                      # already a palette colour
    assert "color=BLACK" in out                    # black is the canvas, kept
    assert "self.BLUE" in out                      # attributes are not colours
    assert 'ManimColor("' in out and "BLUE_E" not in out
    assert all(new in PALETTE_HEX for _old, new in report["color_swaps"])
    compile(out, "s", "exec")


def test_locally_defined_names_and_strings_are_not_touched():
    code = "BLUE = '#123456'\nlabel = Text('BLUE sky')\nx = BLUE\n"
    out, _ = enforce_style(code)
    assert "x = BLUE" in out and "'BLUE sky'" in out


def test_nearest_colour_rules():
    assert nearest_palette_color("#000000") == "#000000"
    assert nearest_palette_color("#FFFFFF") == "#F8FAFC"
    assert nearest_palette_color("#808080") == "#6B7280"
    assert nearest_palette_color("#22d3ee") == "#22d3ee"


def test_broken_code_is_returned_unchanged():
    code = "def f(:\n  x = '#123456'\n"
    out, report = enforce_style(code)
    assert out == code or report.get("color_swaps") == []


def test_dim_small_text_is_brightened_but_big_decorative_glyphs_stay():
    from p2l.authoring.style_enforcer import brighten_dim_text

    code = (
        "a = Text('Perpetual dark', font_size=24, color=TEXT_COLOR).set_opacity(.5)\n"
        "b = Text('Oceans', font_size=26, color=SUBJECT_DEEP)\n"
        "c = Text('?', font_size=74, color=TEXT_COLOR).set_opacity(.28)\n"
        "d = Text('ok', font_size=26, color=TEXT_COLOR).set_opacity(.9)\n"
        "e = Circle(color=SUBJECT_DEEP).set_opacity(.3)\n"
    )
    out, notes = brighten_dim_text(code)
    lines = out.splitlines()
    assert ".set_opacity(0.75)" in lines[0]
    assert "color=TEXT_COLOR" in lines[1]
    assert lines[2] == code.splitlines()[2]
    assert lines[3] == code.splitlines()[3]
    assert lines[4] == code.splitlines()[4]
    assert len(notes) == 2
