export type AppMode = "social" | "dating" | "both";
export type ActiveMode = "dating" | "social";
export type PostKind = "moment" | "voice_vibe" | "hangout";
export type MessageKind = "text" | "voice_note" | "voice_checkin";

export interface VibePromptItem {
  question: string;
  answer: string;
}

export interface ExtractedVibeDNA {
  persona_headline: string;
  synthesized_bio: string;
  core_values: string[];
  humor_style: string;
  communication_cadence: string;
  attachment_boundary_signals: string[];
  dealbreakers: string[];
  vibe_tags: string[];
  who_i_am_summary: string;
  who_i_vibe_with_summary: string;
  opted_in_excerpts: string[];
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
  vibe_dna?: ExtractedVibeDNA | null;
  is_verified: boolean;
  online: boolean;
}

export interface OnboardingSessionOut {
  session_id: string;
  mode: ActiveMode;
  turn_index: number;
  target_turns: number;
  interviewer_text: string;
  audio_wav_base64: string;
  sample_rate_hz: number;
  duration_ms: number;
  waveform: number[];
}

export interface OnboardingTurnResponse {
  session_id: string;
  turn_index: number;
  target_turns: number;
  ready_to_complete: boolean;
  user_transcript: string;
  stripped_control_tokens: string[];
  raw_audio_retained: boolean;
  interviewer_text: string;
  audio_wav_base64: string;
  sample_rate_hz: number;
  duration_ms: number;
  waveform: number[];
  provider: string;
  ttft_ms: number;
  moderation_decision: string;
}

export interface OnboardingCompleteResponse {
  session_id: string;
  profile: Profile;
  vibe_dna: ExtractedVibeDNA;
  dual_vectors_indexed: boolean;
  raw_audio_retained: boolean;
  provider: string;
  model: string;
  latency_ms: number;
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

export interface VoiceOpenerPreview {
  transcript: string;
  audio_wav_base64: string;
  sample_rate_hz: number;
  duration_ms: number;
  waveform: number[];
  moderation: ModerationVerdict;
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
  my_desired_to_their_actual?: number;
  their_desired_to_my_actual?: number;
  bidirectional_cosine?: number;
  rerank_score?: number;
  shared_values?: string[];
  complementary_cadence?: string;
  voice_grounded_hooks?: string[];
  match_explanation?: string;
}

export interface DailySlateResponse {
  mode: ActiveMode;
  slate_size: number;
  anti_scroll_policy: string;
  candidates: DiscoverCandidate[];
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
  message_kind?: MessageKind | string;
  waveform?: number[] | null;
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

export interface PacingSignal {
  match_id: string;
  exchange_count: number;
  viewer_messages: number;
  partner_messages: number;
  reciprocity_status:
    | "fresh_match"
    | "balanced"
    | "your_turn"
    | "awaiting_reply";
  ready_for_voice_checkin: boolean;
  viewer_cadence: string;
  partner_cadence: string;
  anti_ghosting_nudge: string;
  suggested_checkin_topic: string;
}

export interface TagSuggestionResponse {
  suggestion: {
    tags: string[];
    vibe_energy: string;
  };
  routing: NodeRoutingStep;
}
