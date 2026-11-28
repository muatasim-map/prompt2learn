// Turns raw backend status lines into structured log entries (legacy addLog).

export type LogStatus = "OK" | "INFO" | "WARN" | "ERR";

export interface LogEntry {
  id: number;
  time: string;
  status: LogStatus;
  stage: string;
  text: string;
}

const EMOJI = /[\u{1F300}-\u{1F9FF}]|[\u{2600}-\u{26FF}]|[\u{2700}-\u{27BF}]|✓|→|⚡|✗/gu;
let nextId = 1;

export function parseLogLine(raw: string, type: "info" | "success" | "error" | "warning" = "info"): LogEntry {
  let msg = (raw || "").replace(EMOJI, "").trim();
  // Keep implementation-library names out of the customer-facing log.
  msg = msg.replace(/Manim(?: Community Edition| CE)?/gi, "animation engine").replace(/FFmpeg/gi, "video assembly engine");

  let status: LogStatus = "INFO";
  if (type === "error" || msg.includes("[ERR]") || msg.includes("[FAIL]")) status = "ERR";
  else if (type === "success" || msg.includes("[OK]") || msg.includes("[SUCCESS]")) status = "OK";
  else if (type === "warning" || msg.includes("[WARN]")) status = "WARN";

  let stage = "SYSTEM";
  const stageMatch = msg.match(/\[(TTS|LLM|MANIM|RENDER|SYSTEM|CACHE|REPL)\]/i);
  if (stageMatch) {
    stage = stageMatch[1].toUpperCase();
    msg = msg.replace(stageMatch[0], "").trim();
  }
  msg = msg.replace(/^\[(OK|INFO|WARN|ERR|SUCCESS|FAIL)\]\s*/i, "").trim();
  return { id: nextId++, time: new Date().toLocaleTimeString(), status, stage, text: msg };
}

export type LogFilter = "ALL" | "TTS" | "LLM" | "MANIM" | "RENDER" | "ERRORS";
export const LOG_FILTERS: { value: LogFilter; label: string }[] = [
  { value: "ALL", label: "ALL" }, { value: "TTS", label: "TTS" }, { value: "LLM", label: "LLM" },
  { value: "MANIM", label: "SCENES" }, { value: "RENDER", label: "RENDER" }, { value: "ERRORS", label: "ERRORS" },
];

/** ERRORS shows errors and warnings; the others match the stage tag. */
export function filterLogs(entries: LogEntry[], filter: LogFilter): LogEntry[] {
  if (filter === "ALL") return entries;
  if (filter === "ERRORS") return entries.filter((e) => e.status === "ERR" || e.status === "WARN");
  return entries.filter((e) => e.stage.includes(filter));
}

export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  if (total < 60) return `${total}s`;
  return `${Math.floor(total / 60)}m ${String(total % 60).padStart(2, "0")}s`;
}

export const STEP_ORDER = ["script", "tts", "code", "video"] as const;
export const STEP_LABELS: Record<(typeof STEP_ORDER)[number], [string, string]> = {
  script: ["Lesson Plan", "Script & Storyboard"],
  tts: ["Narration", "Voice Synthesis"],
  code: ["Scene Build", "Animation Generator"],
  video: ["Compilation", "Video Assembly"],
};

/** Storyboard direction counts as lesson planning in the four-stage view. */
export function stepIndex(currentStep?: string): number {
  const visible = currentStep === "storyboard" ? "script" : currentStep;
  return STEP_ORDER.indexOf((visible || "") as (typeof STEP_ORDER)[number]);
}
