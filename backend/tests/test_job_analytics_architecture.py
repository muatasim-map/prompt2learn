"""Compatibility contract for the extracted job-analytics module."""

import json

from p2l.quality import job_analytics
from p2l.jobs import video_generator as video
from p2l.media.media_paths import JobWorkspace


def test_video_generator_preserves_analytics_compatibility_names():
    assert video._write_job_log is job_analytics.write_job_log
    assert video._aggregate_cost_report is job_analytics.aggregate_cost_report
    assert video._write_job_summary is job_analytics.write_job_summary


def test_summary_is_written_through_the_analytics_interface(tmp_path, monkeypatch):
    from p2l.media import media_paths

    monkeypatch.setattr(media_paths, "JOBS_DIR", tmp_path / "jobs")
    job_id = "analytics-interface"

    job_analytics.write_job_log(
        job_id,
        "scene_qa",
        {
            "scene": 1,
            "flags": ["long_static_tail"],
            "trailing_static_run_seconds": 1.5,
        },
    )
    job_analytics.write_job_summary(
        job_id=job_id,
        topic="Quadratics",
        scene_count=1,
        output_duration=10.0,
        output_size_mb=2.5,
        has_audio=True,
        cost_report={
            "total_cost_usd": 0.01,
            "total_input_tokens": 100,
            "total_output_tokens": 20,
            "llm_call_count": 1,
            "cost_breakdown": [],
        },
    )

    records = [
        json.loads(line)
        for line in JobWorkspace(job_id).log_file().read_text(encoding="utf-8").splitlines()
    ]
    summary = records[-1]

    assert summary["event"] == "job_summary"
    assert summary["topic"] == "Quadratics"
    assert summary["flagged_scene_count"] == 1
    assert summary["static_fraction"] == 0.15
