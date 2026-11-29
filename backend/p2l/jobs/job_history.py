"""Past lessons (read from saved job manifests) and optional old-job cleanup."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import List, Optional

from p2l.core.env import _env_int
from p2l.media.media_paths import JOBS_DIR

MANIFEST = Path("logs") / "manifest.json"


def _summary(job: dict) -> dict:
    meta = job.get("metadata") if isinstance(job.get("metadata"), dict) else {}
    return {
        "job_id": job.get("job_id"),
        "topic": job.get("topic"),
        "status": job.get("status"),
        "created_at": job.get("created_at"),
        "model": meta.get("selected_model") or job.get("llm_provider"),
        "cost_usd": meta.get("total_cost_usd"),
        "duration_seconds": meta.get("output_duration"),
        "scene_count": meta.get("scene_count"),
        "video_url": job.get("video_url") if job.get("status") == "completed" else None,
    }


def list_jobs(limit: int = 20, jobs_dir: Optional[Path] = None) -> List[dict]:
    """Newest-first summaries of saved jobs. Unreadable manifests are skipped."""
    root = Path(jobs_dir) if jobs_dir is not None else JOBS_DIR
    rows = []
    try:
        folders = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return []
    for folder in folders:
        try:
            payload = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
            job = payload["job"]
            if job.get("job_id") != folder.name:
                continue
            rows.append(_summary(job))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return rows[: max(1, min(int(limit), 100))]


def cleanup_old_jobs(days: Optional[int] = None, jobs_dir: Optional[Path] = None,
                     now: Optional[float] = None) -> int:
    """Delete job folders untouched for ``days`` days. 0 / unset keeps everything.

    Only folders directly under the jobs directory are removed; caches live
    elsewhere under ``media/`` and are never touched.
    """
    days = _env_int("P2L_MEDIA_RETENTION_DAYS", 0) if days is None else int(days)
    if days <= 0:
        return 0
    root = Path(jobs_dir) if jobs_dir is not None else JOBS_DIR
    cutoff = (time.time() if now is None else now) - days * 86400
    removed = 0
    try:
        folders = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return 0
    for folder in folders:
        try:
            if folder.stat().st_mtime < cutoff:
                shutil.rmtree(folder)
                removed += 1
        except OSError:
            continue
    return removed
