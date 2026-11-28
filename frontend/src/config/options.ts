// Single source for every Studio option (was hardcoded <option>s in
// legacy/index.html, ui-config.js and LANGUAGE_VOICES in app.js).

export interface Option {
  value: string;
  label: string;
  description?: string;
}

export const MODEL_OPTIONS: Option[] = [
  { value: "deepgem", label: "DeepGem",
    description: "DeepGem: Gemini 3.5 Flash-Lite directs the storyboard; DeepSeek V4.1 Flash 1017 uses high reasoning for animation." },
  { value: "deepseek-flash-high", label: "DeepSeek V4.1 Flash 1017 High",
    description: "DeepSeek V4.1 Flash 1017 with high reasoning." },
  { value: "terra-low", label: "GPT-6.1 Terra Low", description: "GPT-6.1 Terra with low reasoning." },
  { value: "terra-medium", label: "GPT-6.1 Terra Medium", description: "GPT-6.1 Terra with medium reasoning." },
  { value: "sol-low", label: "GPT-6.2 Sol Low", description: "GPT-6.2 Sol with low reasoning." },
  { value: "luna-high", label: "GPT-6 Luna High", description: "GPT-6 Luna with high reasoning." },
  { value: "terragem", label: "TerraGem",
    description: "Gemini plans the lesson; Terra Low creates and repairs the animations." },
  { value: "solgem", label: "SolGem",
    description: "Gemini plans the lesson; Sol Low creates and repairs the animations." },
  { value: "gemterra", label: "GemTerra",
    description: "Gemini 3.5 Flash-Lite writes the script and storyboard and the simple scenes; Terra Low builds the object-heavy scenes and takes over any scene Gemini cannot finish." },
  { value: "solterra", label: "SolTerra",
    description: "Sol Low writes the script and storyboard; Terra Low creates and repairs the animations." },
  { value: "terrasol", label: "TerraSol",
    description: "Terra Low writes the script and storyboard; Sol Low creates and repairs the animations." },
  { value: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash Lite (Default)",
    description: "Fastest Gemini option. Uses Flash-Lite for every generation stage." },
];
export const DEFAULT_MODEL = "gemini-3.5-flash-lite";

export const DURATION_OPTIONS: Option[] = [
  { value: "30", label: "30 Seconds (Quick Overview)" },
  { value: "60", label: "1 Minute (Standard Lesson)" },
  { value: "120", label: "2 Minutes (In-Depth Explanation)" },
  { value: "180", label: "3 Minutes (Comprehensive Masterclass)" },
];
export const DEFAULT_DURATION = "120";

export const EXPLANATION_MODES: Option[] = [
  { value: "general", label: "General — Balanced explanation",
    description: "Balanced explanation using the strongest structure for the topic." },
  { value: "conceptual_intuition", label: "Conceptual Intuition — Meaning before notation",
    description: "Builds meaning from a concrete visual model before formal notation." },
  { value: "worked_example", label: "Worked Example — Solve one problem step by step",
    description: "Solves one coherent problem with every reasoning and calculation step visible." },
  { value: "derivation_visual_proof", label: "Derivation & Visual Proof — Build the result logically",
    description: "Builds the result from assumptions so each implication is visually justified." },
  { value: "graphical_exploration", label: "Graphical Exploration — Learn through changing graphs",
    description: "Uses accurate axes, parameters and graph transformations as the main explanation." },
  { value: "exam_technique", label: "Exam Technique — Method, working and common traps",
    description: "Emphasizes command words, method choice, mark-earning working, checks and common traps." },
  { value: "misconception_repair", label: "Misconception Repair — Diagnose and correct an error",
    description: "Shows a plausible wrong step, diagnoses it and transforms it into the correct model." },
  { value: "revision_recap", label: "Revision Recap — Retrieval cues and essentials",
    description: "Prioritizes recognition cues, essential results, one compact example and common traps." },
];

export const CURRICULUM_PROFILES: Option[] = [
  { value: "general", label: "General — No exam-board assumptions" },
  { value: "aqa_a_level_mathematics", label: "AQA A-Level Mathematics (7357)" },
  { value: "aqa_a_level_physics", label: "AQA A-Level Physics (7408)" },
];

export const LANGUAGES: Option[] = [
  { value: "en", label: "English" },
  { value: "ar", label: "العربية — Arabic" },
  { value: "ta", label: "தமிழ் — Tamil" },
  { value: "es", label: "Español — Spanish" },
  { value: "fr", label: "Français — French" },
];

export const TTS_PROVIDERS: Option[] = [
  { value: "edge", label: "Edge Multilingual Neural (Language mapped)" },
  { value: "auto", label: "Auto (Language mapped)" },
  { value: "openai", label: "OpenAI HD Neural TTS" },
];

export const VOICES: Option[] = [
  { value: "en-US-AndrewMultilingualNeural", label: "English — Andrew Multilingual" },
  { value: "ar-SA-HamedNeural", label: "Arabic — Hamed" },
  { value: "ta-IN-ValluvarNeural", label: "Tamil — Valluvar" },
  { value: "es-MX-JorgeNeural", label: "Spanish — Jorge" },
  { value: "fr-FR-HenriNeural", label: "French — Henri" },
];

// The lesson language decides the narration voice (Edge/Auto providers).
export const LANGUAGE_VOICES: Record<string, string> = {
  en: "en-US-AndrewMultilingualNeural",
  ar: "ar-SA-HamedNeural",
  ta: "ta-IN-ValluvarNeural",
  es: "es-MX-JorgeNeural",
  fr: "fr-FR-HenriNeural",
};
export const VOICE_LANGUAGES: Record<string, string> = Object.fromEntries(
  Object.entries(LANGUAGE_VOICES).map(([lang, voice]) => [voice, lang]),
);

// Spoken pace used to estimate runtime in the review editor.
export const NARRATION_WORDS_PER_SECOND: Record<string, number> = {
  en: 2.6, ar: 1.8, ta: 2.2, es: 2.3, fr: 2.2,
};

export const SUBTITLE_LABELS: Record<string, string> = {
  en: "English", ar: "Arabic", ta: "Tamil", es: "Spanish", fr: "French",
};

export const MAX_TOPIC_CHARS = 2000;

export const PRESET_TOPICS = [
  "Projectile Motion",
  "Integration & Area",
  "Electromagnetic Induction",
  "Wave Interference",
  "Vectors in 3D",
];

export function describe(options: Option[], value: string): string {
  return options.find((o) => o.value === value)?.description ?? "";
}
