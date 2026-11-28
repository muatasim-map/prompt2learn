import { useEffect, useRef, useState } from "react";
import type { ProgressResponse } from "../../api/types";
import { LOG_FILTERS, STEP_LABELS, STEP_ORDER, filterLogs, formatDuration, stepIndex, type LogEntry, type LogFilter } from "./log";

interface Props {
  progress: ProgressResponse | null;
  logs: LogEntry[];
  reconnecting: number;
  startedAt: number | null;
  done: boolean;
  failed: boolean;
  cancelled?: boolean;
  cancelling?: boolean;
  onCancel?: () => void;
  onClearLogs: () => void;
}

function useElapsed(startedAt: number | null) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!startedAt) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [startedAt]);
  return startedAt ? Math.max(0, (now - startedAt) / 1000) : 0;
}

export function ProgressPanel({ progress, logs, reconnecting, startedAt, done, failed, cancelled, cancelling, onCancel, onClearLogs }: Props) {
  const pct = done ? 100 : Math.round(progress?.progress ?? 0);
  const current = done ? STEP_ORDER.length : stepIndex(progress?.current_step);
  const elapsed = useElapsed(startedAt);
  const [autoScroll, setAutoScroll] = useState(true);
  const [filter, setFilter] = useState<LogFilter>("ALL");
  const visible = filterLogs(logs, filter);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (autoScroll && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [logs, autoScroll]);

  const remaining = Number(progress?.estimated_remaining_seconds);
  const eta = Number.isFinite(remaining) && remaining >= 0 && progress?.estimated_remaining_seconds != null
    ? `ETA: ~${formatDuration(remaining)}` : progress?.stage === "awaiting_approval" ? "Waiting for approval" : "ETA: estimating…";
  const subtitle = reconnecting
    ? `Connection interrupted. Retrying (${Math.min(reconnecting, 5)}/5)…`
    : progress?.update_ready ? "Update ready · restarting after active generation finishes"
    : cancelling ? "Cancelling… stopping after the current step"
    : cancelled ? "Cancelled. Finished work is kept." : failed ? "Generation stopped" : done ? "Lesson complete" : "Building your lesson";

  const copy = () => navigator.clipboard?.writeText(logs.map((l) => `[${l.time}] [${l.status}] [${l.stage}] ${l.text}`).join("\n"));

  return (
    <section id="progress-section" className="glass-card progress" aria-live="polite">
      <header className="progress-head">
        <div>
          <h2 id="progress-title">{cancelled ? "Job cancelled" : failed ? "Generation stopped" : done ? "Lesson ready" : "Generating lesson"}</h2>
          <p id="progress-subtitle" className={reconnecting ? "warn" : ""}>{subtitle}</p>
        </div>
        <div className="progress-meta">
          {startedAt ? <span id="progress-elapsed">{formatDuration(elapsed)}</span> : null}
          <span id="progress-eta">{done || failed || cancelled ? "" : eta}</span>
          {onCancel && !done && !failed && !cancelled ? (
            <button id="cancel-job-btn" type="button" className="btn-secondary btn-danger" disabled={cancelling}
              onClick={() => { if (window.confirm("Cancel this job? Finished scenes are kept and you can retry later.")) onCancel(); }}>
              {cancelling ? "Cancelling…" : "Cancel job"}
            </button>
          ) : null}
        </div>
      </header>

      <div id="progress-bar" className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div id="progress-fill" className={`bar-fill${failed ? " failed" : ""}`} style={{ width: `${pct}%` }} />
      </div>
      <div className="progress-row">
        <span id="progress-stage">{progress?.stage_detail || progress?.stage || progress?.current_step || "Working…"}</span>
        <span className="progress-percentage">{pct}%</span>
      </div>

      <ol className="steps">
        {STEP_ORDER.map((step, i) => (
          <li key={step} id={`step-${step}`} className={`step${i < current ? " completed" : i === current ? " active" : ""}`}>
            <span className="step-num">{i + 1}</span>
            <span><strong>{STEP_LABELS[step][0]}</strong><small>{STEP_LABELS[step][1]}</small></span>
          </li>
        ))}
      </ol>

      <div className="terminal">
        <div className="terminal-bar">
          <span className="dots"><i /><i /><i /></span>
          <span className="terminal-title">pipeline-activity.log</span>
          <span className="filter-pills" id="terminal-filter-pills">
            {LOG_FILTERS.map((f) => (
              <button key={f.value} type="button" aria-pressed={filter === f.value}
                className={`filter-pill${filter === f.value ? " active" : ""}${f.value === "ERRORS" ? " pill-err" : ""}`}
                onClick={() => setFilter(f.value)}>{f.label}</button>
            ))}
          </span>
          <span className="terminal-actions">
            <button type="button" onClick={() => setAutoScroll((a) => !a)}>Scroll: {autoScroll ? "On" : "Off"}</button>
            <button type="button" onClick={onClearLogs}>Clear</button>
            <button type="button" onClick={copy}>Copy log</button>
          </span>
        </div>
        <div id="progress-log" className="log" ref={logRef}>
          {logs.length === 0 ? <div className="log-placeholder">Waiting for pipeline activity…</div> : null}
          {logs.length > 0 && visible.length === 0 ? <div className="log-placeholder">No {filter.toLowerCase()} lines yet.</div> : null}
          {visible.map((l) => (
            <div key={l.id} className="log-line">
              <span className="log-time">[{l.time}]</span>
              <span className={`log-status status-${l.status.toLowerCase()}`}>[{l.status}]</span>
              <span className={`log-stage stage-${l.stage.toLowerCase()}`}>[{l.stage}]</span>
              <span className="log-text">{l.text}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
