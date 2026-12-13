/** Contratos TypeScript espejo de los esquemas Pydantic del backend. */

export type ProjectStatus =
  | "draft"
  | "queued"
  | "generating_audio"
  | "generating_images"
  | "awaiting_review"
  | "rendering"
  | "completed"
  | "paused"
  | "cancelled"
  | "error";

export type SceneKind = "normal" | "quote";

export type SceneStatus =
  | "pending"
  | "audio_ready"
  | "image_ready"
  | "animated"
  | "rendered"
  | "error";

export type AssetKind = "music" | "parchment" | "seal";

export interface Chapter {
  title: string;
  scene_index: number;
  seconds: number;
  timestamp: string;
}

export interface Validation {
  words: number;
  characters: number;
  scenes: number;
  normal_scenes: number;
  quote_scenes: number;
  short_scenes: number;
  estimated_duration_seconds: number;
  estimated_duration_label: string;
  estimated_neurons: number;
  warnings: string[];
  errors: string[];
  chapters: Chapter[];
  short_estimated_seconds: number;
}

export interface Scene {
  id: number;
  project_id: string;
  index: number;
  kind: SceneKind;
  status: SceneStatus;
  text: string;
  prompt: string;
  chapter_title: string | null;
  quote_text: string | null;
  quote_reference: string | null;
  is_short: boolean;
  duration_seconds: number | null;
  duration_label: string;
  has_audio: boolean;
  has_image: boolean;
  image_url: string | null;
  audio_url: string | null;
  error_message: string | null;
  updated_at: string | null;
}

export interface Deliverable {
  key: string;
  label: string;
  url: string;
  filename: string;
  available: boolean;
  size_bytes: number;
}

export interface ProjectSummary {
  id: string;
  title: string;
  status: ProjectStatus;
  progress: number;
  current_stage: string;
  duration_seconds: number | null;
  estimated_duration_seconds: number;
  duration_label: string;
  scene_count: number;
  short_scene_count: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  queue_position: number | null;
  has_video: boolean;
  has_short: boolean;
  is_paused: boolean;
}

export interface ProjectDetail extends ProjectSummary {
  script_text: string;
  voice: string;
  voice_rate: string;
  visual_style: string;
  persona: string;
  pause_for_review: boolean;
  review_approved: boolean;
  generate_short: boolean;
  music_asset_id: string | null;
  parchment_asset_id: string | null;
  seal_asset_id: string | null;
  chapters: Chapter[];
  has_subtitles: boolean;
  has_timestamps: boolean;
  has_contact_sheet: boolean;
  scenes: Scene[];
  deliverables: Deliverable[];
}

export interface Asset {
  id: string;
  kind: AssetKind;
  name: string;
  original_filename: string;
  mime_type: string;
  size_bytes: number;
  created_at: string;
  url: string;
}

export interface AppSettings {
  cf_account_id: string;
  cf_api_token_masked: string | null;
  cf_api_token_configured: boolean;
  image_provider: "cloudflare" | "pollinations";
  pollinations_token_masked: string | null;
  pollinations_token_configured: boolean;
  default_voice: string;
  default_rate: string;
  visual_style: string;
  music_volume: number;
  short_closing_text: string;
  piper_bin: string;
  piper_model: string;
  piper_available: boolean;
}

export interface SettingsUpdate {
  cf_account_id?: string;
  cf_api_token?: string;
  clear_cf_api_token?: boolean;
  image_provider?: "cloudflare" | "pollinations";
  pollinations_token?: string;
  clear_pollinations_token?: boolean;
  default_voice?: string;
  default_rate?: string;
  visual_style?: string;
  music_volume?: number;
  short_closing_text?: string;
  piper_bin?: string;
  piper_model?: string;
}

export interface Usage {
  usage_date: string;
  images_generated: number;
  neurons_used: number;
  neuron_limit: number;
  neurons_remaining: number;
  images_remaining: number;
  percent_used: number;
  resets_at_utc: string;
  neurons_per_image: number;
}

export interface VoiceOption {
  short_name: string;
  display_name: string;
  gender: string;
  locale: string;
}

export interface QueueItem {
  project_id: string;
  title: string;
  status: ProjectStatus;
  queue_position: number | null;
}

export interface QueueStatus {
  worker_enabled: boolean;
  worker_state: string;
  active: boolean;
  current_project_id: string | null;
  current_project_title: string | null;
  current_scene: number | null;
  total_scenes: number | null;
  queued: QueueItem[];
}

export interface TestConnection {
  ok: boolean;
  message: string;
  details: Record<string, unknown>;
}

export interface LogsResponse {
  project_id: string;
  lines: string[];
}

export type WsEvent =
  | {
      type: "snapshot";
      usage: Usage;
      projects: ProjectSummary[];
      queue: QueueStatus | null;
    }
  | {
      type: "project";
      project_id: string;
      status: ProjectStatus;
      progress: number;
      current_stage: string;
      error_message: string | null;
      duration_seconds: number | null;
    }
  | {
      type: "log";
      project_id: string;
      level: "info" | "warning" | "error";
      message: string;
      scene: number | null;
      timestamp: string;
    }
  | { type: "usage"; usage: Usage }
  | { type: "queue"; status: QueueStatus }
  | { type: "heartbeat" }
  | { type: "pong" };

export interface ActivityEntry {
  id: string;
  type: "log";
  projectId: string;
  level: "info" | "warning" | "error";
  message: string;
  scene: number | null;
  timestamp: string;
}
