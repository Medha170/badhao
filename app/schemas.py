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
