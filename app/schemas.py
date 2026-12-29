"""Request bodies for the Badhao API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SessionPlanItem(BaseModel):
    """One planned exercise for the session — what "next up" walks through."""

    exercise_id: str
    name: str = ""
    sets: int = Field(default=1, ge=1, le=20)
    reps: int | None = Field(default=None, ge=1, le=500)
    duration_seconds: int | None = Field(default=None, ge=1, le=7200)
    rest_seconds: int | None = Field(default=None, ge=0, le=600)


class SessionIn(BaseModel):
    note: str = ""
    plan: list[SessionPlanItem] = Field(default_factory=list)


class SetIn(BaseModel):
    """A set is either reps (weight x reps) or a hold (duration_seconds)."""

    exercise_id: str
    weight_kg: float = Field(default=0, ge=0, le=1000, description="weight on the bar / machine, in kg")
    reps: int | None = Field(default=None, ge=1, le=500)
    duration_seconds: int | None = Field(default=None, ge=1, le=7200)
    rir: int | None = Field(default=None, ge=0, le=10, description="reps left in the tank")
    source: Literal["manual", "voice"] = "manual"

    @model_validator(mode="after")
    def _reps_or_duration(self):
        if (self.reps is None) == (self.duration_seconds is None):
            raise ValueError("send exactly one of reps or duration_seconds")
        return self


class ProfileIn(BaseModel):
    body_weight_kg: float | None = Field(default=None, ge=30, le=300)
    rest_seconds: int | None = Field(default=None, ge=10, le=600)
    age: int | None = Field(default=None, ge=10, le=100)
    height_cm: float | None = Field(default=None, ge=100, le=250)
    goal: Literal["fat_loss", "muscle_gain", "strength", "general_fitness", "endurance"] | None = None
    days_per_week: int | None = Field(default=None, ge=1, le=7)
    experience_months: int | None = Field(default=None, ge=0, le=600)
    gender: Literal["female", "male", "other"] | None = None


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language_code: str = "en-IN"
    speaker: str = "shubh"


class ExerciseIn(BaseModel):
    """A lift the user adds themselves — the library is not a closed list."""

    name: str = Field(min_length=2, max_length=60)
    measure: Literal["reps", "duration"] = "reps"
    aliases: list[str] = Field(default_factory=list)
    primary_muscles: list[str] = Field(default_factory=list)
    secondary_muscles: list[str] = Field(default_factory=list)
    equipment: str = ""
    cues: list[str] = Field(default_factory=list)
    mistake: str = ""
    youtube_query: str = ""


class TranslateIn(BaseModel):
    language_code: str = Field(min_length=2, max_length=10)


class SwapIn(BaseModel):
    exercise_id: str
    replacement_id: str


class DayFocusIn(BaseModel):
    """Which kind of day this is: arms, push, pull, legs, upper, lower, full, core — or "" for the default."""

    focus: str = ""


class SplitIn(BaseModel):
    """The week the user wants: a focus per day, and whether core is daily or gets its own day."""

    split: list[str]
    core_mode: Literal["daily", "own_day"] = "daily"


class CustomExerciseIn(BaseModel):
    exercise_id: str
    sets: int = Field(default=3, ge=1, le=20)
    reps: int | None = Field(default=None, ge=1, le=500)
    duration_seconds: int | None = Field(default=None, ge=1, le=7200)


class CustomDayIn(BaseModel):
    title: str = ""
    exercises: list[CustomExerciseIn] = Field(default_factory=list)


class CustomPlanIn(BaseModel):
    days: list[CustomDayIn] = Field(default_factory=list)


class PlanModeIn(BaseModel):
    mode: Literal["generated", "custom"]


class SignupIn(BaseModel):
    """Loose on purpose: the endpoint answers with a readable 400, not a 422."""

    email: str = Field(max_length=200)
    username: str = Field(max_length=60)
    password: str = Field(max_length=200)


class LoginIn(BaseModel):
    identifier: str = Field(max_length=200, description="email or username")
    password: str = Field(max_length=200)


class TweaksIn(BaseModel):
    """Knobs the review suggested: cardio minutes, rest seconds, reps, sets."""

    tweaks: dict[str, int] = Field(default_factory=dict)


class ReviewIn(BaseModel):
    language_code: str = "en-IN"


class AutofillIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
