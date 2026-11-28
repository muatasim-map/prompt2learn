import { useState } from "react";
import type { JobMetadata } from "../../api/types";
import { SUBTITLE_LABELS } from "../../config/options";

export function ResultPanel({ videoUrl, metadata }: { videoUrl: string; metadata: JobMetadata | null }) {
  const [tab, setTab] = useState<"video" | "code">("video");
  const m = metadata || {};
  const silent = ["failed", "partial"].includes(String(m.tts_status));
  const cost = typeof m.total_cost_usd === "number" && Number.isFinite(m.total_cost_usd)
    ? `$${m.total_cost_usd < 0.01 ? m.total_cost_usd.toFixed(6) : m.total_cost_usd.toFixed(4)}` : null;
  const lang = (m.language as string) || "en";

  return (
    <section id="result-section" className="glass-card result">
      <header>
        <h2 id="result-title">{silent ? "Video ready without narration" : "Lesson ready"}</h2>
        <p className="result-desc">
          {silent
            ? "Speech generation failed. Your rendered scenes are preserved, but narration is missing."
            : "Your approved narration and rendered scenes are assembled into a video."}
        </p>
      </header>
      <div className="meta">
        {m.output_duration ? <span className="stat-pill" id="meta-duration">{m.output_duration}s</span> : null}
        {m.output_size_mb ? <span className="stat-pill" id="meta-size">{m.output_size_mb} MB</span> : null}
        {m.selected_model ? <span className="stat-pill" id="meta-model">{m.selected_model}</span> : null}
        {cost ? <span className="stat-pill" id="meta-cost">{cost}</span> : null}
      </div>
      <div className="tabs" role="tablist" onKeyDown={(e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); setTab((t) => (t === "video" ? "code" : "video")); }
      }}>
        <button type="button" role="tab" id="tab-btn-video" aria-selected={tab === "video"} className={tab === "video" ? "active" : ""} onClick={() => setTab("video")}>Video</button>
        <button type="button" role="tab" id="tab-btn-code" aria-selected={tab === "code"} className={tab === "code" ? "active" : ""} onClick={() => setTab("code")}>Scene code</button>
      </div>
      {tab === "video" ? (
        <video id="result-video" className="video" src={videoUrl} controls>
          {m.subtitle_url ? <track kind="subtitles" src={m.subtitle_url} srcLang={lang} label={SUBTITLE_LABELS[lang] || "English"} default /> : null}
        </video>
      ) : (
        <div className="code-frame">
          <button type="button" className="btn-secondary copy" onClick={() => navigator.clipboard?.writeText(m.generated_manim_code || "")}>Copy</button>
          <pre id="result-manim-code">{m.generated_manim_code || "# Scene code was not returned with this job."}</pre>
        </div>
      )}
      <div className="result-actions">
        <a id="download-btn" className="btn-primary" href={videoUrl} download>Download MP4</a>
        {m.contact_sheet_url ? <a className="btn-secondary" href={m.contact_sheet_url} target="_blank" rel="noreferrer">Contact sheet</a> : null}
        {m.storyboard_url ? <a className="btn-secondary" href={m.storyboard_url} target="_blank" rel="noreferrer">Storyboard</a> : null}
        {m.visual_qa_url ? <a className="btn-secondary" href={m.visual_qa_url} target="_blank" rel="noreferrer">Visual QA report</a> : null}
      </div>
    </section>
  );
}

/** Scenes that QA flagged or that failed, each with retry / replace actions. */
export function sceneRecoveryIndices(metadata: JobMetadata | null): number[] {
  if (!metadata) return [];
  const flagged = Object.keys(metadata.visual_flags || {}).map(Number).filter(Number.isFinite);
  const failed = (Array.isArray(metadata.scene_failures) ? metadata.scene_failures : []).map((f) => Number(f.scene));
  return [...new Set([...flagged, ...failed])].filter((n) => n > 0).sort((a, b) => a - b);
}

export function SceneRecovery({ metadata, onRetry }: { metadata: JobMetadata | null;
  onRetry: (scene: number, direction: string | null) => Promise<void> | void }) {
  const indices = sceneRecoveryIndices(metadata);
  const [busy, setBusy] = useState<number | null>(null);
  if (!indices.length) return null;
  const run = async (scene: number, replace: boolean) => {
    const direction = replace ? window.prompt("Describe the replacement visual for this scene:", "") : null;
    if (replace && !direction) return;
    setBusy(scene);
    try {
      await onRetry(scene, direction);
    } finally {
      setBusy(null);
    }
  };
  return (
    <section id="scene-recovery-panel" className="glass-card recovery">
      <p id="scene-recovery-summary">{indices.length} scene(s) can be repaired without regenerating successful siblings.</p>
      <div id="scene-recovery-buttons" className="recovery-buttons">
        {indices.map((n) => (
          <span key={n} className="recovery-pair">
            <button type="button" className="btn-secondary" disabled={busy === n} onClick={() => run(n, false)}>Retry scene {n}</button>
            <button type="button" className="btn-secondary" disabled={busy === n} onClick={() => run(n, true)}>Replace visual {n}</button>
          </span>
        ))}
      </div>
    </section>
  );
}
