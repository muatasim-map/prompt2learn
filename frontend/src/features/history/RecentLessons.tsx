import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { JobSummary } from "../../api/types";

export function formatCost(cost: number | null | undefined): string {
  if (typeof cost !== "number" || !Number.isFinite(cost)) return "";
  return `$${cost < 0.01 ? cost.toFixed(4) : cost.toFixed(3)}`;
}

export function formatWhen(iso: string | null | undefined): string {
  const date = iso ? new Date(iso) : null;
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleString() : "";
}

/** Past lessons from the server's saved job records; each links to the Studio's `?job=` restore. */
export function RecentLessons({ refreshKey }: { refreshKey?: string }) {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  useEffect(() => {
    let live = true;
    api.jobs(8).then((r) => { if (live) setJobs(r.jobs); }).catch(() => { /* history is optional */ });
    return () => { live = false; };
  }, [refreshKey]);
  if (!jobs.length) return null;
  return (
    <section id="recent-lessons" className="glass-card" aria-label="Recent lessons">
      <h3>Recent lessons</h3>
      <ul className="recent-list">
        {jobs.map((j) => (
          <li key={j.job_id}>
            <a href={`?job=${encodeURIComponent(j.job_id)}`}>{j.topic || j.job_id}</a>
            <span className="field-help">
              {[j.status, j.model, formatCost(j.cost_usd), formatWhen(j.created_at)].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
