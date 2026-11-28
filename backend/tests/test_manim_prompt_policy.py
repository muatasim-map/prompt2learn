"""Public compatibility contract for the extracted Manim prompt policy."""

from p2l.authoring import manim_generator
from p2l.authoring import manim_prompt_policy


def test_generator_keeps_legacy_prompt_policy_names():
    """Existing callers/tests can keep using the old module-level helpers."""
    assert manim_generator._core_reasoning_contract is manim_prompt_policy.build_core_reasoning_contract
    assert manim_generator._motion_contract is manim_prompt_policy.build_motion_contract


def test_prompt_policy_version_invalidates_pre_insight_engagement_scene_caches():
    assert manim_prompt_policy.PROMPT_POLICY_VERSION == "2026-09-insight-engagement-v11"


def test_extracted_policy_preserves_representative_output():
    domains = ["mechanics", "calculus"]

    assert manim_generator._core_reasoning_contract(9.0, domains) == (
        manim_prompt_policy.build_core_reasoning_contract(9.0, domains)
    )
    assert manim_generator._motion_contract(9.0) == (
        manim_prompt_policy.build_motion_contract(9.0)
    )


def test_prompt_policy_has_no_application_or_provider_dependencies():
    source_names = set(manim_prompt_policy.__dict__)

    assert "LLMService" not in source_names
    assert "ManimCode" not in source_names
    assert "config" not in source_names
