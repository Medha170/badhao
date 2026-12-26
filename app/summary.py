"""The maths behind a session summary: tonnage, PRs and estimated calories.

Everything here is plain arithmetic on the logged sets, except the calorie
number, which is an estimate from the MET formula and is always labelled so.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

# MET for resistance training, moderate-to-vigorous effort
# (Compendium of Physical Activities: "resistance training, vigorous" = 6.0,
#  "light or moderate" = 3.5). We take the middle and call it an estimate.
MET_RESISTANCE = 5.0


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def duration_minutes(session: sqlite3.Row, now: datetime | None = None) -> float:
    start = parse_ts(session["started_at"])
    end = parse_ts(session["ended_at"]) if session["ended_at"] else (now or datetime.now(timezone.utc))
    return max(0.0, (end - start).total_seconds() / 60.0)


def estimate_kcal(duration_min: float, body_weight_kg: float) -> int:
    """kcal = MET x body weight (kg) x hours. An estimate, not a measurement."""
    return round(MET_RESISTANCE * body_weight_kg * (duration_min / 60.0))


def previous_best(conn: sqlite3.Connection, exercise_id: str, before_iso: str) -> float | None:
    row = conn.execute(
        """SELECT MAX(weight_kg) AS best FROM sets
           WHERE exercise_id = ? AND logged_at < ?""",
        (exercise_id, before_iso),
    ).fetchone()
    return row["best"]


def session_summary(
    conn: sqlite3.Connection,
    session: sqlite3.Row,
    body_weight_kg: float,
    now: datetime | None = None,
) -> dict:
    sid = session["id"]
    rows = conn.execute(
        """SELECT s.*, e.name AS exercise_name
           FROM sets s JOIN exercises e ON e.id = s.exercise_id
           WHERE s.session_id = ?
           ORDER BY s.id""",
        (sid,),
    ).fetchall()

    per_exercise: dict[str, dict] = {}
    tonnage = 0.0
    time_seconds = 0
    for r in rows:
        slot = per_exercise.setdefault(
            r["exercise_id"],
            {
                "exercise_id": r["exercise_id"],
                "name": r["exercise_name"],
                "sets": 0,
                "tonnage_kg": 0.0,
                "time_seconds": 0,
                "best_weight_kg": 0.0,
                "best_duration_seconds": 0,
            },
        )
        slot["sets"] += 1
        if r["reps"] is not None:  # a rep set: weight x reps counts toward tonnage
            volume = r["weight_kg"] * r["reps"]
            tonnage += volume
            slot["tonnage_kg"] += volume
            slot["best_weight_kg"] = max(slot["best_weight_kg"], r["weight_kg"])
        if r["duration_seconds"]:  # a timed set: seconds under tension
            time_seconds += r["duration_seconds"]
            slot["time_seconds"] += r["duration_seconds"]
            slot["best_duration_seconds"] = max(
                slot["best_duration_seconds"], r["duration_seconds"]
            )

    # A PR = this session beats the best logged for the lift in any earlier session:
    # heaviest weight for a rep set, longest hold for a timed lift.
    prs = []
    for ex in per_exercise.values():
        timed = ex["best_duration_seconds"] > 0 and ex["best_weight_kg"] == 0
        if timed:
            best_before = conn.execute(
                """SELECT MAX(duration_seconds) AS best FROM sets
                   WHERE exercise_id = ? AND session_id != ?""",
                (ex["exercise_id"], sid),
            ).fetchone()["best"]
            if best_before is None or ex["best_duration_seconds"] > best_before:
                prs.append(
                    {
                        "exercise_id": ex["exercise_id"],
                        "name": ex["name"],
                        "weight_kg": None,
                        "duration_seconds": ex["best_duration_seconds"],
                        "previous_best_kg": None,
                        "previous_best_seconds": best_before,
                    }
                )
        else:
            best_before = conn.execute(
                """SELECT MAX(weight_kg) AS best FROM sets
                   WHERE exercise_id = ? AND session_id != ? AND reps IS NOT NULL""",
                (ex["exercise_id"], sid),
            ).fetchone()["best"]
            if best_before is None or ex["best_weight_kg"] > best_before:
                prs.append(
                    {
                        "exercise_id": ex["exercise_id"],
                        "name": ex["name"],
                        "weight_kg": ex["best_weight_kg"],
                        "duration_seconds": None,
                        "previous_best_kg": best_before,
                        "previous_best_seconds": None,
                    }
                )

    minutes = duration_minutes(session, now)
    for ex in per_exercise.values():
        ex["tonnage_kg"] = round(ex["tonnage_kg"], 1)

    return {
        "session_id": sid,
        "started_at": session["started_at"],
        "ended_at": session["ended_at"],
        "duration_min": round(minutes, 1),
        "sets": len(rows),
        "exercises": len(per_exercise),
        "tonnage_kg": round(tonnage, 1),
        "time_seconds": time_seconds,
        "est_kcal": estimate_kcal(minutes, body_weight_kg),
        "kcal_is_estimate": True,
        "prs": prs,
        "per_exercise": list(per_exercise.values()),
    }
