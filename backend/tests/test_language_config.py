import sys


from p2l.core.language_config import (  # noqa: E402
    SUPPORTED_LANGUAGE_CODES,
    build_language_prompt_guidance,
    build_narration_tone_guidance,
    edge_prosody_for_language,
    language_profile,
    normalize_language,
    normalize_manim_font_names,
    voice_for_language,
)


def test_language_contract_is_closed_and_defaults_to_english():
    assert SUPPORTED_LANGUAGE_CODES == ("en", "ar", "ta", "es", "fr")
    assert normalize_language(None) == "en"
    assert normalize_language("xx") == "en"
    assert normalize_language(" AR ") == "ar"
    assert normalize_language(" ES ") == "es"
    assert normalize_language("fr") == "fr"


def test_language_voices_are_explicit_and_not_detector_selected():
    assert voice_for_language("en") == "en-US-AndrewMultilingualNeural"
    assert voice_for_language("ar") == "ar-SA-HamedNeural"
    assert voice_for_language("ta") == "ta-IN-ValluvarNeural"
    assert voice_for_language("es") == "es-MX-JorgeNeural"
    assert voice_for_language("fr") == "fr-FR-HenriNeural"


def test_rtl_and_script_specific_prompt_guidance():
    arabic = build_language_prompt_guidance("ar")
    tamil = build_language_prompt_guidance("ta")
    spanish = build_language_prompt_guidance("es")
    french = build_language_prompt_guidance("fr")
    assert "right-align" in arabic
    assert "Noto Sans Arabic" in arabic
    assert "left-to-right" in tamil
    assert language_profile("ta").font in tamil
    assert "contemporary colloquial" in tamil
    assert "Koduntamil (கொடுந்தமிழ்)" in tamil
    assert "Avoid stiff literary Tamil" in tamil
    assert "neutral, contemporary Spanish" in spanish
    assert "natural, contemporary French" in french
    assert "equations" in spanish and "equations" in french


def test_tamil_manim_font_aliases_use_the_configured_render_font():
    selected = language_profile("ta").font
    code = 'Text("தமிழ்", font="Noto Sans Tamil")'
    normalized = normalize_manim_font_names(code, "ta")
    assert selected in normalized
    assert "Noto Sans Tamil" not in normalized or selected == "Noto Sans Tamil"


def test_font_normalization_does_not_touch_other_languages():
    code = 'Text("English", font="Noto Sans Tamil")'
    assert normalize_manim_font_names(code, "en") == code


def test_tamil_narration_has_human_tutor_voice_without_casual_labels():
    guidance = build_narration_tone_guidance("ta")
    assert "human teacher" in guidance
    assert "இங்க என்ன நடக்குது?" in guidance
    assert "on-screen titles and labels must remain short" in guidance
    assert "regional slang" in guidance
    assert "6-14 words" in guidance
    assert "announcer-like delivery" in guidance
    assert build_narration_tone_guidance("en") == ""


def test_tamil_edge_voice_uses_restrained_natural_prosody():
    assert edge_prosody_for_language("ta") == {"pitch": "-2Hz", "volume": "+0%"}
    assert edge_prosody_for_language("en") == {"pitch": "+0Hz", "volume": "+0%"}
