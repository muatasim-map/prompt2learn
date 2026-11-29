// Shapes exchanged with backend/p2l/api/main.py.

export interface Scene {
  chapter: string;
  objective: string;
  text: string;
  animation: string;
  explanation: string;
  duration: number;
}

export interface GenerateRequest {
  topic: string;
  llm_provider: string;
  story_model?: string; // hybrid only
  coder_model?: string; // hybrid only
  enable_tts: boolean;
  tts_provider: string;
  tts_voice: string;
  language: string;
  tts_rate: string; // e.g. "+0%"
  bypass_cache: boolean;
  bypass_scene_cache: boolean;
  target_duration: number;
  explanation_mode: string;
  curriculum_profile: string;
}

export interface JobSummary {
  job_id: string;
  topic?: string | null;
  status?: string | null;
  created_at?: string | null;
  model?: string | null;
  cost_usd?: number | null;
  duration_seconds?: number | null;
  scene_count?: number | null;
  video_url?: string | null;
}

export interface GenerateResponse {
  job_id: string;
  status: string;
  message?: string;
}

export type JobStatus = "queued" | "running" | "awaiting_review" | "completed" | "failed" | string;

export interface JobMetadata {
  failure?: { stage?: string };
  visual_flags?: Record<string, unknown>;
  scene_failures?: { scene: number }[];
  distinct_visual_approaches?: number;
  contact_sheet_url?: string;
  storyboard_url?: string;
  visual_qa_url?: string;
  flagged_scene_count?: number;
  tts_status?: string;
  output_duration?: number;
  output_size_mb?: number;
  selected_model?: string;
  total_cost_usd?: number;
  subtitle_url?: string;
  language?: string;
  generated_manim_code?: string;
  [key: string]: unknown;
}

export interface ProgressMessage {
  seq: number;
  text: string;
}

export interface ProgressResponse {
  status: JobStatus;
  progress: number;
  current_step?: string;
  stage?: string;
  stage_detail?: string;
  message?: string;
  messages?: ProgressMessage[];
  message_seq?: number;
  update_ready?: boolean;
  estimated_remaining_seconds?: number | null;
  video_url?: string;
  metadata?: JobMetadata;
  error?: string;
  error_category?: string;
  video_data?: Partial<Scene>[];
}
