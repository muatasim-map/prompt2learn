"""Durable manifests and safe retry behavior for generation jobs."""

import json

from p2l.media import media_paths
from p2l.core import schemas
from p2l.planning import storyboard
from p2l.jobs import video_generator as vg
from p2l.media.media_paths import JobWorkspace


def test_status_updates_write_a_durable_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(media_paths, "JOBS_DIR", tmp_path / "jobs")
    vg.jobs["manifest-job"] = {
        "job_id": "manifest-job",
        "topic": "Vectors",
        "status": "queued",
        "progress": 0,
        "metadata": {},
    }

    vg.update_job_status(
        "manifest-job",
        status="running",
        progress=15,
        current_step="script",
        meta={"cache_stats": {"script_hits": 1}},
    )

    manifest = json.loads(
        JobWorkspace("manifest-job").manifest_file().read_text(encoding="utf-8")
    )
    assert manifest["schema_version"] == 1
    assert manifest["job"]["status"] == "running"
    assert manifest["job"]["progress"] == 15
    assert manifest["job"]["metadata"]["cache_stats"]["script_hits"] == 1
    assert "_model_selection" not in manifest["job"]


def test_activity_only_message_does_not_replace_blocking_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(media_paths, "JOBS_DIR", tmp_path / "jobs")
    vg.jobs["parallel-job"] = {
        "job_id": "parallel-job",
        "status": "running",
        "progress": 27,
        "current_step": "storyboard",
        "message": "Directing scenes (visual storyboard)...",
        "metadata": {"stage": "storyboard"},
    }

    vg.update_job_status(
        "parallel-job",
        progress=35,
        message="[INFO] [TTS] Scene 14/14: Synthesizing neural audio...",
        activity_only=True,
    )

    job = vg.jobs["parallel-job"]
    assert job["progress"] == 27
    assert job["current_step"] == "storyboard"
    assert job["message"] == "Directing scenes (visual storyboard)..."
    assert job["messages"][-1]["text"].startswith("[INFO] [TTS]")


def test_retry_failed_generation_reuses_successful_caches(monkeypatch):
    started = []
    vg.jobs["retry-job"] = {
        "job_id": "retry-job",
        "status": "failed",
        "progress": 70,
        "current_step": "code",
        "video_data": [{"text": "A", "animation": "Show A"}],
        "bypass_cache": True,
        "bypass_scene_cache": True,
        "metadata": {"scene_failures": [{"scene": 1}]},
    }
    monkeypatch.setattr(vg, "_start_render_thread", lambda job_id: started.append(job_id))

    assert vg.retry_failed_generation("retry-job") is True
    assert started == ["retry-job"]
    assert vg.jobs["retry-job"]["status"] == "queued"
    assert vg.jobs["retry-job"]["bypass_cache"] is False
    assert vg.jobs["retry-job"]["bypass_scene_cache"] is False
    assert vg.jobs["retry-job"]["retry_count"] == 1


def test_retry_preserves_scheduler_profile_in_recovery_history(monkeypatch):
    started = []
    vg.jobs["scheduler-retry-job"] = {
        "job_id": "scheduler-retry-job",
        "status": "failed",
        "video_data": [{"text": "A", "animation": "Show A"}],
        "metadata": {
            "scene_failures": [{"scene": 2}],
            "render_scheduler": {
                "mode": "degraded",
                "timeout_count": 1,
                "total_compiles": 4,
            },
        },
    }
    monkeypatch.setattr(vg, "_start_render_thread", lambda job_id: started.append(job_id))

    assert vg.retry_failed_generation("scheduler-retry-job") is True
    history = vg.jobs["scheduler-retry-job"]["metadata"]["recovery_history"]
    assert history[-1]["render_scheduler"]["timeout_count"] == 1
    assert started == ["scheduler-retry-job"]


def test_rate_limited_retry_uses_flash_lite_only_for_recovery(monkeypatch):
    started = []
    vg.jobs["quota-retry-job"] = {
        "job_id": "quota-retry-job",
        "status": "failed",
        "error_category": "rate_limit",
        "llm_provider": "gemini-3.6-flash",
        "video_data": [{"text": "A", "animation": "Show A"}],
        "metadata": {"scene_failures": [{"scene": 2, "error_category": "rate_limit"}]},
    }
    monkeypatch.setattr(vg, "_start_render_thread", lambda job_id: started.append(job_id))

    assert vg.retry_failed_generation("quota-retry-job") is True

    assert vg.jobs["quota-retry-job"]["metadata"]["quota_recovery_model"] == "gemini-3.5-flash-lite"
    assert started == ["quota-retry-job"]


def test_retry_rejects_non_failed_job(monkeypatch):
    vg.jobs["running-job"] = {
        "job_id": "running-job",
        "status": "running",
        "video_data": [{"text": "A", "animation": "Show A"}],
    }
    monkeypatch.setattr(vg, "_start_render_thread", lambda job_id: None)

    assert vg.retry_failed_generation("running-job") is False


def test_retry_restores_failed_job_from_manifest_after_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(media_paths, "JOBS_DIR", tmp_path / "jobs")
    workspace = JobWorkspace("restored-job").create()
    workspace.manifest_file().write_text(json.dumps({
        "schema_version": 1,
        "job": {
            "job_id": "restored-job",
            "status": "failed",
            "progress": 75,
            "current_step": "code",
            "video_data": [{"text": "A", "animation": "Show A"}],
            "bypass_cache": True,
            "bypass_scene_cache": True,
            "metadata": {"scene_failures": [{"scene": 1}]},
        },
    }), encoding="utf-8")
    vg.jobs.pop("restored-job", None)
    started = []
    monkeypatch.setattr(vg, "_start_render_thread", lambda job_id: started.append(job_id))

    assert vg.retry_failed_generation("restored-job") is True
    assert started == ["restored-job"]
    assert vg.jobs["restored-job"]["bypass_cache"] is False
    assert vg.jobs["restored-job"]["bypass_scene_cache"] is False


def test_continue_video_generation_restores_job_from_manifest_after_restart(tmp_path, monkeypatch):
    """When the server restarts while awaiting review, continuing must restore from manifest."""
    monkeypatch.setattr(media_paths, "JOBS_DIR", tmp_path / "jobs")
    workspace = JobWorkspace("awaiting-review-job").create()
    workspace.manifest_file().write_text(json.dumps({
        "schema_version": 1,
        "job": {
            "job_id": "awaiting-review-job",
            "status": "awaiting_review",
            "progress": 25,
            "current_step": "script",
            "video_data": [{"text": "Original narration", "animation": "Original anim"}],
        },
    }), encoding="utf-8")
    vg.jobs.pop("awaiting-review-job", None)
    started = []
    monkeypatch.setattr(vg, "_start_render_thread", lambda job_id: started.append(job_id))

    new_scene_data = [{"text": "Edited narration", "animation": "Edited anim"}]
    assert vg.continue_video_generation("awaiting-review-job", new_scene_data) is True
    assert started == ["awaiting-review-job"]
    assert vg.jobs["awaiting-review-job"]["video_data"] == new_scene_data
    assert vg.jobs["awaiting-review-job"]["status"] == "queued"
    assert vg.jobs["awaiting-review-job"]["current_step"] == "tts"


def test_recovery_reuses_a_complete_saved_storyboard(tmp_path, monkeypatch):
    """A retry must not spend a new storyboard request for unchanged scenes."""
    monkeypatch.setattr(media_paths, "JOBS_DIR", tmp_path / "jobs")
    workspace = JobWorkspace("storyboard-recovery").create()
    saved = schemas.parse_storyboard([{
        "index": 1,
        "learning_goal": "Show flow control.",
        "key_concept": "Valve angle changes the opening.",
        "visual_metaphor": "pipe cross-section",
        "composition": "centered pipe",
        "primary_objects": ["pipe", "ball"],
        "primary_motion": "rotate the ball",
        "color_role": "blue is fluid",
        "transition_from_prev": "start",
        "anti_repetition_notes": "show the mechanism",
    }])
    storyboard.save_storyboard(saved, workspace.storyboard_file())

    recovered = vg._load_recovery_storyboard(workspace, expected_scene_count=1)

    assert recovered is not None
    assert recovered.scenes[0].visual_metaphor == "pipe cross-section"
