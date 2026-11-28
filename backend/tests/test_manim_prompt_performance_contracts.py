"""Contracts for concise, render-efficient Manim prompt composition.

These tests protect two different performance budgets:

* generated scenes should use bounded geometry and cheap state updates; and
* prompt/repair calls should not resend an unrelated specialist handbook.
"""

from pathlib import Path

from p2l.core import domain_guidance
from p2l.authoring import manim_generator
from p2l.authoring import manim_prompt_policy


def test_core_policy_specifies_render_efficient_state_updates():
    policy = manim_prompt_policy.build_core_reasoning_contract(
        10.0, ["calculus"]
    )
    normalized = " ".join(policy.split())

    assert "RENDER-EFFICIENT IMPLEMENTATION" in policy
    assert "precompute static geometry" in policy
    assert "smallest dependent mobject" in policy
    assert "Text, Axes, Surface, or a whole VGroup inside" in normalized
    assert "TransformMatchingShapes" in policy
    assert "unrelated text" in policy
    assert "font_size >= 22" in policy
    assert "at most 6 Text" in policy


def test_secondary_domains_use_a_compact_correctness_overlay():
    primary = domain_guidance.build_domain_section(["discrete_algorithms"])
    mixed = domain_guidance.build_domain_section(
        ["discrete_algorithms", "calculus"]
    )

    assert "SECONDARY DOMAIN CHECKS" in mixed
    assert "derivatives" in mixed.lower()
    assert "signed area" in mixed.lower()
    # The secondary route must add invariants, not another multi-page recipe.
    assert len(mixed) < len(primary) + 1_000


def test_repair_domain_context_is_bounded_but_keeps_physics_invariants():
    section = domain_guidance.build_domain_repair_section(
        ["mechanics", "electricity"]
    )

    assert "DOMAIN REPAIR INVARIANTS" in section
    assert "different bodies" in section
    assert "current" in section.lower()
    assert "potential difference" in section.lower()
    assert len(section) < 1_600


def test_repair_prompt_does_not_resend_generation_only_recipes():
    prompt = manim_generator._build_fix_prompt(
        "from manim import *\nclass Demo(Scene):\n    def construct(self): pass",
        "example compile error",
        "Demo",
        domain_tags=["calculus", "algebra"],
        scene_intent={
            "learning_goal": "Connect a tangent gradient to the derivative.",
            "dimension": "2d",
        },
    )

    assert "DOMAIN REPAIR INVARIANTS" in prompt
    assert "THE TANGENT SWEEP" not in prompt
    assert "log-linearisation" not in prompt
    assert len(prompt) < 10_000


def test_text_morph_gate_uses_the_scene_model_for_its_targeted_revision():
    source = (Path(__file__).resolve().parents[1] / "p2l/jobs/video_generator.py").read_text(encoding="utf-8")
    gate = source.split("def _apply_text_morph_gate", 1)[1].split(
        "def _apply_motion_gate", 1
    )[0]

    assert 'revision_role="animation"' in gate


def test_compile_repair_routes_only_the_matching_known_fix():
    prompt = manim_generator._build_fix_prompt(
        "from manim import *\nclass Demo(Scene):\n    def construct(self): pass",
        "NameError: name 'CYAN' is not defined",
        "Demo",
    )

    assert "ERROR-SPECIFIC FIX" in prompt
    assert "TEAL" in prompt
    assert "np.PI" not in prompt
    assert "Checkmark" not in prompt
    assert len(prompt) < 5_500


def test_repair_prompt_names_verified_line_apis():
    repair = manim_generator._build_fix_prompt(
        "from manim import *\nclass Demo(Scene):\n    def construct(self): pass",
        "NameError: name 'DashedCircle' is not defined",
        "Demo",
    )

    assert "DashedCircle" in repair
    assert "DashedVMobject(Circle(...))" in repair
    assert "start_point" in repair
    assert "end_point" in repair


def test_full_four_domain_storyboard_prompt_stays_within_attention_budget():
    entry = {
        "dimension": "2d",
        "primary_domain_tag": "calculus",
        "secondary_domain_tags": ["geometry", "algebra", "mechanics"],
        "learning_goal": "Connect a changing gradient to the physical rate it represents.",
        "visual_metaphor": "A moving tangent linked to a velocity arrow and readout.",
        "composition": "Graph left, physical motion right, shared time marker between them.",
        "primary_objects": ["curve", "tangent", "moving body", "velocity arrow"],
        "primary_motion": "Move one point while tangent and velocity update together.",
        "color_role": "Blue is position; gold is rate; grey is construction.",
        "camera_plan": "fixed",
        "transition_from_prev": "Continue the existing axes and time marker.",
        "opening_state": "Axes, curve, path and body are visible.",
        "ending_state": "Tangent gradient and velocity arrow visibly agree.",
        "continuity_mode": "cumulative",
        "visual_beats": [
            {"at_seconds": 1.0, "action": "Establish the path and aligned graph.", "objects": ["path", "graph"]},
            {"at_seconds": 4.0, "action": "Move the body and transform the secant into a tangent.", "objects": ["body", "tangent"]},
            {"at_seconds": 7.0, "action": "Compare tangent gradient with the velocity arrow.", "objects": ["tangent", "velocity arrow"]},
        ],
    }
    prompt = manim_generator._build_generation_prompt(
        text="As the object moves, the tangent gradient gives its instantaneous velocity.",
        animation="Link physical motion to the derivative on aligned axes.",
        previous_context={"ending_state": "the axes and time marker remain visible"},
        audio_duration=10.0,
        chapter="Differentiation in mechanics",
        objective=entry["learning_goal"],
        explanation="The derivative is the limiting rate of change.",
        storyboard_entry=entry,
        global_style="Restrained, high-contrast educational animation.",
        ledger_summary="The axes and blue/gold semantic colors are established.",
    )

    assert len(prompt) < 28_000
    assert len(prompt.splitlines()) < 430
