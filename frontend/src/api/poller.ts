// Progress polling, matching the legacy Studio (frontend/legacy/app.js):
// a setTimeout chain (never overlapping), backoff min(5000, 1000 + 750*fails),
// 500 ms re-check while a request is in flight, and it stops on
// completed / failed / awaiting_review. A fetch failure keeps polling.
import type { ProgressMessage, ProgressResponse } from "./types";

export const TERMINAL_STATUSES = ["completed", "failed", "cancelled", "awaiting_review"] as const;

export function nextDelay(failures: number): number {
  return Math.min(5000, 1000 + failures * 750);
}

export interface PollerHandlers {
  onUpdate: (data: ProgressResponse, newMessages: ProgressMessage[]) => void;
  onDone: (data: ProgressResponse) => void;
  onConnectionError: (failures: number) => void;
}

export interface Poller {
  stop: () => void;
}

export function startPoller(
  jobId: string,
  fetchProgress: (jobId: string, since: number) => Promise<ProgressResponse>,
  handlers: PollerHandlers,
  // Wrapped in arrow functions: browsers throw "Illegal invocation" when
  // setTimeout is called as a method of another object (timers.set(...)).
  timers: { set: typeof setTimeout; clear: typeof clearTimeout } = {
    set: ((fn: () => void, ms?: number) => setTimeout(fn, ms)) as typeof setTimeout,
    clear: ((id?: ReturnType<typeof setTimeout>) => clearTimeout(id)) as typeof clearTimeout,
  },
  // A resumed poll (after approving the script) passes the seq it already
  // showed, so the server does not replay the whole backlog into the log.
  startSeq = 0,
): Poller {
  let stopped = false;
  let inFlight = false;
  let failures = 0;
  let lastSeq = startSeq; // highest message seq rendered (sent as ?since=)
  let lastAppliedSeq = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const schedule = (delay: number) => {
    if (stopped) return;
    if (timer) timers.clear(timer);
    timer = timers.set(poll, delay);
  };

  async function poll() {
    if (stopped) return;
    if (inFlight) return schedule(500);
    inFlight = true;
    try {
      const data = await fetchProgress(jobId, lastSeq);
      if (stopped) return; // replaced by a newer poller while this was in flight
      failures = 0;
      const seq = Number(data.message_seq || 0);
      const fresh = (data.messages || [])
        .slice()
        .sort((a, b) => (a.seq || 0) - (b.seq || 0))
        .filter((m) => m && m.text && (m.seq || 0) > lastSeq);
      if (fresh.length) lastSeq = fresh[fresh.length - 1].seq;
      if (seq >= lastAppliedSeq) {
        lastAppliedSeq = seq;
        handlers.onUpdate(data, fresh);
      }
      if ((TERMINAL_STATUSES as readonly string[]).includes(data.status)) {
        stopped = true;
        handlers.onDone(data);
        return;
      }
    } catch {
      failures += 1;
      handlers.onConnectionError(failures);
    } finally {
      inFlight = false;
    }
    schedule(nextDelay(failures));
  }

  poll();
  return {
    stop: () => {
      stopped = true;
      if (timer) timers.clear(timer);
    },
  };
}
