"""Strict Pydantic v2 schemas for Roxa 3.0 Multi-Agent & Voice Vibe structured outputs."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SharedHook(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: str = Field(min_length=2, max_length=80)
    evidence: str = Field(min_length=4, max_length=240)


class CompatibilityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vibe_score: int = Field(
        ge=0, le=100, description="0-100 calibrated vibe compatibility"
    )
    headline: str = Field(min_length=4, max_length=120)
    summary: str = Field(min_length=12, max_length=500)
    shared_hooks: list[SharedHook] = Field(min_length=1, max_length=5)
    energy_dynamic: str = Field(min_length=6, max_length=220)
    suggested_first_hangout: str = Field(min_length=6, max_length=180)


class IcebreakerOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: Literal["playful", "curious", "hangout_invite"]
    message: str = Field(min_length=8, max_length=280)
    context_hook: str = Field(min_length=3, max_length=120)


class IcebreakerPack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    options: list[IcebreakerOption] = Field(min_length=2, max_length=4)
    wingman_tip: str = Field(min_length=8, max_length=240)


class ModerationVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    safe: bool
    decision: Literal["allow", "flag", "block"]
    categories: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=3, max_length=240)


class VibeTagSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tags: list[str] = Field(min_length=1, max_length=6)
    vibe_energy: str = Field(min_length=3, max_length=64)


class ExtractedVibeDNA(BaseModel):
    """Structured persona & dual-vector profile extracted from a spoken onboarding interview."""

    model_config = ConfigDict(extra="forbid")

    persona_headline: str = Field(min_length=6, max_length=140)
    synthesized_bio: str = Field(min_length=16, max_length=560)
    core_values: list[str] = Field(min_length=2, max_length=6)
    humor_style: str = Field(min_length=4, max_length=140)
    communication_cadence: str = Field(min_length=6, max_length=180)
    attachment_boundary_signals: list[str] = Field(min_length=1, max_length=4)
    dealbreakers: list[str] = Field(min_length=1, max_length=4)
    vibe_tags: list[str] = Field(min_length=2, max_length=7)
    who_i_am_summary: str = Field(min_length=16, max_length=520)
    who_i_vibe_with_summary: str = Field(min_length=16, max_length=520)
    opted_in_excerpts: list[str] = Field(default_factory=list, max_length=4)
