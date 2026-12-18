import type {
  ActiveMode,
  ChatMessage,
  ChatRecap,
  CompatibilityResponse,
  DailySlateResponse,
  DiscoverCandidate,
  MatchItem,
  MessageKind,
  OnboardingCompleteResponse,
  OnboardingSessionOut,
  OnboardingTurnResponse,
  PacingSignal,
  PostKind,
  Profile,
  TagSuggestionResponse,
  VibePost,
  VoiceOpenerPreview,
  VoicePreview,
  WingmanResponse,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export const WS_BASE =
  process.env.NEXT_PUBLIC_WS_URL?.replace(/\/$/, "") || "ws://localhost:8000";

async function apiFetch<T>(
  path: string,
  viewerId: string,
  init?: RequestInit
): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("Content-Type", "application/json");
  if (viewerId) {
    headers.set("X-Demo-User-Id", viewerId);
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) detail = String(errBody.detail);
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const roxaApi = {
  getPersonas: (viewerId: string) =>
    apiFetch<Profile[]>("/api/v1/profiles/personas", viewerId),

  getMe: (viewerId: string) =>
    apiFetch<Profile>("/api/v1/profiles/me", viewerId),

  // --- Voice-First Onboarding ("Zero Typing" Spoken Vibe Interview) ---
  startOnboarding: (viewerId: string, mode: ActiveMode) =>
    apiFetch<OnboardingSessionOut>("/api/v1/onboarding/session", viewerId, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),

  submitOnboardingTurn: (
    viewerId: string,
    payload: {
      session_id: string;
      audio_wav_base64?: string | null;
      transcript?: string | null;
      store_audio_consent?: boolean;
      store_excerpts_consent?: boolean;
    }
  ) =>
    apiFetch<OnboardingTurnResponse>("/api/v1/onboarding/turn", viewerId, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  completeOnboarding: (
    viewerId: string,
    payload: {
      session_id: string;
      store_audio_consent?: boolean;
      store_excerpts_consent?: boolean;
    }
  ) =>
    apiFetch<OnboardingCompleteResponse>(
      "/api/v1/onboarding/complete",
      viewerId,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // --- Vibe Feed & Hangouts ---
  getFeed: (
    viewerId: string,
    mode: ActiveMode,
    kind: string = "all",
    q: string = ""
  ) => {
    const params = new URLSearchParams({ mode, kind });
    if (q.trim()) params.set("q", q.trim());
    return apiFetch<VibePost[]>(`/api/v1/feed?${params.toString()}`, viewerId);
  },

  createPost: (
    viewerId: string,
    payload: {
      mode: "social" | "dating" | "both";
      kind: PostKind;
      content: string;
      vibe_tags: string[];
      voice_transcript?: string | null;
      hangout_title?: string | null;
      location_name?: string | null;
      hangout_time?: string | null;
      max_spots?: number | null;
    }
  ) =>
    apiFetch<VibePost>("/api/v1/feed/posts", viewerId, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  toggleReaction: (viewerId: string, postId: string, emoji: string) =>
    apiFetch<VibePost>(`/api/v1/feed/posts/${postId}/react`, viewerId, {
      method: "POST",
      body: JSON.stringify({ emoji }),
    }),

  toggleJoinHangout: (viewerId: string, postId: string) =>
    apiFetch<VibePost>(`/api/v1/feed/posts/${postId}/join`, viewerId, {
      method: "POST",
    }),

  getVoicePreview: (viewerId: string, postId: string) =>
    apiFetch<VoicePreview>(
      `/api/v1/feed/posts/${postId}/voice-preview`,
      viewerId
    ),

  // --- Dual-Vector Daily Slate & Semantic Discovery ---
  getDailySlate: (viewerId: string, mode: ActiveMode, slateSize = 4) => {
    const params = new URLSearchParams({
      mode,
      slate_size: String(slateSize),
    });
    return apiFetch<DailySlateResponse>(
      `/api/v1/discover/slate?${params.toString()}`,
      viewerId
    );
  },

  discoverPeople: (viewerId: string, mode: ActiveMode, q: string = "") => {
    const params = new URLSearchParams({ mode });
    if (q.trim()) params.set("q", q.trim());
    return apiFetch<DiscoverCandidate[]>(
      `/api/v1/discover?${params.toString()}`,
      viewerId
    );
  },

  listMatches: (viewerId: string) =>
    apiFetch<MatchItem[]>("/api/v1/matches", viewerId),

  sparkUser: (
    viewerId: string,
    targetUserId: string,
    mode: ActiveMode,
    action: "spark" | "pass" = "spark"
  ) =>
    apiFetch<MatchItem>("/api/v1/matches/spark", viewerId, {
      method: "POST",
      body: JSON.stringify({
        target_user_id: targetUserId,
        mode,
        action,
      }),
    }),

  // --- Real-Time Chat, Voice Notes & Anti-Ghosting Pacing ---
  listMessages: (viewerId: string, matchId: string) =>
    apiFetch<ChatMessage[]>(`/api/v1/chat/${matchId}/messages`, viewerId),

  sendMessageRest: (
    viewerId: string,
    matchId: string,
    content: string,
    isAiIcebreaker = false,
    messageKind: MessageKind = "text"
  ) =>
    apiFetch<ChatMessage>(`/api/v1/chat/${matchId}/messages`, viewerId, {
      method: "POST",
      body: JSON.stringify({
        content,
        is_ai_icebreaker: isAiIcebreaker,
        message_kind: messageKind,
      }),
    }),

  getMessageVoicePreview: (
    viewerId: string,
    matchId: string,
    messageId: string
  ) =>
    apiFetch<VoicePreview>(
      `/api/v1/chat/${matchId}/messages/${messageId}/voice-preview`,
      viewerId
    ),

  getChatPacing: (viewerId: string, matchId: string) =>
    apiFetch<PacingSignal>(`/api/v1/chat/${matchId}/pacing`, viewerId),

  sendVoiceCheckin: (
    viewerId: string,
    matchId: string,
    payload: {
      action?: "propose" | "accept";
      duration_minutes?: number;
      topic_hook?: string;
    }
  ) =>
    apiFetch<ChatMessage>(`/api/v1/chat/${matchId}/checkin`, viewerId, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  recapChat: (viewerId: string, matchId: string) =>
    apiFetch<ChatRecap>(`/api/v1/chat/${matchId}/recap`, viewerId, {
      method: "POST",
    }),

  analyzeCompatibility: (
    viewerId: string,
    targetUserId: string,
    forceRefresh = false
  ) =>
    apiFetch<CompatibilityResponse>("/api/v1/ai/compatibility", viewerId, {
      method: "POST",
      body: JSON.stringify({
        target_user_id: targetUserId,
        force_refresh: forceRefresh,
      }),
    }),

  getWingman: (viewerId: string, targetUserId: string, matchId?: string) =>
    apiFetch<WingmanResponse>("/api/v1/ai/wingman", viewerId, {
      method: "POST",
      body: JSON.stringify({
        target_user_id: targetUserId,
        match_id: matchId || null,
      }),
    }),

  previewWingmanVoiceOpener: (viewerId: string, text: string) =>
    apiFetch<VoiceOpenerPreview>("/api/v1/ai/wingman/voice-opener", viewerId, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),

  suggestTags: (viewerId: string, content: string) =>
    apiFetch<TagSuggestionResponse>("/api/v1/ai/tags", viewerId, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),
};
