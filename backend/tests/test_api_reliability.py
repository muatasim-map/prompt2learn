"""API contracts for readiness failures and recovery."""

from p2l.api import main


def test_generate_fails_early_when_runtime_is_not_ready(monkeypatch):
    monkeypatch.setattr(
        main,
        "check_runtime_readiness",
        lambda: {"ready": False, "failed_checks": ["ffmpeg"], "checks": {}},
    )

    response = main.app.test_client().post("/api/generate", json={"topic": "Vectors"})

    assert response.status_code == 503
    assert response.json["error_category"] == "environment_not_ready"
    assert response.json["details"]["failed_checks"] == ["ffmpeg"]


def test_health_exposes_dependency_readiness(monkeypatch):
    readiness = {
        "ready": False,
        "failed_checks": ["ffprobe"],
        "checks": {"ffprobe": {"ok": False}},
    }
    monkeypatch.setattr(main, "check_runtime_readiness", lambda: readiness)

    response = main.app.test_client().get("/api/health")

    assert response.status_code == 200
    assert response.json["status"] == "degraded"
    assert response.json["readiness"] == readiness


def test_retry_endpoint_starts_recovery(monkeypatch):
    monkeypatch.setattr(
        "p2l.jobs.video_generator.retry_failed_generation",
        lambda job_id: job_id == "failed-job",
    )

    response = main.app.test_client().post(
        "/api/generate/retry",
        json={"job_id": "failed-job"},
    )

    assert response.status_code == 202
    assert response.json["status"] == "queued"


def test_scene_retry_endpoint_is_scoped(monkeypatch):
    captured = {}

    def fake_retry(job_id, scene_index, visual_direction=None):
        captured.update(job_id=job_id, scene_index=scene_index, visual_direction=visual_direction)
        return True

    monkeypatch.setattr("p2l.jobs.video_generator.retry_scene_generation", fake_retry)
    response = main.app.test_client().post(
        "/api/generate/retry-scene",
        json={"job_id": "job-1", "scene_index": 3, "visual_direction": "Show a tighter cutaway."},
    )

    assert response.status_code == 202
    assert captured == {
        "job_id": "job-1",
        "scene_index": 3,
        "visual_direction": "Show a tighter cutaway.",
    }


def test_generate_normalizes_and_forwards_learning_profile(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        main,
        "check_runtime_readiness",
        lambda: {"ready": True, "failed_checks": [], "checks": {}},
    )
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})

    def fake_start(*args):
        captured["args"] = args
        return "mode-job"

    monkeypatch.setattr(main, "start_video_generation", fake_start)

    response = main.app.test_client().post(
        "/api/generate",
        json={
            "topic": "Newton-Raphson method",
            "explanation_mode": "exam",
            "curriculum_profile": "AQA 7357",
        },
    )

    assert response.status_code == 202
    assert response.json["explanation_mode"] == "exam_technique"
    assert response.json["curriculum_profile"] == "aqa_a_level_mathematics"
    assert captured["args"][-3:] == (
        "exam_technique",
        "aqa_a_level_mathematics",
        "en",
    )


def test_generate_accepts_aqa_physics_profile(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        main,
        "check_runtime_readiness",
        lambda: {"ready": True, "failed_checks": [], "checks": {}},
    )
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})
    def fake_start(*args):
        captured["args"] = args
        return "physics-job"

    monkeypatch.setattr(main, "start_video_generation", fake_start)

    response = main.app.test_client().post(
        "/api/generate",
        json={
            "topic": "Explain terminal potential difference",
            "curriculum_profile": "aqa_7408",
        },
    )

    assert response.status_code == 202
    assert response.json["curriculum_profile"] == "aqa_a_level_physics"
    assert captured["args"][-2:] == ("aqa_a_level_physics", "en")


def test_generate_starts_directly_from_the_submitted_topic(monkeypatch):
    monkeypatch.setattr(
        main,
        "check_runtime_readiness",
        lambda: {"ready": True, "failed_checks": [], "checks": {}},
    )
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})
    captured = {}

    def fake_start(*args):
        captured["topic"] = args[0]
        return "direct-job"

    monkeypatch.setattr(main, "start_video_generation", fake_start)

    response = main.app.test_client().post(
        "/api/generate",
        json={
            "topic": "Explain tube fitting installation",
        },
    )

    assert response.status_code == 202
    assert captured["topic"] == "Explain tube fitting installation"


def test_generate_rejects_unknown_explanation_mode_before_start(monkeypatch):
    monkeypatch.setattr(
        main,
        "check_runtime_readiness",
        lambda: {"ready": True, "failed_checks": [], "checks": {}},
    )
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})

    response = main.app.test_client().post(
        "/api/generate",
        json={"topic": "Vectors", "explanation_mode": "cinematic magic"},
    )

    assert response.status_code == 400
    assert response.json["error_category"] == "invalid_request"
