"""Turn a spoken sentence into sets the user can confirm.

    "aaj bench press 60 kg, 3 sets of 8"
        -> [{exercise_id: "barbell-bench-press", weight_kg: 60, reps: 8, sets: 3}]

Two parsers:
  1. rules — deterministic, instant, free. Matches a lift against the library's
     aliases, then reads the numbers: "60 kg", "3 sets", "8 reps", "5x5",
     and Hindi number words ("teen set", "aath reps").
  2. llm   — Sarvam 105B, tried only when the rules cannot find a lift at all.
"""
from __future__ import annotations

import json
import re

WORD_NUMBERS = {
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4,
    "panch": 5, "paanch": 5, "chhe": 6, "chheh": 6, "che": 6, "chhah": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12,
    "dedh": 1.5, "dhai": 2.5,
}


def normalise(text: str) -> str:
    """Lowercase, unify units, turn spoken numbers into digits."""
    t = (text or "").lower()
    t = t.replace("×", "x").replace("–", "-").replace("—", " ")
    t = re.sub(r"[^\w\s.\-x]", " ", t)
    t = re.sub(r"\b(kilo|kilos|kgs?|kilogram|kilograms)\b", " kg ", t)
    t = re.sub(r"\b(sets?|setts?)\b", " set ", t)
    t = re.sub(r"\b(reps?|repetitions?)\b", " rep ", t)
    for word, value in WORD_NUMBERS.items():
        t = re.sub(rf"\b{word}\b", str(value), t)
    return re.sub(r"\s+", " ", t).strip()


def find_exercises(text_norm: str, exercises: list[dict]) -> list[tuple[int, int, dict]]:
    """Find lifts in the text. Longest alias wins, overlaps are dropped."""
    hits: list[tuple[int, int, dict]] = []
    for ex in exercises:
        best = None
        for name in [ex["name"], *ex.get("aliases", [])]:
            needle = normalise(name)
            if not needle:
                continue
            # tolerate a plural: "lat pulldowns", "squats", "bench presses"
            pattern = rf"(?<![a-z0-9]){re.escape(needle)}(?:s|es)?(?![a-z0-9])"
            for m in re.finditer(pattern, text_norm):
                if best is None or (m.end() - m.start()) > (best[1] - best[0]):
                    best = (m.start(), m.end(), ex)
        if best:
            hits.append(best)

    hits.sort(key=lambda h: h[1] - h[0], reverse=True)  # longest first
    chosen: list[tuple[int, int, dict]] = []
    for h in hits:
        if all(h[1] <= c[0] or h[0] >= c[1] for c in chosen):
            chosen.append(h)
    chosen.sort(key=lambda h: h[0])
    return chosen


def read_numbers(segment: str):
    """(weight_kg, sets, reps, duration_seconds) from one exercise's piece of the sentence."""
    weight = sets = reps = duration = None
    seg = " " + segment + " "

    m = re.search(r"(\d+(?:\.\d+)?)\s*kg\b", seg)
    if m:
        weight = float(m.group(1))
        seg = seg.replace(m.group(0), " ")

    # a hold: "plank 60 seconds", "wall sit 2 minutes"
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", seg)
    if m:
        duration = int(round(float(m.group(1)) * 60))
        seg = seg.replace(m.group(0), " ")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?)\b", seg)
    if m:
        duration = int(round(float(m.group(1))))
        seg = seg.replace(m.group(0), " ")

    m = re.search(r"(\d+)\s*x\s*(\d+)", seg)  # 5x5
    if m:
        sets, reps = int(m.group(1)), int(m.group(2))
        seg = seg.replace(m.group(0), " ")

    m = re.search(r"(\d+)\s*set\b", seg)
    if m:
        sets = int(m.group(1))
        seg = seg.replace(m.group(0), " ")

    m = re.search(r"(\d+)\s*rep\b", seg)
    if m:
        reps = int(m.group(1))
        seg = seg.replace(m.group(0), " ")

    bare = [int(x) for x in re.findall(r"\d+", seg)]

    # "bench 60 3 set 8" -> the leftover 60 is the weight
    if weight is None and sets is not None and len(bare) >= 2:
        weight = float(bare.pop(0))
    # "bench 60 kg 3 8" -> sets then reps
    if sets is None and reps is None and len(bare) >= 2:
        sets, reps = bare.pop(0), bare.pop(0)
    if reps is None and duration is None and bare:
        reps = bare.pop(0)
    if sets is None and bare:
        sets = bare.pop(0)
    return weight, sets, reps, duration


def _item(ex: dict, weight, n_sets, reps, duration=None) -> dict:
    missing = []
    if ex.get("measure", "reps") == "duration":
        # a bare number on a timed lift ("plank 60") is seconds, not reps
        if duration is None and reps is not None:
            duration = reps
        reps = None
        if duration is None:
            duration = 30
            missing.append("duration")
        if weight is None:
            weight = 0.0
    else:
        if weight is None:
            weight = 0.0
            missing.append("weight")
        if reps is None:
            reps = 1
            missing.append("reps")
        duration = None
    if n_sets is None:
        n_sets = 1
    return {
        "exercise_id": ex["id"],
        "exercise_name": ex["name"],
        "weight_kg": float(weight),
        "reps": int(reps) if reps is not None else None,
        "duration_seconds": int(duration) if duration is not None else None,
        "sets": int(n_sets),
        "missing": missing,
    }


CLAUSE_SPLIT = re.compile(r"\b(?:aur|and|then|phir|uske|baad)\b")


def parse_rules(transcript: str, exercises: list[dict]) -> list[dict]:
    """Split the sentence into clauses ("... aur ..."), then read each lift."""
    text = normalise(transcript)
    out = []
    for clause in CLAUSE_SPLIT.split(text):
        hits = find_exercises(clause, exercises)
        if not hits:
            continue
        for i, (start, end, ex) in enumerate(hits):
            # the numbers around this lift: the whole clause when it is the only
            # lift, else just the stretch between the neighbouring lifts
            if len(hits) == 1:
                segment = clause[:start] + " " + clause[end:]
            else:
                seg_start = hits[i - 1][1] if i > 0 else 0
                seg_end = hits[i + 1][0] if i + 1 < len(hits) else len(clause)
                segment = clause[seg_start:start] + " " + clause[end:seg_end]
            weight, n_sets, reps, duration = read_numbers(segment)
            out.append(_item(ex, weight, n_sets, reps, duration))
    return out


# --------------------------------------------------------------------- 105B
LLM_PROMPT = """You turn a spoken gym log into JSON.
Pick the exercise from this list of ids only: {ids}
Reply with JSON only and nothing else, in exactly this shape:
{{"sets": [{{"exercise_id": "barbell-bench-press", "weight_kg": 60, "reps": 8, "duration_seconds": null, "sets": 3}}]}}
Rules: weight_kg is in kilograms, use 0 when no weight is said; sets defaults to 1.
For a timed hold (plank, wall sit) fill duration_seconds and set reps to null; otherwise set duration_seconds to null.
If the speaker names no exercise, reply {{"sets": []}}."""


def _extract_json(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {"sets": []}
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return {"sets": []}
    return data if isinstance(data, dict) else {"sets": []}


def parse_llm(transcript: str, exercises: list[dict]) -> list[dict]:
    """Ask Sarvam 105B when the rules could not find a lift."""
    from . import sarvam

    by_id = {e["id"]: e for e in exercises}
    reply = sarvam.chat(
        [
            {"role": "system", "content": LLM_PROMPT.format(ids=", ".join(by_id))},
            {"role": "user", "content": transcript},
        ]
    )
    out = []
    for row in _extract_json(reply).get("sets", []):
        ex = by_id.get(str(row.get("exercise_id", "")))
        if ex is None:
            continue
        try:
            out.append(
                _item(
                    ex,
                    row.get("weight_kg"),
                    row.get("sets"),
                    row.get("reps"),
                    row.get("duration_seconds"),
                )
            )
        except (TypeError, ValueError):
            continue
    return out


def parse_log(transcript: str, exercises: list[dict]) -> tuple[list[dict], str]:
    """Returns (sets, which parser answered: "rules" | "llm" | "none")."""
    sets = parse_rules(transcript, exercises)
    if sets:
        return sets, "rules"

    from . import sarvam

    if sarvam.has_key():
        try:
            sets = parse_llm(transcript, exercises)
            if sets:
                return sets, "llm"
        except Exception:  # a failed fallback must not break the voice log
            pass
    return [], "none"
