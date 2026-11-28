"""Best-effort, measured analytics for generation jobs.

The rendering workflow emits structured events through :func:`write_job_log`.
At completion, this module reads that same event stream to calculate provider
usage, cost, rendering-quality signals, and a terminal summary. Analytics are
deliberately non-fatal: logging or aggregation failures must never fail a job.
"""

from __future__ import annotations

import json
from datetime import datetime

from p2l.llm.config import calculate_llm_cost_or_none, calculate_tts_cost
from p2l.media.media_paths import JobWorkspace


_ROLE_LABELS = {
    "script": "Script generation",
    "storyboard": "Storyboard / visual direction",
    "animation": "Manim code generation",
    "repair": "Compile-repair (REPL)",
}

_STAGE_ORDER = {
    "Script generation": 0,
    "Storyboard / visual direction": 1,
    "Manim code generation": 2,
    "Compile-repair (REPL)": 3,
    "Narration TTS": 4,
}


def write_job_log(job_id: str, event: str, payload: dict) -> None:
    """Append a safe, structured line to the per-job log (never raises)."""
    try:
        workspace = JobWorkspace(job_id)
        workspace.logs.mkdir(parents=True, exist_ok=True)
        record = {"ts": datetime.now().isoformat(), "event": event, **payload}
        with open(workspace.log_file(), "a", encoding="utf-8") as log_file:
            log_file.write(
                json.dumps(record, ensure_ascii=False, default=str) + "\n"
            )
    except Exception:
        pass


def aggregate_cost_report(job_id: str, scene_count: int) -> dict:
    """Compute a measured usage/cost report from one job's event log.

    Provider token usage and synthesized narration characters are recorded as
    work happens. Missing data therefore remains explicitly zero or absent; it
    is never replaced with plausible-looking estimates.
    """
    report = {
        "total_cost_usd": 0.0,
        "cost_complete": True,
        "cost_unknown_models": [],
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_tts_characters": 0,
        "llm_call_count": 0,
        "scene_count": scene_count,
        "cost_breakdown": [],
        "data_source": "measured",
    }
    try:
        log_path = JobWorkspace(job_id).log_file()
        if not log_path.exists():
            report["data_source"] = "no_log"
            return report

        usage_by_role: dict = {}
        tts_characters = 0
        tts_provider = None
        with open(log_path, "r", encoding="utf-8") as log_file:
            for line in log_file:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue

                event = record.get("event")
                if event == "llm_usage":
                    role = record.get("role") or "other"
                    model = record.get("model") or "unknown"
                    input_tokens = int(record.get("input_tokens") or 0)
                    output_tokens = int(record.get("output_tokens") or 0)
                    bucket = usage_by_role.setdefault(
                        role,
                        {
                            "model": model,
                            "input_tokens": 0,
                            "output_tokens": 0,
                            "calls": 0,
                        },
                    )
                    bucket["input_tokens"] += input_tokens
                    bucket["output_tokens"] += output_tokens
                    bucket["calls"] += 1
                    bucket["model"] = model
                    report["total_input_tokens"] += input_tokens
                    report["total_output_tokens"] += output_tokens
                    report["llm_call_count"] += 1
                elif event == "tts_usage":
                    tts_characters += int(record.get("characters") or 0)
                    tts_provider = record.get("provider") or tts_provider

        unknown_price_models = []
        for role, bucket in usage_by_role.items():
            cost = calculate_llm_cost_or_none(
                bucket["model"],
                bucket["input_tokens"],
                bucket["output_tokens"],
            )
            if cost is None:
                unknown_price_models.append(bucket["model"])
            else:
                report["total_cost_usd"] += cost
            report["cost_breakdown"].append(
                {
                    "stage": _ROLE_LABELS.get(role, role.title()),
                    "engine": bucket["model"],
                    "input_tokens": bucket["input_tokens"],
                    "output_tokens": bucket["output_tokens"],
                    "calls": bucket["calls"],
                    # None = no known price for this model (not $0).
                    "cost_usd": None if cost is None else round(cost, 6),
                }
            )
        # When a price is missing the total covers priced stages only.
        report["cost_complete"] = not unknown_price_models
        report["cost_unknown_models"] = sorted(set(unknown_price_models))

        if tts_characters > 0:
            tts_engine = tts_provider or "edge-tts"
            tts_cost = calculate_tts_cost(tts_engine, tts_characters)
            report["total_cost_usd"] += tts_cost
            report["total_tts_characters"] = tts_characters
            report["cost_breakdown"].append(
                {
                    "stage": "Narration TTS",
                    "engine": tts_engine,
                    "characters": tts_characters,
                    "cost_usd": round(tts_cost, 6),
                }
            )

        report["total_cost_usd"] = round(report["total_cost_usd"], 6)
        report["cost_breakdown"].sort(
            key=lambda row: _STAGE_ORDER.get(row["stage"], 99)
        )
        if not report["cost_breakdown"]:
            report["data_source"] = "no_usage_recorded"
        return report
    except Exception:
        report["data_source"] = "error"
        return report


def write_job_summary(
    job_id: str,
    topic,
    scene_count,
    output_duration,
    output_size_mb,
    has_audio,
    cost_report: dict,
) -> None:
    """Append one terminal record summarizing cost, quality, and rendering."""
    summary = {
        "topic": topic,
        "scene_count": scene_count,
        "output_duration": output_duration,
        "output_size_mb": output_size_mb,
        "has_audio": has_audio,
        "total_cost_usd": cost_report.get("total_cost_usd"),
        "total_input_tokens": cost_report.get("total_input_tokens"),
        "total_output_tokens": cost_report.get("total_output_tokens"),
        "llm_call_count": cost_report.get("llm_call_count"),
        "cost_breakdown": cost_report.get("cost_breakdown"),
        "cost_complete": cost_report.get("cost_complete", True),
        "cost_unknown_models": cost_report.get("cost_unknown_models", []),
    }
    try:
        log_path = JobWorkspace(job_id).log_file()
        records = []
        if log_path.exists():
            with open(log_path, "r", encoding="utf-8") as log_file:
                for line in log_file:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

        flag_counts: dict = {}
        static_total = 0.0
        flagged_scenes = set()
        domain_counts: dict = {}
        dimension_counts: dict = {}
        error_types: dict = {}
        failed_attempts = 0
        repaired_scenes = set()
        compile_seconds = 0.0

        for record in records:
            event = record.get("event")
            if event == "scene_qa":
                for flag in record.get("flags") or []:
                    flag_counts[flag] = flag_counts.get(flag, 0) + 1
                    flagged_scenes.add(record.get("scene"))
                static_run = record.get("trailing_static_run_seconds")
                if isinstance(static_run, (int, float)):
                    static_total += float(static_run)
            elif event == "domain_routing":
                domain = record.get("primary_domain_tag") or "unknown"
                domain_counts[domain] = domain_counts.get(domain, 0) + 1
                dimension = record.get("dimension") or "2d"
                dimension_counts[dimension] = dimension_counts.get(dimension, 0) + 1
            elif event == "render_attempt":
                seconds = record.get("seconds")
                if isinstance(seconds, (int, float)):
                    compile_seconds += float(seconds)
                if not record.get("ok"):
                    failed_attempts += 1
                    error_type = record.get("error_type") or "unknown"
                    error_types[error_type] = error_types.get(error_type, 0) + 1
                elif (record.get("attempt") or 1) > 1:
                    repaired_scenes.add(record.get("scene"))

        summary.update(
            {
                "flagged_scene_count": len(flagged_scenes),
                "flag_counts": flag_counts,
                "total_static_seconds": round(static_total, 2),
                "static_fraction": (
                    round(static_total / output_duration, 3)
                    if output_duration
                    else None
                ),
                "domain_counts": domain_counts,
                "dimension_counts": dimension_counts,
                "failed_render_attempts": failed_attempts,
                "repaired_scene_count": len(repaired_scenes),
                "render_error_types": error_types,
                "total_compile_seconds": round(compile_seconds, 1),
            }
        )

        if records:
            try:
                started = datetime.fromisoformat(records[0]["ts"])
                summary["wall_clock_seconds"] = round(
                    (datetime.now() - started).total_seconds(),
                    1,
                )
            except Exception:
                pass
    except Exception:
        summary["aggregation"] = "error"

    write_job_log(job_id, "job_summary", summary)


__all__ = [
    "aggregate_cost_report",
    "write_job_log",
    "write_job_summary",
]
