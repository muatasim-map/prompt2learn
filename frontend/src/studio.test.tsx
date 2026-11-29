import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { nextDelay, startPoller } from "./api/poller";
import type { ProgressResponse } from "./api/types";
import { DEFAULT_MODEL, HYBRID_MODEL_OPTIONS, MODEL_OPTIONS } from "./config/options";
import { DEFAULT_VALUES, GenerateForm, toRequest } from "./features/generate/GenerateForm";
import * as ops from "./features/review/scenes";
import { sceneRecoveryIndices } from "./features/result/ResultPanel";
import { describeError } from "./state/useStudio";

describe("options", () => {
  it("defaults to Gemini 3.5 Flash Lite Medium and 2 minutes, with the requested models only", () => {
    expect(DEFAULT_MODEL).toBe("flash-lite-medium");
    expect(MODEL_OPTIONS.map((o) => o.value)).toEqual([
      "flash-lite-medium", "flash-lite-high", "sol-low", "terra-low", "luna-low", "luna-medium", "hybrid",
    ]);
    expect(MODEL_OPTIONS[0].value).toBe(DEFAULT_MODEL); // first in the list, easy to find
    render(<GenerateForm values={DEFAULT_VALUES} onChange={() => {}} onSubmit={() => {}} busy={false} />);
    expect((screen.getByLabelText("AI Model Strategy") as HTMLSelectElement).value).toBe("flash-lite-medium");
    expect((screen.getByLabelText("Target Duration") as HTMLSelectElement).value).toBe("120");
    expect(screen.queryByLabelText(/Story model/)).toBeNull();
    expect(DEFAULT_VALUES.bypassCache && DEFAULT_VALUES.bypassSceneCache).toBe(true);
  });

  it("builds the generate payload the backend expects", () => {
    const req = toRequest({ ...DEFAULT_VALUES, topic: "  Why is the sky blue? ", rate: -10, duration: "120" });
    expect(req).toMatchObject({
      topic: "Why is the sky blue?", llm_provider: "flash-lite-medium", target_duration: 120, tts_rate: "-10%",
      bypass_cache: true, bypass_scene_cache: true, language: "en", tts_voice: "en-US-AndrewMultilingualNeural",
    });
    expect(req.story_model).toBeUndefined();
  });

  it("shows story and coder pickers only for hybrid and sends both", () => {
    const hybrid = { ...DEFAULT_VALUES, model: "hybrid", storyModel: "flash-lite", coderModel: "sol" };
    render(<GenerateForm values={hybrid} onChange={() => {}} onSubmit={() => {}} busy={false} />);
    expect((screen.getByLabelText(/Story model/) as HTMLSelectElement).value).toBe("flash-lite");
    expect((screen.getByLabelText(/Manim coding model/) as HTMLSelectElement).value).toBe("sol");
    expect(HYBRID_MODEL_OPTIONS.map((o) => o.value)).toEqual(["flash-lite", "terra", "sol", "luna"]);
    expect(toRequest({ ...hybrid, topic: "x" })).toMatchObject({
      llm_provider: "hybrid", story_model: "flash-lite", coder_model: "sol",
    });
  });
});

describe("review editing", () => {
  const wps = 2.6;
  const base = ops.normalizeScenes([{ text: "One. Two. Three. Four." }, { text: "Five six." }], wps);

  it("fills every field the continue endpoint receives", () => {
    expect(Object.keys(base[0]).sort()).toEqual(["animation", "chapter", "duration", "explanation", "objective", "text"]);
  });

  it("splits on sentence boundaries and merges back", () => {
    const split = ops.splitScene(base, 0, wps);
    expect(split.map((s) => s.text)).toEqual(["One. Two.", "Three. Four.", "Five six."]);
    const merged = ops.mergeScene(split, 0);
    expect(merged[0].text).toBe("One. Two. Three. Four.");
  });

  it("moves, reorders, duplicates and deletes", () => {
    expect(ops.moveScene(base, 0, 1)[0].text).toBe("Five six.");
    expect(ops.moveScene(base, 0, -1)).toBe(base);
    expect(ops.reorder(base, 1, 0)[0].text).toBe("Five six.");
    expect(ops.duplicateScene(base, 1)).toHaveLength(3);
    expect(ops.deleteScene(base, 0)).toHaveLength(1);
  });

  it("estimates runtime from narration words", () => {
    expect(ops.reviewStats(base, wps).words).toBe(6);
    expect(ops.wordsPerSecond("en", "openai", 50)).toBe(2.6); // rate applies to Edge/Auto only
  });
});

describe("poller", () => {
  const ok = (over: Partial<ProgressResponse>): ProgressResponse => ({ status: "running", progress: 10, ...over });

  it("backs off like the legacy Studio", () => {
    expect([0, 1, 2, 10].map(nextDelay)).toEqual([1000, 1750, 2500, 5000]);
  });

  it.each(["completed", "failed", "awaiting_review"])("stops on %s", async (status) => {
    const fetchProgress = vi.fn().mockResolvedValue(ok({ status }));
    const onDone = vi.fn();
    const set = vi.fn() as unknown as typeof setTimeout;
    startPoller("job1", fetchProgress, { onUpdate: () => {}, onDone, onConnectionError: () => {} }, { set, clear: vi.fn() });
    await vi.waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(set).not.toHaveBeenCalled(); // no further poll scheduled
  });

  it("keeps polling after a network error and sends ?since= the last seq", async () => {
    const fetchProgress = vi.fn()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce(ok({ message_seq: 2, messages: [{ seq: 1, text: "a" }, { seq: 2, text: "b" }] }))
      .mockResolvedValueOnce(ok({ status: "completed", message_seq: 2 }));
    const calls: number[] = [];
    const timers = { set: ((fn: () => void, ms: number) => { calls.push(ms); fn(); return 0; }) as unknown as typeof setTimeout, clear: vi.fn() };
    const onConnectionError = vi.fn();
    const onDone = vi.fn();
    startPoller("job1", fetchProgress, { onUpdate: () => {}, onDone, onConnectionError }, timers);
    await vi.waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(onConnectionError).toHaveBeenCalledWith(1);
    expect(calls[0]).toBe(1750);
    expect(fetchProgress.mock.calls.map((c) => c[1])).toEqual([0, 0, 2]);
  });
});

describe("errors and recovery", () => {
  it("explains a duration mismatch", () => {
    expect(describeError("narration too long", "invalid_output").title).toMatch(/duration/);
    expect(describeError("boom").title).toBe("Generation stopped");
  });

  it("offers recovery for flagged and failed scenes", () => {
    expect(sceneRecoveryIndices({ visual_flags: { "3": [] }, scene_failures: [{ scene: 1 }, { scene: 3 }] })).toEqual([1, 3]);
  });
});

describe("recent lessons", () => {
  it("formats cost and date, and lists jobs from the API", async () => {
    const { RecentLessons, formatCost } = await import("./features/history/RecentLessons");
    expect(formatCost(0.0816)).toBe("$0.082");
    expect(formatCost(0.004)).toBe("$0.0040");
    expect(formatCost(undefined)).toBe("");
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ jobs: [{ job_id: "abc", topic: "Why do planes fly?", status: "completed", cost_usd: 0.08 }] }),
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<RecentLessons />);
    const link = await screen.findByText("Why do planes fly?");
    expect(link.getAttribute("href")).toBe("?job=abc");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/jobs?limit=8");
    vi.unstubAllGlobals();
  });

  it("renders nothing when there is no history or the request fails", async () => {
    const { RecentLessons } = await import("./features/history/RecentLessons");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("down")));
    const { container } = render(<RecentLessons />);
    await new Promise((r) => setTimeout(r, 20));
    expect(container.querySelector("#recent-lessons")).toBeNull();
    vi.unstubAllGlobals();
  });
});
