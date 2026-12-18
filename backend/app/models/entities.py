"""Async SQLAlchemy 2.0 relational models for Roxa v2."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str = "") -> str:
    uid = uuid.uuid4().hex[:16]
    return f"{prefix}_{uid}" if prefix else uid


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: _new_id("usr")
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    handle: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now
    )


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    display_name: Mapped[str] = mapped_column(String(120))
    age: Mapped[int] = mapped_column(Integer, default=26)
    pronouns: Mapped[str] = mapped_column(String(32), default="they/them")
    city: Mapped[str] = mapped_column(String(120), index=True, default="San Francisco")
    neighborhood: Mapped[str] = mapped_column(String(120), default="Mission District")
    avatar_url: Mapped[str] = mapped_column(String(512), default="")
    cover_gradient: Mapped[str] = mapped_column(
        String(255), default="from-rose-500/30 via-fuchsia-600/20 to-indigo-950/60"
    )
    bio: Mapped[str] = mapped_column(Text, default="")
    vibe_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    vibe_prompts: Mapped[list[dict]] = mapped_column(JSON, default=list)
    current_mode: Mapped[str] = mapped_column(
        String(16), index=True, default="both"
    )  # social | dating | both
    looking_for: Mapped[str] = mapped_column(
        String(255), default="Intentional dating & spontaneous local hangs"
    )
    status_text: Mapped[str] = mapped_column(String(200), default="")
    vibe_dna_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now
    )


class VibePost(Base):
    __tablename__ = "vibe_posts"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: _new_id("post")
    )
    author_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(
        String(16), index=True, default="social"
    )  # social | dating | both
    kind: Mapped[str] = mapped_column(
        String(24), index=True, default="moment"
    )  # moment | voice_vibe | hangout
    content: Mapped[str] = mapped_column(Text)
    media_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    vibe_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    voice_transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    hangout_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    location_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    hangout_time: Mapped[str | None] = mapped_column(String(120), nullable=True)
    max_spots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    joined_user_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    reactions: Mapped[dict[str, list[str]]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, index=True
    )


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: _new_id("mtch")
    )
    user_a_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    user_b_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(16), default="dating")
    status: Mapped[str] = mapped_column(
        String(24), index=True, default="matched"
    )  # pending | matched | passed
    initiated_by: Mapped[str] = mapped_column(String(64))
    vector_score: Mapped[float] = mapped_column(Float, default=0.82)
    compatibility_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: _new_id("msg")
    )
    match_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("matches.id", ondelete="CASCADE"), index=True
    )
    sender_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    content: Mapped[str] = mapped_column(Text)
    message_kind: Mapped[str] = mapped_column(
        String(24), default="text"
    )  # text | voice_note | voice_checkin
    is_ai_icebreaker: Mapped[bool] = mapped_column(Boolean, default=False)
    moderation_status: Mapped[str] = mapped_column(
        String(24), default="clean"
    )  # clean | flagged | blocked
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, index=True
    )
