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
