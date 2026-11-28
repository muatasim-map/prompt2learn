"""Contracts for the user-selectable Hybrid Mode model policy."""

import pytest

from p2l.llm.config import (
    HYBRID_FAST_MODEL,
    HYBRID_VISUAL_MODEL,
    hybrid_scene_roles,
    resolve_model_selection,
    route_hybrid_scenes,
)


@pytest.fixture(autouse=True)
def gemini_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_HYBRID_FAST_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_HYBRID_VISUAL_MODEL", raising=False)


def test_hybrid_selection_assigns_models_by_pipeline_role():
    selection = resolve_model_selection("hybrid")

    assert selection.is_hybrid is True
    assert selection.strict is False
    assert selection.display_model == "Hybrid Mode"
    assert selection.model_for("script") == HYBRID_FAST_MODEL
    assert selection.model_for("storyboard") == HYBRID_VISUAL_MODEL
    assert selection.model_for("animation") == HYBRID_VISUAL_MODEL
    assert selection.model_for("repair") == HYBRID_VISUAL_MODEL
    assert selection.roles.fallback == HYBRID_FAST_MODEL
    assert selection.audit()["fallback_enabled"] is True


def test_hybrid_routes_simple_2d_scene_to_fast_model():
    entries = [
        {"dimension": "2.5d", "primary_domain_tag": "mechanics"},
        {
            "dimension": "2d",
            "scene_kind": "explanation",
            "primary_domain_tag": "general",
            "secondary_domain_tags": [],
            "camera_plan": "Fixed wide framing",
        },
    ]

    routes = route_hybrid_scenes(entries)

    assert routes[1].tier == "fast"
    assert routes[1].model == HYBRID_FAST_MODEL


@pytest.mark.parametrize(
    "entry, expected_reason",
    [
        ({"dimension": "2.5d"}, "2.5D depth"),
        ({"dimension": "3d"}, "3D scene"),
        ({"dimension": "2d", "scene_kind": "worked_problem"}, "worked problem"),
        (
            {
                "dimension": "2d",
                "primary_domain_tag": "mechanics",
                "secondary_domain_tags": ["calculus", "geometry"],
            },
            "multi-domain reasoning",
        ),
        (
            {"dimension": "2d", "camera_plan": "Slow zoom following the force vector"},
            "camera movement",
        ),
    ],
)
def test_hybrid_promotes_visually_complex_scenes(entry, expected_reason):
    routes = route_hybrid_scenes([entry, {"dimension": "2.5d"}])

    assert routes[0].tier == "visual"
    assert routes[0].model == HYBRID_VISUAL_MODEL
    assert expected_reason in routes[0].reason


def test_hybrid_guarantees_one_visual_anchor_when_every_scene_is_simple():
    entries = [
        {"index": 1, "dimension": "2d", "primary_domain_tag": "general"},
        {"index": 2, "dimension": "2d", "primary_domain_tag": "general"},
        {"index": 3, "dimension": "2d", "primary_domain_tag": "general"},
    ]

    routes = route_hybrid_scenes(entries)

    assert [route.tier for route in routes] == ["fast", "visual", "fast"]
    assert routes[1].reason == "visual anchor for the lesson"


def test_fast_scene_uses_visual_model_for_repair_and_fallback():
    route = route_hybrid_scenes(
        [
            {"dimension": "2.5d"},
            {"dimension": "2d", "primary_domain_tag": "general"},
        ]
    )[1]

    roles = hybrid_scene_roles(route)

    assert roles.animation == HYBRID_FAST_MODEL
    assert roles.repair == HYBRID_VISUAL_MODEL
    assert roles.fallback == HYBRID_VISUAL_MODEL


def test_visual_scene_falls_back_to_lite_when_flash_is_unavailable():
    route = route_hybrid_scenes([{"dimension": "3d"}])[0]

    roles = hybrid_scene_roles(route)

    assert roles.animation == HYBRID_VISUAL_MODEL
    assert roles.repair == HYBRID_VISUAL_MODEL
    assert roles.fallback == HYBRID_FAST_MODEL


def test_every_hybrid_route_has_a_bounded_fallback():
    routes = route_hybrid_scenes([
        {"dimension": "2d", "primary_domain_tag": "general"},
        {"dimension": "3d"},
    ])

    assert all(hybrid_scene_roles(route).fallback for route in routes)


def test_existing_explicit_model_selection_remains_uniform_and_strict():
    selection = resolve_model_selection("gemini-3.6-flash")

    assert selection.is_hybrid is False
    assert selection.strict is True
    assert selection.display_model == "gemini-3.6-flash"
    for role in ("script", "storyboard", "animation", "repair"):
        assert selection.model_for(role) == "gemini-3.6-flash"
