"""Strict Pydantic v2 schemas for Roxa's Multi-Agent LLM structured outputs."""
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
