"""In-process job state with durable manifest snapshots.

The Flask and rendering workflows share the ``jobs`` dictionary exposed here.
This module owns state transitions and persistence; it intentionally does not
know how generation stages run. A future Redis/database adapter can replace this
module at the same seam without moving workflow logic.

Manifest writes are diagnostic and best-effort: a filesystem problem must never
terminate an otherwise healthy generation job.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime
from typing import Optional

from p2l.media.media_paths import JobWorkspace


jobs: dict = {}

MAX_JOB_MESSAGES = 2000
MANIFEST_SCHEMA_VERSION = 1

_STAGE_LABELS = {
    "queued": "queued",
    "script": "scripting",
    "storyboard": "directing",
    "tts": "synthesizing_audio",
    "code": "generating_code",
    "video": "assembling_video",
}


class JobCancelled(BaseException):
    """Raised at a checkpoint when the user cancelled the job.

    Derives from BaseException on purpose: the pipeline has many
    ``except Exception`` blocks that turn an error into a failed scene, and a
    cancellation must pass through all of them to the worker's top level.
    """


def is_cancel_requested(job_id: str) -> bool:
    return bool((jobs.get(job_id) or {}).get("_cancel"))


def raise_if_cancelled(job_id: str) -> None:
    """Checkpoint: stop the worker if the user cancelled this job."""
    if is_cancel_requested(job_id):
        raise JobCancelled(job_id)


def _canonical_stage(
    status: Optional[str],
    current_step: Optional[str],
    message: Optional[str] = None,
) -> str:
    """Map legacy status/step fields to one stable frontend state."""
    detail = str(message or "").upper()
    if "[FALLBACK]" in detail:
        return "fallback"
    if "[REPL]" in detail or "REPAIR" in detail:
        return "repairing"
    if status == "awaiting_review":
        return "awaiting_approval"
    if status == "completed":
        return "completed"
    if status == "failed":
        return "failed"
    if status == "cancelled":
        return "cancelled"
    if status == "running" and current_step == "code":
        return "compiling"
    if status == "running" and current_step == "video":
        return "assembling"
    return _STAGE_LABELS.get(current_step or "", status or "queued")

_manifest_lock = threading.RLock()
_safe_job_id_pattern = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


def estimate_remaining_seconds(job: dict, now: Optional[float] = None) -> Optional[int]:
    """Return a conservative ETA from observed progress, or ``None``."""
    if not isinstance(job, dict) or job.get("stage") in {
        "awaiting_approval", "completed", "failed", "cancelled"
    }:
        return None
    try:
        progress = float(job.get("progress") or 0)
        created = datetime.fromisoformat(str(job["created_at"])).timestamp()
    except (KeyError, TypeError, ValueError, OSError):
        return None
    if progress <= 0 or progress >= 100:
        return None
    current = time.time() if now is None else float(now)
    elapsed = current - created
    if elapsed < 1:
        return None
    return max(0, round(elapsed * (100.0 - progress) / progress))


def public_job_snapshot(job: dict) -> dict:
    """Return the JSON-safe, frontend-visible portion of a job."""
    return {key: value for key, value in job.items() if not key.startswith("_")}


def persist_job_manifest(job_id: str) -> None:
    """Atomically persist current job state without interrupting generation."""
    job = jobs.get(job_id)
    if not job:
        return

    try:
        with _manifest_lock:
            workspace = JobWorkspace(job_id)
            workspace.logs.mkdir(parents=True, exist_ok=True)
            target = workspace.manifest_file()
            temporary = target.with_suffix(
                f".{os.getpid()}.{threading.get_ident()}.tmp"
            )
            payload = {
                "schema_version": MANIFEST_SCHEMA_VERSION,
                "written_at": datetime.now().isoformat(),
                "job": public_job_snapshot(job),
            }
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
            temporary.replace(target)
    except Exception:
        # Persistence is recovery telemetry. It must never kill a running job.
        pass


def restore_job_from_manifest(job_id: str) -> Optional[dict]:
    """Restore a durable job record after the Flask process restarts."""
    if not isinstance(job_id, str) or not _safe_job_id_pattern.fullmatch(job_id):
        return None

    existing = jobs.get(job_id)
    if existing is not None:
        return existing

    manifest_path = JobWorkspace(job_id).manifest_file()
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != MANIFEST_SCHEMA_VERSION
    ):
        return None

    restored_job = payload.get("job")
    if not isinstance(restored_job, dict) or restored_job.get("job_id") != job_id:
        return None

    if restored_job.get("status") in {"queued", "running"}:
        restored_job["status"] = "failed"
        restored_job["error"] = "Generation was interrupted by a server restart."
        restored_job["error_category"] = "server_restarted"
        metadata = restored_job.setdefault("metadata", {})
        if isinstance(metadata, dict):
            metadata["recovery_available"] = bool(restored_job.get("video_data"))

    jobs[job_id] = restored_job
    return restored_job


def record_cache_result(job_id: str, layer: str, hit: bool) -> None:
    """Increment per-job cache observability counters."""
    job = jobs.setdefault(job_id, {})
    metadata = job.setdefault("metadata", {})
    stats = metadata.setdefault("cache_stats", {})
    key = f"{layer}_{'hits' if hit else 'misses'}"
    stats[key] = int(stats.get(key, 0)) + 1
    persist_job_manifest(job_id)


def update_job_status(
    job_id: str,
    status: Optional[str] = None,
    progress: Optional[float] = None,
    current_step: Optional[str] = None,
    message: Optional[str] = None,
    error: Optional[str] = None,
    video_url: Optional[str] = None,
    meta: Optional[dict] = None,
    error_category: Optional[str] = None,
    activity_only: bool = False,
) -> None:
    """Update a job and merge ``meta`` into frontend-visible metadata.

    ``activity_only`` records a concurrent worker message in the activity feed
    without replacing the headline for the stage that currently blocks the
    pipeline. This keeps parallel TTS updates visible while storyboard planning
    remains the user-facing active step.
    """
    job = jobs.setdefault(job_id, {})
    now = time.time()

    next_status = status or job.get("status")
    next_step = current_step or job.get("current_step")
    next_stage = _canonical_stage(next_status, next_step, message or job.get("message"))
    previous_stage = job.get("stage")
    if previous_stage != next_stage:
        job["_stage_started_at"] = now
        job["stage_started_at"] = datetime.now().isoformat()
    job["stage"] = next_stage

    if current_step and current_step != job.get("current_step"):
        previous_step = job.get("current_step")
        previous_started = job.get("_stage_started_at")
        if previous_step and previous_started:
            elapsed = max(0.0, now - float(previous_started))
            timings = job.setdefault("metadata", {}).setdefault("stage_seconds", {})
            timings[previous_step] = round(
                float(timings.get(previous_step, 0)) + elapsed,
                2,
            )
        job["_stage_started_at"] = now

    if status:
        job["status"] = status
    if progress is not None and not activity_only:
        job["progress"] = progress
    if current_step:
        job["current_step"] = current_step
    if message:
        job["stage_detail"] = message
        if not activity_only:
            job["message"] = message
        feed = job.setdefault("messages", [])
        sequence = int(job.get("message_seq") or 0) + 1
        job["message_seq"] = sequence
        feed.append({
            "seq": sequence,
            "ts": datetime.now().isoformat(),
            "text": message,
        })
        if len(feed) > MAX_JOB_MESSAGES:
            del feed[:-MAX_JOB_MESSAGES]
    if error:
        job["error"] = error
    if error_category:
        job["error_category"] = error_category
    if video_url:
        job["video_url"] = video_url
    if meta:
        job.setdefault("metadata", {}).update(meta)

    if status in {"completed", "failed", "cancelled"} and job.get("_stage_started_at"):
        active_step = job.get("current_step")
        if active_step:
            elapsed = max(0.0, now - float(job["_stage_started_at"]))
            timings = job.setdefault("metadata", {}).setdefault("stage_seconds", {})
            timings[active_step] = round(
                float(timings.get(active_step, 0)) + elapsed,
                2,
            )
        job.pop("_stage_started_at", None)

    stage_started = job.get("_stage_started_at")
    job["stage_elapsed_seconds"] = round(
        max(0.0, now - float(stage_started)) if stage_started else 0.0,
        2,
    )
    job.setdefault("stage_detail", job.get("message") or "")

    job["updated_at"] = datetime.now().isoformat()
    persist_job_manifest(job_id)


__all__ = [
    "jobs",
    "estimate_remaining_seconds",
    "persist_job_manifest",
    "public_job_snapshot",
    "record_cache_result",
    "restore_job_from_manifest",
    "update_job_status",
]
