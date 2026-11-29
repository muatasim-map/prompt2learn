// The Studio controller: one place that owns the job lifecycle. Components
// only render state and call these actions.
import { useCallback, useEffect, useRef, useState } from "react";
import { api as defaultApi, type Api } from "../api/client";
import { startPoller, type Poller } from "../api/poller";
import type { GenerateRequest, JobMetadata, ProgressResponse, Scene } from "../api/types";
import { parseLogLine, type LogEntry } from "../features/progress/log";

export type Phase = "idle" | "running" | "review" | "completed" | "failed" | "cancelled";

export interface StudioError {
  title: string;
  message: string;
  help: string;
}

export interface StudioState {
  phase: Phase;
  jobId: string | null;
  progress: ProgressResponse | null;
  logs: LogEntry[];
  reconnecting: number; // consecutive poll failures (0 = connected)
  reviewScenes: Partial<Scene>[] | null;
  videoUrl: string | null;
  metadata: JobMetadata | null;
  error: StudioError | null;
  canRetryJob: boolean;
  cancelling: boolean; // cancel requested, worker still stopping
  startedAt: number | null;
}

const JOB_KEY = "p2l.activeJobId";
export const isValidJobId = (v: unknown): v is string =>
  typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(v);

function rememberJob(jobId: string) {
  try {
    sessionStorage.setItem(JOB_KEY, jobId);
  } catch {
    /* storage disabled: the URL is still a recovery path */
  }
  const url = new URL(window.location.href);
  url.searchParams.set("job", jobId);
  window.history.replaceState(null, "", url);
}

function restoredJobId(): string | null {
  const params = new URLSearchParams(window.location.search);
  const fromUrl = params.get("job") || params.get("jobId") || params.get("job_id");
  if (isValidJobId(fromUrl)) return fromUrl;
  try {
    const stored = sessionStorage.getItem(JOB_KEY);
    return isValidJobId(stored) ? stored : null;
  } catch {
    return null;
  }
}

export function describeError(message?: string, category?: string): StudioError {
  const text = message || "The lesson could not be generated.";
  const duration = category === "invalid_output" && /duration|narration|spoken/i.test(text);
  return {
    title: duration ? "Narration does not fit the selected duration" : "Generation stopped",
    message: text,
    help: duration
      ? "Shorten the script or choose a longer video duration, then try again."
      : "Review the activity log and try again.",
  };
}

const initial: StudioState = {
  phase: "idle", jobId: null, progress: null, logs: [], reconnecting: 0, reviewScenes: null,
  videoUrl: null, metadata: null, error: null, canRetryJob: false, cancelling: false, startedAt: null,
};

export function useStudio(api: Api = defaultApi) {
  const [state, setState] = useState<StudioState>(initial);
  const poller = useRef<Poller | null>(null);
  const jobRef = useRef<string | null>(null);
  const seqRef = useRef(0); // last progress message shown; a resumed poll starts after it

  const log = useCallback((text: string, type?: "info" | "success" | "error" | "warning") => {
    setState((s) => ({ ...s, logs: [...s.logs, parseLogLine(text, type)] }));
  }, []);
  const clearLogs = useCallback(() => setState((s) => ({ ...s, logs: [] })), []);

  const handleDone = useCallback(
    (data: ProgressResponse) => {
      if (data.status === "completed") {
        const m = data.metadata || {};
        if (m.distinct_visual_approaches) log(`[OK] [MANIM] ${m.distinct_visual_approaches} distinct visual approaches directed by storyboard`);
        if (m.contact_sheet_url) log(`[INFO] [SYSTEM] Contact sheet: ${m.contact_sheet_url}`);
        if (m.storyboard_url) log(`[INFO] [SYSTEM] Storyboard: ${m.storyboard_url}`);
        if (m.visual_qa_url) log(`[INFO] [SYSTEM] Visual QA report: ${m.visual_qa_url}`);
        if (typeof m.flagged_scene_count === "number" && m.flagged_scene_count > 0)
          log(`[WARN] [SYSTEM] ${m.flagged_scene_count} scene(s) flagged for visual review`);
        const silent = ["failed", "partial"].includes(String(m.tts_status));
        log(silent ? "[WARN] [TTS] Narration is missing. The rendered video is silent." : "[OK] [SYSTEM] Video generation completed successfully!",
          silent ? "warning" : "success");
        setState((s) => ({ ...s, phase: "completed", videoUrl: data.video_url || null, metadata: m, startedAt: null }));
      } else if (data.status === "failed") {
        const stage = data.metadata?.failure?.stage ? ` at ${data.metadata.failure.stage}` : "";
        log(`[ERR] [SYSTEM] Generation failed${stage}: ${data.error}`, "error");
        setState((s) => ({
          ...s, phase: "failed", metadata: data.metadata || null, startedAt: null,
          error: describeError(data.error, data.error_category), canRetryJob: Boolean(data.video_data),
        }));
      } else if (data.status === "cancelled") {
        log("[WARN] [SYSTEM] Job cancelled. Finished scenes are kept; Retry continues from where it stopped.", "warning");
        setState((s) => ({
          ...s, phase: "cancelled", metadata: data.metadata || null, startedAt: null,
          cancelling: false, error: null, canRetryJob: Boolean(data.video_data),
        }));
      } else if (data.status === "awaiting_review") {
        log("[OK] [LLM] Script generation finished. Entering Scene Storyboard Studio...", "success");
        setState((s) => ({ ...s, phase: "review", reviewScenes: data.video_data || [], startedAt: null }));
      }
    },
    [log],
  );

  const poll = useCallback(
    (jobId: string) => {
      poller.current?.stop();
      poller.current = startPoller(jobId, api.progress, {
        onUpdate: (data, fresh) => {
          if (fresh.length) seqRef.current = fresh[fresh.length - 1].seq;
          setState((s) => ({
            ...s, progress: data, reconnecting: 0,
            logs: fresh.length ? [...s.logs, ...fresh.map((m) => parseLogLine(m.text))] : s.logs,
          }));
        },
        onDone: handleDone,
        onConnectionError: (failures) => setState((s) => ({ ...s, reconnecting: failures })),
      }, undefined, seqRef.current);
    },
    [api, handleDone],
  );

  const begin = useCallback(
    (jobId: string) => {
      jobRef.current = jobId;
      setState((s) => ({ ...s, jobId, phase: "running", error: null, startedAt: Date.now(), reconnecting: 0 }));
      poll(jobId);
    },
    [poll],
  );

  const generate = useCallback(
    async (payload: GenerateRequest) => {
      seqRef.current = 0;
      setState((s) => ({ ...initial, logs: [], phase: "running", startedAt: Date.now() }));
      try {
        const data = await api.generate(payload);
        rememberJob(data.job_id);
        log(`[OK] [SYSTEM] Job initialized: ${data.job_id}`, "success");
        log(`[INFO] [SYSTEM] Topic: ${payload.topic}`);
        log(`[INFO] [SYSTEM] Lesson direction: ${payload.explanation_mode} / ${payload.curriculum_profile} / ${payload.language}`);
        begin(data.job_id);
      } catch (e) {
        log(`[ERR] [SYSTEM] Error: ${(e as Error).message}`, "error");
        setState((s) => ({ ...s, phase: "idle", startedAt: null }));
      }
    },
    [api, begin, log],
  );

  const approve = useCallback(
    async (scenes: Scene[]) => {
      const jobId = jobRef.current;
      if (!jobId) return;
      log("[INFO] [SYSTEM] Submitting revised scenes list to rendering pipeline...");
      try {
        await api.continueJob(jobId, scenes);
        log(`[OK] [LLM] Scene storyboard approved with ${scenes.length} scenes.`, "success");
        log("[OK] [SYSTEM] Rendering pipeline resumed successfully", "success");
        setState((s) => ({ ...s, reviewScenes: null }));
        begin(jobId);
      } catch (e) {
        log(`[ERR] [SYSTEM] Error resuming: ${(e as Error).message}`, "error");
        setState((s) => ({ ...s, error: describeError((e as Error).message) }));
      }
    },
    [api, begin, log],
  );

  const cancel = useCallback(async () => {
    const jobId = jobRef.current;
    if (!jobId) return;
    setState((s) => ({ ...s, cancelling: true }));
    try {
      const result = await api.cancelJob(jobId);
      if (result.status === "cancelled") {
        // Nothing was running (for example it was waiting for review): done now.
        poller.current?.stop();
        log("[WARN] [SYSTEM] Job cancelled. Retry continues from where it stopped.", "warning");
        setState((s) => ({ ...s, phase: "cancelled", cancelling: false, startedAt: null, canRetryJob: Boolean(s.reviewScenes?.length) || s.canRetryJob }));
      } else {
        log("[WARN] [SYSTEM] Cancelling… stopping after the current step.", "warning");
      }
    } catch (e) {
      log(`[ERR] [SYSTEM] ${(e as Error).message}`, "error");
      setState((s) => ({ ...s, cancelling: false }));
    }
  }, [api, log]);

  const retryJob = useCallback(async () => {
    const jobId = jobRef.current;
    if (!jobId) return;
    try {
      await api.retryJob(jobId);
      log("[INFO] [SYSTEM] Recovery started; reusing successful cached artifacts.");
      begin(jobId);
    } catch (e) {
      log(`[ERR] [SYSTEM] ${(e as Error).message}`, "error");
    }
  }, [api, begin, log]);

  const retryScene = useCallback(
    async (sceneIndex: number, visualDirection: string | null) => {
      const jobId = jobRef.current;
      if (!jobId) return;
      try {
        await api.retryScene(jobId, sceneIndex, visualDirection);
        log(`[INFO] [SYSTEM] Scene ${sceneIndex} recovery queued; successful siblings will be reused.`);
        setState((s) => ({ ...s, videoUrl: null }));
        begin(jobId);
      } catch (e) {
        log(`[ERR] [SYSTEM] ${(e as Error).message}`, "error");
      }
    },
    [api, begin, log],
  );

  // Resume a job from ?job= or the session after a reload.
  useEffect(() => {
    const jobId = restoredJobId();
    if (jobId && !jobRef.current) begin(jobId);
    return () => poller.current?.stop();
  }, [begin]);

  return { state, generate, approve, cancel, retryJob, retryScene, clearLogs };
}
