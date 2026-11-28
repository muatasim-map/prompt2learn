"""Cancelling a job: checkpoints, worker handling, the API route, and retry."""

import threading

import pytest

from p2l.api import main
from p2l.jobs import job_store, video_generator as vg
from p2l.jobs.job_store import JobCancelled, jobs, raise_if_cancelled


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr(job_store, "persist_job_manifest", lambda *a, **k: None)
    monkeypatch.setattr(vg, "_persist_job_manifest", lambda *a, **k: None)
    monkeypatch.setattr(vg, "_restore_job_from_manifest", lambda job_id: None)
    created = []

    def make(status, **extra):
        job_id = f"cancel-test-{len(created)}"
        jobs[job_id] = {"job_id": job_id, "status": status, "progress": 40, "current_step": "code",
                        "metadata": {}, **extra}
        created.append(job_id)
        return job_id

    yield make
    for job_id in created:
        jobs.pop(job_id, None)
    vg._active_jobs.clear()


def test_checkpoint_stops_a_cancelled_job_through_except_exception(_isolated):
    job_id = _isolated("running")
    raise_if_cancelled(job_id)  # not cancelled: no effect
    jobs[job_id]["_cancel"] = True
    swallowed = False
    try:
        try:
            raise_if_cancelled(job_id)
        except Exception:  # the pipeline's "a worker must never kill the job" blocks
            swallowed = True
    except JobCancelled:
        pass
    assert swallowed is False, "a cancellation must not be turned into a scene failure"


def test_llm_calls_are_a_checkpoint(_isolated):
    job_id = _isolated("running")
    sink = vg._make_llm_status(job_id)
    assert sink.budget_exceeded() in (None, "")
    jobs[job_id]["_cancel"] = True
    with pytest.raises(JobCancelled):
        sink.budget_exceeded()


def test_cancel_unknown_and_finished_jobs(_isolated):
    assert vg.cancel_job("no-such-job") == "not_found"
    for status in ("completed", "failed", "cancelled"):
        assert vg.cancel_job(_isolated(status)) == "not_cancellable"


def test_job_waiting_for_review_is_cancelled_at_once(_isolated):
    job_id = _isolated("awaiting_review", video_data=[{"text": "a"}])
    assert vg.cancel_job(job_id) == "cancelled"
    assert jobs[job_id]["status"] == "cancelled" and jobs[job_id]["stage"] == "cancelled"
    assert jobs[job_id]["metadata"]["recovery_available"] is True


def test_orphaned_running_job_is_cancelled_at_once(_isolated):
    job_id = _isolated("running")  # no live worker (for example a dead thread)
    assert vg.cancel_job(job_id) == "cancelled"
    assert jobs[job_id]["status"] == "cancelled"


def test_running_worker_stops_at_its_next_checkpoint(_isolated):
    job_id = _isolated("running", video_data=[{"text": "a"}])
    at_checkpoint = threading.Event()
    proceed = threading.Event()
    reached_after = []

    def worker(jid):
        at_checkpoint.set()
        proceed.wait(5)
        raise_if_cancelled(jid)           # the next scene / compile / LLM call
        reached_after.append("ran past the checkpoint")

    thread = threading.Thread(target=vg._run_job_worker, args=(worker, job_id, job_id))
    thread.start()
    assert at_checkpoint.wait(5)
    assert vg.cancel_job(job_id) == "cancelling"          # worker alive: asks it to stop
    assert jobs[job_id]["status"] == "running" and "Cancelling" in jobs[job_id]["message"]
    proceed.set()
    thread.join(5)
    assert reached_after == []
    assert jobs[job_id]["status"] == "cancelled" and jobs[job_id]["metadata"]["cancelled"] is True
    assert job_id not in vg._active_jobs


def test_a_cancelled_job_can_be_retried_and_starts_uncancelled(_isolated, monkeypatch):
    job_id = _isolated("cancelled", video_data=[{"text": "a"}], _cancel=True)
    started = []
    monkeypatch.setattr(vg.threading, "Thread", lambda **kw: type("T", (), {"start": lambda s: started.append(kw)})())
    assert vg.retry_failed_generation(job_id) is True
    assert started and "_cancel" not in jobs[job_id]


def test_cancel_route(_isolated):
    client = main.app.test_client()
    assert client.post("/api/generate/cancel", json={}).status_code == 400
    assert client.post("/api/generate/cancel", json={"job_id": "nope"}).status_code == 404
    assert client.post("/api/generate/cancel", json={"job_id": _isolated("completed")}).status_code == 409
    ok = client.post("/api/generate/cancel", json={"job_id": _isolated("awaiting_review")})
    assert ok.status_code == 200 and ok.get_json()["status"] == "cancelled"
