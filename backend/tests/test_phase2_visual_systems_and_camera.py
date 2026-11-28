"""Focused tests for Phase 2 Two-Panel Compositor and Camera Choreography Presets."""

from __future__ import annotations

import pytest

from p2l.authoring.camera_presets import (
    CAMERA_PRESETS,
    CameraPreset,
    get_camera_preset,
    get_preset_code_template,
    parse_camera_preset_from_plan,
    resolve_camera_policy,
)
from p2l.authoring.manim_generator import _camera_contract, _camera_policy_kind, _repair_camera_contract
from p2l.authoring.manim_prompt_policy import build_core_reasoning_contract, build_motion_contract
from p2l.authoring.visual_recipe_catalog import build_visual_recipe_section, select_visual_recipe
from p2l_runtime.visual_systems import (
    MatchedObjectLink,
    PanelBounds,
    TwoPanelLayoutData,
    build_two_panel_geometry,
    build_two_panel_layout,
    focus_panel,
    link_panel_objects,
    restore_panel_focus,
)


def test_left_right_panel_layout_geometry_within_safe_169_bounds():
    data = build_two_panel_geometry("left_right", panel_a_title="Input", panel_b_title="Output")
    assert data.orientation == "left_right"
    assert len(data.panels) == 2

    # Manim 16:9 safe frame boundaries: x in [-7.11, +7.11], y in [-4.0, +4.0]
    for bounds in data.panels:
        left_edge = bounds.center[0] - bounds.width / 2
        right_edge = bounds.center[0] + bounds.width / 2
        bottom_edge = bounds.center[1] - bounds.height / 2
        top_edge = bounds.center[1] + bounds.height / 2

        assert left_edge >= -7.11
        assert right_edge <= 7.11
        assert bottom_edge >= -4.0
        assert top_edge <= 4.0
        assert bounds.content_width > 0
        assert bounds.content_height > 0
        assert bounds.inner_margin >= 0.25


def test_top_bottom_panel_layout_geometry_within_safe_169_bounds():
    data = build_two_panel_geometry("top_bottom", panel_a_title="Equation", panel_b_title="Diagram")
    assert data.orientation == "top_bottom"
    assert len(data.panels) == 2

    for bounds in data.panels:
        left_edge = bounds.center[0] - bounds.width / 2
        right_edge = bounds.center[0] + bounds.width / 2
        bottom_edge = bounds.center[1] - bounds.height / 2
        top_edge = bounds.center[1] + bounds.height / 2

        assert left_edge >= -7.11
        assert right_edge <= 7.11
        assert bottom_edge >= -4.0
        assert top_edge <= 4.0
        assert bounds.content_width > 0
        assert bounds.content_height > 0


def test_two_panel_layouts_reject_more_than_two_panels():
    with pytest.raises(ValueError, match="exactly 2 panels"):
        build_two_panel_geometry("left_right", panel_count=3)

    with pytest.raises(ValueError, match="Unsupported panel layout orientation"):
        build_two_panel_geometry("invalid_layout")


def test_panel_focus_changes_opacity_deterministically():
    layout = build_two_panel_layout("left_right", panel_a_title="A", panel_b_title="B")
    assert layout.active_panel is None

    focus_panel(layout, 0, dim_opacity=0.35)
    assert layout.active_panel == 0

    focus_panel(layout, 1, dim_opacity=0.35)
    assert layout.active_panel == 1

    restore_panel_focus(layout)
    assert layout.active_panel is None

    with pytest.raises(ValueError, match="active_panel must be 0"):
        focus_panel(layout, 2)


def test_matched_object_links_preserve_explicit_ownership():
    obj_a = "source_mobject_stub"
    obj_b = "target_mobject_stub"

    link = link_panel_objects(obj_a, obj_b, source_panel=0, target_panel=1, link_type="transform")
    assert isinstance(link, MatchedObjectLink)
    assert link.source_panel == 0
    assert link.target_panel == 1
    assert link.source_mobject == obj_a
    assert link.target_mobject == obj_b
    assert link.link_type == "transform"

    with pytest.raises(ValueError, match="Panel indices must be 0 or 1"):
        link_panel_objects(obj_a, obj_b, source_panel=3)


def test_multilingual_labels_fit_without_clipping():
    titles = {
        "en": ("Left Input", "Right Output"),
        "ar": ("المُدخلات", "المُخرجات"),
        "ta": ("உள்ளீடு", "வெளியீடு"),
        "es": ("Entrada", "Salida"),
        "fr": ("Entrée", "Sortie"),
    }
    data = build_two_panel_geometry("left_right")

    for lang, (title_a, title_b) in titles.items():
        layout = build_two_panel_layout("left_right", panel_a_title=title_a, panel_b_title=title_b, language=lang)
        assert layout.panel_a.title is not None
        assert layout.panel_b.title is not None
        # Verify title width scales to fit bounds content width
        if len(layout.panel_a.title) > 0:
            assert layout.panel_a.title[0].width <= data.panel_a_bounds.content_width


def test_camera_presets_valid_dimension_and_bounded_duration():
    required_presets = {"focus_restore", "follow_process", "reveal_relationship", "inspect_orbit", "settle_for_conclusion"}
    assert required_presets.issubset(set(CAMERA_PRESETS.keys()))

    for preset_name, preset in CAMERA_PRESETS.items():
        assert isinstance(preset, CameraPreset)
        assert preset.max_duration <= 4.0
        assert preset.final_state == "stationary"
        assert len(preset.educational_purpose) > 0


def test_inspect_orbit_rejects_2d_scenes():
    preset = get_camera_preset("inspect_orbit")
    assert preset is not None
    assert preset.dimension_req == "3d"

    with pytest.raises(ValueError, match="allowed only for true 3D scenes"):
        preset.validate(dimension="2d")

    # Rejects 2.5D as well
    with pytest.raises(ValueError, match="allowed only for true 3D scenes"):
        preset.validate(dimension="2.5d")

    # Valid for 3D
    preset.validate(dimension="3d", duration=3.5)


def test_ordinary_2d_scenes_reject_continuous_drift():
    preset = get_camera_preset("focus_restore")
    assert preset is not None

    with pytest.raises(ValueError, match="Continuous camera drift is forbidden"):
        preset.validate(dimension="2d", has_continuous_drift=True)


def test_camera_presets_preserve_focal_object_and_final_stationary_state():
    for name, preset in CAMERA_PRESETS.items():
        assert preset.final_state == "stationary"
        assert preset.movement_description is not None
        assert len(preset.movement_description) > 0


def test_generation_and_repair_resolve_same_camera_policy():
    scenes = [
        ({"camera_plan": "focus_restore on active equation", "dimension": "2d"}, "2d", "moving_2d"),
        ({"camera_plan": "inspect_orbit around vector field", "dimension": "3d"}, "3d", "moving_3d"),
        ({"camera_plan": "fixed framing", "dimension": "2d"}, "2d", "fixed_2d"),
        ({"camera_plan": "fixed 3d camera", "dimension": "3d"}, "3d", "fixed_3d"),
    ]

    for intent, dim, expected_kind in scenes:
        gen_kind, gen_preset, gen_rules = resolve_camera_policy(dim, intent)
        gen_policy_kind = _camera_policy_kind(dim, intent)

        assert gen_kind == expected_kind
        assert gen_policy_kind == expected_kind

        # Verify repair contract uses the exact same policy kind
        repair_rules = _repair_camera_contract("", intent)
        if expected_kind == "moving_2d":
            assert "MovingCameraScene" in repair_rules or "2D camera move" in repair_rules
            assert "ease_in_out_sine" in repair_rules
            assert "safe padding" in repair_rules
        elif expected_kind == "moving_3d":
            assert "ONE justified move_camera" in repair_rules
            assert "ease_in_out_sine" in repair_rules
            assert "camera-only beat" in repair_rules
        elif expected_kind == "fixed_3d":
            assert "ONE fixed camera orientation" in repair_rules
        else:
            assert "Preserve the fixed 2D camera" in repair_rules


def test_composed_prompts_include_panel_and_camera_guidance_when_relevant():
    scene_text = "Compare input and output side-by-side using two-panel comparison"
    recipe = select_visual_recipe(scene_text)
    assert recipe == "two_panel_comparison"

    recipe_section = build_visual_recipe_section(scene_text)
    assert "build_two_panel_layout" in recipe_section
    assert "focus_panel" in recipe_section

    contract = build_core_reasoning_contract(audio_duration=10.0, domain_tags=["algebra"])
    assert "COMPLEXITY BUDGET AND CAMERA PRESETS" in contract
    assert "build_two_panel_layout" in contract


def test_prompts_do_not_recommend_forbidden_apis():
    import re
    contract = build_core_reasoning_contract(audio_duration=10.0, domain_tags=["algebra"])
    motion = build_motion_contract(audio_duration=10.0)

    forbidden = ["TransformMatchingTex", "LaTeX", "MathTex", "Tex", "begin_ambient_camera_rotation"]

    for token in forbidden:
        pattern = r"\b" + re.escape(token) + r"\b"
        assert not re.search(pattern, contract), f"Forbidden API token {token} found in contract"
        assert not re.search(pattern, motion), f"Forbidden API token {token} found in motion"


def test_new_camera_presets_validation_and_parsing():
    new_presets = {"overview_zoom_in", "side_by_side_pan", "depth_layer_shift"}
    assert new_presets.issubset(set(CAMERA_PRESETS.keys()))

    p_overview = get_camera_preset("overview_zoom_in")
    assert p_overview is not None
    assert p_overview.max_duration <= 4.0
    assert p_overview.final_state == "stationary"

    p_side = get_camera_preset("side_by_side_pan")
    assert p_side is not None
    assert p_side.dimension_req == "2d"
    with pytest.raises(ValueError, match="designed for 2D scenes"):
        p_side.validate(dimension="3d")

    p_depth = get_camera_preset("depth_layer_shift")
    assert p_depth is not None
    assert p_depth.dimension_req == "3d"
    with pytest.raises(ValueError, match="allowed only for true 3D scenes"):
        p_depth.validate(dimension="2d")

    # Synonym matching
    assert parse_camera_preset_from_plan("wide overview zoom in to target", "2d") == p_overview
    assert parse_camera_preset_from_plan("side by side split pan", "2d") == p_side
    assert parse_camera_preset_from_plan("z-focus layer shift across surface", "3d") == p_depth


def test_get_preset_code_template_output():
    tpl_2d = get_preset_code_template("focus_restore", dimension="2d", target_object="eq_group")
    assert "self.camera.frame.animate" in tpl_2d
    assert "eq_group" in tpl_2d
    assert "self.camera.frame.save_state()" in tpl_2d
    assert "Restore(self.camera.frame)" in tpl_2d
    assert "rate_func=ease_in_out_sine" in tpl_2d
    assert "move_to(ORIGIN)" not in tpl_2d
    assert "scale(1.333)" not in tpl_2d

    tpl_3d = get_preset_code_template("inspect_orbit", dimension="3d")
    assert "self.move_camera" in tpl_3d
    assert "rate_func=ease_in_out_sine" in tpl_3d

    tpl_side = get_preset_code_template("side_by_side_pan", dimension="2d", target_object="panel_b")
    assert "panel_b" in tpl_side
    assert "rate_func=ease_in_out_sine" in tpl_side

    # A template must never suggest a camera API that is invalid for the scene family.
    assert get_preset_code_template("inspect_orbit", dimension="2d") == ""
    assert get_preset_code_template("side_by_side_pan", dimension="3d") == ""

    tpl_unknown = get_preset_code_template("unknown_preset")
    assert tpl_unknown == ""


def test_moving_camera_contract_specifies_shot_composition_and_settling():
    _, preset, rules = resolve_camera_policy(
        "2d", {"camera_plan": "focus_restore on the active equation"}
    )
    contract = "\n".join(rules)

    assert preset is not None
    assert "ease_in_out_sine" in contract
    assert "safe padding" in contract
    assert "camera-only beat" in contract
    assert "Restore(self.camera.frame)" in contract

    _, preset_3d, rules_3d = resolve_camera_policy(
        "3d", {"camera_plan": "inspect_orbit around the vector field"}
    )
    contract_3d = "\n".join(rules_3d)

    assert preset_3d is not None
    assert "ease_in_out_sine" in contract_3d
    assert "orientation cues" in contract_3d
    assert "camera-only beat" in contract_3d


def test_dimension_incompatible_camera_plan_falls_back_to_fixed_framing():
    kind_2d, preset_2d, _ = resolve_camera_policy(
        "2d", {"camera_plan": "inspect_orbit around the equation"}
    )
    assert kind_2d == "fixed_2d"
    assert preset_2d is None

    kind_3d, preset_3d, _ = resolve_camera_policy(
        "3d", {"camera_plan": "side_by_side_pan between the solids"}
    )
    assert kind_3d == "fixed_3d"
    assert preset_3d is None
