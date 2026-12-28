"""Substep 1 of the smart plan: which level is this person training at?

Rules decide (deterministic, explainable). Sarvam 105B may override the level
when it sees a reason the rules miss, and the override is shown to the user.
"""
from __future__ import annotations

import json
import random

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


# =====================================================================
# Substep 2: turn the level + goal into a week of sessions.
# Order of a session: warm-up stretches -> cardio -> main lifts -> core -> cool-down stretches
# =====================================================================

LEVEL_NUM = {"beginner": 1, "intermediate": 2, "advanced": 3}

# how much work a level can take: main lifts, sets, base reps, rest, hold seconds
LEVEL_SHAPE = {
    "beginner": {"main": 3, "sets": 3, "reps": 12, "rest": 90, "hold": 30},
    "intermediate": {"main": 4, "sets": 3, "reps": 10, "rest": 75, "hold": 45},
    "advanced": {"main": 5, "sets": 4, "reps": 8, "rest": 90, "hold": 60},
}

# the goal nudges cardio time, rest and reps
GOAL_TWEAK = {
    "fat_loss": {"cardio_min": 12, "rest": -15, "reps": 2},
    "muscle_gain": {"cardio_min": 5, "rest": 0, "reps": 0},
    "strength": {"cardio_min": 5, "rest": 30, "reps": -4},
    "general_fitness": {"cardio_min": 8, "rest": 0, "reps": 0},
    "endurance": {"cardio_min": 15, "rest": -30, "reps": 6},
}

# which kind of day each day of the week is, by how many days you train.
# NOTE for substep 4: the user will be able to say how they want to split the week
# (e.g. "arms day instead of a second upper day"), and the core day should be a choice.
SPLITS = {
    1: ["full"],
    2: ["full", "full"],
    3: ["full", "full", "full"],
    4: ["upper", "lower", "upper", "lower"],
    5: ["push", "pull", "legs", "upper", "core"],
    6: ["push", "pull", "legs", "push", "pull", "legs"],
    7: ["push", "pull", "legs", "upper", "lower", "core", "full"],
}

# day type -> (title, movement patterns in order; the level's count is taken from the front)
DAY_TEMPLATES = {
    "full": ("Full body", ["squat", "push", "hinge", "pull", "shoulders", "arms", "calves"]),
    "upper": ("Upper body", ["push", "pull", "push", "pull", "shoulders", "arms"]),
    "lower": ("Lower body", ["squat", "hinge", "squat", "hinge", "calves", "squat"]),
    "push": ("Push day", ["push", "push", "push", "shoulders", "arms", "arms"]),
    "pull": ("Pull day", ["pull", "pull", "pull", "pull", "arms", "shoulders"]),
    "legs": ("Leg day", ["squat", "hinge", "squat", "hinge", "calves", "squat"]),
    "core": ("Core day", ["core", "core", "core", "core", "core", "core"]),
    "arms": ("Arms day", ["arms", "arms", "arms", "arms", "shoulders", "arms"]),
}

DAY_FOCUSES = list(DAY_TEMPLATES)

WARMUP_COUNT = 3
COOLDOWN_COUNT = 3
CORE_PER_DAY = 2
STRETCH_SECONDS = 40   # how long each warm-up / cool-down stretch is held

# Bodyweight upper-body movements ask for more upper-body strength to start with.
# For a female user the beginner plan treats them as one level harder, so it picks
# machines and dumbbells instead until she is past the beginner level. It is a
# starting-point adjustment, not a rule about anyone: the plan can always be swapped.
GENDER_MIN_LEVEL_BUMP = {"female": {"push-up": 1}}


def _pick(exercises, kind, pattern, level_num, counts, offset, phase=None, today=None,
          strict=False, bump=None):
    """Choose one exercise for a slot: right kind, allowed at this level, used least so far."""
    cands = [
        e for e in exercises
        if e["kind"] == kind
        and (pattern is None or e["pattern"] == pattern)
        and (phase is None or e["phase"] == phase)
    ]
    if kind == "lift":
        bump = bump or {}
        allowed = [
            e for e in cands if e["min_level"] + bump.get(e["id"], 0) <= level_num
        ] or cands
    else:
        allowed = cands
    if not allowed:
        return None

    allowed.sort(key=lambda e: e["id"])
    least = min(counts.get(e["id"], 0) for e in allowed)
    pool = [e for e in allowed if counts.get(e["id"], 0) == least]
    if today:  # never the same lift twice in one session
        fresh = [e for e in pool if e["id"] not in today]
        if strict and not fresh:
            return None
        pool = fresh or pool
    return pool[offset % len(pool)]


def _pool(exercises: list[dict], kind: str, phase: str | None = None) -> list[dict]:
    """The exercises a custom day may wrap itself in: stretches of a phase, or cardio machines."""
    return sorted(
        [e for e in exercises if e["kind"] == kind and (phase is None or e.get("phase") == phase)],
        key=lambda e: e["id"],
    )


def _core_item(ex: dict, sets: int, reps: int, hold: int) -> dict:
    item = {"exercise_id": ex["id"], "name": ex["name"], "sets": sets}
    if ex["measure"] == "duration":
        item["duration_seconds"] = hold
    else:
        item["reps"] = reps
    return item


def effective_split(profile: dict, day_focus: dict | None = None) -> list[str]:
    """The week's day types: the user's own split if set, else the default for their days."""
    days = max(1, min(7, int(profile.get("days_per_week") or 3)))
    base = profile.get("plan_split")
    if not (isinstance(base, list) and len(base) == days and all(f in DAY_TEMPLATES for f in base)):
        base = SPLITS[days]
    split = list(base)
    for k, v in (day_focus or {}).items():
        try:
            i = int(k) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < days and v in DAY_TEMPLATES:
            split[i] = v
    return split


# Only the lifting prescription can be tweaked — cardio time and stretches stay as they are.
TWEAK_RANGES = {
    "rest_seconds": (30, 180),
    "reps": (4, 20),
    "sets": (2, 6),
}


def clean_tweaks(raw: dict | None) -> dict:
    """Keep only the plan knobs we trust, inside sane ranges."""
    out = {}
    for key, (lo, hi) in TWEAK_RANGES.items():
        try:
            value = int((raw or {}).get(key))
        except (TypeError, ValueError):
            continue
        out[key] = max(lo, min(hi, value))
    return out


def build_plan(profile: dict, exercises: list[dict], swaps: dict | None = None,
               day_focus: dict | None = None) -> dict:
    """A week of sessions for this profile: warm-up -> cardio -> main -> core -> cool-down.

    `swaps` is {original exercise id: replacement id} — the user's "too hard / too easy" swaps.
    `day_focus` is {"1": "arms"} — a day the user re-focused ("arms today instead of legs").
    """
    level = profile.get("level") or "beginner"
    goal = profile.get("goal") or "general_fitness"
    days = max(1, min(7, int(profile.get("days_per_week") or 3)))

    shape = dict(LEVEL_SHAPE.get(level, LEVEL_SHAPE["beginner"]))
    tweak = GOAL_TWEAK.get(goal, GOAL_TWEAK["general_fitness"])
    reps = max(5, shape["reps"] + tweak["reps"])
    rest = max(30, shape["rest"] + tweak["rest"])
    cardio_min = tweak["cardio_min"]
    # tweaks the Token Factory review suggested and the user applied
    applied = clean_tweaks(profile.get("plan_tweaks"))
    if applied:
        reps = applied.get("reps", reps)
        rest = applied.get("rest_seconds", rest)
        shape["sets"] = applied.get("sets", shape["sets"])
    level_num = LEVEL_NUM.get(level, 1)
    bump = GENDER_MIN_LEVEL_BUMP.get(profile.get("gender") or "", {})

    by_id = {e["id"]: e for e in exercises}
    swaps = swaps or {}
    counts: dict[str, int] = {}   # how often each exercise is used this week
    out_days = []
    split = effective_split(profile, day_focus)
    core_mode = profile.get("core_mode") or "daily"
    if core_mode == "own_day" and "core" not in split:
        split = split[:-1] + ["core"]      # the last day becomes the core day
    seen: dict[str, int] = {}

    for i, focus in enumerate(split):
        title, patterns = DAY_TEMPLATES[focus]
        day_cardio = cardio_min + (8 if focus == "core" else 0)
        today: set[str] = set()

        def take(kind, pattern, offset, phase=None, strict=False):
            ex = _pick(exercises, kind, pattern, level_num, counts, offset,
                       phase=phase, today=today, strict=strict, bump=bump)
            if ex and ex["id"] in swaps:  # the user swapped this lift
                rep = by_id.get(swaps[ex["id"]])
                if rep and rep["id"] not in today:
                    ex = rep
            if ex:
                counts[ex["id"]] = counts.get(ex["id"], 0) + 1
                today.add(ex["id"])
            return ex

        # "Upper body A", "Upper body B" when the same day comes twice in a week
        seen[focus] = seen.get(focus, 0) + 1
        if split.count(focus) > 1:
            title = f"{title} {chr(64 + seen[focus])}"

        warmup = []
        for k in range(WARMUP_COUNT):
            ex = take("stretch", None, i + k, phase="warmup")
            if ex:
                warmup.append({"exercise_id": ex["id"], "name": ex["name"], "duration_seconds": STRETCH_SECONDS, "sets": 1})

        cardio_ex = take("cardio", None, i)
        cardio = None
        if cardio_ex:
            cardio = {"exercise_id": cardio_ex["id"], "name": cardio_ex["name"], "duration_min": day_cardio}

        main, core = [], []

        if focus == "core":
            # the whole day is core work — no separate core block on top of it
            for k in range(shape["main"] + 1):
                ex = take("lift", "core", i + k, strict=True)
                if ex is None:
                    break
                item = _core_item(ex, sets=shape["sets"], reps=reps, hold=shape["hold"])
                item.update({"pattern": "core", "rest_seconds": rest})
                main.append(item)
        else:
            for k, pattern in enumerate(patterns[: shape["main"]]):
                ex = take("lift", pattern, i + k)
                if ex is None:
                    continue
                item = {"exercise_id": ex["id"], "name": ex["name"], "pattern": pattern, "sets": shape["sets"]}
                if ex["measure"] == "duration":  # a hold used as a main lift, e.g. wall sit
                    item["duration_seconds"] = shape["hold"]
                else:
                    item["reps"] = reps
                item["rest_seconds"] = rest
                main.append(item)

            if core_mode == "daily":
                for k in range(CORE_PER_DAY):
                    ex = take("lift", "core", i + k)
                    if ex is None:
                        continue
                    core.append(_core_item(ex, sets=3, reps=max(8, reps - 2), hold=shape["hold"]))

        cooldown = []
        for k in range(COOLDOWN_COUNT):
            ex = take("stretch", None, i + k, phase="cooldown")
            if ex:
                cooldown.append({"exercise_id": ex["id"], "name": ex["name"], "duration_seconds": STRETCH_SECONDS, "sets": 1})

        minutes = 1.5 + day_cardio + 1.5
        for m in main:
            work = m.get("duration_seconds", m.get("reps", 10) * 4)
            minutes += m["sets"] * (work + m["rest_seconds"]) / 60
        for c in core:
            work = c.get("duration_seconds", c.get("reps", 10) * 4)
            minutes += c["sets"] * (work + 45) / 60

        out_days.append({
            "day": i + 1,
            "focus": focus,
            "title": title,
            "estimated_min": round(minutes),
            "warmup": warmup,
            "cardio": cardio,
            "main": main,
            "core": core,
            "cooldown": cooldown,
        })

    return {
        "level": level,
        "goal": goal,
        "gender": profile.get("gender"),
        "days_per_week": days,
        "reps": reps,
        "rest_seconds": rest,
        "cardio_min": cardio_min,
        "split": split,
        "core_mode": core_mode,
        "mode": "generated",
        "tweaks": applied,
        "days": out_days,
    }


def alternatives(exercises: list[dict], exercise_id: str, direction: str = "easier") -> list[dict]:
    """Same-pattern lifts that are easier (lower level) or harder (higher level) than this one."""
    ex = next((e for e in exercises if e["id"] == exercise_id), None)
    if ex is None:
        return []
    same = [
        e for e in exercises
        if e["kind"] == "lift" and e["pattern"] == ex["pattern"] and e["id"] != ex["id"]
    ]
    if direction == "harder":
        picks = [e for e in same if e["min_level"] > ex["min_level"]]
        if not picks:  # already the hardest of its pattern — offer a same-level change
            picks = [e for e in same if e["min_level"] >= ex["min_level"]]
    else:
        picks = [e for e in same if e["min_level"] < ex["min_level"]]
        if not picks:  # already the easiest — offer a same-level change
            picks = [e for e in same if e["min_level"] <= ex["min_level"]]
    picks.sort(key=lambda e: (e["min_level"], e["id"]))
    return [
        {"exercise_id": e["id"], "name": e["name"], "min_level": e["min_level"], "measure": e["measure"]}
        for e in picks[:6]
    ]


def next_up(plan_items: list[dict], logged_sets: list[dict]) -> dict | None:
    """The next planned exercise that still has sets left (for the spoken "next up")."""
    counts: dict[str, int] = {}
    for st in logged_sets:
        counts[st["exercise_id"]] = counts.get(st["exercise_id"], 0) + 1
    for item in plan_items or []:
        planned = int(item.get("sets") or 1)
        done = counts.get(item["exercise_id"], 0)
        if done < planned:
            return {
                "exercise_id": item["exercise_id"],
                "name": item.get("name") or item["exercise_id"],
                "sets_done": done,
                "sets_planned": planned,
                "reps": item.get("reps"),
                "duration_seconds": item.get("duration_seconds"),
            }
    return None


def build_custom_plan(profile: dict, exercises: list[dict], custom_days: list[dict]) -> dict:
    """Substep 4b: the user's own routine, wrapped in the same warm-up, cardio and cool-down."""
    level = profile.get("level") or "beginner"
    goal = profile.get("goal") or "general_fitness"
    shape = dict(LEVEL_SHAPE.get(level, LEVEL_SHAPE["beginner"]))
    tweak = GOAL_TWEAK.get(goal, GOAL_TWEAK["general_fitness"])
    reps_default = max(5, shape["reps"] + tweak["reps"])
    rest = max(30, shape["rest"] + tweak["rest"])
    cardio_min = tweak["cardio_min"]
    applied = clean_tweaks(profile.get("plan_tweaks"))
    if applied:
        reps_default = applied.get("reps", reps_default)
        rest = applied.get("rest_seconds", rest)
        shape["sets"] = applied.get("sets", shape["sets"])
    level_num = LEVEL_NUM.get(level, 1)
    by_id = {e["id"]: e for e in exercises}

    warm_pool = _pool(exercises, "stretch", "warmup")
    cool_pool = _pool(exercises, "stretch", "cooldown")
    cardio_pool = _pool(exercises, "cardio")
    out_days = []

    for i, d in enumerate(custom_days):
        # the wrapper is picked at random, fresh for every day (and the same on every reload)
        rng = random.Random(f"badhao-custom-day-{i}")

        warmup = [
            {"exercise_id": ex["id"], "name": ex["name"], "duration_seconds": STRETCH_SECONDS, "sets": 1}
            for ex in rng.sample(warm_pool, min(WARMUP_COUNT, len(warm_pool)))
        ]

        cardio_ex = rng.choice(cardio_pool) if cardio_pool else None
        cardio = (
            {"exercise_id": cardio_ex["id"], "name": cardio_ex["name"], "duration_min": cardio_min}
            if cardio_ex else None
        )

        main = []
        for it in d.get("exercises", []):
            ex = by_id.get(it.get("exercise_id"))
            if ex is None:
                continue
            # an applied review tweak overrides the numbers typed in the builder
            sets = int(applied["sets"]) if "sets" in applied else int(it.get("sets") or shape["sets"])
            item = {
                "exercise_id": ex["id"],
                "name": ex["name"],
                "pattern": ex["pattern"],
                "sets": sets,
                "rest_seconds": rest,
            }
            if ex["measure"] == "duration":
                item["duration_seconds"] = int(it.get("duration_seconds") or shape["hold"])
            else:
                item["reps"] = int(applied["reps"]) if "reps" in applied else int(it.get("reps") or reps_default)
            main.append(item)

        cooldown = [
            {"exercise_id": ex["id"], "name": ex["name"], "duration_seconds": STRETCH_SECONDS, "sets": 1}
            for ex in rng.sample(cool_pool, min(COOLDOWN_COUNT, len(cool_pool)))
        ]

        minutes = 1.5 + cardio_min + 1.5
        for m in main:
            work = m.get("duration_seconds", m.get("reps", 10) * 4)
            minutes += m["sets"] * (work + m["rest_seconds"]) / 60

        out_days.append({
            "day": i + 1,
            "focus": "custom",
            "title": (d.get("title") or "").strip() or f"My day {i + 1}",
            "estimated_min": round(minutes),
            "warmup": warmup,
            "cardio": cardio,
            "main": main,
            "core": [],
            "cooldown": cooldown,
        })

    return {
        "level": level,
        "goal": goal,
        "gender": profile.get("gender"),
        "days_per_week": len(out_days),
        "reps": reps_default,
        "rest_seconds": rest,
        "cardio_min": cardio_min,
        "split": ["custom"] * len(out_days),
        "core_mode": "custom",
        "mode": "custom",
        "tweaks": applied,
        "days": out_days,
    }


# =====================================================================
# Token Factory review: another model reads the week and says if it is feasible
# =====================================================================
REVIEW_MODEL = "glm5.3-flash"

REVIEW_PROMPT = """You are a strength coach reviewing one person's workout week before they start it.
You get their age, gender, goal, days per week, months of gym experience and their level,
then the week itself: each day's main lifts (sets x reps, rest), core work and cardio minutes.
Reply with JSON only, nothing else:
{{"verdict": "ok" | "too much" | "too little",
  "notes": ["<short note>", "<short note>", "<short note>"],
  "tweaks": {{"rest_seconds": <int 30-180>, "reps": <int 4-20>, "sets": <int 2-6>}}}}
Each note is one sentence under 20 words, specific to this week (for example the cardio time,
the rest time, or a day that looks heavy for the level). Do not invent injuries or medical
history and do not give medical advice.
Judge the work inside each planned day — sets x reps, rest, cardio, core — against the person's
level and experience. Do NOT use the number of days as a measure of the plan: people plan only
the days they can actually do, so a one-day or two-day plan is not "too little" by itself.
Say "too little" only when a single day's work is too easy for their level.
In "tweaks" put only the lifting knobs you would actually change (rest, reps, sets) — never cardio
time or stretches, those stay fixed. Leave out what you would not change; if the week is fine,
send an empty object."""


def plan_summary_text(profile: dict, plan_data: dict) -> str:
    lines = [
        f"age {profile.get('age')}, gender {profile.get('gender') or 'not said'}, "
        f"goal {profile.get('goal')}, {profile.get('days_per_week')} days a week, "
        f"{profile.get('experience_months')} months of gym experience, level {profile.get('level')}.",
        f"Plan: {plan_data.get('days_per_week')} days, {plan_data.get('reps')} reps per main set, "
        f"rest {plan_data.get('rest_seconds')} s, cardio {plan_data.get('cardio_min')} min a day.",
    ]
    for d in plan_data.get("days", []):
        main = "; ".join(
            f"{m['name']} {m['sets']}x{m.get('reps') or str(m.get('duration_seconds')) + 's'}"
            for m in d.get("main", [])
        )
        core = "; ".join(c["name"] for c in d.get("core", []))
        lines.append(f"Day {d['day']} ({d['title']}): {main}" + (f" | core: {core}" if core else ""))
    return "\n".join(lines)


def review_plan(profile: dict, plan_data: dict) -> dict:
    """Ask a Token Factory model (GLM-5.3 Flash) whether this week is feasible for this person."""
    from . import sarvam

    reply = sarvam.chat(
        [
            {"role": "system", "content": REVIEW_PROMPT},
            {"role": "user", "content": plan_summary_text(profile, plan_data)},
        ],
        model=REVIEW_MODEL,
        reasoning_effort="low",
        max_tokens=400,
    )
    data = _extract_json(reply)
    verdict = str(data.get("verdict", "")).strip().lower()
    if verdict not in ("ok", "too much", "too little"):
        verdict = "ok" if not verdict else verdict
    notes = [str(n).strip() for n in (data.get("notes") or []) if str(n).strip()][:4]
    return {
        "model": REVIEW_MODEL,
        "verdict": verdict,
        "notes": notes,
        "tweaks": clean_tweaks(data.get("tweaks")),
    }
