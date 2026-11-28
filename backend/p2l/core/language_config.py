"""Supported lesson languages and their rendering/TTS policy.

The language value is deliberately small and closed: it is part of the job
contract, prompt inputs, and every content cache key.  Keeping the mapping in
one module prevents a UI label, a voice, and a renderer from drifting apart.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class LanguageProfile:
    code: str
    label: str
    voice: str
    font: str
    direction: str
    shaping: str
    # Initial planning rate used to size scripts before real TTS is available.
    # Final duration is always checked against measured audio.
    words_per_second: float


LANGUAGE_PROFILES = {
    "en": LanguageProfile(
        code="en", label="English", voice="en-US-AndrewMultilingualNeural",
        font="DejaVu Sans", direction="ltr", shaping="standard Unicode shaping",
        words_per_second=2.6,  # job 69c21633 measured 2.72 w/s; 2.6 keeps a margin
    ),
    "ar": LanguageProfile(
        code="ar", label="Arabic", voice="ar-SA-HamedNeural",
        font="Noto Sans Arabic", direction="rtl", shaping="Arabic shaping via Pango/font fallback",
        words_per_second=1.8,
    ),
    "ta": LanguageProfile(
        code="ta", label="Tamil", voice="ta-IN-ValluvarNeural",
        font=(os.getenv("P2L_TAMIL_FONT") or (
            "Nirmala UI" if os.name == "nt" else "Noto Sans Tamil"
        )),
        direction="ltr", shaping="standard Unicode shaping",
        words_per_second=2.2,
    ),
    "es": LanguageProfile(
        code="es", label="Spanish", voice="es-MX-JorgeNeural",
        font="DejaVu Sans", direction="ltr", shaping="standard Unicode shaping",
        words_per_second=2.3,
    ),
    "fr": LanguageProfile(
        code="fr", label="French", voice="fr-FR-HenriNeural",
        font="DejaVu Sans", direction="ltr", shaping="standard Unicode shaping",
        words_per_second=2.2,
    ),
}

DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGE_CODES = tuple(LANGUAGE_PROFILES)


def normalize_language(value: Optional[str]) -> str:
    """Return a supported lesson language; missing/unknown values use English."""
    key = str(value or DEFAULT_LANGUAGE).strip().lower()
    return key if key in LANGUAGE_PROFILES else DEFAULT_LANGUAGE


def language_profile(value: Optional[str]) -> LanguageProfile:
    return LANGUAGE_PROFILES[normalize_language(value)]


def voice_for_language(value: Optional[str]) -> str:
    return language_profile(value).voice


def fallback_voice_for_language(value: Optional[str]) -> Optional[str]:
    """Return the standard (non-Multilingual) twin of the mapped voice, if any.

    Edge occasionally serves no audio for ``*MultilingualNeural`` voices while
    the standard voice of the same speaker still works.
    """
    voice = voice_for_language(value)
    standard = voice.replace("Multilingual", "")
    return standard if standard != voice else None


def edge_prosody_for_language(value: Optional[str]) -> dict[str, str]:
    """Return restrained voice tuning for the fixed Edge language voice.

    Rate remains controlled by the job/UI.  Tamil gets a very small pitch
    reduction to keep Valluvar calm without turning the narration into a
    character voice.
    """
    if normalize_language(value) == "ta":
        return {"pitch": "-2Hz", "volume": "+0%"}
    return {"pitch": "+0Hz", "volume": "+0%"}


def speech_words_per_second(value: Optional[str]) -> float:
    """Return the planning speech rate for the selected language voice."""
    return language_profile(value).words_per_second


def normalize_manim_font_names(code: str, language: Optional[str]) -> str:
    """Replace known unavailable font aliases with the configured render font."""
    if normalize_language(language) != "ta" or not code:
        return code
    selected = language_profile("ta").font
    for alias in ("Noto Sans Tamil", "Nirmala Text", "Latha", "Vijaya"):
        if alias != selected:
            code = code.replace(alias, selected)
    return code


def build_language_prompt_guidance(value: Optional[str]) -> str:
    """Prompt contract shared by script, storyboard, and Manim generation."""
    profile = language_profile(value)
    if profile.code == "ar":
        text_rules = (
            "Write Arabic naturally in Unicode. Preserve Arabic joining and shaping; "
            "use the configured Arabic-compatible font, right-align labels where "
            "appropriate, and keep equation tokens/numbers readable left-to-right "
            "inside the Arabic sentence."
        )
    elif profile.code == "ta":
        text_rules = (
            "Write contemporary colloquial Koduntamil (கொடுந்தமிழ்) for a friendly, "
            "knowledgeable tutor: short, direct everyday sentences that sound natural "
            "when spoken aloud. Use widely understood modern spoken Tamil, not a "
            "region-specific dialect or social-media slang. "
            "Avoid stiff literary Tamil, bureaucratic phrasing, honorific-heavy "
            "wording, and literal English-to-Tamil translations. Keep it educational, "
            "not slangy: introduce a necessary technical term once in clear Tamil, "
            "then use it consistently. Keep Tamil left-to-right and preserve equations, "
            "numbers, and scientific units exactly where they carry symbolic meaning."
        )
    elif profile.code == "es":
        text_rules = (
            "Write neutral, contemporary Spanish that sounds like a clear, friendly "
            "human tutor for learners across Latin America. Avoid country-specific "
            "slang, stiff textbook phrasing, and unnecessary English. Keep Spanish "
            "left-to-right and preserve equations, mathematical symbols, numbers, "
            "and scientific units exactly where they carry symbolic meaning."
        )
    elif profile.code == "fr":
        text_rules = (
            "Write natural, contemporary French that sounds like a clear, friendly "
            "human tutor. Avoid overly formal academic phrasing, literal English "
            "translations, and unnecessary English. Keep French left-to-right and "
            "preserve equations, mathematical symbols, numbers, and scientific units "
            "exactly where they carry symbolic meaning."
        )
    else:
        text_rules = (
            "Write natural English in Unicode. Keep equations, mathematical symbols, "
            "numbers, and measurement units unchanged when they carry symbolic meaning."
        )
    return (
        f"LANGUAGE CONTRACT: output language is {profile.label} ({profile.code}). "
        f"All lesson text, narration, storyboard prose, labels, explanations, "
        f"captions, and subtitles must use {profile.label}; do not mix languages "
        f"unless a technical symbol, equation, unit, or proper name requires it. "
        f"Text direction: {profile.direction}. Font: {profile.font}. {text_rules}"
    )


def build_narration_tone_guidance(value: Optional[str]) -> str:
    """Return narration-only tone rules without changing concise screen labels."""
    if normalize_language(value) != "ta":
        return ""
    return (
        "TAMIL KODUNTAMIL SPOKEN-TUTOR VOICE: Narration must use natural, modern "
        "Koduntamil (கொடுந்தமிழ்) and sound like a capable human "
        "teacher explaining the idea beside the learner, not reading a textbook. "
        "Write speakable phrases, usually 6-14 words, with commas and full stops that "
        "create genuine breathing pauses. Use natural spoken connectors, varied "
        "sentence lengths, and occasional direct learner "
        "cues such as ‘இங்க என்ன நடக்குது?’, ‘இந்த அம்பை கவனிங்க’, or ‘சரி, இதை ஒரு "
        "சின்ன உதாரணத்துல பார்ப்போம்’ only where they genuinely help. Build each "
        "explanation as: a simple question or intuition, what the learner can notice "
        "on screen, then the precise scientific or mathematical point. Prefer active "
        "voice and concrete verbs. Avoid repeated lecture templates like ‘இப்போது நாம்’, "
        "fake dialogue, announcer-like delivery, excessive enthusiasm, filler, "
        "regional slang, and unnecessary "
        "English mixing. Narration may be conversational, but on-screen titles and "
        "labels must remain short, standard, and technically precise Tamil."
    )


__all__ = [
    "DEFAULT_LANGUAGE", "LANGUAGE_PROFILES", "SUPPORTED_LANGUAGE_CODES",
    "LanguageProfile", "build_language_prompt_guidance",
    "build_narration_tone_guidance", "edge_prosody_for_language", "language_profile",
    "normalize_language", "normalize_manim_font_names",
    "speech_words_per_second", "voice_for_language", "fallback_voice_for_language",
]
