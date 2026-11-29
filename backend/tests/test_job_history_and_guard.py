"""Job history list, optional retention cleanup, optional access token and rate limit."""
import json
import os
import time

import pytest

from p2l.api import main
from p2l.jobs import job_history


def _manifest(root, job_id, **job):
    folder = root / job_id / "logs"
    folder.mkdir(parents=True)
    base = {"job_id": job_id, "topic": f"topic {job_id}", "status": "completed",
            "created_at": f"2026-01-0{job_id[-1]}T10:00:00", "llm_provider": "flash-lite-medium",
            "metadata": {"selected_model": "Gemini 3.5 Flash Lite Medium", "total_cost_usd": 0.08,
                         "output_duration": 120.5, "scene_count": 12}, "video_url": f"/media/{job_id}.mp4"}
    base.update(job)
    (folder / "manifest.json").write_text(json.dumps({"schema_version": 1, "job": base}), encoding="utf-8")


def test_history_is_newest_first_and_skips_broken_records(tmp_path):
    _manifest(tmp_path, "job-1")
    _manifest(tmp_path, "job-3", status="failed")
    _manifest(tmp_path, "job-2")
    (tmp_path / "junk" / "logs").mkdir(parents=True)
    (tmp_path / "junk" / "logs" / "manifest.json").write_text("{not json", encoding="utf-8")
    rows = job_history.list_jobs(10, jobs_dir=tmp_path)
    assert [r["job_id"] for r in rows] == ["job-3", "job-2", "job-1"]
    assert rows[0]["video_url"] is None            # only completed jobs link a video
    assert rows[1]["cost_usd"] == 0.08 and rows[1]["scene_count"] == 12


def test_history_limit_is_bounded(tmp_path):
    for i in range(1, 6):
        _manifest(tmp_path, f"job-{i}")
    assert len(job_history.list_jobs(2, jobs_dir=tmp_path)) == 2


def test_history_endpoint(monkeypatch):
    monkeypatch.setattr(main, "list_jobs", lambda limit: [{"job_id": "x", "limit": limit}])
    r = main.app.test_client().get("/api/jobs?limit=3")
    assert r.status_code == 200 and r.json["jobs"] == [{"job_id": "x", "limit": 3}]


def test_cleanup_is_off_by_default_and_removes_only_old_job_folders(tmp_path, monkeypatch):
    monkeypatch.delenv("P2L_MEDIA_RETENTION_DAYS", raising=False)
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir(); new.mkdir()
    long_ago = time.time() - 40 * 86400
    os.utime(old, (long_ago, long_ago))
    assert job_history.cleanup_old_jobs(jobs_dir=tmp_path) == 0 and old.exists()
    assert job_history.cleanup_old_jobs(days=30, jobs_dir=tmp_path) == 1
    assert not old.exists() and new.exists()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "check_runtime_readiness",
                        lambda: {"ready": True, "failed_checks": [], "checks": {}})
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})
    monkeypatch.setenv("GEMINI_API_KEY", "t")
    monkeypatch.setattr(main, "start_video_generation", lambda *a: "j")
    main._generate_hits.clear()
    return main.app.test_client()


def test_no_token_configured_means_open(client, monkeypatch):
    monkeypatch.delenv("P2L_ACCESS_TOKEN", raising=False)
    assert client.post("/api/generate", json={"topic": "x"}).status_code == 202


def test_token_is_required_for_post_when_configured(client, monkeypatch):
    monkeypatch.setenv("P2L_ACCESS_TOKEN", "s3cret")
    assert client.post("/api/generate", json={"topic": "x"}).status_code == 401
    assert client.post("/api/generate", json={"topic": "x"}, headers={"X-P2L-Token": "no"}).status_code == 401
    assert client.post("/api/generate", json={"topic": "x"}, headers={"X-P2L-Token": "s3cret"}).status_code == 202
    assert client.post("/api/generate", json={"topic": "x"},
                       headers={"Authorization": "Bearer s3cret"}).status_code == 202
    assert client.get("/api/health").status_code in (200, 503)   # reads stay open


def test_generate_rate_limit_per_ip(client, monkeypatch):
    monkeypatch.delenv("P2L_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("P2L_GENERATE_PER_HOUR", "2")
    codes = [client.post("/api/generate", json={"topic": "x"}).status_code for _ in range(3)]
    assert codes == [202, 202, 429]
