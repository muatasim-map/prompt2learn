"""Characterization tests for content-addressed generation cache keys."""

from p2l.media.cache_keys import compute_scene_cache_key, compute_script_cache_key


def test_scene_cache_key_is_deterministic_for_the_same_inputs():
    kwargs = {
        "text": "Explain a parabola",
        "animation": "Show the focus and directrix",
        "index": 0,
        "previous_context": {
            "text": "Coordinate axes",
            "metaphor": "A moving point",
            "ending_state": "Point on curve",
        },
        "provider": "gemini",
        "model": "gemini-animation",
        "audio_duration": 8.0,
        "chapter": "Quadratics",
        "objective": "Connect equation and graph",
        "explanation": "The curve is defined by equal distances.",
        "visual_key": "parabola-focus",
        "explanation_mode": "visual_proof",
        "curriculum_profile": "aqa_maths",
        "render_quality": "medium",
    }

    assert compute_scene_cache_key(**kwargs) == compute_scene_cache_key(**kwargs)


def test_scene_cache_key_normalizes_unknown_render_quality_to_low():
    kwargs = {
        "text": "Explain vectors",
        "animation": "Draw two arrows",
        "index": 1,
        "previous_context": None,
        "provider": "gemini",
        "model": "gemini-animation",
        "audio_duration": 5.0,
    }

    assert compute_scene_cache_key(**kwargs, render_quality="unknown") == compute_scene_cache_key(
        **kwargs, render_quality="low"
    )


def test_script_cache_key_changes_when_prompt_inputs_change():
    base = dict(
        topic="Explain integration",
        provider="gemini",
        model="gemini-script",
        target_duration=60,
        explanation_mode="general",
        curriculum_profile="general",
    )

    changed = {**base, "explanation_mode": "worked_example"}

    assert compute_script_cache_key(**base) != compute_script_cache_key(**changed)
