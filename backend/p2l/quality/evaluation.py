"""Offline quality scoring for P2L.ai benchmark jobs.

The evaluator consumes measurements already produced by the rendering pipeline.
It never calls an LLM and never claims to measure pedagogy or factual correctness;
those dimensions require the separate human/LLM-judge rubric documented in
``docs/EVALUATION.md``.
"""

from __future__ import annotations

from typing import Mapping, Optional


_SEVERE_VISUAL_FLAG_WEIGHTS = {
    "blank_or_black": 100.0,
    "nearly_white_empty": 90.0,
    "text_only_scene": 60.0,
    "no_meaningful_change": 55.0,
    "long_static_run": 35.0,
    "av_drift": 60.0,
}
_ADVISORY_VISUAL_FLAG_WEIGHTS = {
    "content_near_edge_possible_clipping": 6.0,
    "low_variance_no_content": 8.0,
    "near_identical_to_previous_scene": 8.0,
    "likely_repeated_layout": 5.0,
    "likely_repeated_metaphor": 5.0,
    "static_end_padding": 4.0,
}


def _number(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _bounded(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 1)


def _duration_score(summary: Mapping) -> Optional[float]:
    target = _number(summary.get("target_duration"))
    actual = _number(summary.get("output_duration"))
    if target <= 0 or actual <= 0:
        return None
    relative_error = abs(actual - target) / target
    return _bounded(100.0 - relative_error * 100.0)


def _reliability_score(summary: Mapping) -> Optional[float]:
    if not any(
        key in summary
        for key in (
            "scene_count",
            "failed_render_attempts",
            "repaired_scene_count",
            "fallback_scene_count",
        )
    ):
        return None
    scenes = max(1.0, _number(summary.get("scene_count"), 1.0))
    failed = _number(summary.get("failed_render_attempts"))
    repaired = _number(summary.get("repaired_scene_count"))
    fallbacks = _number(summary.get("fallback_scene_count"))
    penalty = (failed / scenes) * 25.0
    penalty += (repaired / scenes) * 15.0
    penalty += (fallbacks / scenes) * 100.0
    return _bounded(100.0 - penalty)


def _visual_health_score(summary: Mapping) -> Optional[float]:
    if "flag_counts" not in summary and "flagged_scene_count" not in summary:
        return None
    scenes = max(1.0, _number(summary.get("scene_count"), 1.0))
    flag_counts = summary.get("flag_counts") or {}
    penalty = 0.0
    for flag, count in flag_counts.items():
        weight = _SEVERE_VISUAL_FLAG_WEIGHTS.get(
            str(flag), _ADVISORY_VISUAL_FLAG_WEIGHTS.get(str(flag), 3.0)
        )
        penalty += weight * _number(count)
    # Normalise flag penalties by scene count so videos of different lengths
    # remain comparable while repeated failures still accumulate.
    return _bounded(100.0 - penalty / scenes)


def _efficiency_score(summary: Mapping) -> Optional[float]:
    duration = _number(summary.get("output_duration"))
    wall = _number(summary.get("wall_clock_seconds"))
    if duration <= 0 or wall <= 0:
        return None
    wall_to_video_ratio = wall / duration
    # Full credit through 2x real time, then a gradual and transparent penalty.
    return _bounded(100.0 - max(0.0, wall_to_video_ratio - 2.0) * 12.5)


def score_job_summary(summary: Mapping) -> dict:
    """Score measured technical quality without pretending to judge teaching."""
    duration = _duration_score(summary)
    dimensions = {
        "duration_accuracy": duration,
        "render_reliability": _reliability_score(summary),
        "visual_health": _visual_health_score(summary),
        "generation_efficiency": _efficiency_score(summary),
    }
    measured = [score for score in dimensions.values() if score is not None]
    overall = round(sum(measured) / len(measured), 1) if measured else None

    observations = []
    if duration is None:
        observations.append("duration_not_measured")
    if dimensions["render_reliability"] is None:
        observations.append("render_reliability_not_measured")
    if dimensions["visual_health"] is None:
        observations.append("visual_health_not_measured")
    if dimensions["generation_efficiency"] is None:
        observations.append("generation_efficiency_not_measured")
    fallbacks = int(_number(summary.get("fallback_scene_count")))
    if fallbacks:
        observations.append(f"fallback_scene_count={fallbacks}")
    if _number(summary.get("failed_render_attempts")):
        observations.append(
            f"failed_render_attempts={int(_number(summary.get('failed_render_attempts')))}"
        )
    return {"overall": overall, "dimensions": dimensions, "observations": observations}


def compare_to_baseline(
    baseline: Mapping,
    candidate: Mapping,
    allowed_drop: float = 5.0,
) -> dict:
    """Report dimension-level regressions beyond an absolute point guardrail."""
    regressions = []
    baseline_dimensions = baseline.get("dimensions") or {}
    candidate_dimensions = candidate.get("dimensions") or {}
    for metric, baseline_value in baseline_dimensions.items():
        candidate_value = candidate_dimensions.get(metric)
        if baseline_value is None or candidate_value is None:
            continue
        change = round(float(candidate_value) - float(baseline_value), 1)
        if change < -abs(float(allowed_drop)):
            regressions.append({
                "metric": metric,
                "baseline": float(baseline_value),
                "candidate": float(candidate_value),
                "change": change,
            })
    return {"has_regression": bool(regressions), "regressions": regressions}


__all__ = ["compare_to_baseline", "score_job_summary"]
