// Typed calls to the Flask API. Every error surfaces the server's own `error`
// field so the real reason (stale build, bad config) reaches the user.
import type { GenerateRequest, GenerateResponse, JobSummary, ProgressResponse, Scene } from "./types";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  let body: any = null;
  try {
    body = await response.json();
  } catch {
    /* non-JSON response */
  }
  if (!response.ok) {
    throw new Error((body && body.error) || `Request failed (HTTP ${response.status})`);
  }
  return body as T;
}

const post = <T>(url: string, payload: unknown) =>
  request<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

export const api = {
  jobs: (limit = 20) => request<{ jobs: JobSummary[] }>(`/api/jobs?limit=${limit}`),
  generate: (payload: GenerateRequest) => post<GenerateResponse>("/api/generate", payload),
  continueJob: (jobId: string, scenes: Scene[]) =>
    post<GenerateResponse>("/api/generate/continue", { job_id: jobId, video_data: scenes }),
  cancelJob: (jobId: string) =>
    post<{ job_id: string; status: "cancelled" | "cancelling" }>("/api/generate/cancel", { job_id: jobId }),
  retryJob: (jobId: string) => post<GenerateResponse>("/api/generate/retry", { job_id: jobId }),
  retryScene: (jobId: string, sceneIndex: number, visualDirection: string | null) =>
    post<GenerateResponse>("/api/generate/retry-scene", {
      job_id: jobId,
      scene_index: sceneIndex,
      visual_direction: visualDirection,
    }),
  progress: (jobId: string, since: number) =>
    request<ProgressResponse>(`/api/progress/${encodeURIComponent(jobId)}?since=${since}`),
};

export type Api = typeof api;
