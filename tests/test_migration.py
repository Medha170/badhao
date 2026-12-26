"""A database made by v1 must open cleanly on the v2 code (timed sets)."""
from __future__ import annotations

import sqlite3

from app import db

V1_SCHEMA = """
CREATE TABLE exercises (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]', primary_muscles TEXT NOT NULL DEFAULT '[]',
    secondary_muscles TEXT NOT NULL DEFAULT '[]', equipment TEXT NOT NULL DEFAULT '',
    cues TEXT NOT NULL DEFAULT '[]', mistake TEXT NOT NULL DEFAULT '',
    youtube_query TEXT NOT NULL DEFAULT '', youtube_id TEXT
);
CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
    ended_at TEXT, note TEXT NOT NULL DEFAULT '');
CREATE TABLE sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, exercise_id TEXT NOT NULL,
    weight_kg REAL NOT NULL, reps INTEGER NOT NULL, rir INTEGER,
    source TEXT NOT NULL DEFAULT 'manual', logged_at TEXT NOT NULL
);
CREATE TABLE profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def test_a_v1_database_opens_on_v2_and_accepts_a_timed_set(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(V1_SCHEMA)
    conn.execute("INSERT INTO exercises (id, name) VALUES ('barbell-bench-press', 'Barbell Bench Press')")
    conn.execute("INSERT INTO sessions (started_at) VALUES ('2026-12-26T10:00:00+00:00')")
    conn.execute(
        "INSERT INTO sets (session_id, exercise_id, weight_kg, reps, logged_at) "
        "VALUES (1, 'barbell-bench-press', 60, 8, '2026-12-26T10:01:00+00:00')"
    )
    conn.commit()
    conn.close()

    c = db.connect(str(path))
    db.init_db(c)

    old = c.execute("SELECT reps, duration_seconds FROM sets").fetchone()
    assert old["reps"] == 8 and old["duration_seconds"] is None

    # reps is now nullable, so a timed set goes in
    c.execute(
        "INSERT INTO sets (session_id, exercise_id, weight_kg, reps, duration_seconds, source, logged_at) "
        "VALUES (1, 'plank', 0, NULL, 60, 'manual', '2026-12-26T10:02:00+00:00')"
    )
    c.commit()
    assert c.execute("SELECT measure FROM exercises WHERE id = 'plank'").fetchone()["measure"] == "duration"
    assert c.execute("SELECT COUNT(*) AS n FROM sets").fetchone()["n"] == 2
    c.close()
