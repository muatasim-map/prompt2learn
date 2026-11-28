import ast
import sys
from pathlib import Path


from p2l.core.schemas import ManimCode, qualify_rate_functions
from p2l.jobs.video_generator import append_duration_sync

HELPER_FIRST = '''from manim import *

class HexScene(Scene):
    def construct_hexagon(self, r):
        h = RegularPolygon(6)
        if r:
            for _ in range(2):
                h.scale(r)
        return h

    def construct(self):
        self.add(self.construct_hexagon(1))
        self.wait(1)

    def helper(self):
        pass
'''


def _construct_body_source(code):
    tree = ast.parse(code)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "construct")
    return ast.get_source_segment(code, fn)


def test_sync_goes_into_construct_not_a_construct_prefixed_helper():
    out = append_duration_sync(HELPER_FIRST, 5.0)
    ast.parse(out)  # previously IndentationError-prone
    assert "_target = 5.0000" in _construct_body_source(out)


def test_sync_respects_two_space_indentation():
    code = "from manim import *\nclass S(Scene):\n  def construct(self):\n    self.wait(1)\n  def other(self):\n    pass\n"
    out = append_duration_sync(code, 3.0)
    ast.parse(out)
    assert "_target = 3.0000" in _construct_body_source(out)


def test_sync_goes_into_last_copy_when_module_is_duplicated():
    one = (
        "from manim import *\n\n"
        "class S(Scene):\n"
        "    def construct(self):\n"
        "        self.wait(1)\n"
    )
    out = append_duration_sync(one + "\n" + one, 4.0)
    ast.parse(out)
    assert out.rindex("_target = 4.0000") > out.rindex("class S(Scene)")


def test_sync_leaves_unparseable_code_alone():
    bad = "class S(Scene):\n    def construct(self)\n        pass\n"
    assert append_duration_sync(bad, 3.0) == bad


def test_bare_easing_is_qualified():
    code = "self.play(FadeIn(d), rate_func=ease_out_cubic)\nf = ease_out_back"
    out = qualify_rate_functions(code)
    assert "rate_func=rate_functions.ease_out_cubic" in out
    assert "f = rate_functions.ease_out_back" in out


def test_qualified_strings_and_local_names_untouched():
    code = (
        "a = rate_functions.ease_out_cubic\n"
        "t = Text('ease_out_cubic')\n"
        "def ease_in_sine(t):\n    return t\n"
        "b = ease_in_sine\n"
    )
    assert qualify_rate_functions(code) == code


def test_manimcode_validation_accepts_and_fixes_bare_easing():
    src = (
        "from manim import *\n\nclass S(Scene):\n    def construct(self):\n"
        "        self.play(Create(Square()), rate_func=ease_in_out_cubic)\n"
    )
    code = ManimCode(content=src, class_name="S")
    assert "rate_functions.ease_in_out_cubic" in code.content
