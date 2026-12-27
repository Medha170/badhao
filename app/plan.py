"""Substep 1 of the smart plan: which level is this person training at?

Rules decide (deterministic, explainable). Sarvam 105B may override the level
when it sees a reason the rules miss, and the override is shown to the user.
"""
from __future__ import annotations

import json

LEVELS = ("beginner", "intermediate", "advanced")
GOALS = ("fat_loss", "muscle_gain", "strength", "general_fitness", "endurance")


def level_by_rules(profile: dict) -> dict:
    """experience -> level, adjusted by days a week and age. Returns level + a short reason."""
    exp = profile.get("experience_months") or 0
    days = profile.get("days_per_week") or 3
    age = profile.get("age") or 25
    reasons = []

    if exp < 6:
        level = "beginner"
    elif exp < 24:
        level = "intermediate"
    else:
        level = "advanced"
    reasons.append(f"{exp} month{'s' if exp != 1 else ''} of training")

    if level == "advanced" and days <= 2:
        level = "intermediate"
        reasons.append(f"only {days} day{'s' if days != 1 else ''} a week")
    if level == "intermediate" and days <= 1:
        level = "beginner"
        reasons.append("one day a week")

    if age >= 50 and exp < 12 and level != "beginner":
        level = "beginner"
        reasons.append("over 50 with under a year of training")

    return {"level": level, "reason": "; ".join(reasons)}


LEVEL_PROMPT = """You are a strength coach deciding the training level of a new client.
You get their age, height, weight, goal, days per week and months of gym experience,
plus the level a simple rule chose and why.
Reply with JSON only, nothing else:
{{"level": "beginner|intermediate|advanced", "reason": "<one short sentence, under 20 words>"}}
Keep the rule's level unless you see a clear reason to change it (for example an
injury history is NOT given, so never invent one)."""


def _extract_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {}
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def level_override(profile: dict, rule: dict) -> dict | None:
    """Ask Sarvam 105B whether the rule's level should change. None when it should not."""
    from . import sarvam

    if not sarvam.has_key():
        return None
    summary = (
        f"age {profile.get('age')}, height {profile.get('height_cm')} cm, "
        f"weight {profile.get('body_weight_kg')} kg, goal {profile.get('goal')}, "
        f"{profile.get('days_per_week')} days a week, "
        f"{profile.get('experience_months')} months of gym experience. "
        f"Rule chose {rule['level']} because: {rule['reason']}."
    )
    try:
        reply = sarvam.chat(
            [
                {"role": "system", "content": LEVEL_PROMPT},
                {"role": "user", "content": summary},
            ],
            max_tokens=150,
        )
    except Exception:  # a failed override must never block the profile save
        return None

    data = _extract_json(reply)
    level = str(data.get("level", "")).lower()
    reason = str(data.get("reason", "")).strip()
    if level in LEVELS and level != rule["level"] and reason:
        return {"level": level, "reason": reason}
    return None
