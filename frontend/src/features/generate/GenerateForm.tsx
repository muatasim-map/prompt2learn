import { useEffect, useState } from "react";
import type { GenerateRequest } from "../../api/types";
import {
  CURRICULUM_PROFILES, DEFAULT_CODER_MODEL, DEFAULT_DURATION, DEFAULT_MODEL, DEFAULT_STORY_MODEL,
  DURATION_OPTIONS, EXPLANATION_MODES, HYBRID_MODEL_OPTIONS,
  LANGUAGE_VOICES, LANGUAGES, MAX_TOPIC_CHARS, MODEL_OPTIONS, PRESET_TOPICS, TTS_PROVIDERS,
  VOICE_LANGUAGES, VOICES, describe, type Option,
} from "../../config/options";

export interface FormValues {
  topic: string;
  model: string;
  storyModel: string;
  coderModel: string;
  duration: string;
  explanationMode: string;
  curriculum: string;
  language: string;
  enableTts: boolean;
  ttsProvider: string;
  voice: string;
  rate: number;
  bypassCache: boolean;
  bypassSceneCache: boolean;
}

const labelOf = (options: Option[], value: string) => options.find((o) => o.value === value)?.label ?? value;

export function curriculumNote(profile: string): string {
  if (profile === "aqa_a_level_mathematics") return "Aligned to AQA A-Level Mathematics (7357).";
  if (profile === "aqa_a_level_physics") return "Aligned to AQA A-Level Physics (7408).";
  return "No exam-board assumptions.";
}

export const DEFAULT_VALUES: FormValues = {
  topic: "", model: DEFAULT_MODEL, storyModel: DEFAULT_STORY_MODEL,
  coderModel: DEFAULT_CODER_MODEL, duration: DEFAULT_DURATION, explanationMode: "general",
  curriculum: "general", language: "en", enableTts: true, ttsProvider: "edge",
  voice: LANGUAGE_VOICES.en, rate: 0,
  // Cache bypass is the default so a new lesson reflects the latest code.
  bypassCache: true, bypassSceneCache: true,
};

export function toRequest(v: FormValues): GenerateRequest {
  const hybrid = v.model === "hybrid" ? { story_model: v.storyModel, coder_model: v.coderModel } : {};
  return {
    topic: v.topic.trim(), llm_provider: v.model, ...hybrid, enable_tts: v.enableTts, tts_provider: v.ttsProvider,
    tts_voice: v.voice, language: v.language, tts_rate: `${v.rate >= 0 ? "+" : ""}${v.rate}%`,
    bypass_cache: v.bypassCache, bypass_scene_cache: v.bypassSceneCache,
    target_duration: parseInt(v.duration, 10), explanation_mode: v.explanationMode,
    curriculum_profile: v.curriculum,
  };
}

function Select(props: { id: string; label: string; value: string; options: Option[];
  onChange: (v: string) => void; disabled?: boolean; help?: string; title?: string }) {
  return (
    <div className="field">
      <label className="form-label" htmlFor={props.id}>{props.label}</label>
      <select id={props.id} className="select" value={props.value} disabled={props.disabled}
        title={props.title} onChange={(e) => props.onChange(e.target.value)}>
        {props.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {props.help ? <p className="field-help">{props.help}</p> : null}
    </div>
  );
}

interface Props {
  values: FormValues;
  onChange: (v: FormValues) => void;
  onSubmit: () => void;
  busy: boolean;
}

export function GenerateForm({ values: v, onChange, onSubmit, busy }: Props) {
  const [advanced, setAdvanced] = useState(false);
  const set = (patch: Partial<FormValues>) => onChange({ ...v, ...patch });
  const voiceMapped = v.ttsProvider === "edge" || v.ttsProvider === "auto";

  // Language drives the narration voice, and the page direction.
  useEffect(() => {
    document.documentElement.lang = v.language;
    document.documentElement.dataset.lessonDirection = v.language === "ar" ? "rtl" : "ltr";
  }, [v.language]);

  return (
    <form id="video-form" className="glass-card generator" onSubmit={(e) => { e.preventDefault(); if (v.topic.trim()) onSubmit(); }}>
      <label className="eyebrow" htmlFor="topic-input">What would you like to teach?</label>
      <textarea id="topic-input" className="topic-input" rows={2} maxLength={MAX_TOPIC_CHARS}
        placeholder="What should the lesson explain?" value={v.topic}
        onChange={(e) => set({ topic: e.target.value })}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (v.topic.trim() && !busy) onSubmit(); } }} />
      <div className="topic-meta">
        <span id="char-counter">{v.topic.length} / {MAX_TOPIC_CHARS}</span>
        <span><kbd>Enter</kbd> to generate</span>
      </div>
      <div className="presets" aria-label="Example topics">
        <span className="presets-label">Explore a visual lesson:</span>
        {PRESET_TOPICS.map((t) => (
          <button key={t} type="button" className="chip" onClick={() => set({ topic: t })}>{t}</button>
        ))}
      </div>

      <p id="lesson-direction-summary" className="direction-summary">
        {describe(EXPLANATION_MODES, v.explanationMode)} {curriculumNote(v.curriculum)}
      </p>

      <div className="grid-2">
        <Select id="llm-select" label="AI Model Strategy" value={v.model} options={MODEL_OPTIONS}
          onChange={(model) => set({ model })} help={describe(MODEL_OPTIONS, v.model)} />
        {v.model === "hybrid" ? (
          <>
            <Select id="story-model-select" label="Story model (script + storyboard)" value={v.storyModel}
              options={HYBRID_MODEL_OPTIONS} onChange={(storyModel) => set({ storyModel })} />
            <Select id="coder-model-select" label="Manim coding model" value={v.coderModel}
              options={HYBRID_MODEL_OPTIONS} onChange={(coderModel) => set({ coderModel })} />
          </>
        ) : null}
        <Select id="duration-select" label="Target Duration" value={v.duration} options={DURATION_OPTIONS}
          onChange={(duration) => set({ duration })} />
        <Select id="explanation-mode-select" label="Explanation Mode" value={v.explanationMode}
          options={EXPLANATION_MODES} onChange={(explanationMode) => set({ explanationMode })}
          help={describe(EXPLANATION_MODES, v.explanationMode)} />
        <Select id="curriculum-profile-select" label="Curriculum" value={v.curriculum}
          options={CURRICULUM_PROFILES} onChange={(curriculum) => set({ curriculum })} />
        <Select id="language-select" label="Lesson Language" value={v.language} options={LANGUAGES}
          onChange={(language) => set({ language, voice: LANGUAGE_VOICES[language] || LANGUAGE_VOICES.en })} />
      </div>

      <button type="button" className="accordion-toggle" aria-expanded={advanced}
        onClick={() => setAdvanced((a) => !a)}>
        {advanced ? "Hide" : "Show"} narration & cache settings
      </button>
      {advanced ? (
        <div className="advanced grid-2">
          <label className="toggle">
            <input type="checkbox" checked={v.enableTts} onChange={(e) => set({ enableTts: e.target.checked })} />
            Narration (TTS) <span id="tts-status-label" className="field-help">{v.enableTts ? "Narration on" : "Narration off"}</span>
          </label>
          <Select id="tts-provider-select" label="Voice Engine" value={v.ttsProvider} options={TTS_PROVIDERS}
            onChange={(ttsProvider) => set({ ttsProvider })} disabled={!v.enableTts} />
          <Select id="tts-voice-select" label="Voice" value={v.voice} options={VOICES}
            disabled={!v.enableTts || !voiceMapped}
            title={voiceMapped ? "Voice is mapped to the selected lesson language." : "OpenAI TTS uses its configured provider voice."}
            // Picking a voice moves the lesson language with it, so script,
            // captions and narration cannot diverge.
            onChange={(voice) => set({ voice, language: VOICE_LANGUAGES[voice] || v.language })} />
          <div className="field">
            <label className="form-label" htmlFor="tts-rate-range">Speaking rate: {v.rate >= 0 ? "+" : ""}{v.rate}%</label>
            <input id="tts-rate-range" type="range" min={-50} max={50} value={v.rate}
              disabled={!v.enableTts} onChange={(e) => set({ rate: parseInt(e.target.value, 10) })} />
          </div>
          <label className="toggle">
            <input type="checkbox" checked={v.bypassCache} onChange={(e) => set({ bypassCache: e.target.checked })} />
            Fresh script (bypass script cache)
          </label>
          <label className="toggle">
            <input type="checkbox" checked={v.bypassSceneCache} onChange={(e) => set({ bypassSceneCache: e.target.checked })} />
            Fresh scenes (bypass scene cache)
          </label>
        </div>
      ) : null}

      <p id="generation-action-detail" className="field-help action-detail">
        {v.topic.trim()
          ? `${labelOf(DURATION_OPTIONS, v.duration).split(" (")[0]} · ${labelOf(EXPLANATION_MODES, v.explanationMode).split(" — ")[0]} · ${labelOf(LANGUAGES, v.language).split(" — ").pop()}`
          : "Add a topic to begin. Your active lesson settings will appear here."}
      </p>
      <button id="generate-btn" type="submit" className="btn-primary" disabled={busy || !v.topic.trim()}>
        {busy ? "Generating Animated Lesson..." : "Generate Animated Lesson"}
      </button>
    </form>
  );
}
