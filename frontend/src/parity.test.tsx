import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DEFAULT_VALUES, GenerateForm } from "./features/generate/GenerateForm";
import { filterLogs, type LogEntry } from "./features/progress/log";

const entries = [
  { id: 1, time: "t", status: "INFO", stage: "TTS", text: "a" },
  { id: 2, time: "t", status: "WARN", stage: "RENDER", text: "b" },
  { id: 3, time: "t", status: "ERR", stage: "LLM", text: "c" },
  { id: 4, time: "t", status: "OK", stage: "MANIM", text: "d" },
] as LogEntry[];

describe("features carried over from the old Studio", () => {
  it("filters the activity log by stage and by errors/warnings", () => {
    expect(filterLogs(entries, "ALL")).toHaveLength(4);
    expect(filterLogs(entries, "TTS").map((e) => e.id)).toEqual([1]);
    expect(filterLogs(entries, "MANIM").map((e) => e.id)).toEqual([4]);
    expect(filterLogs(entries, "ERRORS").map((e) => e.id)).toEqual([2, 3]);
  });

  it("summarises the lesson direction and the action about to run", () => {
    const form = (over: object) => (
      <GenerateForm values={{ ...DEFAULT_VALUES, ...over }} onChange={() => {}} onSubmit={() => {}} busy={false} />
    );
    const { unmount } = render(form({ curriculum: "aqa_a_level_physics" }));
    expect(document.getElementById("lesson-direction-summary")!.textContent).toMatch(/AQA A-Level Physics \(7408\)/);
    expect(document.getElementById("generation-action-detail")!.textContent).toMatch(/Add a topic/);
    unmount();
    render(form({ topic: "x" }));
    expect(screen.getByText("2 Minutes · General · English")).toBeTruthy();
  });
});
