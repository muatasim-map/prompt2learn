"""Advisory final-output quality decision.

The rendering pipeline deliberately preserves a playable output when individual
scenes need attention.  This small, pure module gives that output an honest
delivery state without changing the public job status or blocking access to the
video.  It consumes the existing scene QA reports; it never renders, repairs,
or mutates them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List

from p2l.rendering import scene_checks
from p2l.quality import visual_qa


# A short static hold can be a useful reading pause.  Longer unchanged footage
# is usually a visible regression, even when its frame analysis is otherwise
# clean.  Keep this independent from tuning knobs used by scene-level repair.
SEVERE_STATIC_RUN_SECONDS = 3.0
SEVERE_END_PADDING_SECONDS = 2.0


@dataclass(frozen=True)
class DeliveryQualityDecision:
    """A stable, serializable assessment of whether a completed video needs review."""

    state: str
    reasons_by_scene: Dict[int, List[str]]

    @property
    def review_recommended(self) -> bool:
        return self.state == "review_recommended"

    def as_metadata(self) -> Dict[str, Any]:
        """Return the compact form stored in a job manifest and API snapshot."""
        return {
            "state": self.state,
            "review_recommended": self.review_recommended,
            "flagged_scene_indices": sorted(self.reasons_by_scene),
            "reasons_by_scene": {
                str(index): reasons for index, reasons in sorted(self.reasons_by_scene.items())
            },
        }


def _report_reasons(report: Dict[str, Any]) -> List[str]:
    """Translate only severe existing QA evidence into product-facing reasons."""
    flags = set(report.get("flags") or [])
    reasons: List[str] = []

    if report.get("fallback_used") or str(report.get("class_name") or "").startswith("Fallback"):
        reasons.append("fallback_scene")
    if report.get("blank") or visual_qa.FLAG_BLANK in flags:
        reasons.append("blank_scene")
    if "render_failed" in flags:
        reasons.append("render_failed")
    if scene_checks.FLAG_MANUAL_MATH_LAYOUT in flags:
        reasons.append("structured_math_unreadable")
    if visual_qa.FLAG_EDGE_CLIP in flags:
        reasons.append("content_clipped")
    if scene_checks.FLAG_SMALL_TEXT in flags:
        reasons.append("text_unreadable")
    if visual_qa.FLAG_NO_CHANGE in flags:
        reasons.append("no_meaningful_change")

    longest_static = float(report.get("longest_static_run_seconds") or 0.0)
    if visual_qa.FLAG_LONG_STATIC_RUN in flags and longest_static >= SEVERE_STATIC_RUN_SECONDS:
        reasons.append("static_for_too_long")

    end_padding = float(report.get("pad_seconds") or 0.0)
    if report.get("static_end_padding") and end_padding >= SEVERE_END_PADDING_SECONDS:
        reasons.append("static_end_padding")

    return reasons


def evaluate_delivery_quality(reports: Iterable[Dict[str, Any]]) -> DeliveryQualityDecision:
    """Assess final delivery without preventing a technically valid output.

    Missing or malformed QA reports are ignored: the existing render/FFmpeg
    validation remains authoritative for hard failures.  A completed video is
    marked ``review_recommended`` only for deterministic, learner-visible
    quality risks.
    """
    reasons_by_scene: Dict[int, List[str]] = {}
    for position, report in enumerate(reports, start=1):
        if not isinstance(report, dict):
            continue
        reasons = _report_reasons(report)
        if reasons:
            index = int(report.get("index") or position)
            reasons_by_scene[index] = reasons

    state = "review_recommended" if reasons_by_scene else "passed"
    return DeliveryQualityDecision(state=state, reasons_by_scene=reasons_by_scene)
