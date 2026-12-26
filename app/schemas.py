"""Request bodies for the Badhao API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SessionIn(BaseModel):
    note: str = ""


class SetIn(BaseModel):
    exercise_id: str
    weight_kg: float = Field(ge=0, le=1000, description="weight on the bar / machine, in kg")
    reps: int = Field(ge=1, le=500)
    rir: int | None = Field(default=None, ge=0, le=10, description="reps left in the tank")
    source: Literal["manual", "voice"] = "manual"


class ProfileIn(BaseModel):
    body_weight_kg: float | None = Field(default=None, ge=30, le=300)
    rest_seconds: int | None = Field(default=None, ge=10, le=600)


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language_code: str = "en-IN"
    speaker: str = "shubh"


class ExerciseIn(BaseModel):
    """A lift the user adds themselves — the library is not a closed list."""

    name: str = Field(min_length=2, max_length=60)
    aliases: list[str] = Field(default_factory=list)
    primary_muscles: list[str] = Field(default_factory=list)
    secondary_muscles: list[str] = Field(default_factory=list)
    equipment: str = ""
    cues: list[str] = Field(default_factory=list)
    mistake: str = ""
    youtube_query: str = ""
