"""Substep 1 of the smart plan: the level rules and the profile endpoint."""
from __future__ import annotations

import pytest

from app.plan import level_by_rules


def prof(exp, days, age=25, **kw):
    return {"experience_months": exp, "days_per_week": days, "age": age, **kw}


def test_experience_sets_the_base_level():
    assert level_by_rules(prof(3, 4))["level"] == "beginner"
    assert level_by_rules(prof(12, 4))["level"] == "intermediate"
    assert level_by_rules(prof(30, 4))["level"] == "advanced"


def test_fewer_days_a_week_caps_the_level():
    assert level_by_rules(prof(30, 2))["level"] == "intermediate"
    assert level_by_rules(prof(12, 1))["level"] == "beginner"


def test_over_fifty_with_under_a_year_is_beginner():
    assert level_by_rules(prof(8, 4, age=55))["level"] == "beginner"
    assert level_by_rules(prof(24, 4, age=55))["level"] == "advanced"


def test_the_reason_is_human_readable():
    r = level_by_rules(prof(3, 4))
    assert "3 months of training" in r["reason"]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BADHAO_DB", str(tmp_path / "plan.db"))
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def test_saving_plan_inputs_computes_the_level(client):
    r = client.put("/api/profile", json={
        "age": 22, "height_cm": 165, "body_weight_kg": 58, "goal": "muscle_gain",
        "days_per_week": 4, "experience_months": 3,
    })
    assert r.status_code == 200
    p = r.json()
    assert p["level"] == "beginner"
    assert p["level_source"] == "rules"
    assert "3 months of training" in p["level_reason"]
    assert p["goal"] == "muscle_gain"

    # the level is remembered on the next read
    assert client.get("/api/profile").json()["level"] == "beginner"

    # editing the experience re-buckets
    p2 = client.put("/api/profile", json={"experience_months": 30}).json()
    assert p2["level"] == "advanced"


def test_bad_plan_input_is_rejected(client):
    assert client.put("/api/profile", json={"days_per_week": 9}).status_code == 422
    assert client.put("/api/profile", json={"goal": "become_rich"}).status_code == 422


def test_105b_can_override_the_rule(client, monkeypatch):
    from app import sarvam

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(
        sarvam, "chat",
        lambda *a, **k: '{"level": "intermediate", "reason": "Active sport background, 3 days suits a step up."}',
    )
    p = client.put("/api/profile", json={
        "age": 22, "height_cm": 165, "body_weight_kg": 58, "goal": "muscle_gain",
        "days_per_week": 4, "experience_months": 3,
    }).json()
    assert p["level"] == "intermediate"
    assert p["level_source"] == "sarvam-105b"
    assert "Active sport" in p["level_reason"]


def test_a_failed_override_keeps_the_rule(client, monkeypatch):
    from app import sarvam

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")

    def boom(*a, **k):
        raise sarvam.SarvamError(500, "server_error", "down")

    monkeypatch.setattr(sarvam, "chat", boom)
    p = client.put("/api/profile", json={
        "days_per_week": 4, "experience_months": 3, "age": 22, "goal": "strength",
    }).json()
    assert p["level"] == "beginner"
    assert p["level_source"] == "rules"


# ------------------------------------------------------------------ substep 2: the week
def test_plan_needs_the_profile_details_first(client):
    assert client.get("/api/plan").status_code == 400


def _save(client, **kw):
    body = {"age": 22, "height_cm": 165, "body_weight_kg": 58, "goal": "muscle_gain",
            "days_per_week": 4, "experience_months": 3}
    body.update(kw)
    return client.put("/api/profile", json=body).json()


def test_plan_is_a_week_in_the_right_order(client):
    _save(client)
    p = client.get("/api/plan").json()
    assert p["level"] == "beginner" and p["days_per_week"] == 4
    assert len(p["days"]) == 4
    assert [d["focus"] for d in p["days"]] == ["upper", "lower", "upper", "lower"]
    assert [d["title"] for d in p["days"]] == [
        "Upper body A", "Lower body A", "Upper body B", "Lower body B"]

    day = p["days"][0]
    assert len(day["warmup"]) == 3 and len(day["main"]) == 3
    assert len(day["core"]) == 2 and len(day["cooldown"]) == 3
    assert day["cardio"]["duration_min"] == 5
    assert day["main"][0]["sets"] == 3 and day["main"][0]["reps"] == 12
    assert day["estimated_min"] > 20
    # nothing repeats inside a day
    names = [x["name"] for x in day["warmup"] + day["main"] + day["core"] + day["cooldown"]]
    assert len(names) == len(set(names))


def test_the_level_sets_the_load(client):
    _save(client, experience_months=3)
    beginner = client.get("/api/plan").json()
    _save(client, experience_months=30)
    advanced = client.get("/api/plan").json()
    assert len(beginner["days"][0]["main"]) == 3
    assert len(advanced["days"][0]["main"]) == 5
    assert advanced["days"][0]["main"][0]["sets"] == 4


def test_a_beginner_gets_no_advanced_lifts(client):
    _save(client, experience_months=2, days_per_week=3)
    p = client.get("/api/plan").json()
    names = {m["name"] for d in p["days"] for m in d["main"]}
    assert "Deadlift" not in " ".join(names)
    assert "Pull-Up" not in names
    assert "Barbell Back Squat" not in names


def test_the_goal_nudges_cardio_and_rest(client):
    _save(client, goal="fat_loss")
    fat = client.get("/api/plan").json()
    _save(client, goal="strength")
    strength = client.get("/api/plan").json()
    _save(client, goal="muscle_gain")
    muscle = client.get("/api/plan").json()
    assert fat["cardio_min"] > muscle["cardio_min"]
    assert strength["rest_seconds"] > fat["rest_seconds"]
    assert strength["reps"] < muscle["reps"]


def test_five_days_include_a_core_day(client):
    _save(client, days_per_week=5)
    p = client.get("/api/plan").json()
    assert [d["focus"] for d in p["days"]] == ["push", "pull", "legs", "upper", "core"]
    core_day = p["days"][4]
    assert core_day["core"] == []           # the whole day is core work
    assert all(m["pattern"] == "core" for m in core_day["main"])
    assert core_day["cardio"]["duration_min"] > p["days"][0]["cardio"]["duration_min"]


# ------------------------------------------------------------------ gender
def test_gender_is_saved_with_the_profile(client):
    p = _save(client, gender="female")
    assert p["gender"] == "female"
    assert client.get("/api/profile").json()["gender"] == "female"
    assert client.put("/api/profile", json={"gender": "nope"}).status_code == 422


def _all_main_lifts(client, level_months, gender):
    """Every lift that can appear in a week, across all goals and day counts."""
    names = set()
    for goal in ("fat_loss", "muscle_gain", "strength", "general_fitness", "endurance"):
        for days in range(1, 8):
            _save(client, goal=goal, days_per_week=days, experience_months=level_months, gender=gender)
            p = client.get("/api/plan").json()
            for d in p["days"]:
                names |= {m["name"] for m in d["main"]}
    return names


def test_a_female_beginner_gets_no_push_ups(client):
    assert "Push-Up" not in _all_main_lifts(client, 3, "female")
    assert "Push-Up" in _all_main_lifts(client, 3, "male")


def test_push_ups_come_back_once_she_is_intermediate(client):
    assert "Push-Up" in _all_main_lifts(client, 12, "female")


def test_the_plan_echoes_the_gender_it_used(client):
    _save(client, gender="female")
    assert client.get("/api/plan").json()["gender"] == "female"


# ------------------------------------------------------------------ substep 3: swaps
def test_alternatives_are_same_pattern_and_the_right_direction(client):
    _save(client)
    easier = client.get("/api/exercises/barbell-bench-press/alternatives",
                        params={"direction": "easier"}).json()["options"]
    assert easier and all(o["min_level"] < 2 for o in easier)
    assert "chest-press-machine" in [o["exercise_id"] for o in easier]

    harder = client.get("/api/exercises/dumbbell-bench-press/alternatives",
                        params={"direction": "harder"}).json()["options"]
    assert "barbell-bench-press" in [o["exercise_id"] for o in harder]

    assert client.get("/api/exercises/nope/alternatives").status_code == 404
    assert client.get("/api/exercises/plank/alternatives",
                      params={"direction": "sideways"}).status_code == 422


def test_a_swap_is_remembered_and_shows_in_the_week(client):
    _save(client, experience_months=12, days_per_week=3, goal="muscle_gain")
    before = client.get("/api/plan").json()
    names = [m["name"] for d in before["days"] for m in d["main"]]
    original = next(n for n in names if n in ("Barbell Bench Press", "Incline Dumbbell Press", "Cable Crossover"))
    original_id = {"Barbell Bench Press": "barbell-bench-press",
                   "Incline Dumbbell Press": "incline-dumbbell-press",
                   "Cable Crossover": "cable-crossover"}[original]

    r = client.post("/api/plan/swap", json={"exercise_id": original_id,
                                            "replacement_id": "dumbbell-bench-press"})
    assert r.status_code == 200
    after = r.json()
    after_names = [m["name"] for d in after["days"] for m in d["main"]]
    assert "Dumbbell Bench Press" in after_names
    assert original not in after_names
    assert after["swaps"] == {original_id: "dumbbell-bench-press"}

    # it sticks on the next read too
    again = client.get("/api/plan").json()
    assert "Dumbbell Bench Press" in [m["name"] for d in again["days"] for m in d["main"]]

    # and can be undone
    cleared = client.delete("/api/plan/swaps").json()
    assert original in [m["name"] for d in cleared["days"] for m in d["main"]]
    assert cleared["swaps"] == {}


def test_a_swap_must_stay_in_the_same_movement(client):
    _save(client)
    bad = client.post("/api/plan/swap", json={"exercise_id": "barbell-bench-press",
                                              "replacement_id": "lat-pulldown"})
    assert bad.status_code == 400
    same = client.post("/api/plan/swap", json={"exercise_id": "barbell-bench-press",
                                               "replacement_id": "barbell-bench-press"})
    assert same.status_code == 400


def test_a_swap_never_duplicates_a_lift_in_a_day(client):
    _save(client, experience_months=30, days_per_week=4, goal="muscle_gain")  # upper day has two push
    plan = client.get("/api/plan").json()
    day1 = plan["days"][0]["main"]
    # find a day that has two lifts of the same pattern and swap one onto the other
    by_pattern = {}
    for m in day1:
        by_pattern.setdefault(m["pattern"], []).append(m["exercise_id"])
    pair = next(ids for ids in by_pattern.values() if len(ids) >= 2)
    swapped = client.post("/api/plan/swap", json={"exercise_id": pair[0], "replacement_id": pair[1]}).json()
    names = [m["name"] for m in swapped["days"][0]["main"]]
    assert len(names) == len(set(names)), names


# ------------------------------------------------------------------ substep 4: next up + focus
def test_a_session_can_start_from_a_planned_day_and_has_a_next_up(client):
    _save(client)
    plan = client.get("/api/plan").json()
    day = plan["days"][0]
    items = (
        [{"exercise_id": w["exercise_id"], "name": w["name"], "sets": 1, "duration_seconds": w["duration_seconds"]}
         for w in day["warmup"]]
        + [{"exercise_id": day["cardio"]["exercise_id"], "name": day["cardio"]["name"], "sets": 1,
            "duration_seconds": day["cardio"]["duration_min"] * 60}]
        + [{"exercise_id": m["exercise_id"], "name": m["name"], "sets": m["sets"],
            "reps": m.get("reps"), "duration_seconds": m.get("duration_seconds"),
            "rest_seconds": m["rest_seconds"]} for m in day["main"]]
    )
    s = client.post("/api/sessions", json={"note": "Day 1", "plan": items}).json()
    got = client.get(f"/api/sessions/{s['id']}").json()
    assert len(got["plan"]) == len(items)
    assert got["next_up"]["exercise_id"] == items[0]["exercise_id"]
    assert got["next_up"]["sets_done"] == 0 and got["next_up"]["sets_planned"] == 1

    # log the warm-up stretch -> next up moves on
    client.post(f"/api/sessions/{s['id']}/sets",
                json={"exercise_id": items[0]["exercise_id"], "duration_seconds": 30})
    nxt = client.get(f"/api/sessions/{s['id']}").json()["next_up"]
    assert nxt["exercise_id"] == items[1]["exercise_id"]

    # log everything -> no next up
    for it in items[1:]:
        body = {"exercise_id": it["exercise_id"], "sets": it["sets"]}
        body = {"exercise_id": it["exercise_id"],
                "reps": it.get("reps") or None, "duration_seconds": it.get("duration_seconds") or None}
        if body["reps"] is None and body["duration_seconds"] is None:
            body["reps"] = 10
        for _ in range(it["sets"]):
            client.post(f"/api/sessions/{s['id']}/sets", json=body)
    assert client.get(f"/api/sessions/{s['id']}").json()["next_up"] is None


def test_a_session_without_a_plan_has_no_next_up(client):
    sid = client.post("/api/sessions", json={}).json()["id"]
    got = client.get(f"/api/sessions/{sid}").json()
    assert got["plan"] == [] and got["next_up"] is None


def test_a_day_can_be_re_focused_to_arms(client):
    _save(client, days_per_week=4)   # upper, lower, upper, lower
    before = client.get("/api/plan").json()
    assert before["days"][1]["title"].startswith("Lower body")

    after = client.post("/api/plan/day/2/focus", json={"focus": "arms"}).json()
    day2 = after["days"][1]
    assert day2["title"] == "Arms day"
    assert all(m["pattern"] in ("arms", "shoulders") for m in day2["main"])
    assert after["day_focus"] == {"2": "arms"}
    assert after["days"][0]["title"] == before["days"][0]["title"]  # other days untouched

    # it sticks on the next read
    assert client.get("/api/plan").json()["days"][1]["title"] == "Arms day"

    # "" puts the planned day back
    back = client.post("/api/plan/day/2/focus", json={"focus": ""}).json()
    assert back["days"][1]["title"].startswith("Lower body")
    assert back["day_focus"] == {}


def test_a_bad_focus_is_rejected(client):
    _save(client)
    assert client.post("/api/plan/day/1/focus", json={"focus": "yoga"}).status_code == 400
    assert client.post("/api/plan/day/9/focus", json={"focus": "arms"}).status_code == 400


# ------------------------------------------------------------------ substep 4b: split + own plan
def test_the_user_can_set_their_own_week_split(client):
    _save(client, days_per_week=3)
    r = client.put("/api/plan/split", json={"split": ["push", "pull", "arms"], "core_mode": "daily"})
    assert r.status_code == 200
    p = r.json()
    assert p["split"] == ["push", "pull", "arms"]
    assert [d["title"] for d in p["days"]] == ["Push day", "Pull day", "Arms day"]
    assert all(len(d["core"]) == 2 for d in p["days"])
    # remembered
    assert client.get("/api/plan").json()["split"] == ["push", "pull", "arms"]


def test_core_can_get_its_own_day(client):
    _save(client, days_per_week=4)
    p = client.put("/api/plan/split",
                   json={"split": ["upper", "lower", "upper", "lower"], "core_mode": "own_day"}).json()
    assert p["days"][3]["focus"] == "core" and p["days"][3]["title"] == "Core day"
    assert all(d["core"] == [] for d in p["days"][:3])   # no core on the other days
    assert len(p["days"][3]["main"]) >= 3                # the core day is core work


def test_a_bad_split_is_rejected(client):
    _save(client, days_per_week=3)
    assert client.put("/api/plan/split", json={"split": ["push", "pull"]}).status_code == 400
    assert client.put("/api/plan/split", json={"split": ["push", "pull", "yoga"]}).status_code == 400


def test_the_user_can_follow_their_own_plan(client):
    _save(client, days_per_week=2)
    r = client.put("/api/plan/custom", json={"days": [
        {"title": "My push day", "exercises": [
            {"exercise_id": "barbell-bench-press", "sets": 4, "reps": 6},
            {"exercise_id": "plank", "sets": 3},
        ]},
        {"title": "", "exercises": [{"exercise_id": "lat-pulldown", "sets": 3, "reps": 10}]},
    ]})
    assert r.status_code == 200
    p = r.json()
    assert p["mode"] == "custom"
    assert [d["title"] for d in p["days"]] == ["My push day", "My day 2"]
    day1 = p["days"][0]
    assert [(m["name"], m["sets"], m.get("reps") or m.get("duration_seconds")) for m in day1["main"]] == [
        ("Barbell Bench Press", 4, 6), ("Plank", 3, 30)]
    assert len(day1["warmup"]) == 3 and day1["cardio"] and len(day1["cooldown"]) == 3

    # back to the generated plan, and again to mine
    gen = client.post("/api/plan/mode", json={"mode": "generated"}).json()
    assert gen["mode"] == "generated" and gen["days"][0]["title"] != "My push day"
    mine = client.post("/api/plan/mode", json={"mode": "custom"}).json()
    assert mine["mode"] == "custom" and mine["days"][0]["title"] == "My push day"


def test_a_custom_plan_rejects_unknown_exercises_and_empty_mode_switch(client):
    _save(client, days_per_week=2)
    assert client.post("/api/plan/mode", json={"mode": "custom"}).status_code == 400  # nothing saved yet
    bad = client.put("/api/plan/custom", json={"days": [{"title": "x", "exercises": [
        {"exercise_id": "not-a-lift", "sets": 3}]}]})
    assert bad.status_code == 400


# ------------------------------------------------------------------ token factory review
def test_token_factory_reviews_the_plan(client, monkeypatch):
    from app import sarvam

    seen = {}

    def fake(messages, **kw):
        seen.update(kw)
        seen["prompt"] = messages[-1]["content"]
        return ('{"verdict": "too much", "notes": ["Cardio 15 min on top of five lifts is a lot for a beginner.", '
                '"Rest of 60 s is short while learning the lifts."]}')

    monkeypatch.setattr(sarvam, "chat", fake)
    _save(client, goal="endurance", days_per_week=5, experience_months=3)
    r = client.post("/api/plan/review")
    assert r.status_code == 200
    body = r.json()
    assert body["model"] == "glm5.3-flash"
    assert body["verdict"] == "too much"
    assert len(body["notes"]) == 2
    assert seen["model"] == "glm5.3-flash" and seen["reasoning_effort"] == "low"
    assert "Day 1" in seen["prompt"] and "beginner" in seen["prompt"]


def test_review_needs_the_profile_first(client):
    assert client.post("/api/plan/review").status_code == 400


def test_a_failed_review_is_reported_not_swallowed(client, monkeypatch):
    from app import sarvam

    def boom(*a, **k):
        raise sarvam.SarvamError(403, "invalid_api_key_error", "bad key")

    monkeypatch.setattr(sarvam, "chat", boom)
    _save(client)
    r = client.post("/api/plan/review")
    assert r.status_code == 502
    assert "Token Factory review failed" in r.json()["detail"]


# ------------------------------------------------------------------ polish after a full run
def test_stretches_are_forty_seconds(client):
    _save(client)
    day = client.get("/api/plan").json()["days"][0]
    assert all(w["duration_seconds"] == 40 for w in day["warmup"])
    assert all(c["duration_seconds"] == 40 for c in day["cooldown"])


def test_next_up_carries_the_prescription(client):
    _save(client)
    day = client.get("/api/plan").json()["days"][0]
    items = [{"exercise_id": w["exercise_id"], "name": w["name"], "sets": 1,
              "duration_seconds": w["duration_seconds"]} for w in day["warmup"]]
    items += [{"exercise_id": m["exercise_id"], "name": m["name"], "sets": m["sets"],
               "reps": m.get("reps"), "duration_seconds": m.get("duration_seconds")} for m in day["main"]]
    sid = client.post("/api/sessions", json={"plan": items}).json()["id"]
    nu = client.get(f"/api/sessions/{sid}").json()["next_up"]
    assert nu["duration_seconds"] == 40 and nu["reps"] is None   # the first warm-up stretch


def test_review_tweaks_can_be_applied_and_cleared(client, monkeypatch):
    from app import sarvam

    monkeypatch.setattr(sarvam, "chat", lambda *a, **k: (
        '{"verdict": "too much", "notes": ["Rest is short."], '
        '"tweaks": {"cardio_min": 4, "rest_seconds": 120, "reps": 99}}'
    ))
    _save(client, goal="fat_loss", days_per_week=3)
    before = client.get("/api/plan").json()
    assert before["cardio_min"] == 12

    review = client.post("/api/plan/review").json()
    # cardio is not a tweak — it is ignored; 99 is clamped to 20
    assert review["tweaks"] == {"rest_seconds": 120, "reps": 20}

    after = client.post("/api/plan/tweaks", json={"tweaks": review["tweaks"]}).json()
    assert after["rest_seconds"] == 120 and after["reps"] == 20
    assert after["cardio_min"] == 12                      # cardio untouched
    assert after["tweaks"] == {"rest_seconds": 120, "reps": 20}

    cleared = client.delete("/api/plan/tweaks").json()
    assert cleared["tweaks"] == {}


def test_the_review_can_be_translated_with_mayura(client, monkeypatch):
    from app import sarvam

    monkeypatch.setattr(sarvam, "chat", lambda *a, **k: (
        '{"verdict": "too much", "notes": ["Rest is short."], "tweaks": {}}'
    ))
    monkeypatch.setattr(sarvam, "translate", lambda text, lang: f"[{lang}] {text}")
    _save(client, days_per_week=3)

    en = client.post("/api/plan/review", json={"language_code": "en-IN"}).json()
    assert en["verdict_text"] == "Too much" and en["notes"] == ["Rest is short."]

    hi = client.post("/api/plan/review", json={"language_code": "hi-IN"}).json()
    assert hi["language_code"] == "hi-IN"
    assert hi["verdict_text"] == "[hi-IN] Too much"
    assert hi["notes"] == ["[hi-IN] Rest is short."]
    assert hi["verdict"] == "too much"                    # the machine-readable verdict stays

    assert client.post("/api/plan/review", json={"language_code": "fr-FR"}).status_code == 400


def test_exercise_list_says_what_kind_each_one_is(client):
    exs = {e["id"]: e for e in client.get("/api/exercises").json()["exercises"]}
    assert exs["plank"]["kind"] == "lift"
    assert exs["arm-circles"]["kind"] == "stretch"
    assert exs["treadmill"]["kind"] == "cardio"


# ------------------------------------------------------------------ Sarvam Prism: next weight
def test_prism_decides_the_next_weight(client, monkeypatch):
    from app import sarvam

    seen = {}

    def fake(state, questions):
        seen["state"] = state
        seen["questions"] = questions
        return {"next_weight": {"type": "choice", "choice": "increase", "confidence": 0.71,
                                "probabilities": {"increase": 0.71, "hold": 0.2, "reduce": 0.09}}}

    monkeypatch.setattr(sarvam, "decide", fake)
    _save(client)
    sid = client.post("/api/sessions", json={}).json()["id"]
    client.post(f"/api/sessions/{sid}/sets", json={"exercise_id": "barbell-bench-press", "weight_kg": 60, "reps": 8})

    r = client.post("/api/exercises/barbell-bench-press/next-weight")
    assert r.status_code == 200
    body = r.json()
    assert body["decision"] == "increase" and body["model"] == "sarvam-prism"
    assert body["confidence"] == 0.71
    assert body["last_best"] == 60 and body["last_reps"] == 8

    q = seen["questions"]["next_weight"]
    assert q["type"] == "choice" and set(q["criteria"]) == {"increase", "hold", "reduce"}
    assert seen["state"]["exercise"] == "Barbell Bench Press"
    assert seen["state"]["last_session"]["best_weight_kg"] == 60


def test_prism_needs_a_logged_set_first(client):
    _save(client)
    r = client.post("/api/exercises/barbell-bench-press/next-weight")
    assert r.status_code == 400 and "Log this exercise" in r.json()["detail"]


def test_a_prism_failure_is_reported(client, monkeypatch):
    from app import sarvam

    def boom(*a, **k):
        raise sarvam.SarvamError(403, "invalid_api_key_error", "bad key")

    monkeypatch.setattr(sarvam, "decide", boom)
    _save(client)
    sid = client.post("/api/sessions", json={}).json()["id"]
    client.post(f"/api/sessions/{sid}/sets", json={"exercise_id": "plank", "duration_seconds": 60})
    client.post(f"/api/sessions/{sid}/sets", json={"exercise_id": "lat-pulldown", "weight_kg": 40, "reps": 10})
    r = client.post("/api/exercises/lat-pulldown/next-weight")
    assert r.status_code == 502 and "Prism failed" in r.json()["detail"]


def test_the_review_works_on_the_users_own_plan_too(client, monkeypatch):
    from app import sarvam

    seen = {}

    def fake(messages, **kw):
        seen["prompt"] = messages[-1]["content"]
        return '{"verdict": "too little", "notes": ["Add a second day."], "tweaks": {"sets": 4}}'

    monkeypatch.setattr(sarvam, "chat", fake)
    _save(client, days_per_week=2)
    client.put("/api/plan/custom", json={"days": [
        {"title": "My push day", "exercises": [{"exercise_id": "barbell-bench-press", "sets": 3, "reps": 8}]},
    ]})

    r = client.post("/api/plan/review")
    assert r.status_code == 200
    body = r.json()
    assert body["verdict"] == "too little" and body["tweaks"] == {"sets": 4}
    assert "My push day" in seen["prompt"]          # the model saw the user's own plan

    applied = client.post("/api/plan/tweaks", json={"tweaks": body["tweaks"]}).json()
    assert applied["mode"] == "custom"
    assert applied["days"][0]["main"][0]["sets"] == 4   # the tweak overrides the typed 3
    assert applied["tweaks"] == {"sets": 4}


def test_a_custom_day_wraps_itself_in_random_stretches_and_cardio(client):
    _save(client, days_per_week=3)
    days = [
        {"title": f"Mine {i}", "exercises": [{"exercise_id": "barbell-bench-press", "sets": 3, "reps": 8}]}
        for i in range(3)
    ]
    p = client.put("/api/plan/custom", json={"days": days}).json()
    for d in p["days"]:
        assert len(d["warmup"]) == 3 and len(d["cooldown"]) == 3
        assert d["cardio"] and d["cardio"]["duration_min"] == p["cardio_min"]
        assert len({w["exercise_id"] for w in d["warmup"]}) == 3      # no repeats within a day

    # each day gets a fresh pick, and it does not change when the plan is read again
    assert [w["name"] for w in p["days"][0]["warmup"]] != [w["name"] for w in p["days"][1]["warmup"]]
    again = client.get("/api/plan").json()
    assert [w["name"] for w in again["days"][0]["warmup"]] == [w["name"] for w in p["days"][0]["warmup"]]


def test_the_review_does_not_judge_by_the_number_of_days(client, monkeypatch):
    from app import sarvam

    seen = {}

    def fake(messages, **kw):
        seen["system"] = messages[0]["content"]
        return '{"verdict": "ok", "notes": ["Solid day."], "tweaks": {}}'

    monkeypatch.setattr(sarvam, "chat", fake)
    _save(client, days_per_week=1)
    client.put("/api/plan/custom", json={"days": [
        {"title": "My only day", "exercises": [{"exercise_id": "barbell-bench-press", "sets": 4, "reps": 8}]},
    ]})
    assert client.post("/api/plan/review").status_code == 200
    assert "Do NOT use the number of days" in seen["system"]
