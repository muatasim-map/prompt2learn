"""Regression contracts for the staged prompt-policy improvement."""

from p2l.planning import animations
from p2l.core import learning_profiles
from p2l.authoring import manim_generator
from p2l.authoring import manim_prompt_policy
from p2l.planning import storyboard


def test_script_prompt_requires_visible_evidence_and_one_visual_system():
    prompt = animations._build_prompt("Explain differentiation", 30)

    assert "ONE clear learning objective" in prompt
    assert "ONE dominant visual system" in prompt
    assert "visible evidence" in prompt
    assert "TEACHING-FIRST CINEMATIC EXPLAINER" in prompt
    assert "does not earn a place in the scene" in prompt
    assert "concise means no filler" in prompt
    assert "Create an engaging and educational script" not in prompt


def test_script_schema_repair_preserves_pedagogy_and_duration_contracts():
    prompt = animations._build_repair_prompt(
        "Explain differentiation",
        30,
        '[{"chapter": "Calculus", "text": "A tangent gives the gradient."}]',
        "animation is required",
    )

    assert "Preserve every valid scene and valid field" in prompt
    assert "visible evidence" in prompt
    assert "teaching-first cinematic" in prompt.lower()
    assert "word budget" in prompt
    assert "visual/narration alignment" in prompt.lower()
    assert "MATHS AND PHYSICS VISUAL PLANNING" in prompt


def test_storyboard_prompt_uses_evidence_beats_and_a_real_2d_default():
    prompt = storyboard._build_prompt(
        "differentiation",
        [{
            "chapter": "Calculus",
            "text": "The tangent gradient is the derivative.",
            "objective": "Connect the tangent to the derivative.",
            "explanation": "The derivative is a local rate of change.",
        }],
        30,
        "Clean educational animation.",
    )
    normalized = " ".join(prompt.split())

    for beat_type in ("setup", "change", "comparison", "measurement", "inference", "conclusion"):
        assert beat_type in normalized.lower()
    assert "roughly every 2-3 seconds" in normalized
    assert "2d is the default" in normalized.lower()
    assert "DEFAULT TO 2.5d" not in prompt
    assert "ABOUT A THIRD" not in prompt
    assert "237 rendered scenes" not in prompt
    assert "UNIQUE concrete metaphor" not in prompt


def test_storyboard_repair_includes_previous_output_and_limits_the_rewrite():
    previous = '{"global_style":{"palette":"blue"},"scenes":[{"index":1,"learning_goal":"g"}]}'
    prompt = storyboard._build_repair_prompt(
        "BASE STORYBOARD CONTRACT",
        previous,
        ["Scenes 1 and 2 repeat the same composition"],
    )

    assert previous in prompt
    assert "Change only the fields implicated" in prompt
    assert "learning goals, domain routing, curriculum topics" in prompt
    assert "video-level composer intent" in prompt
    assert "BASE STORYBOARD CONTRACT" in prompt


def _manim_prompt(domain="general", dimension="2d", camera_plan=None):
    return manim_generator._build_generation_prompt(
        text="Explain the relationship.",
        animation="Transform the visual model to reveal the relationship.",
        previous_context=None,
        audio_duration=9.0,
        chapter="Explanation",
        objective="Make the relationship visible.",
        explanation="The visible change is the evidence.",
        storyboard_entry={
            "dimension": dimension,
            "primary_domain_tag": domain,
            "camera_plan": camera_plan,
        },
        global_style="Clean educational animation.",
        ledger_summary="",
    )


def test_core_policy_routes_detailed_maths_only_to_maths_scenes():
    maths = manim_prompt_policy.build_core_reasoning_contract(9, ["calculus"])
    general = manim_prompt_policy.build_core_reasoning_contract(9, ["general"])

    for requirement in (
        "notation and domains",
        "sign conventions",
        "axis scales",
        "graphical or geometric meaning",
    ):
        assert requirement in maths
        assert requirement not in general


def test_core_policy_routes_physics_system_model_and_cause_effect_rules():
    physics = manim_prompt_policy.build_core_reasoning_contract(9, ["mechanics"])
    general = manim_prompt_policy.build_core_reasoning_contract(9, ["general"])

    for requirement in (
        "physical system",
        "reference frame",
        "assumptions",
        "conceptual model",
        "force to acceleration",
        "different bodies",
    ):
        assert requirement in physics
        assert requirement not in general


def test_core_policy_defines_teaching_first_cinematic_visual_reasoning():
    prompt = manim_prompt_policy.build_core_reasoning_contract(9, ["mechanics"])
    normalized = " ".join(prompt.split()).lower()

    assert "teaching-first cinematic standard" in normalized
    assert "what the learner understands because it exists or moves" in normalized
    assert "question -> setup -> intervention -> observed consequence -> inference" in normalized
    assert "cannot count as a teaching beat" in normalized
    assert "delete it" in normalized


def test_storyboard_encodes_cinematic_direction_as_visible_teaching_evidence():
    prompt = storyboard._build_prompt(
        "electromagnetic induction",
        [{
            "chapter": "Fields",
            "text": "Moving the magnet changes flux and induces an emf.",
            "objective": "Connect changing flux to induced emf.",
            "explanation": "The measured emf responds to the flux change.",
        }],
        30,
        "Clean educational animation.",
        curriculum_profile="aqa_a_level_physics",
    )
    normalized = " ".join(prompt.split()).lower()

    assert "teaching-first cinematic direction" in normalized
    assert "visual evidence chain" in normalized
    assert "does not count as a visual beat" in normalized
    assert "infer the conclusion before" in normalized


def test_storyboard_runs_a_video_level_composer_preflight_before_scene_planning():
    prompt = storyboard._build_prompt(
        "Cramer's rule",
        [{
            "chapter": "Linear systems",
            "text": "The determinants locate the unique intersection.",
            "objective": "Connect the algebraic solution to two intersecting lines.",
            "explanation": "Column replacement solves for each coordinate.",
        }],
        30,
        "Clean educational animation.",
    )
    normalized = " ".join(prompt.split()).lower()

    for requirement in (
        "composer preflight",
        "central learner question",
        "assumed prerequisite",
        "aha moment",
        "real misconception",
        "primary narrative pattern",
        "representation bridge",
    ):
        assert requirement in normalized
    assert "encode the decisions into the existing storyboard fields" in normalized


def test_storyboard_composer_offers_fitting_narrative_patterns_without_forcing_novelty():
    prompt = storyboard._build_prompt(
        "Cramer's rule",
        [{"chapter": "C", "text": "T", "objective": "O", "explanation": "E"}],
        30,
        "Clean educational animation.",
    )
    normalized = " ".join(prompt.split()).lower()

    for pattern in (
        "mystery -> investigation -> resolution",
        "build-up -> payoff",
        "two perspectives -> unity",
        "wrong -> less wrong -> right",
        "specific -> general",
    ):
        assert pattern in normalized
    assert "one coherent visual world" in normalized
    assert "do not create variety merely to satisfy a pattern" in normalized


def test_probability_statistics_receives_maths_correctness_guidance():
    prompt = manim_prompt_policy.build_core_reasoning_contract(
        9, ["probability_statistics"]
    )

    assert "notation and domains" in prompt
    assert "probability" in prompt.lower()


def test_derivation_mode_recommends_only_no_latex_transformations():
    prompt = learning_profiles.build_manim_guidance(
        "derivation_visual_proof", "aqa_a_level_mathematics"
    )

    assert "TransformMatchingTex" not in prompt
    assert "TransformMatchingShapes" in prompt
    assert "plain Text" in prompt


def test_generation_prompt_removes_unsupported_benchmark_claims():
    prompt = _manim_prompt("geometry")

    for claim in (
        "3x MORE THAN THE ENTIRE REST OF THE SCENE",
        "measured 40s against 3.6s",
        "Measured across 237 rendered scenes",
    ):
        assert claim not in prompt


def test_2d_and_2p5d_prompts_do_not_force_layered_depth():
    flat = _manim_prompt("algebra", "2d")
    layered = _manim_prompt("algebra", "2.5d")

    assert "LIFT INTO DEPTH" not in flat
    assert "stay in 2d" in flat.lower()
    assert "Apply 2.5D depth across all" not in layered
    assert "educational reason" in layered


def test_generation_prefers_representation_fitness_over_forced_novelty():
    prompt = _manim_prompt("calculus", "2d")

    assert "make it concrete + unique" not in prompt
    assert "continuity teaches more than novelty" in prompt


def test_2d_family_camera_plans_use_moving_camera_scene_consistently():
    for dimension, plan in (
        ("2d", "One slow pullback to reveal the graph and tangent together"),
        ("2.5d", "One slow reframe to preserve the layered comparison"),
    ):
        prompt = _manim_prompt("calculus", dimension, plan)
        assert "MUST inherit from MovingCameraScene" in prompt
        assert "self.camera.frame.animate" in prompt
        assert "at most ONE" in prompt


def test_3d_camera_is_fixed_by_default_but_allows_one_justified_reorientation():
    fixed = _manim_prompt("linear_algebra", "3d", None)
    moving = _manim_prompt(
        "linear_algebra",
        "3d",
        "One slow reorientation to show that the vectors lie in the same plane",
    )

    assert "ONE fixed camera orientation" in fixed
    assert "DO NOT use move_camera" in fixed
    assert "MUST inherit from ThreeDScene" in moving
    assert "at most ONE move_camera" in moving
    assert "move_camera(phi=..., theta=..., run_time=...)" in moving
    assert "begin_ambient_camera_rotation" in moving


def test_repair_uses_the_same_camera_contract_as_generation():
    intent = {
        "dimension": "2d",
        "camera_plan": "One slow zoom toward the tangent and then restore",
        "learning_goal": "Connect tangent gradient to the derivative.",
    }
    prompt = manim_generator._build_fix_prompt(
        "class Lesson(MovingCameraScene):\n    pass",
        "example error",
        "Lesson",
        domain_tags=["calculus"],
        scene_intent=intent,
    )

    assert "MovingCameraScene stays a MovingCameraScene" in prompt
    assert "self.camera.frame.animate" in prompt
    assert "Never MovingCameraScene" not in prompt
    assert "Keep the exact class name `Lesson`" in prompt


def test_repair_preserves_successful_states_beats_and_3d_camera_intent():
    intent = {
        "dimension": "3d",
        "camera_plan": "One slow reorientation to reveal the plane normal",
        "learning_goal": "See why the normal is perpendicular to the plane.",
        "opening_state": "axes, plane, and normal are visible",
        "ending_state": "the right-angle marker remains beside the normal",
        "visual_beats": [
            {"at_seconds": 3.0, "action": "project the normal onto the plane"},
            {"at_seconds": 6.0, "action": "reveal the right-angle marker"},
        ],
    }
    prompt = manim_generator._build_fix_prompt(
        "class SpatialLesson(ThreeDScene):\n    pass",
        "example error",
        "SpatialLesson",
        domain_tags=["linear_algebra"],
        scene_intent=intent,
    )

    assert "Opening state: axes, plane, and normal are visible" in prompt
    assert "Ending state: the right-angle marker remains beside the normal" in prompt
    assert "project the normal onto the plane" in prompt
    assert "reveal the right-angle marker" in prompt
    assert "at most ONE justified move_camera" in prompt
    assert "ThreeDScene stays a ThreeDScene" in prompt


def test_compile_repair_preserves_the_visual_evidence_chain_without_spectacle():
    prompt = manim_generator._build_fix_prompt(
        "class MotorLesson(Scene):\n    pass",
        "example error",
        "MotorLesson",
        domain_tags=["mechanics", "magnetism"],
        scene_intent={
            "learning_goal": "Connect current reversal to force reversal.",
            "visual_beats": [
                {"at_seconds": 2.0, "action": "reverse the current arrow"},
                {"at_seconds": 4.0, "action": "show the force arrow reverse"},
            ],
        },
    )
    normalized = " ".join(prompt.split()).lower()

    assert "teaching-first repair gate" in normalized
    assert "cause-to-effect evidence chain" in normalized
    assert "decorative effects or camera motion" in normalized
    assert "physics cause-and-measurement" in normalized
    assert "correct body" in normalized
