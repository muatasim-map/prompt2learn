import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { GenerateRequest, ProgressResponse } from "../api/types";
import { useStudio } from "./useStudio";

const payload = { topic: "t" } as GenerateRequest;
const running: ProgressResponse = { status: "running", progress: 10, message_seq: 1, messages: [{ seq: 1, text: "working" }] };
const review: ProgressResponse = {
  status: "awaiting_review", progress: 25, message_seq: 2,
  messages: [{ seq: 2, text: "Script generated." }], video_data: [{ text: "Scene one." }],
};

function fakeApi(sequence: ProgressResponse[]): Api {
  let i = 0;
  return {
    generate: vi.fn().mockResolvedValue({ job_id: "job_1", status: "queued" }),
    progress: vi.fn(async () => sequence[Math.min(i++, sequence.length - 1)]),
    continueJob: vi.fn().mockResolvedValue({ job_id: "job_1", status: "running" }),
    retryJob: vi.fn(), retryScene: vi.fn(),
  } as unknown as Api;
}

// Browsers throw "Illegal invocation" if setTimeout is called as a method of
// another object. jsdom does not, so enforce it here: with the old default
// timers the poller died after its first request in a real browser.
function strictBrowserTimers() {
  const real = globalThis.setTimeout.bind(globalThis);
  vi.stubGlobal("setTimeout", function (this: unknown, fn: () => void, ms?: number) {
    if (this !== undefined && this !== globalThis) throw new TypeError("Illegal invocation");
    return real(fn, ms);
  });
}

beforeEach(() => {
  // A previous test's ?job= / stored job id would be restored on mount.
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("useStudio live transitions", () => {
  it("keeps polling with the default timers until the script is ready", async () => {
    strictBrowserTimers();
    const api = fakeApi([running, running, review]);
    const { result } = renderHook(() => useStudio(api));
    await act(async () => { await result.current.generate(payload); });
    await waitFor(() => expect(result.current.state.phase).toBe("review"), { timeout: 6000 });
    expect((api.progress as any).mock.calls.length).toBeGreaterThanOrEqual(3);
    vi.unstubAllGlobals();
  });

  it("moves to the review screen by itself when the script is ready", async () => {
    const api = fakeApi([running, review]);
    const { result } = renderHook(() => useStudio(api));
    await act(async () => { await result.current.generate(payload); });
    await waitFor(() => expect(result.current.state.phase).toBe("review"), { timeout: 5000 });
    expect(result.current.state.reviewScenes).toEqual([{ text: "Scene one." }]);
  });

  it("shows review when the very first poll is already awaiting_review", async () => {
    const api = fakeApi([review]);
    const { result } = renderHook(() => useStudio(api));
    await act(async () => { await result.current.generate(payload); });
    await waitFor(() => expect(result.current.state.phase).toBe("review"));
  });

  it("resumes rendering after approve and reaches the result", async () => {
    const done: ProgressResponse = { status: "completed", progress: 100, video_url: "/media/x.mp4", message_seq: 3, messages: [] };
    const api = fakeApi([review, running, done]);
    const { result } = renderHook(() => useStudio(api));
    await act(async () => { await result.current.generate(payload); });
    await waitFor(() => expect(result.current.state.phase).toBe("review"));
    await act(async () => { await result.current.approve([{ chapter: "c", objective: "o", text: "t", animation: "a", explanation: "e", duration: 2 }]); });
    await waitFor(() => expect(result.current.state.phase).toBe("completed"), { timeout: 6000 });
    expect(result.current.state.videoUrl).toBe("/media/x.mp4");
  });
});
