"""Accounts: signup, login, logout, and data that belongs to one user only."""
from __future__ import annotations

import pytest


@pytest.fixture()
def make_client(tmp_path, monkeypatch):
    monkeypatch.setenv("BADHAO_DB", str(tmp_path / "auth.db"))
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    from fastapi.testclient import TestClient

    from app.main import app

    opened = []

    def make():
        c = TestClient(app)
        c.__enter__()
        opened.append(c)
        return c

    yield make
    for c in opened:
        c.__exit__(None, None, None)


def signup(client, email="medha@example.com", username="medha", password="secret123"):
    return client.post("/api/auth/signup",
                       json={"email": email, "username": username, "password": password})


def test_signup_logs_you_in(make_client):
    c = make_client()
    assert c.get("/api/auth/me").json()["user"] is None

    r = signup(c)
    assert r.status_code == 201
    user = r.json()["user"]
    assert user["email"] == "medha@example.com" and user["username"] == "medha"
    assert "password" not in user and "password_hash" not in user
    assert c.get("/api/auth/me").json()["user"]["id"] == user["id"]


def test_signup_rejects_bad_and_duplicate_details(make_client):
    c = make_client()
    assert signup(c, email="not-an-email").status_code == 400
    assert signup(c, username="a b").status_code == 400
    short = signup(c, password="123")                            # readable 400, not a 422
    assert short.status_code == 400
    assert "6 characters" in short.json()["detail"]
    assert signup(c).status_code == 201
    assert signup(c, email="other@example.com").status_code == 409   # username taken
    assert signup(c, username="other").status_code == 409            # email taken


def test_login_with_email_or_username_and_logout(make_client):
    c = make_client()
    signup(c)
    c.post("/api/auth/logout")
    assert c.get("/api/auth/me").json()["user"] is None

    assert c.post("/api/auth/login", json={"identifier": "medha@example.com", "password": "wrong"}).status_code == 401
    assert c.post("/api/auth/login", json={"identifier": "nobody", "password": "secret123"}).status_code == 401

    assert c.post("/api/auth/login", json={"identifier": "medha@example.com", "password": "secret123"}).status_code == 200
    assert c.get("/api/auth/me").json()["user"]["username"] == "medha"
    c.post("/api/auth/logout")
    assert c.post("/api/auth/login", json={"identifier": "medha", "password": "secret123"}).status_code == 200


def test_each_user_sees_only_their_own_data(make_client):
    a, b = make_client(), make_client()
    signup(a, email="a@example.com", username="ayesha")
    signup(b, email="b@example.com", username="bhavna")

    sid = a.post("/api/sessions", json={}).json()["id"]
    a.post(f"/api/sessions/{sid}/sets", json={"exercise_id": "plank", "duration_seconds": 60})
    a.put("/api/profile", json={"body_weight_kg": 52, "age": 24, "days_per_week": 3, "experience_months": 3})

    # b cannot see or touch a's session
    assert b.get(f"/api/sessions/{sid}").status_code == 404
    assert b.get("/api/sessions").json()["sessions"] == []
    assert b.get("/api/profile").json()["body_weight_kg"] == 70.0   # b's own default
    assert a.get("/api/profile").json()["body_weight_kg"] == 52.0
    assert b.get("/api/plan").status_code == 400                    # b has no details yet
    assert a.get("/api/plan").status_code == 200


def test_signing_up_claims_what_was_built_anonymously(make_client):
    anon = make_client()
    anon.put("/api/profile", json={"age": 22, "days_per_week": 4, "experience_months": 3})
    sid = anon.post("/api/sessions", json={}).json()["id"]

    c = make_client()
    assert signup(c, email="c@example.com", username="chitra").status_code == 201
    assert c.get("/api/profile").json()["age"] == 22
    assert c.get("/api/plan").status_code == 200
    assert any(s["id"] == sid for s in c.get("/api/sessions").json()["sessions"])
