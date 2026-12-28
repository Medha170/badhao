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
    measure           TEXT NOT NULL DEFAULT 'reps',  -- 'reps' or 'duration' (plank, holds)
    kind              TEXT NOT NULL DEFAULT 'lift',  -- 'lift' | 'stretch' | 'cardio'
    pattern           TEXT NOT NULL DEFAULT '',      -- push, pull, squat, hinge, core, arms, shoulders, calves, carry
    min_level         INTEGER NOT NULL DEFAULT 1,    -- 1 beginner-friendly, 2 intermediate, 3 advanced
    phase             TEXT NOT NULL DEFAULT ''       -- for stretches: 'warmup' | 'cooldown'
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL DEFAULT 0,  -- 0 = anonymous (before signing in)
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    note       TEXT NOT NULL DEFAULT '',
    plan       TEXT NOT NULL DEFAULT ''   -- JSON: the planned exercises for this session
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
    user_id INTEGER NOT NULL DEFAULT 0,   -- 0 = anonymous
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
"""

DEFAULT_PROFILE = {"body_weight_kg": "70", "rest_seconds": "90"}


def db_path() -> str:
    """Path of the SQLite file. Tests point BADHAO_DB at a temp file."""
    return os.environ.get("BADHAO_DB", DEFAULT_DB)


class BadhaoConn(sqlite3.Connection):
    """A connection that remembers whose request it is serving (0 = anonymous)."""

    user_id: int = 0


def connect(path: str | None = None) -> sqlite3.Connection:
    p = path or db_path()
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False, factory=BadhaoConn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def who(conn: sqlite3.Connection) -> int:
    """The user id this connection is acting for (0 when nobody is signed in)."""
    return getattr(conn, "user_id", 0) or 0


def _columns(conn: sqlite3.Connection, table: str) -> dict:
    return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring a database created by v1 up to the timed-set schema."""
    ex_cols = _columns(conn, "exercises")
    if "measure" not in ex_cols:
        conn.execute("ALTER TABLE exercises ADD COLUMN measure TEXT NOT NULL DEFAULT 'reps'")
    for column, ddl in (
        ("kind", "TEXT NOT NULL DEFAULT 'lift'"),
        ("pattern", "TEXT NOT NULL DEFAULT ''"),
        ("min_level", "INTEGER NOT NULL DEFAULT 1"),
        ("phase", "TEXT NOT NULL DEFAULT ''"),
    ):
        if column not in ex_cols:
            conn.execute(f"ALTER TABLE exercises ADD COLUMN {column} {ddl}")

    if "plan" not in _columns(conn, "sessions"):
        conn.execute("ALTER TABLE sessions ADD COLUMN plan TEXT NOT NULL DEFAULT ''")
    if "user_id" not in _columns(conn, "sessions"):
        conn.execute("ALTER TABLE sessions ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")

    if "user_id" not in _columns(conn, "profile"):
        # rebuild profile so each user has their own key/value rows
        conn.executescript(
            """
            CREATE TABLE profile_new (
                user_id INTEGER NOT NULL DEFAULT 0,
                key     TEXT NOT NULL,
                value   TEXT NOT NULL,
                PRIMARY KEY (user_id, key)
            );
            INSERT INTO profile_new (user_id, key, value) SELECT 0, key, value FROM profile;
            DROP TABLE profile;
            ALTER TABLE profile_new RENAME TO profile;
            """
        )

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
        "INSERT OR IGNORE INTO profile(user_id, key, value) VALUES (0, ?, ?)",
        list(DEFAULT_PROFILE.items()),
    )
    conn.commit()


def _tags(e: dict) -> tuple[str, str, int, str]:
    """(kind, pattern, min_level, phase) for a seed exercise."""
    from .seed_data import TAGS

    if e.get("kind"):
        return (e["kind"], e.get("pattern", ""), e.get("min_level", 1), e.get("phase", ""))
    pattern, level = TAGS.get(e["id"], ("", 1))
    kind = "cardio" if pattern == "cardio" else "lift"
    return (kind, pattern, level, "")


def seed_exercises(conn: sqlite3.Connection) -> int:
    from .seed_data import EXERCISES

    rows = []
    for e in EXERCISES:
        kind, pattern, level, phase = _tags(e)
        rows.append((
            e["id"], e["name"], json.dumps(e.get("aliases", [])),
            json.dumps(e.get("primary", [])), json.dumps(e.get("secondary", [])),
            e.get("equipment", ""), json.dumps(e.get("cues", [])), e.get("mistake", ""),
            e.get("youtube_query", ""), e.get("youtube_id"), e.get("measure", "reps"),
            kind, pattern, level, phase,
        ))
    conn.executemany(
        """INSERT OR IGNORE INTO exercises
           (id, name, aliases, primary_muscles, secondary_muscles, equipment,
            cues, mistake, youtube_query, youtube_id, measure,
            kind, pattern, min_level, phase)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    # rows that already existed keep their data but take the seed's tags
    conn.executemany(
        """UPDATE exercises SET measure = ?, kind = ?, pattern = ?, min_level = ?, phase = ?
           WHERE id = ?""",
        [(r[10], r[11], r[12], r[13], r[14], r[0]) for r in rows],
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
        "kind": row["kind"],
        "pattern": row["pattern"],
        "min_level": row["min_level"],
        "phase": row["phase"],
        "youtube_url": youtube_url(row["youtube_query"], row["youtube_id"]),
    }


def set_profile(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        "INSERT INTO profile(user_id, key, value) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
        (who(conn), key, "" if value is None else str(value)),
    )


def _opt_int(value):
    return int(value) if value not in (None, "") else None


def _opt_float(value):
    return float(value) if value not in (None, "") else None


def _opt_json(value):
    """A JSON value stored as text in the profile table."""
    if value in (None, ""):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def get_profile(conn: sqlite3.Connection) -> dict:
    out = dict(DEFAULT_PROFILE)
    for row in conn.execute("SELECT key, value FROM profile WHERE user_id = ?", (who(conn),)):
        out[row["key"]] = row["value"]
    return {
        "body_weight_kg": float(out["body_weight_kg"]),
        "rest_seconds": int(out["rest_seconds"]),
        "age": _opt_int(out.get("age")),
        "height_cm": _opt_float(out.get("height_cm")),
        "goal": out.get("goal") or None,
        "days_per_week": _opt_int(out.get("days_per_week")),
        "experience_months": _opt_int(out.get("experience_months")),
        "gender": out.get("gender") or None,
        "level": out.get("level") or None,
        "level_reason": out.get("level_reason") or None,
        "level_source": out.get("level_source") or None,
        "core_mode": out.get("core_mode") or "daily",
        "plan_split": _opt_json(out.get("plan_split")),
        "plan_mode": out.get("plan_mode") or "generated",
        "custom_plan": _opt_json(out.get("custom_plan")) or [],
        "plan_tweaks": _opt_json(out.get("plan_tweaks")) or {},
    }
