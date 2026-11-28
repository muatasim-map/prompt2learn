import json
from pathlib import Path

from p2l.quality.evaluation import compare_to_baseline, score_job_summary


ROOT = Path(__file__).resolve().parents[1]


def test_benchmark_set_covers_core_product_domains_and_languages():
    cases = json.loads((ROOT.parent / "evals" / "benchmark_cases.json").read_text(encoding="utf-8"))

    ids = {case["id"] for case in cases}
    languages = {case["language"] for case in cases}
    domains = {case["domain"] for case in cases}

    assert {
        "math_cramers_rule",
        "math_differentiation",
        "physics_electric_motor",
        "physics_waves",
        "general_odoo_inventory",
    } <= ids
    assert {"en", "ar", "ta", "es", "fr"} <= languages
    assert {"mathematics", "physics", "business_software"} <= domains
    assert all(case["expected_visual_evidence"] for case in cases)
    assert all(case["quality_risks"] for case in cases)


def test_clean_job_scores_full_marks_without_invented_quality_claims():
    score = score_job_summary({
        "scene_count": 8,
        "output_duration": 120.0,
        "target_duration": 120.0,
        "flagged_scene_count": 0,
        "flag_counts": {},
        "failed_render_attempts": 0,
        "repaired_scene_count": 0,
        "fallback_scene_count": 0,
        "total_compile_seconds": 180.0,
        "wall_clock_seconds": 220.0,
    })

    assert score["overall"] == 100.0
    assert score["dimensions"] == {
        "duration_accuracy": 100.0,
        "render_reliability": 100.0,
        "visual_health": 100.0,
        "generation_efficiency": 100.0,
    }
    assert score["observations"] == []


def test_severe_visual_failures_and_fallbacks_are_penalized_more_than_advisory_flags():
    severe = score_job_summary({
        "scene_count": 4,
        "output_duration": 60.0,
        "target_duration": 60.0,
        "flagged_scene_count": 4,
        "flag_counts": {
            "text_only_scene": 2,
            "no_meaningful_change": 2,
            "static_end_padding": 1,
        },
        "failed_render_attempts": 2,
        "repaired_scene_count": 1,
        "fallback_scene_count": 1,
        "total_compile_seconds": 180.0,
        "wall_clock_seconds": 240.0,
    })
    advisory = score_job_summary({
        "scene_count": 4,
        "output_duration": 60.0,
        "target_duration": 60.0,
        "flagged_scene_count": 1,
        "flag_counts": {"content_near_edge_possible_clipping": 1},
        "failed_render_attempts": 0,
        "repaired_scene_count": 0,
        "fallback_scene_count": 0,
        "total_compile_seconds": 90.0,
        "wall_clock_seconds": 120.0,
    })

    assert severe["overall"] < advisory["overall"]
    assert severe["dimensions"]["render_reliability"] < 70
    assert severe["dimensions"]["visual_health"] < 50
    assert "fallback_scene_count=1" in severe["observations"]


def test_duration_score_uses_relative_error_and_handles_missing_measurements():
    short = score_job_summary({"output_duration": 80, "target_duration": 120})
    missing = score_job_summary({})

    assert short["dimensions"]["duration_accuracy"] < 70
    assert missing["dimensions"]["duration_accuracy"] is None
    assert missing["overall"] is None
    assert "duration_not_measured" in missing["observations"]


def test_baseline_comparison_reports_guardrail_regressions():
    result = compare_to_baseline(
        baseline={
            "overall": 88.0,
            "dimensions": {
                "duration_accuracy": 95.0,
                "render_reliability": 90.0,
                "visual_health": 82.0,
                "generation_efficiency": 85.0,
            },
        },
        candidate={
            "overall": 83.0,
            "dimensions": {
                "duration_accuracy": 94.0,
                "render_reliability": 78.0,
                "visual_health": 84.0,
                "generation_efficiency": 80.0,
            },
        },
        allowed_drop=5.0,
    )

    assert result["has_regression"] is True
    assert result["regressions"] == [
        {
            "metric": "render_reliability",
            "baseline": 90.0,
            "candidate": 78.0,
            "change": -12.0,
        }
    ]
