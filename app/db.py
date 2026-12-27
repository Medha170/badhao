"""SQLite storage for Badhao: schema, connection, and the exercise seed."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

DEFAULT_DB = "data/badhao.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS exercises (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    aliases           TEXT NOT NULL DEFAULT '[]',
    primary_muscles   TEXT NOT NULL DEFAULT '[]',
    secondary_muscles TEXT NOT NULL DEFAULT '[]',
    equipment         TEXT NOT NULL DEFAULT '',
    cues              TEXT NOT NULL DEFAULT '[]',
    mistake           TEXT NOT NULL DEFAULT '',
    youtube_query     TEXT NOT NULL DEFAULT '',
    youtube_id        TEXT,
    measure           TEXT NOT NULL DEFAULT 'reps'   -- 'reps' or 'duration' (plank, holds)
);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    note       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sets (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id       INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    exercise_id      TEXT    NOT NULL REFERENCES exercises(id),
    weight_kg        REAL    NOT NULL DEFAULT 0,
    reps             INTEGER,          -- NULL for a timed set (plank, wall sit)
    duration_seconds INTEGER,          -- NULL for a rep set
    rir              INTEGER,
    source           TEXT    NOT NULL DEFAULT 'manual',
    logged_at        TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sets_session  ON sets(session_id);
CREATE INDEX IF NOT EXISTS idx_sets_exercise ON sets(exercise_id);

CREATE TABLE IF NOT EXISTS profile (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

DEFAULT_PROFILE = {"body_weight_kg": "70", "rest_seconds": "90"}


def db_path() -> str:
    """Path of the SQLite file. Tests point BADHAO_DB at a temp file."""
    return os.environ.get("BADHAO_DB", DEFAULT_DB)


def connect(path: str | None = None) -> sqlite3.Connection:
    p = path or db_path()
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> dict:
    return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring a database created by v1 up to the timed-set schema."""
    if "measure" not in _columns(conn, "exercises"):
        conn.execute("ALTER TABLE exercises ADD COLUMN measure TEXT NOT NULL DEFAULT 'reps'")

    set_cols = _columns(conn, "sets")
    if "duration_seconds" not in set_cols or set_cols["reps"]["notnull"] == 1:
        # rebuild sets so reps can be NULL for a timed set
        conn.executescript(
            """
            CREATE TABLE sets_new (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id       INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                exercise_id      TEXT    NOT NULL REFERENCES exercises(id),
                weight_kg        REAL    NOT NULL DEFAULT 0,
                reps             INTEGER,
                duration_seconds INTEGER,
                rir              INTEGER,
                source           TEXT    NOT NULL DEFAULT 'manual',
                logged_at        TEXT    NOT NULL
            );
            INSERT INTO sets_new (id, session_id, exercise_id, weight_kg, reps, duration_seconds,
                                  rir, source, logged_at)
                SELECT id, session_id, exercise_id, weight_kg, reps, NULL, rir, source, logged_at
                FROM sets;
            DROP TABLE sets;
            ALTER TABLE sets_new RENAME TO sets;
            CREATE INDEX IF NOT EXISTS idx_sets_session  ON sets(session_id);
            CREATE INDEX IF NOT EXISTS idx_sets_exercise ON sets(exercise_id);
            """
        )
    conn.commit()


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    seed_exercises(conn)
    conn.executemany(
        "INSERT OR IGNORE INTO profile(key, value) VALUES (?, ?)",
        list(DEFAULT_PROFILE.items()),
    )
    conn.commit()


def seed_exercises(conn: sqlite3.Connection) -> int:
    from .seed_data import EXERCISES

    rows = [
        (
            e["id"],
            e["name"],
            json.dumps(e.get("aliases", [])),
            json.dumps(e.get("primary", [])),
            json.dumps(e.get("secondary", [])),
            e.get("equipment", ""),
            json.dumps(e.get("cues", [])),
            e.get("mistake", ""),
            e.get("youtube_query", ""),
            e.get("youtube_id"),
            e.get("measure", "reps"),
        )
        for e in EXERCISES
    ]
    conn.executemany(
        """INSERT OR IGNORE INTO exercises
           (id, name, aliases, primary_muscles, secondary_muscles, equipment,
            cues, mistake, youtube_query, youtube_id, measure)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    # lifts that became timed after a row already existed (plank, wall sit ...)
    conn.executemany(
        "UPDATE exercises SET measure = ? WHERE id = ? AND measure != ?",
        [(e.get("measure", "reps"), e["id"], e.get("measure", "reps")) for e in EXERCISES],
    )
    conn.commit()
    return len(rows)


def youtube_url(query: str, video_id: str | None = None) -> str:
    """A hand-picked video if we have one, else a YouTube search link."""
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    from urllib.parse import quote_plus

    return f"https://www.youtube.com/results?search_query={quote_plus(query)}"


def exercise_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "aliases": json.loads(row["aliases"]),
        "primary_muscles": json.loads(row["primary_muscles"]),
        "secondary_muscles": json.loads(row["secondary_muscles"]),
        "equipment": row["equipment"],
        "cues": json.loads(row["cues"]),
        "mistake": row["mistake"],
        "measure": row["measure"],
        "youtube_url": youtube_url(row["youtube_query"], row["youtube_id"]),
    }


def set_profile(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        "INSERT INTO profile(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, "" if value is None else str(value)),
    )


def _opt_int(value):
    return int(value) if value not in (None, "") else None


def _opt_float(value):
    return float(value) if value not in (None, "") else None


def get_profile(conn: sqlite3.Connection) -> dict:
    out = dict(DEFAULT_PROFILE)
    for row in conn.execute("SELECT key, value FROM profile"):
        out[row["key"]] = row["value"]
    return {
        "body_weight_kg": float(out["body_weight_kg"]),
        "rest_seconds": int(out["rest_seconds"]),
        "age": _opt_int(out.get("age")),
        "height_cm": _opt_float(out.get("height_cm")),
        "goal": out.get("goal") or None,
        "days_per_week": _opt_int(out.get("days_per_week")),
        "experience_months": _opt_int(out.get("experience_months")),
        "level": out.get("level") or None,
        "level_reason": out.get("level_reason") or None,
        "level_source": out.get("level_source") or None,
    }
