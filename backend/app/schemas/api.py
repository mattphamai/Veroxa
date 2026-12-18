"""Strict Pydantic v2 schemas for all Roxa 3.0 FastAPI requests and responses."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai import CompatibilityReport, ExtractedVibeDNA

AppMode = Literal["social", "dating", "both"]
FeedModeFilter = Literal["social", "dating"]
PostKind = Literal["moment", "voice_vibe", "hangout"]
MessageKind = Literal["text", "voice_note", "voice_checkin"]


class VibePromptItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=140)
    answer: str = Field(min_length=2, max_length=360)


# --- Auth & Profiles ---
class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=255)
    handle: str = Field(min_length=2, max_length=48)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)
    age: int = Field(default=25, ge=18, le=99)
    city: str = Field(default="San Francisco", max_length=120)
    neighborhood: str = Field(default="Mission District", max_length=120)
    bio: str = Field(default="", max_length=600)
    vibe_tags: list[str] = Field(default_factory=list, max_length=12)
    current_mode: AppMode = "both"


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    age: int | None = Field(default=None, ge=18, le=99)
    pronouns: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=120)
    neighborhood: str | None = Field(default=None, max_length=120)
    avatar_url: str | None = Field(default=None, max_length=512)
    bio: str | None = Field(default=None, max_length=600)
    vibe_tags: list[str] | None = Field(default=None, max_length=12)
    vibe_prompts: list[VibePromptItem] | None = Field(default=None, max_length=5)
    current_mode: AppMode | None = None
    looking_for: str | None = Field(default=None, max_length=255)
    status_text: str | None = Field(default=None, max_length=200)


class ProfileOut(BaseModel):
    user_id: str
    handle: str
    display_name: str
    age: int
    pronouns: str
    city: str
    neighborhood: str
    avatar_url: str
    cover_gradient: str
    bio: str
    vibe_tags: list[str]
    vibe_prompts: list[VibePromptItem]
    current_mode: AppMode
    looking_for: str
    status_text: str
    vibe_dna: ExtractedVibeDNA | None = None
    is_verified: bool
    online: bool = False


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    profile: ProfileOut


# --- Voice-First Onboarding ("Zero Typing" Spoken Vibe Interview) ---
class OnboardingStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: FeedModeFilter = "dating"


class OnboardingSessionOut(BaseModel):
    session_id: str
    mode: FeedModeFilter
    turn_index: int
    target_turns: int
    interviewer_text: str
    audio_wav_base64: str
    sample_rate_hz: int
    duration_ms: int
    waveform: list[float]


class OnboardingTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=4, max_length=96)
    audio_wav_base64: str | None = None
    transcript: str | None = Field(default=None, max_length=2000)
    store_audio_consent: bool = False
    store_excerpts_consent: bool = True


class OnboardingTurnResponse(BaseModel):
    session_id: str
    turn_index: int
    target_turns: int
    ready_to_complete: bool
    user_transcript: str
    stripped_control_tokens: list[str] = Field(default_factory=list)
    raw_audio_retained: bool = False
    interviewer_text: str
    audio_wav_base64: str
    sample_rate_hz: int
    duration_ms: int
    waveform: list[float]
    provider: str
    ttft_ms: int
    moderation_decision: str


class OnboardingCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=4, max_length=96)
    store_audio_consent: bool = False
    store_excerpts_consent: bool = True


class OnboardingCompleteResponse(BaseModel):
    session_id: str
    profile: ProfileOut
    vibe_dna: ExtractedVibeDNA
    dual_vectors_indexed: bool
    raw_audio_retained: bool
    provider: str
    model: str
    latency_ms: int


# --- Vibe Feed & Local Hangouts ---
class VibePostCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AppMode = "social"
    kind: PostKind = "moment"
    content: str = Field(min_length=2, max_length=1000)
    media_url: str | None = Field(default=None, max_length=512)
    vibe_tags: list[str] = Field(default_factory=list, max_length=8)
    voice_transcript: str | None = Field(default=None, max_length=600)
    hangout_title: str | None = Field(default=None, max_length=160)
    location_name: str | None = Field(default=None, max_length=160)
    hangout_time: str | None = Field(default=None, max_length=120)
    max_spots: int | None = Field(default=None, ge=2, le=50)


class ReactPostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    emoji: str = Field(min_length=1, max_length=8)


class VibePostOut(BaseModel):
    id: str
    mode: AppMode
    kind: PostKind
    content: str
    media_url: str | None
    vibe_tags: list[str]
    voice_transcript: str | None
    waveform: list[float] | None = None
    hangout_title: str | None
    location_name: str | None
    hangout_time: str | None
    max_spots: int | None
    joined_count: int = 0
    spots_left: int | None = None
    viewer_joined: bool = False
    joined_profiles: list[ProfileOut] = Field(default_factory=list)
    reactions: dict[str, int] = Field(default_factory=dict)
    viewer_reactions: list[str] = Field(default_factory=list)
    author: ProfileOut
    vibe_match_score: int | None = None
    created_at: datetime


class VoicePreviewResponse(BaseModel):
    post_id: str
    transcript: str
    audio_wav_base64: str
    sample_rate_hz: int
    duration_ms: int
    waveform: list[float]


# --- Dual-Vector Discovery, Curated Daily Slate & Matches ---
class DiscoverCandidateOut(BaseModel):
    profile: ProfileOut
    vector_score: float
    vibe_score: int
    shared_tags: list[str]
    highlight_post: str | None = None
    my_desired_to_their_actual: float = 0.0
    their_desired_to_my_actual: float = 0.0
    bidirectional_cosine: float = 0.0
    rerank_score: float = 0.0
    shared_values: list[str] = Field(default_factory=list)
    complementary_cadence: str = ""
    voice_grounded_hooks: list[str] = Field(default_factory=list)
    match_explanation: str = ""


class DailySlateResponse(BaseModel):
    mode: FeedModeFilter
    slate_size: int
    anti_scroll_policy: str
    candidates: list[DiscoverCandidateOut]


class SparkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: str = Field(min_length=2, max_length=64)
    mode: FeedModeFilter = "dating"
    action: Literal["spark", "pass"] = "spark"


class MatchOut(BaseModel):
    id: str
    mode: str
    status: str
    vector_score: float
    vibe_score: int
    partner: ProfileOut
    compatibility: CompatibilityReport | None = None
    last_message_preview: str | None = None
    created_at: datetime


# --- Real-Time Chat, Voice Notes, Mutual Pacing & Recap ---
class MessageCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=2000)
    is_ai_icebreaker: bool = False
    message_kind: MessageKind = "text"
    audio_wav_base64: str | None = None


class MessageOut(BaseModel):
    id: str
    match_id: str
    sender_id: str
    content: str
    message_kind: str = "text"
    waveform: list[float] | None = None
    is_ai_icebreaker: bool
    moderation_status: str
    created_at: datetime


class ChatRecapResponse(BaseModel):
    match_id: str
    summary: str
    provider: str
    message_count: int
    latency_ms: int


class PacingSignalResponse(BaseModel):
    match_id: str
    exchange_count: int
    viewer_messages: int
    partner_messages: int
    reciprocity_status: Literal[
        "fresh_match", "balanced", "your_turn", "awaiting_reply"
    ]
    ready_for_voice_checkin: bool
    viewer_cadence: str
    partner_cadence: str
    anti_ghosting_nudge: str
    suggested_checkin_topic: str


class VoiceCheckinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["propose", "accept"] = "propose"
    duration_minutes: int = Field(default=5, ge=3, le=20)
    topic_hook: str = Field(default="", max_length=240)
