export type AppMode = "social" | "dating" | "both";
export type ActiveMode = "dating" | "social";
export type PostKind = "moment" | "voice_vibe" | "hangout";

export interface VibePromptItem {
  question: string;
  answer: string;
}

export interface Profile {
  user_id: string;
  handle: string;
  display_name: string;
  age: number;
  pronouns: string;
  city: string;
  neighborhood: string;
  avatar_url: string;
  cover_gradient: string;
  bio: string;
  vibe_tags: string[];
  vibe_prompts: VibePromptItem[];
  current_mode: AppMode;
  looking_for: string;
  status_text: string;
  is_verified: boolean;
  online: boolean;
}

export interface VibePost {
  id: string;
  mode: AppMode;
  kind: PostKind;
  content: string;
  media_url: string | null;
  vibe_tags: string[];
  voice_transcript: string | null;
  waveform: number[] | null;
  hangout_title: string | null;
  location_name: string | null;
  hangout_time: string | null;
  max_spots: number | null;
  joined_count: number;
  spots_left: number | null;
  viewer_joined: boolean;
  joined_profiles: Profile[];
  reactions: Record<string, number>;
  viewer_reactions: string[];
  author: Profile;
  vibe_match_score: number | null;
  created_at: string;
}

export interface VoicePreview {
  post_id: string;
  transcript: string;
  audio_wav_base64: string;
  sample_rate_hz: number;
  duration_ms: number;
  waveform: number[];
}

export interface SharedHook {
  theme: string;
  evidence: string;
}

export interface CompatibilityReport {
  vibe_score: number;
  headline: string;
  summary: string;
  shared_hooks: SharedHook[];
  energy_dynamic: string;
  suggested_first_hangout: string;
}

export interface NodeRoutingStep {
  node: string;
  task_tier: string;
  provider: string;
  model: string;
  latency_ms: number;
  attempts: number;
  fallback_used: boolean;
  failed_attempts: string[];
}

export interface CompatibilityResponse {
  target_user_id: string;
  vector_score: number;
  report: CompatibilityReport;
  cached: boolean;
  routing: NodeRoutingStep[];
}

export interface IcebreakerOption {
  style: "playful" | "curious" | "hangout_invite";
  message: string;
  context_hook: string;
}

export interface IcebreakerPack {
  options: IcebreakerOption[];
  wingman_tip: string;
}

export interface ModerationVerdict {
  safe: boolean;
  decision: "allow" | "flag" | "block";
  categories: string[];
  reason: string;
}

export interface WingmanResponse {
  target_user_id: string;
  icebreakers: IcebreakerPack;
  moderation: ModerationVerdict;
  routing: NodeRoutingStep[];
}

export interface DiscoverCandidate {
  profile: Profile;
  vector_score: number;
  vibe_score: number;
  shared_tags: string[];
  highlight_post: string | null;
}

export interface MatchItem {
  id: string;
  mode: string;
  status: string;
  vector_score: number;
  vibe_score: number;
  partner: Profile;
  compatibility: CompatibilityReport | null;
  last_message_preview: string | null;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  match_id: string;
  sender_id: string;
  content: string;
  is_ai_icebreaker: boolean;
  moderation_status: string;
  created_at: string;
}

export interface ChatRecap {
  match_id: string;
  summary: string;
  provider: string;
  message_count: number;
  latency_ms: number;
}

export interface TagSuggestionResponse {
  suggestion: {
    tags: string[];
    vibe_energy: string;
  };
  routing: NodeRoutingStep;
}
