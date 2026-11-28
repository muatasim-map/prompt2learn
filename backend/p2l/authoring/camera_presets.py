"""Deterministic camera choreography presets for P2L.ai scenes.

This module defines the bounded vocabulary of camera presets used in storyboard
planning, scene generation, and repair quality enforcement.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class CameraPreset:
    """Specification for one deterministic camera movement preset."""

    name: str
    dimension_req: str  # "2d", "3d", or "any"
    educational_purpose: str
    max_duration: float
    movement_description: str
    final_state: str = "stationary"

    def validate(
        self,
        dimension: str,
        duration: Optional[float] = None,
        has_continuous_drift: bool = False,
    ) -> None:
        """Validate that a scene configuration satisfies this preset's contracts."""
        dim = str(dimension).lower().strip()
        if self.dimension_req == "3d" and dim != "3d":
            raise ValueError(
                f"Camera preset '{self.name}' is allowed only for true 3D scenes (got dimension '{dimension}')"
            )
        if self.dimension_req == "2d" and dim == "3d":
            raise ValueError(
                f"Camera preset '{self.name}' is designed for 2D scenes (got dimension '{dimension}')"
            )
        if dim == "2d" and has_continuous_drift:
            raise ValueError("Continuous camera drift is forbidden in 2D scenes")
        if duration is not None and duration > self.max_duration + 0.5:
            raise ValueError(
                f"Camera preset '{self.name}' duration ({duration:.2f}s) exceeds maximum allowed duration ({self.max_duration:.2f}s)"
            )


CAMERA_PRESETS: Dict[str, CameraPreset] = {
    "focus_restore": CameraPreset(
        name="focus_restore",
        dimension_req="any",
        educational_purpose="Focus on a specific element or region then restore wider context",
        max_duration=4.0,
        movement_description="Zoom or pan to focal object then restore frame",
        final_state="stationary",
    ),
    "follow_process": CameraPreset(
        name="follow_process",
        dimension_req="2d",
        educational_purpose="Track sequential progression along a path or pipeline",
        max_duration=4.0,
        movement_description="Smooth pan following the active lead object along a trajectory",
        final_state="stationary",
    ),
    "reveal_relationship": CameraPreset(
        name="reveal_relationship",
        dimension_req="any",
        educational_purpose="Reframe between connected elements to show their structural relationship",
        max_duration=4.0,
        movement_description="Pan or zoom out from first element to encompass both connected elements",
        final_state="stationary",
    ),
    "inspect_orbit": CameraPreset(
        name="inspect_orbit",
        dimension_req="3d",
        educational_purpose="3D spatial inspection when depth is necessary for understanding",
        max_duration=4.0,
        movement_description="Slow, fixed-rate 3D camera orbit around spatial focal object",
        final_state="stationary",
    ),
    "settle_for_conclusion": CameraPreset(
        name="settle_for_conclusion",
        dimension_req="any",
        educational_purpose="Bring camera to a stable, readable framing for final takeaway",
        max_duration=3.5,
        movement_description="Slow gentle pan/zoom to stationary final framing",
        final_state="stationary",
    ),
    "overview_zoom_in": CameraPreset(
        name="overview_zoom_in",
        dimension_req="any",
        educational_purpose="Establish wide context first then zoom smoothly to focal target element",
        max_duration=4.0,
        movement_description="Start at wide framing, then scale/pan frame to focus on focal element",
        final_state="stationary",
    ),
    "side_by_side_pan": CameraPreset(
        name="side_by_side_pan",
        dimension_req="2d",
        educational_purpose="Pan smoothly between side-by-side comparison panels or split views",
        max_duration=4.0,
        movement_description="Pan frame horizontally from left panel to right panel",
        final_state="stationary",
    ),
    "depth_layer_shift": CameraPreset(
        name="depth_layer_shift",
        dimension_req="3d",
        educational_purpose="Shift focal attention across z-axis depth layers in spatial layout",
        max_duration=3.5,
        movement_description="Adjust camera orientation or position to highlight back or front depth layer",
        final_state="stationary",
    ),
}


def get_camera_preset(name: str) -> Optional[CameraPreset]:
    """Retrieve a camera preset by name if defined."""
    clean_name = str(name or "").strip().lower()
    return CAMERA_PRESETS.get(clean_name)


def get_preset_code_template(
    name: str,
    dimension: str = "2d",
    target_object: str = "target",
) -> str:
    """Return a canonical Manim code snippet implementing the requested preset."""
    clean_name = str(name or "").strip().lower()
    dim = str(dimension).strip().lower()
    preset = get_camera_preset(clean_name)
    if preset is None:
        return ""
    try:
        preset.validate(dimension=dim)
    except ValueError:
        return ""

    if clean_name == "focus_restore":
        if dim == "3d":
            return (
                "# 3D focus_restore\n"
                "self.wait(0.2)  # let the learner register the starting view\n"
                "self.move_camera(phi=70 * DEGREES, theta=60 * DEGREES, "
                "run_time=1.4, rate_func=ease_in_out_sine)\n"
                "self.wait(0.35)\n"
                "self.move_camera(phi=65 * DEGREES, theta=45 * DEGREES, "
                "run_time=1.4, rate_func=ease_in_out_sine)\n"
                "self.wait(0.2)  # settle before the next visual beat"
            )
        return (
            "# 2D focus_restore\n"
            "self.camera.frame.save_state()\n"
            f"_focus_width = max({target_object}.width * 1.35, "
            f"{target_object}.height * config.frame_width / config.frame_height * 1.35, 4.5)\n"
            "self.wait(0.2)  # let the learner register the starting view\n"
            f"self.play(self.camera.frame.animate.move_to({target_object})"
            ".set_width(_focus_width), "
            "run_time=1.4, rate_func=ease_in_out_sine)\n"
            "self.wait(0.35)\n"
            "self.play(Restore(self.camera.frame), run_time=1.4, "
            "rate_func=ease_in_out_sine)\n"
            "self.wait(0.2)  # settle before the next visual beat"
        )

    if clean_name == "follow_process":
        return (
            "# 2D follow_process\n"
            "self.wait(0.2)\n"
            f"self.play(self.camera.frame.animate.move_to({target_object}), run_time=1.8, "
            "rate_func=ease_in_out_sine)\n"
            "self.wait(0.25)"
        )

    if clean_name == "reveal_relationship":
        if dim == "3d":
            return (
                "# 3D reveal_relationship\n"
                "self.wait(0.2)\n"
                "self.move_camera(phi=55 * DEGREES, theta=30 * DEGREES, "
                "run_time=1.8, rate_func=ease_in_out_sine)\n"
                "self.wait(0.25)"
            )
        return (
            "# 2D reveal_relationship\n"
            f"_relationship_width = max({target_object}.width * 1.25, "
            f"{target_object}.height * config.frame_width / config.frame_height * 1.25, 5.0)\n"
            "self.wait(0.2)\n"
            f"self.play(self.camera.frame.animate.move_to({target_object})"
            ".set_width(_relationship_width), "
            "run_time=1.8, rate_func=ease_in_out_sine)\n"
            "self.wait(0.25)"
        )

    if clean_name == "inspect_orbit":
        return (
            "# 3D inspect_orbit\n"
            "self.wait(0.2)\n"
            "self.move_camera(phi=75 * DEGREES, theta=135 * DEGREES, "
            "run_time=3.0, rate_func=ease_in_out_sine)\n"
            "self.wait(0.2)"
        )

    if clean_name == "settle_for_conclusion":
        if dim == "3d":
            return (
                "# 3D settle_for_conclusion\n"
                "self.move_camera(phi=65 * DEGREES, theta=45 * DEGREES, "
                "run_time=1.5, rate_func=ease_in_out_sine)\n"
                "self.wait(0.3)"
            )
        return (
            "# 2D settle_for_conclusion\n"
            "self.play(self.camera.frame.animate.move_to(ORIGIN).set_width(14), "
            "run_time=1.5, rate_func=ease_in_out_sine)\n"
            "self.wait(0.3)"
        )

    if clean_name == "overview_zoom_in":
        if dim == "3d":
            return (
                "# 3D overview_zoom_in\n"
                "self.wait(0.25)\n"
                "self.move_camera(phi=60 * DEGREES, theta=45 * DEGREES, "
                "run_time=1.8, rate_func=ease_in_out_sine)\n"
                "self.wait(0.25)"
            )
        return (
            "# 2D overview_zoom_in\n"
            f"_focus_width = max({target_object}.width * 1.35, "
            f"{target_object}.height * config.frame_width / config.frame_height * 1.35, 4.5)\n"
            "self.wait(0.25)\n"
            f"self.play(self.camera.frame.animate.move_to({target_object})"
            ".set_width(_focus_width), "
            "run_time=1.8, rate_func=ease_in_out_sine)\n"
            "self.wait(0.25)"
        )

    if clean_name == "side_by_side_pan":
        return (
            "# 2D side_by_side_pan\n"
            "self.wait(0.2)\n"
            f"self.play(self.camera.frame.animate.move_to({target_object}), run_time=1.8, "
            "rate_func=ease_in_out_sine)\n"
            "self.wait(0.25)"
        )

    if clean_name == "depth_layer_shift":
        return (
            "# 3D depth_layer_shift\n"
            "self.wait(0.2)\n"
            "self.move_camera(phi=80 * DEGREES, theta=90 * DEGREES, "
            "run_time=1.8, rate_func=ease_in_out_sine)\n"
            "self.wait(0.25)"
        )

    return ""


def parse_camera_preset_from_plan(
    camera_plan: Optional[str],
    dimension: str = "2d",
) -> Optional[CameraPreset]:
    """Extract or match a camera preset from a text camera plan."""
    plan_text = str(camera_plan or "").strip().lower()
    if not plan_text or plan_text in {"none", "null", "fixed", "default framing"}:
        return None

    # Check for direct preset names
    for preset_name, preset in CAMERA_PRESETS.items():
        if preset_name in plan_text:
            return preset

    # Match descriptive phrasing
    dim = str(dimension).lower().strip()
    if dim == "3d":
        if any(tok in plan_text for tok in ("orbit", "3d inspect", "spatial rotation", "viewpoint")):
            return CAMERA_PRESETS["inspect_orbit"]
        if any(tok in plan_text for tok in ("depth", "z-focus", "layer shift", "layer transition")):
            return CAMERA_PRESETS["depth_layer_shift"]
        if any(tok in plan_text for tok in ("overview", "zoom in", "wide to focal")):
            return CAMERA_PRESETS["overview_zoom_in"]
        if any(tok in plan_text for tok in ("reveal", "relationship", "connect")):
            return CAMERA_PRESETS["reveal_relationship"]
        if any(tok in plan_text for tok in ("settle", "conclusion", "final view")):
            return CAMERA_PRESETS["settle_for_conclusion"]
        if any(tok in plan_text for tok in ("zoom", "focus", "restore")):
            return CAMERA_PRESETS["focus_restore"]
    else:
        if any(tok in plan_text for tok in ("follow", "track", "process", "pipeline", "path")):
            return CAMERA_PRESETS["follow_process"]
        if any(tok in plan_text for tok in ("side by side", "split pan", "dual panel", "pan left to right")):
            return CAMERA_PRESETS["side_by_side_pan"]
        if any(tok in plan_text for tok in ("overview", "zoom in", "wide to focal")):
            return CAMERA_PRESETS["overview_zoom_in"]
        if any(tok in plan_text for tok in ("reveal", "relationship", "both", "encompass")):
            return CAMERA_PRESETS["reveal_relationship"]
        if any(tok in plan_text for tok in ("settle", "conclusion", "takeaway", "final")):
            return CAMERA_PRESETS["settle_for_conclusion"]
        if any(tok in plan_text for tok in ("zoom", "focus", "restore", "reframe")):
            return CAMERA_PRESETS["focus_restore"]

    return None


def resolve_camera_policy(
    dimension: str,
    storyboard_entry: Optional[dict] = None,
) -> Tuple[str, Optional[CameraPreset], Tuple[str, str]]:
    """Determine camera policy kind, preset, and rules for generation and repair.
    
    Returns:
        (policy_kind, matched_preset, (class_restriction, technical_rules))
    """
    dim = str(dimension or "2d").lower().strip()
    entry = storyboard_entry or {}
    plan = str(entry.get("camera_plan") or "").strip().lower()

    preset = parse_camera_preset_from_plan(plan, dimension=dim)
    incompatible_preset = False

    # Validate preset if preset requested
    if preset is not None:
        try:
            preset.validate(dimension=dim)
        except ValueError:
            # Never silently reinterpret a dimension-invalid named shot as a
            # different move; fixed framing is the safe deterministic fallback.
            preset = None
            incompatible_preset = True

    movement_terms = (
        "zoom",
        "pan",
        "track",
        "follow",
        "orbit",
        "reorient",
        "move_camera",
        "camera move",
    )
    if (
        incompatible_preset
        or not plan
        or plan in {"none", "null", "fixed", "default framing"}
        or (preset is None and not any(tok in plan for tok in movement_terms))
    ):
        policy_kind = "fixed_3d" if dim == "3d" else "fixed_2d"
    else:
        if dim == "3d":
            policy_kind = "moving_3d"
            if preset is None:
                preset = CAMERA_PRESETS["inspect_orbit"]
        else:
            policy_kind = "moving_2d"
            if preset is None:
                preset = CAMERA_PRESETS["focus_restore"]

    if policy_kind == "moving_3d":
        preset_note = (
            f" Use camera preset '{preset.name}' ({preset.movement_description})."
            if preset
            else ""
        )
        class_restriction = (
            "1. The class MUST inherit from ThreeDScene and follow the TRUE 3D RECIPE.\n"
            "4. Establish the complete spatial system first, then use at most ONE move_camera "
            f"camera sequence.{preset_note}"
        )
        technical_rules = (
            "2. DO NOT use self.camera.frame in ThreeDScene.\n"
            "5. Stage the reorientation as a camera-only beat: hold the established view\n"
            "   briefly, use move_camera(phi=..., theta=..., run_time=...) with\n"
            "   rate_func=ease_in_out_sine, then hold the\n"
            "   destination before object motion resumes. Keep focal geometry visible,\n"
            "   retain axes/projections as orientation cues, and settle on a stable\n"
            "   readable view. Never use begin_ambient_camera_rotation or repeated camera loops."
        )
    elif policy_kind == "fixed_3d":
        class_restriction = (
            "1. The class MUST inherit from ThreeDScene and follow the TRUE 3D RECIPE.\n"
            "4. Set ONE fixed camera orientation; DO NOT use move_camera or ambient rotation."
        )
        technical_rules = (
            "2. DO NOT use self.camera.frame in ThreeDScene.\n"
            "5. Keep the fixed 3D orientation chosen above and animate the objects rather\n"
            "   than orbiting the viewer."
        )
    elif policy_kind == "moving_2d":
        preset_note = (
            f" Use camera preset '{preset.name}' ({preset.movement_description})."
            if preset
            else ""
        )
        restore_note = (
            " If the shot returns to its opening frame, call "
            "self.camera.frame.save_state() first and use Restore(self.camera.frame); "
            "never reconstruct the old frame with guessed scale or position values."
            if preset and preset.name == "focus_restore"
            else ""
        )
        class_restriction = (
            "1. The class MUST inherit from MovingCameraScene because the storyboard\n"
            "   explicitly requires one purposeful move in the 2D scene family.\n"
            "4. Make at most ONE slow planned camera sequence."
            f"{preset_note}{restore_note}"
        )
        technical_rules = (
            "2. Stage the move as a camera-only beat: hold the source framing briefly,\n"
            "   animate with self.camera.frame.animate and rate_func=ease_in_out_sine, and let the\n"
            "   destination settle before object motion resumes. Frame the complete focal\n"
            "   group with safe padding on every side; keep labels inside the frame.\n"
            "5. The move must reveal detail, preserve context, or clarify a relationship.\n"
            "   Do not move the lead object simultaneously or use decorative drift."
        )
    else:
        class_restriction = (
            "1. The class MUST inherit from Scene and keep a fixed 2D camera.\n"
            "4. Build the explanation from persistent objects and their transformations."
        )
        technical_rules = (
            "2. DO NOT use self.camera.frame (this scene uses a fixed camera).\n"
            "5. Emphasise with object motion, scale, color, guides, or Indicate."
        )

    return policy_kind, preset, (class_restriction, technical_rules)


__all__ = [
    "CameraPreset",
    "CAMERA_PRESETS",
    "get_camera_preset",
    "get_preset_code_template",
    "parse_camera_preset_from_plan",
    "resolve_camera_policy",
]
