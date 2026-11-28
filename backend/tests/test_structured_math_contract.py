from p2l.authoring.manim_generator import _build_fix_prompt, _build_generation_prompt
from p2l.rendering.scene_checks import (
    FLAG_MANUAL_MATH_LAYOUT,
    analyze_scene_code,
    build_structured_math_feedback,
)
from p2l.rendering.scene_render_policy import visual_repair_reason


CRAMER_INTENT = {
    "learning_goal": "Use Cramer's rule to solve a 2x2 linear system",
    "key_concept": "determinants and column replacement",
    "visual_metaphor": "coefficient matrix A becomes Dx and Dy",
    "primary_motion": "replace one matrix column, then show x = Dx / D",
    "dimension": "2d",
}


def test_cramer_generation_requires_structured_math_primitives():
    prompt = _build_generation_prompt(
        "Compute x = Dx / D and y = Dy / D.",
        "Show the coefficient matrix and replace one column at a time.",
        None,
        8,
        "Cramer's rule",
        "Solve the system",
        "The determinants give the solution.",
        storyboard_entry=CRAMER_INTENT,
    )
    assert "STRUCTURED MATH PRIMITIVE CONTRACT" in prompt
    assert "matrix_label" in prompt
    assert "fraction_label" in prompt
    assert "independent Text" in prompt


def test_general_scene_does_not_receive_matrix_contract():
    prompt = _build_generation_prompt(
        "Watch the point move along the curve.",
        "Trace a graph and highlight the tangent.",
        None,
        8,
        "Differentiation",
        "Interpret a gradient",
        "The slope changes.",
        storyboard_entry={"learning_goal": "Interpret a gradient", "dimension": "2d"},
    )
    assert "STRUCTURED MATH PRIMITIVE CONTRACT" not in prompt


def test_repair_prompt_preserves_structured_math_contract():
    prompt = _build_fix_prompt(
        "from manim import *\nclass C(Scene):\n    pass",
        "NameError: matrix_label is not defined",
        "C",
        domain_tags=["linear_algebra"],
        scene_intent=CRAMER_INTENT,
    )
    assert "STRUCTURED MATH PRIMITIVE CONTRACT" in prompt
    assert "replace any hand-built primary" in prompt


def test_manual_matrix_layout_is_flagged_only_when_intent_requires_it():
    manual = """
from manim import *
class C(Scene):
    def construct(self):
        self.play(Write(Text('[')), Write(Text('2')), Write(Text('1')), Write(Text(']')))
"""
    assert FLAG_MANUAL_MATH_LAYOUT in analyze_scene_code(
        manual, requires_matrix=True
    ).static_quality_flags
    assert FLAG_MANUAL_MATH_LAYOUT not in analyze_scene_code(manual).static_quality_flags


def test_structured_math_feedback_is_actionable():
    feedback = build_structured_math_feedback([FLAG_MANUAL_MATH_LAYOUT])
    assert "matrix_label" in feedback
    assert "fraction_label" in feedback
    assert "LaTeX" in feedback


def test_structured_math_failure_is_repairable_without_advisory_qa():
    reason = visual_repair_reason(
        {"flags": [FLAG_MANUAL_MATH_LAYOUT]}, 8.0, allow_advisory=False
    )
    assert reason is not None
    assert "matrix_label" in reason[1]
