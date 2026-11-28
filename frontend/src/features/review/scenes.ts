// Pure storyboard operations (ported from legacy/app.js). Every function
// returns a new array; the editor component only holds state.
import type { Scene } from "../../api/types";
import { NARRATION_WORDS_PER_SECOND } from "../../config/options";

export function countWords(text: string): number {
  return (text || "").trim().split(/\s+/).filter(Boolean).length;
}

/** Words per second for the current language and Edge/Auto speaking rate. */
export function wordsPerSecond(language: string, provider: string, ratePercent: number): number {
  const base = NARRATION_WORDS_PER_SECOND[language] ?? NARRATION_WORDS_PER_SECOND.en;
  const rate = provider === "edge" || provider === "auto" ? ratePercent : 0;
  return base * Math.max(0.5, Math.min(1.5, 1 + rate / 100));
}

export function durationFor(text: string, wps: number): number {
  return Math.max(1.5, Math.round((countWords(text) / wps) * 10) / 10);
}

export function normalizeScenes(raw: Partial<Scene>[], wps: number): Scene[] {
  return (raw || []).map((scene, index) => {
    const defaultChapter =
      index >= 6 ? "Chapter 3: Summary & Conclusion" : index >= 3 ? "Chapter 2: Core Concepts" : "Chapter 1: Introduction";
    const text = scene.text || "";
    return {
      chapter: scene.chapter || defaultChapter,
      text,
      animation: scene.animation || "",
      objective: scene.objective || `Understand section ${index + 1} of the lesson`,
      explanation: scene.explanation || "Detailed explanation of the visual demonstration.",
      duration: scene.duration || durationFor(text, wps),
    };
  });
}

export function moveScene(scenes: Scene[], index: number, direction: -1 | 1): Scene[] {
  const target = index + direction;
  if (target < 0 || target >= scenes.length) return scenes;
  const next = scenes.slice();
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

export function reorder(scenes: Scene[], from: number, to: number): Scene[] {
  if (from === to) return scenes;
  const next = scenes.slice();
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

export function deleteScene(scenes: Scene[], index: number): Scene[] {
  return scenes.filter((_, i) => i !== index);
}

export function duplicateScene(scenes: Scene[], index: number): Scene[] {
  const s = scenes[index];
  if (!s) return scenes;
  const next = scenes.slice();
  next.splice(index + 1, 0, { ...s, objective: `${s.objective} (Copy)` });
  return next;
}

function part(source: Scene, text: string, label: string, wps: number): Scene {
  return {
    chapter: source.chapter,
    text,
    animation: `${source.animation} (${label})`,
    objective: `${source.objective} (${label})`,
    explanation: `${source.explanation || ""} (${label})`,
    duration: durationFor(text, wps),
  };
}

export function splitScene(scenes: Scene[], index: number, wps: number): Scene[] {
  const s = scenes[index];
  if (!s) return scenes;
  const text = s.text || "";
  const sentences = text.match(/[^.!?]+[.!?]+(\s|$)/g);
  let first: string;
  let second: string;
  if (sentences && sentences.length > 1) {
    const mid = Math.ceil(sentences.length / 2);
    first = sentences.slice(0, mid).join("").trim();
    second = sentences.slice(mid).join("").trim();
  } else {
    const mid = Math.floor(text.length / 2);
    first = text.substring(0, mid).trim();
    second = text.substring(mid).trim();
  }
  const next = scenes.slice();
  next.splice(index, 1, part(s, first, "Part 1", wps), part(s, second, "Part 2", wps));
  return next;
}

export function mergeScene(scenes: Scene[], index: number): Scene[] {
  if (index >= scenes.length - 1) return scenes;
  const a = scenes[index];
  const b = scenes[index + 1];
  const next = scenes.slice();
  next.splice(index, 2, {
    chapter: a.chapter,
    text: `${a.text} ${b.text}`.trim(),
    animation: `${a.animation} | ${b.animation}`.trim(),
    objective: a.objective,
    explanation: `${a.explanation || ""} ${b.explanation || ""}`.trim(),
    duration: a.duration + b.duration,
  });
  return next;
}

export function renameChapter(scenes: Scene[], from: string, to: string): Scene[] {
  return scenes.map((s) => (s.chapter === from ? { ...s, chapter: to } : s));
}

export function addScene(scenes: Scene[], wps: number): Scene[] {
  const chapter = scenes.length ? scenes[scenes.length - 1].chapter : "Chapter 1: Introduction";
  const text = "New scene text narration.";
  return [
    ...scenes,
    {
      chapter,
      text,
      animation: "Describe the visual for this scene.",
      objective: `Understand section ${scenes.length + 1} of the lesson`,
      explanation: "Detailed explanation of the visual demonstration.",
      duration: durationFor(text, wps),
    },
  ];
}

export function reviewStats(scenes: Scene[], wps: number) {
  const words = scenes.reduce((sum, s) => sum + countWords(s.text), 0);
  return {
    scenes: scenes.length,
    chapters: new Set(scenes.map((s) => s.chapter)).size,
    words,
    projectedSeconds: Math.round(words / wps),
  };
}
