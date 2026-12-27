"""Voice logging: the rules parser and the /api/voice/* endpoints."""
from __future__ import annotations

import pytest

from app.voice import normalise, parse_rules

EXERCISES = [
    {"id": "barbell-bench-press", "name": "Barbell Bench Press",
     "aliases": ["bench press", "bench", "flat bench"]},
    {"id": "barbell-back-squat", "name": "Barbell Back Squat",
     "aliases": ["squat", "back squat"]},
    {"id": "romanian-deadlift", "name": "Romanian Deadlift", "aliases": ["rdl"]},
    {"id": "push-up", "name": "Push-Up", "aliases": ["push up", "push ups"]},
]


def one(text):
    sets = parse_rules(text, EXERCISES)
    assert len(sets) == 1, sets
    return sets[0]


def test_plain_sentence():
    s = one("aaj bench press 60 kg 3 sets of 8")
    assert (s["exercise_id"], s["weight_kg"], s["reps"], s["sets"]) == (
        "barbell-bench-press", 60.0, 8, 3)
    assert s["missing"] == []


def test_sets_and_reps_written_as_5x5():
    s = one("squat 80 kg 5x5")
    assert (s["weight_kg"], s["reps"], s["sets"]) == (80.0, 5, 5)


def test_hindi_number_words():
    s = one("bench press 60 kilo teen set aath")
    assert (s["weight_kg"], s["reps"], s["sets"]) == (60.0, 8, 3)


def test_numbers_before_the_lift_name():
    s = one("3 sets of 10 push ups")
    assert (s["exercise_id"], s["reps"], s["sets"]) == ("push-up", 10, 3)
    assert s["missing"] == ["weight"]


def test_two_lifts_in_one_sentence():
    sets = parse_rules("bench 60 kg 3 sets of 8 aur squat 80 kg 5x5", EXERCISES)
    assert [(s["exercise_id"], s["weight_kg"], s["reps"], s["sets"]) for s in sets] == [
        ("barbell-bench-press", 60.0, 8, 3),
        ("barbell-back-squat", 80.0, 5, 5),
    ]


def test_sentence_with_no_lift():
    assert parse_rules("aaj bahut maza aaya", EXERCISES) == []


def test_normalise_units():
    assert normalise("60 Kgs, 3 Sets of 8 Reps") == "60 kg 3 set of 8 rep"


# ------------------------------------------------------------------ endpoints
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BADHAO_DB", str(tmp_path / "voice.db"))
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c


def test_voice_parse_returns_sets_to_confirm(client, monkeypatch):
    from app import sarvam

    monkeypatch.setattr(
        sarvam, "transcribe",
        lambda *a, **k: {"transcript": "aaj bench press 60 kg 3 sets of 8", "language_code": "hi-IN"},
    )
    r = client.post("/api/voice/parse", files={"file": ("set.webm", b"fake-audio", "audio/webm")})
    assert r.status_code == 200
    body = r.json()
    assert body["parser"] == "rules"
    assert body["transcript"].startswith("aaj bench")
    assert body["sets"] == [{
        "exercise_id": "barbell-bench-press",
        "exercise_name": "Barbell Bench Press",
        "weight_kg": 60.0,
        "reps": 8,
        "duration_seconds": None,
        "sets": 3,
        "missing": [],
    }]


def test_voice_parse_with_no_lift_returns_empty(client, monkeypatch):
    from app import sarvam

    monkeypatch.setattr(sarvam, "transcribe",
                        lambda *a, **k: {"transcript": "aaj bahut maza aaya", "language_code": "hi-IN"})
    body = client.post("/api/voice/parse",
                       files={"file": ("set.webm", b"fake-audio", "audio/webm")}).json()
    assert body["sets"] == []
    assert body["parser"] == "none"


def test_voice_parse_reports_a_sarvam_failure(client, monkeypatch):
    from app import sarvam

    def boom(*a, **k):
        raise sarvam.SarvamError(403, "invalid_api_key_error", "bad key")

    monkeypatch.setattr(sarvam, "transcribe", boom)
    r = client.post("/api/voice/parse", files={"file": ("set.webm", b"x", "audio/webm")})
    assert r.status_code == 502
    assert "Saaras failed" in r.json()["detail"]


def test_speak_returns_wav(client, monkeypatch):
    from app import sarvam

    monkeypatch.setattr(sarvam, "speak", lambda *a, **k: b"RIFFfakewav")
    r = client.post("/api/speak", json={"text": "Brace your core"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/wav")
    assert r.content == b"RIFFfakewav"


def test_speak_reports_a_sarvam_failure(client, monkeypatch):
    from app import sarvam

    def boom(*a, **k):
        raise sarvam.SarvamError(402, "insufficient_quota_error", "no credits")

    monkeypatch.setattr(sarvam, "speak", boom)
    r = client.post("/api/speak", json={"text": "hi"})
    assert r.status_code == 502
    assert "Bulbul failed" in r.json()["detail"]


def test_hinglish_transcript_from_a_real_session():
    """The sentence that went to the 105B fallback: a lift the library was missing."""
    from app.seed_data import EXERCISES as SEED

    exercises = [{"id": e["id"], "name": e["name"], "aliases": e.get("aliases", [])} for e in SEED]
    sets = parse_rules("मैंने आज dumbbell chest press किए 7.5 kg के dumbbell से 3 * 12 reps.", exercises)
    assert len(sets) == 1
    s = sets[0]
    assert (s["exercise_id"], s["weight_kg"], s["reps"], s["sets"]) == (
        "dumbbell-bench-press", 7.5, 12, 3)
    assert s["missing"] == []


def test_speak_is_cached_for_repeated_phrases(client, monkeypatch):
    from app import sarvam

    calls = []
    monkeypatch.setattr(sarvam, "speak", lambda *a, **k: (calls.append(1), b"RIFFwav")[1])
    r1 = client.post("/api/speak", json={"text": "Rest over. Ek aur set."})
    r2 = client.post("/api/speak", json={"text": "Rest over. Ek aur set."})
    assert r1.status_code == r2.status_code == 200
    assert r1.content == r2.content == b"RIFFwav"
    assert len(calls) == 1  # Bulbul was paid for the line once, not twice


def test_plural_lift_names_match_the_same_lift():
    """'lat pulldowns' used to fall through to the 105B fallback."""
    from app.seed_data import EXERCISES as SEED

    exercises = [{"id": e["id"], "name": e["name"], "aliases": e.get("aliases", [])} for e in SEED]
    sets = parse_rules("aaj lat pulldowns 45 kg 3 sets of 10", exercises)
    assert len(sets) == 1
    assert (sets[0]["exercise_id"], sets[0]["weight_kg"], sets[0]["reps"], sets[0]["sets"]) == (
        "lat-pulldown", 45.0, 10, 3)
    assert parse_rules("bench presses 60 kg 3 sets of 8", exercises)[0]["exercise_id"] == "barbell-bench-press"
    assert parse_rules("squats 80 kg 5x5", exercises)[0]["exercise_id"] == "barbell-back-squat"


def test_timed_holds_are_read_in_seconds_and_minutes():
    from app.seed_data import EXERCISES as SEED

    exercises = [{"id": e["id"], "name": e["name"], "aliases": e.get("aliases", []),
                  "measure": e.get("measure", "reps")} for e in SEED]
    plank = parse_rules("aaj plank 60 seconds", exercises)[0]
    assert (plank["exercise_id"], plank["duration_seconds"], plank["reps"], plank["sets"]) == (
        "plank", 60, None, 1)
    wall = parse_rules("wall sit 2 minutes", exercises)[0]
    assert (wall["exercise_id"], wall["duration_seconds"]) == ("wall-sit", 120)
    bare = parse_rules("hollow hold 30", exercises)[0]
    assert bare["duration_seconds"] == 30  # a bare number on a timed lift is seconds
    assert parse_rules("plank 3 sets of 45 seconds", exercises)[0]["sets"] == 3


def test_cardio_minutes_become_seconds():
    from app.seed_data import EXERCISES as SEED

    exercises = [{"id": e["id"], "name": e["name"], "aliases": e.get("aliases", []),
                  "measure": e.get("measure", "reps")} for e in SEED]
    s = parse_rules("treadmill 20 minutes", exercises)[0]
    assert (s["exercise_id"], s["duration_seconds"], s["reps"], s["sets"]) == ("treadmill", 1200, None, 1)
    s2 = parse_rules("aaj 15 min cycling", exercises)[0]
    assert (s2["exercise_id"], s2["duration_seconds"]) == ("stationary-bike", 900)
