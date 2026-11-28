"""Tests for Pydantic script/scene validation."""

import pytest

from p2l.core import schemas
from p2l.core.schemas import (
    MAX_SCENES,
    ScriptValidationError,
    parse_manim_code,
    parse_script,
    parse_script_from_text,
    validate_target_duration,
)


def _scene(**overrides):
    base = {
        "chapter": "Chapter 1: Intro",
        "text": "Language models turn text into numbers.",
        "animation": "Show the word Hello then split into tokens.",
        "objective": "Understand tokenization.",
        "explanation": "Text is parsed into tokens mapped to ids.",
    }
    base.update(overrides)
    return base


def test_valid_script_parses():
    script = parse_script([_scene(), _scene(duration=8.0)])
    assert len(script.scenes) == 2
    assert script.scenes[1].duration == 8.0
    dicts = script.as_scene_dicts()
    assert dicts[0]["chapter"] == "Chapter 1: Intro"


def test_blank_text_rejected():
    with pytest.raises(ScriptValidationError) as exc:
        parse_script([_scene(text="   ")])
    assert "text" in str(exc.value)


def test_blank_animation_rejected():
    with pytest.raises(ScriptValidationError):
        parse_script([_scene(animation="")])


def test_missing_field_rejected():
    bad = _scene()
    del bad["objective"]
    with pytest.raises(ScriptValidationError):
        parse_script([bad])


def test_too_many_scenes_rejected():
    with pytest.raises(ScriptValidationError):
        parse_script([_scene() for _ in range(MAX_SCENES + 1)])


def test_zero_scenes_rejected():
    with pytest.raises(ScriptValidationError):
        parse_script([])


def test_excessively_long_text_rejected():
    with pytest.raises(ScriptValidationError):
        parse_script([_scene(text="x" * (schemas.MAX_TEXT_CHARS + 1))])


def test_unicode_preserved():
    script = parse_script([_scene(text="¿Qué es un modelo? 日本語 café", chapter="Capítulo 1")])
    assert "日本語" in script.scenes[0].text
    assert "café" in script.scenes[0].text


def test_whitespace_normalized_but_newlines_kept():
    script = parse_script([_scene(text="hello    world\nsecond   line")])
    assert script.scenes[0].text == "hello world\nsecond line"


def test_scene_duration_over_max_rejected():
    with pytest.raises(ScriptValidationError):
        parse_script([_scene(duration=999)])


def test_non_positive_duration_becomes_none():
    script = parse_script([_scene(duration=0)])
    assert script.scenes[0].duration is None


def test_object_with_scenes_key():
    script = parse_script({"scenes": [_scene()]})
    assert len(script.scenes) == 1


def test_markdown_fenced_json_extracted():
    raw = '```json\n[' + '{"chapter":"C","text":"t","animation":"a","objective":"o","explanation":"e"}' + ']\n```'
    script = parse_script_from_text(raw)
    assert script.scenes[0].chapter == "C"


def test_invalid_json_text_raises():
    with pytest.raises(ScriptValidationError):
        parse_script_from_text("not json at all")


def test_extra_future_fields_allowed():
    # Forward-compatibility: template/style fields must not break validation.
    script = parse_script([_scene(style="dark", transition="fade")])
    assert script.scenes[0].chapter


def test_target_duration_clamped():
    assert validate_target_duration(1) == schemas.MIN_TARGET_DURATION
    assert validate_target_duration(99999) == schemas.MAX_TARGET_DURATION
    assert validate_target_duration("60") == 60
    assert validate_target_duration("bad") == 60


def test_manim_code_validation():
    code = parse_manim_code({"content": "from manim import *\nclass A(Scene):\n    def construct(self): pass", "class_name": "A"})
    assert code.class_name == "A"


def test_manim_code_blank_rejected():
    with pytest.raises(ScriptValidationError):
        parse_manim_code({"content": "   ", "class_name": "A"})


def test_manim_code_invalid_class_name_rejected():
    with pytest.raises(ScriptValidationError):
        parse_manim_code({"content": "class A(Scene): pass", "class_name": "1bad name"})


def test_manim_code_rejects_invalid_python_syntax():
    with pytest.raises(ScriptValidationError, match="valid Python"):
        parse_manim_code({
            "content": "from manim import *\nclass Demo(Scene)\n    pass",
            "class_name": "Demo",
        })


def test_manim_code_requires_declared_scene_class():
    with pytest.raises(ScriptValidationError, match="must define class Demo"):
        parse_manim_code({
            "content": "from manim import *\nclass Other(Scene):\n    pass",
            "class_name": "Demo",
        })


@pytest.mark.parametrize(
    "name",
    ["CYAN", "AMBER", "MAGENTA", "LIME", "ORANGE_D", "TRANSPARENT", "Right", "DashedCircle"],
)
def test_manim_code_rejects_known_invalid_color_names(name):
    with pytest.raises(ScriptValidationError, match="unsupported Manim name"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                f"    def construct(self): self.add(Circle(color={name}))"
            ),
            "class_name": "Demo",
        })


def test_manim_code_qualifies_bare_css_easing_name():
    code = parse_manim_code({
        "content": (
            "from manim import *\n"
            "class Demo(Scene):\n"
            "    def construct(self):\n"
            "        self.play(Create(Circle()), rate_func=ease_out_cubic)"
        ),
        "class_name": "Demo",
    })
    assert "rate_func=rate_functions.ease_out_cubic" in code.content


def test_manim_code_rejects_curved_arrow_without_both_endpoints():
    with pytest.raises(ScriptValidationError, match="start_point and end_point"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                "        self.add(CurvedArrow(angle=PI / 2))"
            ),
            "class_name": "Demo",
        })


@pytest.mark.parametrize(
    "expression",
    [
        "CurvedArrow(LEFT, RIGHT, angle=PI / 2)",
        "CurvedArrow(start_point=LEFT, end_point=RIGHT, angle=PI / 2)",
    ],
)
def test_manim_code_accepts_curved_arrow_with_both_endpoints(expression):
    parsed = parse_manim_code({
        "content": (
            "from manim import *\n"
            "class Demo(Scene):\n"
            "    def construct(self):\n"
            f"        self.add({expression})"
        ),
        "class_name": "Demo",
    })
    assert parsed.class_name == "Demo"


def test_manim_code_rejects_add_on_a_statically_known_list():
    with pytest.raises(ScriptValidationError, match=r"list.*\.add"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                "        labels = []\n"
                "        labels.add(Text('x'))\n"
            ),
            "class_name": "Demo",
        })


def test_manim_code_requires_visual_primitives_import_for_helpers():
    with pytest.raises(ScriptValidationError, match="visual_primitives"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self): self.add(make_box('Input'))"
            ),
            "class_name": "Demo",
        })


def test_manim_code_requires_visual_primitives_import_for_math_helpers():
    with pytest.raises(ScriptValidationError, match="visual_primitives"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self): self.add(fraction_label('ΔV', 'Δt'))"
            ),
            "class_name": "Demo",
        })


def test_manim_code_accepts_an_imported_math_helper():
    code = parse_manim_code({
        "content": (
            "from manim import *\n"
            "from visual_primitives import fraction_label\n"
            "class Demo(Scene):\n"
            "    def construct(self): self.add(fraction_label('ΔV', 'Δt'))"
        ),
        "class_name": "Demo",
    })
    assert code.class_name == "Demo"


@pytest.mark.parametrize("invalid_name", ["Animate", "GrowFromBottom"])
def test_manim_code_rejects_known_nonexistent_animation_names(invalid_name):
    with pytest.raises(ScriptValidationError, match=invalid_name):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                f"        self.play({invalid_name}(Circle()))\n"
            ),
            "class_name": "Demo",
        })


def test_manim_code_rejects_known_invalid_keyword_and_method():
    with pytest.raises(ScriptValidationError, match="DIRECTION|stretch_in_place"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                "        dot = Dot(DIRECTION=RIGHT)\n"
                "        dot.stretch_in_place(2, 0)\n"
            ),
            "class_name": "Demo",
        })


@pytest.mark.parametrize(
    "snippet, invalid_api",
    [
        ("circle.clone()", "clone"),
        ("numpy.linalg_norm([1, 2])", "linalg_norm"),
    ],
)
def test_manim_code_rejects_known_runtime_api_mistakes(snippet, invalid_api):
    with pytest.raises(ScriptValidationError, match=invalid_api):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "import numpy\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                "        circle = Circle()\n"
                f"        self.add({snippet})\n"
            ),
            "class_name": "Demo",
        })


@pytest.mark.parametrize("invalid_keyword", ["rx_range", "about_edge"])
def test_manim_code_rejects_render_proven_invalid_keywords(invalid_keyword):
    with pytest.raises(ScriptValidationError, match=invalid_keyword):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                f"        self.add(Circle({invalid_keyword}=RIGHT))\n"
            ),
            "class_name": "Demo",
        })


@pytest.mark.parametrize("constructor", ["ImageMobject", "SVGMobject"])
def test_manim_code_rejects_unavailable_external_asset_paths(constructor):
    with pytest.raises(ScriptValidationError, match="external asset"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                f"        self.add({constructor}('missing-file.png'))\n"
            ),
            "class_name": "Demo",
        })


def test_manim_code_accepts_qualified_easing_and_imported_helper():
    code = parse_manim_code({
        "content": (
            "from manim import *\n"
            "from visual_primitives import make_box\n"
            "class Demo(Scene):\n"
            "    def construct(self):\n"
            "        box = make_box('Input')\n"
            "        self.play(FadeIn(box), rate_func=rate_functions.ease_out_cubic)"
        ),
        "class_name": "Demo",
    })
    assert code.class_name == "Demo"


@pytest.mark.parametrize(
    "snippet, expected",
    [
        ("self.add(SurroundingBox(Circle()))", "SurroundingBox"),
        ("matrix.columns", "columns"),
        ("matrix.rows", "rows"),
        ("matrix.entries", "entries"),
    ],
)
def test_manim_code_rejects_observed_generated_api_hallucinations(snippet, expected):
    with pytest.raises(ScriptValidationError, match=expected):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                "        matrix = VGroup(Circle())\n"
                f"        {snippet}\n"
            ),
            "class_name": "Demo",
        })


def test_manim_code_rejects_rendering_a_mobject_as_text():
    with pytest.raises(ScriptValidationError, match="mobject.*text"):
        parse_manim_code({
            "content": (
                "from manim import *\n"
                "class Demo(Scene):\n"
                "    def construct(self):\n"
                "        matrix = VGroup(Circle(), Square())\n"
                "        self.add(Text(str(matrix)))\n"
            ),
            "class_name": "Demo",
        })
