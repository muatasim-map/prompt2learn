import sys


from p2l.media.cache_keys import (  # noqa: E402
    compute_scene_cache_key,
    compute_script_cache_key,
    compute_subtitle_cache_key,
)


def test_script_scene_and_subtitle_caches_are_language_isolated():
    common = dict(
        text="Force and acceleration",
        animation="Show a force arrow",
        index=1,
        previous_context=None,
        provider="gemini",
        model="model",
        audio_duration=6,
    )
    assert compute_scene_cache_key(**common, language="en") != compute_scene_cache_key(**common, language="ar")
    assert compute_scene_cache_key(**common, language="es") != compute_scene_cache_key(**common, language="fr")
    script = dict(
        topic="Newton's second law", provider="gemini", model="model",
        target_duration=60, explanation_mode="general", curriculum_profile="general",
    )
    assert compute_script_cache_key(**script, language="en") != compute_script_cache_key(**script, language="ta")
    assert compute_script_cache_key(**script, language="es") != compute_script_cache_key(**script, language="fr")
    assert compute_subtitle_cache_key("F = ma", "en") != compute_subtitle_cache_key("F = ma", "ar")
    assert compute_subtitle_cache_key("F = ma", "es") != compute_subtitle_cache_key("F = ma", "fr")


def test_unknown_cache_language_normalizes_to_english():
    common = dict(
        text="x", animation="y", index=1, previous_context=None,
        provider="gemini", model="model", audio_duration=1,
    )
    assert compute_scene_cache_key(**common, language="unknown") == compute_scene_cache_key(**common, language="en")
