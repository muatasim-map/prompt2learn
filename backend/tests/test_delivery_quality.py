"""Contract tests for the final, advisory delivery-quality decision."""

from p2l.quality.delivery_quality import evaluate_delivery_quality
from p2l.rendering import scene_checks
from p2l.quality import visual_qa


def test_clean_reports_pass_the_delivery_quality_gate():
    decision = evaluate_delivery_quality([{"index": 1, "flags": [], "blank": False}])

    assert decision.state == "passed"
    assert decision.reasons_by_scene == {}
    assert decision.as_metadata()["review_recommended"] is False


def test_fallback_or_blank_scene_requests_review_without_rejecting_output():
    decision = evaluate_delivery_quality([
        {"index": 2, "flags": [], "fallback_used": True},
        {"index": 3, "flags": [visual_qa.FLAG_BLANK], "blank": True},
    ])

    assert decision.state == "review_recommended"
    assert decision.reasons_by_scene[2] == ["fallback_scene"]
    assert "blank_scene" in decision.reasons_by_scene[3]


def test_unreadable_math_and_severe_visual_issues_request_review():
    decision = evaluate_delivery_quality([
        {"index": 1, "flags": [scene_checks.FLAG_MANUAL_MATH_LAYOUT]},
        {"index": 2, "flags": [visual_qa.FLAG_EDGE_CLIP]},
        {
            "index": 3,
            "flags": [visual_qa.FLAG_LONG_STATIC_RUN],
            "longest_static_run_seconds": 3.1,
        },
    ])

    assert decision.state == "review_recommended"
    assert "structured_math_unreadable" in decision.reasons_by_scene[1]
    assert "content_clipped" in decision.reasons_by_scene[2]
    assert "static_for_too_long" in decision.reasons_by_scene[3]


def test_brief_static_hold_does_not_request_review():
    decision = evaluate_delivery_quality([{
        "index": 1,
        "flags": [visual_qa.FLAG_LONG_STATIC_RUN],
        "longest_static_run_seconds": 1.4,
    }])

    assert decision.state == "passed"
