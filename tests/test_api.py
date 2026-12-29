"""End-to-end tests for the Badhao API. Run: pytest -q"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import summary


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BADHAO_DB", str(tmp_path / "test.db"))
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_library_is_seeded_and_searchable(client):
    all_ex = client.get("/api/exercises").json()
    assert all_ex["count"] >= 35

    bench = client.get("/api/exercises", params={"q": "bench"}).json()
    ids = [e["id"] for e in bench["exercises"]]
    assert "barbell-bench-press" in ids

    # spoken alias matches too
    alias = client.get("/api/exercises", params={"q": "rdl"}).json()
    assert [e["id"] for e in alias["exercises"]] == ["romanian-deadlift"]


def test_exercise_detail_has_cues_and_a_video_link(client):
    ex = client.get("/api/exercises/barbell-back-squat").json()
    assert ex["name"] == "Barbell Back Squat"
    assert len(ex["cues"]) == 3
    assert "quads" in ex["primary_muscles"]
    assert ex["youtube_url"].startswith("https://www.youtube.com/")
    assert client.get("/api/exercises/not-a-lift").status_code == 404


def test_logging_a_session_and_the_summary_maths(client):
    sid = client.post("/api/sessions", json={"note": "push day"}).json()["id"]

    first = client.post(
        f"/api/sessions/{sid}/sets",
        json={"exercise_id": "barbell-bench-press", "weight_kg": 60, "reps": 8},
    ).json()
    assert first["is_pr"] is True
    assert first["previous_best_kg"] is None

    client.post(f"/api/sessions/{sid}/sets",
                json={"exercise_id": "barbell-bench-press", "weight_kg": 60, "reps": 8})
    client.post(f"/api/sessions/{sid}/sets",
                json={"exercise_id": "barbell-bench-press", "weight_kg": 65, "reps": 6})

    s = client.post(f"/api/sessions/{sid}/finish").json()
    assert s["sets"] == 3
    assert s["exercises"] == 1
    # 60*8 + 60*8 + 65*6 = 480 + 480 + 390 = 1350
    assert s["tonnage_kg"] == 1350.0
    assert s["kcal_is_estimate"] is True
    assert [p["exercise_id"] for p in s["prs"]] == ["barbell-bench-press"]
    assert s["per_exercise"][0]["best_weight_kg"] == 65.0

    # the session is readable back with its sets
    got = client.get(f"/api/sessions/{sid}").json()
    assert len(got["sets"]) == 3
    assert got["sets"][0]["exercise_name"] == "Barbell Bench Press"


def test_pr_is_judged_against_earlier_sessions(client):
    s1 = client.post("/api/sessions", json={}).json()["id"]
    client.post(f"/api/sessions/{s1}/sets",
                json={"exercise_id": "barbell-back-squat", "weight_kg": 80, "reps": 5})
    client.post(f"/api/sessions/{s1}/finish")

    s2 = client.post("/api/sessions", json={}).json()["id"]
    same = client.post(f"/api/sessions/{s2}/sets",
                       json={"exercise_id": "barbell-back-squat", "weight_kg": 80, "reps": 5}).json()
    assert same["is_pr"] is False
    assert same["previous_best_kg"] == 80.0

    heavier = client.post(f"/api/sessions/{s2}/sets",
                          json={"exercise_id": "barbell-back-squat", "weight_kg": 85, "reps": 5}).json()
    assert heavier["is_pr"] is True
    assert heavier["previous_best_kg"] == 80.0

    s = client.post(f"/api/sessions/{s2}/finish").json()
    assert s["prs"][0]["weight_kg"] == 85.0
    assert s["prs"][0]["previous_best_kg"] == 80.0


def test_bad_input_is_rejected(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    bad_ex = client.post(f"/api/sessions/{sid}/sets",
                         json={"exercise_id": "no-such-lift", "weight_kg": 20, "reps": 5})
    assert bad_ex.status_code == 404
    zero_reps = client.post(f"/api/sessions/{sid}/sets",
                            json={"exercise_id": "push-up", "weight_kg": 0, "reps": 0})
    assert zero_reps.status_code == 422
    assert client.get("/api/sessions/9999").status_code == 404


def test_deleting_a_set(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    set_id = client.post(f"/api/sessions/{sid}/sets",
                         json={"exercise_id": "plank", "weight_kg": 0, "reps": 1}).json()["set"]["id"]
    assert client.delete(f"/api/sets/{set_id}").status_code == 204
    assert client.delete(f"/api/sets/{set_id}").status_code == 404
    assert client.get(f"/api/sessions/{sid}").json()["sets"] == []


def test_profile_drives_the_calorie_estimate(client):
    p = client.get("/api/profile").json()
    assert p["body_weight_kg"] == 70.0 and p["rest_seconds"] == 90
    assert p["level"] is None  # no plan inputs yet
    assert client.put("/api/profile", json={"body_weight_kg": 55}).json()["body_weight_kg"] == 55.0


def test_calorie_estimate_formula():
    # MET 5.0 x 70 kg x 1 hour = 350 kcal
    assert summary.estimate_kcal(60, 70) == 350
    assert summary.estimate_kcal(60, 90) == 450
    assert summary.estimate_kcal(0, 70) == 0


def test_phone_ui_is_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "BADHAO" in page.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


def test_a_user_can_add_a_lift_and_voice_logging_matches_it(client):
    from app.voice import parse_rules

    r = client.post("/api/exercises", json={
        "name": "Cable Chest Press",
        "primary_muscles": ["chest", "triceps"],
        "equipment": "cable machine",
        "cues": ["Sit tall", "Press forward", "Come back slowly"],
        "mistake": "Leaning back",
    })
    assert r.status_code == 201
    ex = r.json()
    assert ex["id"] == "cable-chest-press"
    assert ex["cues"] == ["Sit tall", "Press forward", "Come back slowly"]
    assert ex["youtube_url"].startswith("https://www.youtube.com/results?search_query=")

    assert client.post("/api/exercises", json={"name": "Cable Chest Press"}).status_code == 409

    found = client.get("/api/exercises", params={"q": "cable chest"}).json()
    assert [e["id"] for e in found["exercises"]] == ["cable-chest-press"]

    library = client.get("/api/exercises").json()["exercises"]
    sets = parse_rules("aaj cable chest press 20 kg 3 sets of 12", library)
    assert sets[0]["exercise_id"] == "cable-chest-press"
    assert (sets[0]["weight_kg"], sets[0]["reps"], sets[0]["sets"]) == (20.0, 12, 3)


def test_a_timed_set_is_logged_in_seconds_and_not_counted_as_tonnage(client):
    sid = client.post("/api/sessions", json={}).json()["id"]

    r = client.post(f"/api/sessions/{sid}/sets",
                    json={"exercise_id": "plank", "duration_seconds": 60})
    assert r.status_code == 201
    logged = r.json()["set"]
    assert logged["duration_seconds"] == 60
    assert logged["reps"] is None
    assert logged["weight_kg"] == 0

    client.post(f"/api/sessions/{sid}/sets",
                json={"exercise_id": "plank", "duration_seconds": 45})
    client.post(f"/api/sessions/{sid}/sets",
                json={"exercise_id": "barbell-bench-press", "weight_kg": 50, "reps": 10})

    s = client.post(f"/api/sessions/{sid}/finish").json()
    assert s["sets"] == 3
    assert s["time_seconds"] == 105
    assert s["tonnage_kg"] == 500.0  # only the rep set counts
    plank = next(e for e in s["per_exercise"] if e["exercise_id"] == "plank")
    assert plank["time_seconds"] == 105
    assert plank["best_duration_seconds"] == 60


def test_a_longer_hold_is_a_timed_pr(client):
    s1 = client.post("/api/sessions", json={}).json()["id"]
    client.post(f"/api/sessions/{s1}/sets", json={"exercise_id": "plank", "duration_seconds": 60})
    client.post(f"/api/sessions/{s1}/finish")

    s2 = client.post("/api/sessions", json={}).json()["id"]
    client.post(f"/api/sessions/{s2}/sets", json={"exercise_id": "plank", "duration_seconds": 90})
    s = client.post(f"/api/sessions/{s2}/finish").json()
    assert s["prs"][0]["exercise_id"] == "plank"
    assert s["prs"][0]["duration_seconds"] == 90
    assert s["prs"][0]["previous_best_seconds"] == 60


def test_a_set_needs_reps_or_duration_but_not_both(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    neither = client.post(f"/api/sessions/{sid}/sets", json={"exercise_id": "plank"})
    assert neither.status_code == 422
    both = client.post(f"/api/sessions/{sid}/sets",
                       json={"exercise_id": "plank", "reps": 10, "duration_seconds": 60})
    assert both.status_code == 422


def test_library_says_which_lifts_are_timed(client):
    all_ex = client.get("/api/exercises").json()["exercises"]
    timed = {e["id"] for e in all_ex if e["measure"] == "duration"}
    assert {"plank", "side-plank", "wall-sit", "hollow-hold"} <= timed
    assert next(e for e in all_ex if e["id"] == "barbell-bench-press")["measure"] == "reps"


def test_translate_exercise_uses_mayura_and_caches(client, monkeypatch):
    from app import sarvam

    calls = []

    def fake(text, target, source="en-IN"):
        calls.append(target)
        return f"[{target}] {text}"

    monkeypatch.setattr(sarvam, "translate", fake)
    r = client.post("/api/exercises/barbell-bench-press/translate", json={"language_code": "hi-IN"})
    assert r.status_code == 200
    body = r.json()
    assert body["language_code"] == "hi-IN"
    assert body["cues"][0] == "[hi-IN] Grip just outside shoulder width, wrists stacked over elbows"
    assert body["mistake"].startswith("[hi-IN]")
    assert calls == ["hi-IN"] * 4  # three cues + the commonest mistake

    again = client.post("/api/exercises/barbell-bench-press/translate", json={"language_code": "hi-IN"})
    assert again.json() == body
    assert len(calls) == 4  # served from the cache the second time


def test_translate_to_english_calls_nothing(client, monkeypatch):
    from app import sarvam

    monkeypatch.setattr(sarvam, "translate", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not call Mayura")))
    body = client.post("/api/exercises/plank/translate", json={"language_code": "en-IN"}).json()
    assert body["cues"][0].startswith("Elbows under the shoulders")


def test_translate_rejects_a_language_mayura_does_not_cover(client):
    r = client.post("/api/exercises/plank/translate", json={"language_code": "fr-FR"})
    assert r.status_code == 400


def test_translate_reports_a_mayura_failure(client, monkeypatch):
    from app import sarvam

    def boom(*a, **k):
        raise sarvam.SarvamError(403, "invalid_api_key_error", "bad key")

    monkeypatch.setattr(sarvam, "translate", boom)
    r = client.post("/api/exercises/lat-pulldown/translate", json={"language_code": "ta-IN"})
    assert r.status_code == 502
    assert "Mayura failed" in r.json()["detail"]


def test_cardio_machines_are_in_the_library(client):
    for term, lift in [("treadmill", "treadmill"), ("cycle", "stationary-bike"),
                       ("rowing", "rowing-machine"), ("elliptical", "elliptical")]:
        hits = client.get("/api/exercises", params={"q": term}).json()["exercises"]
        assert lift in [h["id"] for h in hits], term
    ex = client.get("/api/exercises/treadmill").json()
    assert ex["measure"] == "duration"
    assert len(ex["cues"]) == 3


def test_pwa_files_are_served(client):
    page = client.get("/").text
    assert 'rel="manifest"' in page

    m = client.get("/manifest.webmanifest")
    assert m.status_code == 200
    assert "manifest+json" in m.headers["content-type"]
    body = m.json()
    assert body["short_name"] == "Badhao" and body["display"] == "standalone"
    assert len(body["icons"]) == 3 and all(i["src"].startswith("/static/") for i in body["icons"])

    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/icon-192.png").status_code == 200
    assert client.get("/static/icon-512.png").status_code == 200
    links = client.get("/.well-known/assetlinks.json")   # added after PWABuilder signed the APK
    assert links.status_code == 200
    assert links.json()[0]["target"]["package_name"].startswith("com.")


def test_autofill_fills_the_lift_form_with_a_tool_call(client, monkeypatch):
    from app import sarvam

    seen = {}

    def fake_tool(messages, tools, tool_choice=None, **kw):
        seen["tools"] = tools
        seen["choice"] = tool_choice
        return {"aliases": ["cable fly"], "primary_muscles": ["chest"], "secondary_muscles": ["front delts"],
                "equipment": "cable machine", "cues": ["Elbows slightly bent", "Squeeze at the front", "Come back slowly"],
                "mistake": "Swinging the body", "measure": "reps"}

    monkeypatch.setattr(sarvam, "chat_tool", fake_tool)
    r = client.post("/api/exercises/autofill", json={"name": "Cable Chest Press"})
    assert r.status_code == 200
    body = r.json()
    assert body["primary_muscles"] == ["chest"] and body["equipment"] == "cable machine"
    assert len(body["cues"]) == 3 and body["mistake"] == "Swinging the body"
    assert seen["tools"][0]["function"]["name"] == "fill_exercise"
    assert seen["choice"]["function"]["name"] == "fill_exercise"


def test_autofill_reports_a_model_failure(client, monkeypatch):
    from app import sarvam

    def boom(*a, **k):
        raise sarvam.SarvamError(500, "internal", "nope")

    monkeypatch.setattr(sarvam, "chat_tool", boom)
    r = client.post("/api/exercises/autofill", json={"name": "Cable Chest Press"})
    assert r.status_code == 502
