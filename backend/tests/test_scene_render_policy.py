"""Characterization tests for the extracted scene-render policy boundary."""

from p2l.rendering import scene_render_policy as policy
from p2l.jobs import video_generator as video_generator


def test_compile_policy_is_available_without_orchestration():
    assert policy.is_timeout_error("Timeout: compilation exceeded 120 seconds")
    assert policy.should_use_fallback_card("Timeout: compilation exceeded 120 seconds")
    assert policy.should_use_fallback_card("NameError: Circle")


def test_legacy_video_generator_helpers_preserve_policy_results():
    error = "Traceback\nNameError: Circle"
    assert video_generator._compile_error_signature(error) == policy.compile_error_signature(error)
    assert video_generator._visual_repair_reason(
        {"blank": True, "flags": []}, 8.0
    ) == policy.visual_repair_reason({"blank": True, "flags": []}, 8.0)


def test_fallback_source_keeps_stable_scene_contract():
    code, class_name = policy.generate_fallback_card_code(
        2, {"chapter": "Vectors", "objective": "Show direction"}, 5.0
    )
    assert class_name == "FallbackCardScene2"
    assert f"class {class_name}(Scene)" in code
    assert "Show direction" in code


def test_valve_fallback_preserves_a_teachable_cross_section():
    code, class_name = policy.generate_fallback_card_code(
        5,
        {"chapter": "Valve restriction", "objective": "Show fluid flow through a pipe"},
        8.0,
        scene={
            "text": "Rotate the ball valve to a partial opening and restrict fluid flow.",
            "animation": "A ball valve rotates inside the pipe.",
        },
    )
    assert class_name == "FallbackValveScene5"
    assert "class FallbackValveScene5(Scene)" in code
    assert "pipe_top" in code and "housing" in code and "bore" in code
    assert "RoundedRectangle(corner_radius=0.2, width=10.0" not in code
