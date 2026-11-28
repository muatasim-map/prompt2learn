"""Contract tests for the AQA A-level Physics curriculum profile."""

import re

import pytest

from p2l.core import domain_guidance as dg
from p2l.authoring import manim_generator as mg
from p2l.core.learning_profiles import (
    CURRICULUM_PROFILES,
    build_manim_guidance,
    build_script_guidance,
    build_storyboard_guidance,
    normalize_curriculum_profile,
)
from p2l.core.schemas import A_LEVEL_PHYSICS_TOPICS, Storyboard, StoryboardScene
from p2l.planning.storyboard import _build_prompt, clear_off_profile_physics_topics


def _entry(topic=None):
    return {
        "index": 1,
        "learning_goal": "Understand the physical model",
        "key_concept": "A measurable relationship",
        "visual_metaphor": "An evolving physical diagram",
        "composition": "Diagram and graph",
        "primary_objects": ["body", "vector", "axes"],
        "primary_motion": "Transform the representation",
        "color_role": "Stable colors for corresponding quantities",
        "transition_from_prev": "Continue the model",
        "anti_repetition_notes": "New composition",
        "primary_domain_tag": "mechanics",
        "secondary_domain_tags": [],
        "a_level_physics_topic": topic,
    }


def _generation_prompt(topic):
    return re.sub(r"\s+", " ", mg._build_generation_prompt(
        text="Explain the relationship",
        animation="Show the measured quantities changing",
        previous_context=None,
        audio_duration=8.0,
        chapter="A-level Physics",
        objective="Connect the model to evidence",
        explanation="A physical quantity changes according to the stated model",
        storyboard_entry=_entry(topic),
        global_style="clear",
        ledger_summary="",
        curriculum_profile="aqa_a_level_physics",
    ))


def test_aqa_physics_profile_is_supported_and_aliases_normalize():
    assert "aqa_a_level_physics" in CURRICULUM_PROFILES
    assert normalize_curriculum_profile("aqa_physics") == "aqa_a_level_physics"
    assert normalize_curriculum_profile("aqa_7408") == "aqa_a_level_physics"


@pytest.mark.parametrize("topic", A_LEVEL_PHYSICS_TOPICS)
def test_every_aqa_physics_topic_has_first_class_guidance(topic):
    section = dg.build_a_level_physics_section(topic)
    assert section
    assert "A-LEVEL PHYSICS FOCUS" in section


def test_profile_guidance_reaches_all_prompt_stages():
    assert "AQA A-level Physics (7408)" in build_script_guidance(
        "general", "aqa_a_level_physics"
    )
    assert "AQA 7408 VISUAL ACCURACY" in build_storyboard_guidance(
        "general", "aqa_a_level_physics"
    )
    assert "AQA 7408 SCENE STANDARD" in build_manim_guidance(
        "general", "aqa_a_level_physics"
    )


def test_topic_normalizes_and_unknown_topic_is_rejected():
    scene = StoryboardScene.model_validate(_entry("Mechanics and materials"))
    assert scene.a_level_physics_topic == "mechanics_materials"

    with pytest.raises(ValueError, match="unknown A-level physics topic"):
        StoryboardScene.model_validate(_entry("astrology"))


def test_old_storyboards_remain_valid_without_physics_topic():
    scene = StoryboardScene.model_validate(_entry())
    assert scene.a_level_physics_topic is None


def test_topic_guidance_is_selective():
    prompt = _generation_prompt("measurements_errors")
    assert "MEASUREMENTS AND THEIR ERRORS" in prompt
    assert "error bars" in prompt.lower()
    assert "truth tables" not in prompt.lower()


def test_repair_prompt_preserves_physics_topic():
    prompt = mg._build_fix_prompt(
        "from manim import *",
        "NameError",
        "Scene1",
        domain_tags=["mechanics"],
        scene_intent=_entry("mechanics_materials"),
        curriculum_profile="aqa_a_level_physics",
    )
    assert "MECHANICS AND MATERIALS" in prompt
    assert "AQA 7408" in prompt
    assert "physical meaning" in prompt


def test_storyboard_prompt_requests_physics_topic_routing():
    prompt = _build_prompt(
        "A-level Physics",
        [{"chapter": "c", "text": "t", "objective": "o", "explanation": "e"}],
        60,
        "style",
        curriculum_profile="aqa_a_level_physics",
    )
    assert "a_level_physics_topic" in prompt
    assert "AQA 7408" in prompt
    for topic in A_LEVEL_PHYSICS_TOPICS:
        assert topic in prompt


@pytest.mark.parametrize("profile", ["general", "aqa_a_level_mathematics"])
def test_non_physics_storyboards_do_not_receive_physics_routing(profile):
    prompt = _build_prompt(
        "Existing lesson",
        [{"chapter": "c", "text": "t", "objective": "o", "explanation": "e"}],
        60,
        "style",
        curriculum_profile=profile,
    )
    assert "A-LEVEL PHYSICS TOPICS" not in prompt
    assert "measurements_errors" not in prompt
    assert "a_level_physics_topic" not in prompt


@pytest.mark.parametrize("profile", ["general", "aqa_a_level_mathematics"])
def test_stray_physics_topic_never_changes_non_physics_manim_prompt(profile):
    prompt = mg._build_generation_prompt(
        text="Explain the relationship",
        animation="Show the quantities changing",
        previous_context=None,
        audio_duration=8.0,
        chapter="Existing lesson",
        objective="Explain",
        explanation="Explain",
        storyboard_entry=_entry("mechanics_materials"),
        global_style="clear",
        ledger_summary="",
        curriculum_profile=profile,
    )
    assert "A-LEVEL PHYSICS FOCUS" not in prompt
    assert "AQA 7408 SCENE STANDARD" not in prompt


def test_stray_physics_topic_never_changes_non_physics_repair_prompt():
    prompt = mg._build_fix_prompt(
        "from manim import *",
        "NameError",
        "Scene1",
        domain_tags=["mechanics"],
        scene_intent=_entry("mechanics_materials"),
        curriculum_profile="general",
    )
    assert "A-LEVEL PHYSICS FOCUS" not in prompt
    assert "AQA 7408" not in prompt


def test_stray_physics_topic_is_cleared_from_non_physics_storyboard():
    scene = StoryboardScene.model_validate(_entry("mechanics_materials"))
    storyboard = Storyboard(scenes=[scene])

    assert clear_off_profile_physics_topics(storyboard, "general") == [1]
    assert storyboard.scenes[0].a_level_physics_topic is None


def test_physics_topic_is_preserved_for_physics_storyboard():
    scene = StoryboardScene.model_validate(_entry("mechanics_materials"))
    storyboard = Storyboard(scenes=[scene])

    assert clear_off_profile_physics_topics(
        storyboard, "aqa_a_level_physics"
    ) == []
    assert storyboard.scenes[0].a_level_physics_topic == "mechanics_materials"
