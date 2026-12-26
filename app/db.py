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
    youtube_id        TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    note       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    exercise_id TEXT    NOT NULL REFERENCES exercises(id),
    weight_kg   REAL    NOT NULL,
    reps        INTEGER NOT NULL,
    rir         INTEGER,
    source      TEXT    NOT NULL DEFAULT 'manual',
    logged_at   TEXT    NOT NULL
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


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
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
        )
        for e in EXERCISES
    ]
    conn.executemany(
        """INSERT OR IGNORE INTO exercises
           (id, name, aliases, primary_muscles, secondary_muscles, equipment,
            cues, mistake, youtube_query, youtube_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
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
        "youtube_url": youtube_url(row["youtube_query"], row["youtube_id"]),
    }


def get_profile(conn: sqlite3.Connection) -> dict:
    out = dict(DEFAULT_PROFILE)
    for row in conn.execute("SELECT key, value FROM profile"):
        out[row["key"]] = row["value"]
    return {
        "body_weight_kg": float(out["body_weight_kg"]),
        "rest_seconds": int(out["rest_seconds"]),
    }
