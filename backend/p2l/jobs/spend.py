"""Per-job LLM spend tracking and the optional cost cap (P2L_MAX_JOB_COST_USD)."""

from __future__ import annotations
import os
import threading
from typing import Optional
from p2l.llm.config import calculate_llm_cost_or_none
from p2l.quality.job_analytics import aggregate_cost_report as _aggregate_cost_report


# --------------------------------------------------------------------------- #
# Per-job spend cap (P2L_MAX_JOB_COST_USD). Measured from real token usage; the
# running total is seeded from the job log so it spans the script and render
# stages. When reached, no new model call starts; finished scenes are kept and
# the rest fall back to deterministic cards.
# --------------------------------------------------------------------------- #
_job_spend: dict = {}


_job_spend_lock = threading.Lock()


def job_cost_cap_usd() -> Optional[float]:
    raw = os.getenv("P2L_MAX_JOB_COST_USD", "").strip()
    try:
        value = float(raw) if raw else None
    except ValueError:
        return None
    return value if value and value > 0 else None


def _job_spend_usd(job_id: str) -> float:
    with _job_spend_lock:
        if job_id not in _job_spend:
            try:
                _job_spend[job_id] = float(_aggregate_cost_report(job_id, 0).get("total_cost_usd") or 0.0)
            except Exception:
                _job_spend[job_id] = 0.0
        return _job_spend[job_id]


def _record_job_spend(job_id: str, event: dict) -> None:
    try:
        cost = calculate_llm_cost_or_none(
            event.get("model") or "", int(event.get("input_tokens") or 0),
            int(event.get("output_tokens") or 0)) or 0.0
    except Exception:
        return
    with _job_spend_lock:
        seeded = job_id in _job_spend
        if seeded:
            _job_spend[job_id] += cost
    if not seeded:
        _job_spend_usd(job_id)  # seeds from the log, which already has this event


def _job_budget_message(job_id: str) -> Optional[str]:
    cap = job_cost_cap_usd()
    if cap is None:
        return None
    spent = _job_spend_usd(job_id)
    if spent >= cap:
        return (f"Job spend cap reached (${spent:.3f} of ${cap:.2f}, P2L_MAX_JOB_COST_USD). "
                "No new model calls; finished scenes are kept.")
    return None
