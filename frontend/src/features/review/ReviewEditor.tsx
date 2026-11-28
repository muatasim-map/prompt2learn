import { useMemo, useState } from "react";
import type { Scene } from "../../api/types";
import * as ops from "./scenes";

interface Props {
  initial: Partial<Scene>[];
  wps: number; // words per second for the chosen language/voice/rate
  targetSeconds: number;
  onApprove: (scenes: Scene[]) => Promise<void> | void;
  onCancel?: () => void;
}

const TEXT_FIELDS: { key: keyof Scene; label: string; area?: boolean; short?: boolean }[] = [
  { key: "chapter", label: "Chapter Title" },
  { key: "objective", label: "Learning Objective" },
  { key: "text", label: "Narration Text", area: true },
  { key: "animation", label: "Animation Description", area: true },
  { key: "explanation", label: "Detailed Explanation", area: true, short: true },
];

export function ReviewEditor({ initial, wps, targetSeconds, onApprove, onCancel }: Props) {
  const [scenes, setScenes] = useState<Scene[]>(() => ops.normalizeScenes(initial, wps));
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const stats = useMemo(() => ops.reviewStats(scenes, wps), [scenes, wps]);

  const update = (i: number, key: keyof Scene, value: string) =>
    setScenes((all) =>
      all.map((s, j) => {
        if (j !== i) return s;
        if (key === "text") return { ...s, text: value, duration: ops.durationFor(value, wps) };
        if (key === "duration") return { ...s, duration: parseFloat(value) || 0 };
        return { ...s, [key]: value };
      }),
    );

  const approve = async () => {
    setSubmitting(true);
    try {
      await onApprove(scenes);
    } finally {
      setSubmitting(false);
    }
  };

  let lastChapter: string | null = null;
  return (
    <section id="review-section" className="glass-card review">
      <header className="review-head">
        <div>
          <h2>Scene Storyboard Studio</h2>
          <p>Edit narration and visuals, then approve to render.</p>
        </div>
        <div id="review-stats" className="stats">
          <span className="stat-pill">{stats.scenes} scene{stats.scenes === 1 ? "" : "s"}</span>
          <span className="stat-pill">{stats.chapters} chapter{stats.chapters === 1 ? "" : "s"}</span>
          <span className="stat-pill">{stats.words} words</span>
          <span className="stat-pill stat-pill-runtime"
            title={`Estimate from ${stats.words} words at ${wps.toFixed(2)} words/sec`}>
            ~{stats.projectedSeconds}s estimated · {targetSeconds}s planning target
          </span>
        </div>
      </header>

      <div id="scenes-container">
        {scenes.map((scene, i) => {
          const divider = scene.chapter !== lastChapter;
          lastChapter = scene.chapter;
          return (
            <div key={i}>
              {divider ? (
                <div className="chapter-divider">
                  <span className="chapter-badge">Chapter</span>
                  <input className="chapter-title-input" aria-label="Chapter title" defaultValue={scene.chapter}
                    onBlur={(e) => { if (e.target.value !== scene.chapter) setScenes((all) => ops.renameChapter(all, scene.chapter, e.target.value)); }} />
                </div>
              ) : null}
              <article
                className={`scene-card${dragFrom === i ? " dragging" : ""}${dragOver === i && dragFrom !== i ? " drag-over" : ""}`}
                draggable
                onDragStart={(e) => { setDragFrom(i); e.dataTransfer.effectAllowed = "move"; }}
                onDragOver={(e) => { e.preventDefault(); setDragOver(i); }}
                onDrop={(e) => { e.preventDefault(); if (dragFrom !== null) setScenes((all) => ops.reorder(all, dragFrom, i)); setDragFrom(null); setDragOver(null); }}
                onDragEnd={() => { setDragFrom(null); setDragOver(null); }}
              >
                <div className="scene-card-header">
                  <span className="scene-number-title">⋮⋮ Scene {i + 1}</span>
                  <div className="scene-card-controls">
                    <button type="button" className="scene-btn" aria-label={`Move scene ${i + 1} up`} disabled={i === 0}
                      onClick={() => setScenes((all) => ops.moveScene(all, i, -1))}>↑</button>
                    <button type="button" className="scene-btn" aria-label={`Move scene ${i + 1} down`} disabled={i === scenes.length - 1}
                      onClick={() => setScenes((all) => ops.moveScene(all, i, 1))}>↓</button>
                    <button type="button" className="scene-btn" onClick={() => setScenes((all) => ops.splitScene(all, i, wps))}>Split</button>
                    <button type="button" className="scene-btn" disabled={i === scenes.length - 1}
                      onClick={() => setScenes((all) => ops.mergeScene(all, i))}>Merge</button>
                    <button type="button" className="scene-btn" onClick={() => setScenes((all) => ops.duplicateScene(all, i))}>Duplicate</button>
                    <button type="button" className="scene-btn btn-danger" onClick={() => setScenes((all) => ops.deleteScene(all, i))}>Delete</button>
                  </div>
                </div>
                <div className="scene-card-body">
                  {TEXT_FIELDS.map((f) => {
                    const id = `scene-${i}-${f.key}`;
                    return (
                      <div key={f.key} className="scene-card-col">
                        <label className="form-label" htmlFor={id}>{f.label}</label>
                        {f.area ? (
                          <textarea id={id} className={`scene-textarea${f.short ? " short" : ""}`} value={String(scene[f.key] ?? "")}
                            onChange={(e) => update(i, f.key, e.target.value)} />
                        ) : (
                          <input id={id} className="scene-input" value={String(scene[f.key] ?? "")}
                            onChange={(e) => update(i, f.key, e.target.value)} />
                        )}
                      </div>
                    );
                  })}
                  <div className="scene-card-col">
                    <label className="form-label" htmlFor={`scene-${i}-duration`}>Duration (seconds)</label>
                    <input id={`scene-${i}-duration`} type="number" step="0.1" className="scene-input" value={scene.duration}
                      onChange={(e) => update(i, "duration", e.target.value)} />
                  </div>
                </div>
              </article>
            </div>
          );
        })}
      </div>

      <div className="review-actions">
        <button id="add-scene-btn" type="button" className="btn-secondary" onClick={() => setScenes((all) => ops.addScene(all, wps))}>
          + Add scene
        </button>
        {onCancel ? (
          <button id="cancel-review-btn" type="button" className="btn-secondary btn-danger" disabled={submitting}
            onClick={() => { if (window.confirm("Cancel this job? You can retry it later from the Studio.")) onCancel(); }}>
            Cancel job
          </button>
        ) : null}
        <button id="approve-btn" type="button" className="btn-primary" disabled={submitting || scenes.length === 0} onClick={approve}>
          {submitting ? "Submitting…" : "Approve & Compile Video"}
        </button>
      </div>
    </section>
  );
}
