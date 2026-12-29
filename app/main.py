"""Badhao API — log a set, learn the lift, see the session add up.

Run it:  uvicorn app.main:app --reload
Docs:    http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import auth, db, plan, sarvam, summary, voice
from .schemas import (AutofillIn, CustomPlanIn, DayFocusIn, ExerciseIn, LoginIn, PlanModeIn,
                      ProfileIn, ReviewIn, SessionIn, SetIn, SignupIn, SpeakIn, SplitIn, SwapIn,
                      TranslateIn, TweaksIn)

__version__ = "0.21.0"

AUTH_COOKIE = "badhao_auth"
AUTH_MAX_AGE = 60 * 60 * 24 * 30   # 30 days
OAUTH_STATE_COOKIE = "badhao_oauth_state"

STATIC_DIR = Path(__file__).parent / "static"


def _load_dotenv() -> None:
    """Tiny .env reader: SARVAM_API_KEY stays on the machine, never in git."""
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    conn = db.connect()
    db.init_db(conn)
    conn.close()
    yield


app = FastAPI(title="Badhao API", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def get_conn(request: Request):
    """One connection per request, carrying the signed-in user (0 when anonymous)."""
    conn = db.connect()
    try:
        user = auth.user_for_token(conn, request.cookies.get(AUTH_COOKIE))
        conn.user_id = user["id"] if user else 0
        yield conn
    finally:
        conn.close()


def _claim_anonymous(conn: sqlite3.Connection, user_id: int) -> None:
    """Hand whatever was built before signing in over to the new account."""
    conn.execute(
        "INSERT INTO profile (user_id, key, value) "
        "SELECT ?, key, value FROM profile WHERE user_id = 0 "
        "ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value",
        (user_id,),
    )
    conn.execute("UPDATE sessions SET user_id = ? WHERE user_id = 0", (user_id,))


def _google_redirect_uri(request: Request) -> str:
    return os.environ.get("GOOGLE_REDIRECT_URI") or (
        str(request.base_url).rstrip("/") + "/api/auth/google/callback"
    )


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        AUTH_COOKIE, token, max_age=AUTH_MAX_AGE, httponly=True, samesite="lax", path="/"
    )


# ------------------------------------------------------------------ accounts
@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupIn, response: Response, conn: sqlite3.Connection = Depends(get_conn)):
    """Email + username + password. Claims whatever was built anonymously before signing up."""
    email = body.email.strip().lower()
    username = body.username.strip()
    if not auth.EMAIL_RE.match(email) or len(email) > 120:
        raise HTTPException(status_code=400, detail="That email doesn't look right")
    if not auth.USERNAME_RE.match(username):
        raise HTTPException(status_code=400, detail="Username: 3-20 letters, numbers or _")
    if len(body.password) < 6:
        raise HTTPException(status_code=400, detail="Password needs at least 6 characters")
    try:
        user = auth.create_user(conn, email, username, body.password)
    except db.INTEGRITY_ERRORS:
        raise HTTPException(status_code=409, detail="That email or username is already taken")

    _claim_anonymous(conn, user["id"])

    token = auth.new_token(conn, user["id"])
    conn.commit()
    _set_auth_cookie(response, token)
    return {"user": auth.public(user)}


@app.post("/api/auth/login")
def login(body: LoginIn, response: Response, conn: sqlite3.Connection = Depends(get_conn)):
    user = auth.find_user(conn, body.identifier)
    if user is None or not auth.verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email/username or password")
    token = auth.new_token(conn, user["id"])
    conn.commit()
    _set_auth_cookie(response, token)
    return {"user": auth.public(user)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)):
    token = request.cookies.get(AUTH_COOKIE)
    if token:
        conn.execute("DELETE FROM auth_tokens WHERE token = ?", (token,))
        conn.commit()
    response.delete_cookie(AUTH_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(request: Request, conn: sqlite3.Connection = Depends(get_conn)):
    user = auth.user_for_token(conn, request.cookies.get(AUTH_COOKIE))
    return {
        "user": auth.public(user) if user else None,
        "google": auth.google_configured(),
        # shown on the sign-in screen so it can be matched against Google Cloud Console
        "google_redirect_uri": _google_redirect_uri(request) if auth.google_configured() else None,
    }


@app.get("/api/auth/google/start")
def google_start(request: Request):
    """Send the browser to Google's consent screen."""
    if not auth.google_configured():
        raise HTTPException(
            status_code=400,
            detail="Google sign-in is not configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET",
        )
    state_token = secrets.token_urlsafe(16)
    query = urlencode(
        {
            "client_id": os.environ["GOOGLE_CLIENT_ID"],
            "redirect_uri": _google_redirect_uri(request),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state_token,
            "prompt": "select_account",
        }
    )
    resp = RedirectResponse(f"{auth.GOOGLE_AUTH_URL}?{query}", status_code=302)
    resp.set_cookie(
        OAUTH_STATE_COOKIE, state_token, max_age=600, httponly=True, samesite="lax", path="/"
    )
    return resp


@app.get("/api/auth/google/callback")
def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Google sends the browser back here with ?code — trade it for the account, set the cookie."""
    if error or not code:
        return RedirectResponse("/?auth_error=google", status_code=302)
    expected = request.cookies.get(OAUTH_STATE_COOKIE)
    if not state or not expected or state != expected:
        raise HTTPException(status_code=400, detail="Google sign-in expired — go back and try again")
    try:
        profile = auth.google_exchange(code, _google_redirect_uri(request))
    except Exception as exc:  # network, bad code, no email — tell the user plainly
        raise HTTPException(status_code=502, detail=f"Google sign-in failed: {exc}")
    user = auth.find_or_create_google_user(conn, profile["email"], profile.get("name", ""))
    _claim_anonymous(conn, user["id"])
    token = auth.new_token(conn, user["id"])
    conn.commit()
    resp = RedirectResponse("/", status_code=302)
    _set_auth_cookie(resp, token)
    resp.delete_cookie(OAUTH_STATE_COOKIE, path="/")
    return resp


def _session_or_404(conn: sqlite3.Connection, session_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM sessions WHERE id = ? AND user_id = ?", (session_id, db.who(conn))
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"No session with id {session_id}")
    return row


def _exercise_or_404(conn: sqlite3.Connection, exercise_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM exercises WHERE id = ?", (exercise_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"No exercise with id '{exercise_id}'")
    return row


def _set_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "exercise_id": row["exercise_id"],
        "exercise_name": row["exercise_name"],
        "weight_kg": row["weight_kg"],
        "reps": row["reps"],
        "duration_seconds": row["duration_seconds"],
        "rir": row["rir"],
        "source": row["source"],
        "logged_at": row["logged_at"],
    }


def _sets_of_session(conn: sqlite3.Connection, session_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT s.*, e.name AS exercise_name
           FROM sets s JOIN exercises e ON e.id = s.exercise_id
           WHERE s.session_id = ? ORDER BY s.id""",
        (session_id,),
    ).fetchall()
    return [_set_dict(r) for r in rows]


# ------------------------------------------------------------------ basics
@app.get("/api/health")
def health():
    return {"ok": True, "name": "badhao", "version": __version__}


# ------------------------------------------------------------------ exercises
@app.get("/api/exercises")
def list_exercises(
    q: str = Query(default="", description="search name, alias or muscle"),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """The exercise library. `q` matches the name, any spoken alias, or a muscle."""
    rows = conn.execute("SELECT * FROM exercises ORDER BY name").fetchall()
    needle = q.strip().lower()
    out = []
    for r in rows:
        ex = db.exercise_from_row(r)
        if needle:
            hay = " ".join(
                [ex["name"].lower(), *[a.lower() for a in ex["aliases"]],
                 *[m.lower() for m in ex["primary_muscles"]],
                 *[m.lower() for m in ex["secondary_muscles"]]]
            )
            if needle not in hay:
                continue
        out.append(
            {
                "id": ex["id"],
                "name": ex["name"],
                "primary_muscles": ex["primary_muscles"],
                "equipment": ex["equipment"],
                "measure": ex["measure"],
                "kind": ex["kind"],
            }
        )
    return {"count": len(out), "exercises": out}


@app.get("/api/exercises/{exercise_id}")
def get_exercise(exercise_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    """Everything the coach screen needs: cues, muscles, the video link."""
    return db.exercise_from_row(_exercise_or_404(conn, exercise_id))


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "lift"


@app.post("/api/exercises", status_code=201)
def create_exercise(body: ExerciseIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Add a lift the library did not have. It is searchable and voice-matchable at once."""
    name = body.name.strip()
    slug = _slugify(name)
    if conn.execute("SELECT 1 FROM exercises WHERE id = ?", (slug,)).fetchone():
        raise HTTPException(status_code=409, detail=f"A lift with the id '{slug}' already exists")

    cues = [c.strip() for c in body.cues if c.strip()]
    conn.execute(
        """INSERT INTO exercises
           (id, name, aliases, primary_muscles, secondary_muscles, equipment,
            cues, mistake, youtube_query, youtube_id, measure)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)""",
        (
            slug,
            name,
            json.dumps([a.strip() for a in body.aliases if a.strip()]),
            json.dumps([m.strip() for m in body.primary_muscles if m.strip()]),
            json.dumps([m.strip() for m in body.secondary_muscles if m.strip()]),
            body.equipment.strip(),
            json.dumps(cues),
            body.mistake.strip(),
            body.youtube_query.strip() or f"{name} form",
            body.measure,
        ),
    )
    conn.commit()
    return db.exercise_from_row(_exercise_or_404(conn, slug))


# ------------------------------------------------------------------ sessions
@app.post("/api/sessions", status_code=201)
def start_session(body: SessionIn, conn: sqlite3.Connection = Depends(get_conn)):
    plan_json = json.dumps([p.model_dump() for p in body.plan]) if body.plan else ""
    cur = conn.execute(
        "INSERT INTO sessions (user_id, started_at, note, plan) VALUES (?, ?, ?, ?) RETURNING id",
        (db.who(conn), now_iso(), body.note, plan_json),
    )
    new_id = cur.fetchone()["id"]
    conn.commit()
    row = _session_or_404(conn, new_id)
    return {
        "id": row["id"],
        "started_at": row["started_at"],
        "note": row["note"],
        "plan": body.plan and [p.model_dump() for p in body.plan] or [],
    }


@app.get("/api/sessions")
def list_sessions(limit: int = Query(default=20, ge=1, le=100),
                  conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute(
        "SELECT * FROM sessions WHERE user_id = ? ORDER BY id DESC LIMIT ?", (db.who(conn), limit)
    ).fetchall()
    out = []
    for r in rows:
        agg = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(weight_kg * reps), 0) AS tonnage FROM sets WHERE session_id = ?",
            (r["id"],),
        ).fetchone()
        out.append(
            {
                "id": r["id"],
                "started_at": r["started_at"],
                "ended_at": r["ended_at"],
                "sets": agg["n"],
                "tonnage_kg": round(agg["tonnage"], 1),
            }
        )
    return {"sessions": out}


def _session_plan(row: sqlite3.Row) -> list[dict]:
    try:
        data = json.loads(row["plan"]) if row["plan"] else []
    except ValueError:
        data = []
    return data if isinstance(data, list) else []


@app.get("/api/sessions/{session_id}")
def get_session(session_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    row = _session_or_404(conn, session_id)
    sets = _sets_of_session(conn, session_id)
    plan_items = _session_plan(row)
    return {
        "id": row["id"],
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
        "note": row["note"],
        "plan": plan_items,
        "next_up": plan.next_up(plan_items, sets) if plan_items else None,
        "sets": sets,
    }


# ------------------------------------------------------------------ sets
@app.post("/api/sessions/{session_id}/sets", status_code=201)
def add_set(session_id: int, body: SetIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Log one set. Replies with whether it is a PR against everything logged before."""
    _session_or_404(conn, session_id)
    _exercise_or_404(conn, body.exercise_id)
    logged_at = now_iso()
    cur = conn.execute(
        """INSERT INTO sets
           (session_id, exercise_id, weight_kg, reps, duration_seconds, rir, source, logged_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (session_id, body.exercise_id, body.weight_kg, body.reps, body.duration_seconds,
         body.rir, body.source, logged_at),
    )
    new_id = cur.fetchone()["id"]
    conn.commit()
    row = conn.execute(
        """SELECT s.*, e.name AS exercise_name
           FROM sets s JOIN exercises e ON e.id = s.exercise_id WHERE s.id = ?""",
        (new_id,),
    ).fetchone()
    best_before = summary.previous_best(conn, body.exercise_id, logged_at)
    return {
        "set": _set_dict(row),
        "is_pr": best_before is None or body.weight_kg > best_before,
        "previous_best_kg": best_before,
    }


@app.delete("/api/sets/{set_id}", status_code=204)
def delete_set(set_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    cur = conn.execute(
        "DELETE FROM sets WHERE id = ? AND session_id IN (SELECT id FROM sessions WHERE user_id = ?)",
        (set_id, db.who(conn)),
    )
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail=f"No set with id {set_id}")


# ------------------------------------------------------------------ summary
@app.post("/api/sessions/{session_id}/finish")
def finish_session(session_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    """End the session and return its summary: tonnage, PRs, estimated kcal."""
    row = _session_or_404(conn, session_id)
    if row["ended_at"] is None:
        conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now_iso(), session_id))
        conn.commit()
        row = _session_or_404(conn, session_id)
    return summary.session_summary(conn, row, db.get_profile(conn)["body_weight_kg"])


@app.get("/api/sessions/{session_id}/summary")
def session_summary(session_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    row = _session_or_404(conn, session_id)
    return summary.session_summary(conn, row, db.get_profile(conn)["body_weight_kg"])


# ------------------------------------------------------------------ profile
@app.get("/api/profile")
def read_profile(conn: sqlite3.Connection = Depends(get_conn)):
    return db.get_profile(conn)


def _refresh_level(conn: sqlite3.Connection) -> dict:
    """Recompute the training level from the profile: rules first, 105B may override."""
    profile = db.get_profile(conn)
    if profile["experience_months"] is None or profile["days_per_week"] is None:
        return profile

    rule = plan.level_by_rules(profile)
    level, reason, source = rule["level"], rule["reason"], "rules"

    override = plan.level_override(profile, rule)
    if override:
        level, reason, source = override["level"], override["reason"], "sarvam-105b"

    db.set_profile(conn, "level", level)
    db.set_profile(conn, "level_reason", reason)
    db.set_profile(conn, "level_source", source)
    conn.commit()
    return db.get_profile(conn)


@app.put("/api/profile")
def update_profile(body: ProfileIn, conn: sqlite3.Connection = Depends(get_conn)):
    for field in (
        "body_weight_kg", "rest_seconds", "age", "height_cm",
        "goal", "days_per_week", "experience_months", "gender",
    ):
        value = getattr(body, field)
        if value is not None:
            db.set_profile(conn, field, value)
    conn.commit()
    return _refresh_level(conn)


@app.get("/manifest.webmanifest")
def manifest():
    """The PWA manifest — PWABuilder and Chrome read this to build the Android app."""
    return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    """Served from the root so its scope covers the whole app."""
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


@app.get("/.well-known/assetlinks.json")
def assetlinks():
    """Digital Asset Links for the Android app (Trusted Web Activity).

    PWABuilder gives you this file with your signing key's SHA-256 fingerprint —
    drop it at app/static/.well-known/assetlinks.json and the APK opens without
    the browser address bar.
    """
    path = STATIC_DIR / ".well-known" / "assetlinks.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="assetlinks.json not added yet")
    return FileResponse(path, media_type="application/json")


@app.get("/")
def root():
    """The phone UI. The JSON API lives under /api/*; docs at /docs."""
    return FileResponse(STATIC_DIR / "index.html")


# ------------------------------------------------------------------ translate (Mayura)
# The 10 Indian languages Mayura v1 covers, plus English.
MAYURA_LANGUAGES = {
    "en-IN", "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN",
    "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN",
}
_TRANSLATION_CACHE: dict[str, dict] = {}
_TRANSLATION_CACHE_MAX = 400


FILL_TOOL = {
    "type": "function",
    "function": {
        "name": "fill_exercise",
        "description": "Fill the details of a gym exercise from its name",
        "parameters": {
            "type": "object",
            "properties": {
                "aliases": {"type": "array", "items": {"type": "string"},
                            "description": "other names people use for this exercise"},
                "primary_muscles": {"type": "array", "items": {"type": "string"}},
                "secondary_muscles": {"type": "array", "items": {"type": "string"}},
                "equipment": {"type": "string"},
                "cues": {"type": "array", "items": {"type": "string"},
                         "description": "3 short form cues"},
                "mistake": {"type": "string", "description": "the commonest mistake"},
                "measure": {"type": "string", "enum": ["reps", "duration"],
                            "description": "duration for a hold like a plank or wall sit"},
            },
            "required": ["primary_muscles", "equipment", "cues"],
        },
    },
}

FILL_PROMPT = (
    "You fill a gym app's exercise library. Given the name of one exercise, call "
    "fill_exercise with its muscles, equipment, three short form cues and the "
    "commonest mistake. Keep every cue under 12 words. If the name is not a real "
    "exercise, call it with empty lists."
)


def _str_list(value, limit: int = 6) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v).strip()][:limit]


@app.post("/api/exercises/autofill")
def autofill_exercise(body: AutofillIn):
    """Sarvam 105B fills the rest of the add-a-lift form — the name is all you type."""
    name = body.name.strip()
    try:
        data = sarvam.chat_tool(
            [{"role": "system", "content": FILL_PROMPT}, {"role": "user", "content": f"Exercise: {name}"}],
            [FILL_TOOL],
            tool_choice={"type": "function", "function": {"name": "fill_exercise"}},
        )
    except sarvam.SarvamError as e:
        raise HTTPException(status_code=502, detail=f"Sarvam 105B failed ({e.status} {e.code}): {e.message}")
    measure = data.get("measure") if data.get("measure") in ("reps", "duration") else "reps"
    return {
        "name": name,
        "aliases": _str_list(data.get("aliases")),
        "primary_muscles": _str_list(data.get("primary_muscles")),
        "secondary_muscles": _str_list(data.get("secondary_muscles")),
        "equipment": str(data.get("equipment") or "").strip()[:60],
        "cues": _str_list(data.get("cues"), 3),
        "mistake": str(data.get("mistake") or "").strip()[:120],
        "measure": measure,
    }


@app.post("/api/exercises/{exercise_id}/translate")
def translate_exercise(
    exercise_id: str,
    body: TranslateIn,
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Mayura: a lift's three cues and its commonest mistake in an Indian language."""
    ex = db.exercise_from_row(_exercise_or_404(conn, exercise_id))
    lang = body.language_code
    if lang not in MAYURA_LANGUAGES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported language '{lang}'. Pick one of: {', '.join(sorted(MAYURA_LANGUAGES))}",
        )
    if lang == "en-IN":
        return {"language_code": lang, "cues": ex["cues"], "mistake": ex["mistake"]}

    key = f"{exercise_id}|{lang}"
    if key in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[key]
    try:
        cues = [sarvam.translate(c, lang) for c in ex["cues"]]
        mistake = sarvam.translate(ex["mistake"], lang) if ex["mistake"] else ""
    except sarvam.SarvamError as e:
        raise HTTPException(
            status_code=502, detail=f"Mayura failed ({e.status} {e.code}): {e.message}"
        )
    out = {"language_code": lang, "cues": cues, "mistake": mistake}
    if len(_TRANSLATION_CACHE) >= _TRANSLATION_CACHE_MAX:
        _TRANSLATION_CACHE.clear()
    _TRANSLATION_CACHE[key] = out
    return out


def _plan_swaps(conn: sqlite3.Connection) -> dict:
    """The user's swaps: {original exercise id: replacement id}."""
    row = conn.execute("SELECT value FROM profile WHERE key = 'plan_swaps'").fetchone()
    if row is None or not row["value"]:
        return {}
    try:
        data = json.loads(row["value"])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _all_exercises(conn: sqlite3.Connection) -> list[dict]:
    return [db.exercise_from_row(r) for r in conn.execute("SELECT * FROM exercises")]


def _plan_day_focus(conn: sqlite3.Connection) -> dict:
    """Days the user re-focused: {"1": "arms"}."""
    row = conn.execute("SELECT value FROM profile WHERE key = 'plan_day_focus'").fetchone()
    if row is None or not row["value"]:
        return {}
    try:
        data = json.loads(row["value"])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@app.get("/api/plan")
def get_plan(conn: sqlite3.Connection = Depends(get_conn)):
    """Substep 2-4: the week for this profile — generated, or the user's own plan."""
    profile = db.get_profile(conn)
    if profile["level"] is None or profile["days_per_week"] is None:
        raise HTTPException(
            status_code=400,
            detail="Save your details in the Plan tab first (age, days per week, experience).",
        )

    if profile["plan_mode"] == "custom" and profile["custom_plan"]:
        plan_data = plan.build_custom_plan(profile, _all_exercises(conn), profile["custom_plan"])
        plan_data["swaps"] = {}
        plan_data["day_focus"] = {}
        plan_data["custom_days"] = profile["custom_plan"]
        return plan_data

    swaps = _plan_swaps(conn)
    day_focus = _plan_day_focus(conn)
    plan_data = plan.build_plan(profile, _all_exercises(conn), swaps, day_focus)
    plan_data["swaps"] = swaps
    plan_data["day_focus"] = day_focus
    plan_data["custom_days"] = profile["custom_plan"]
    return plan_data


@app.put("/api/plan/split")
def set_plan_split(body: SplitIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Substep 4b: the user's own week — a focus per day, and core daily or on its own day."""
    profile = db.get_profile(conn)
    days = profile["days_per_week"]
    if days is None:
        raise HTTPException(status_code=400, detail="Save your details first (days per week).")
    if len(body.split) != days:
        raise HTTPException(
            status_code=400, detail=f"Send exactly {days} days — one focus per day you train"
        )
    bad = [f for f in body.split if f not in plan.DAY_TEMPLATES]
    if bad:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown focus {bad[0]!r}. Pick from: {', '.join(plan.DAY_FOCUSES)}",
        )
    db.set_profile(conn, "plan_split", json.dumps(body.split))
    db.set_profile(conn, "core_mode", body.core_mode)
    conn.commit()
    return get_plan(conn)


@app.put("/api/plan/custom")
def set_custom_plan(body: CustomPlanIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Substep 4b: the user's own routine — their exercises, day by day."""
    profile = db.get_profile(conn)
    if profile["level"] is None:
        raise HTTPException(status_code=400, detail="Save your details first (Plan tab).")
    known = {r["id"] for r in conn.execute("SELECT id FROM exercises")}
    days = []
    for i, d in enumerate(body.days, start=1):
        items = []
        for ex in d.exercises:
            if ex.exercise_id not in known:
                raise HTTPException(status_code=400, detail=f"No exercise with id '{ex.exercise_id}'")
            items.append(ex.model_dump())
        days.append({"title": d.title.strip() or f"My day {i}", "exercises": items})
    db.set_profile(conn, "custom_plan", json.dumps(days))
    db.set_profile(conn, "plan_mode", "custom")
    conn.commit()
    return get_plan(conn)


@app.post("/api/plan/tweaks")
def set_plan_tweaks(body: TweaksIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Apply the review's suggestions to the generated plan (clamped to sane ranges)."""
    tweaks = plan.clean_tweaks(body.tweaks)
    db.set_profile(conn, "plan_tweaks", json.dumps(tweaks) if tweaks else "")
    conn.commit()
    return get_plan(conn)


@app.delete("/api/plan/tweaks")
def clear_plan_tweaks(conn: sqlite3.Connection = Depends(get_conn)):
    db.set_profile(conn, "plan_tweaks", "")
    conn.commit()
    return get_plan(conn)


VERDICT_TEXT = {"ok": "Looks good", "too much": "Too much", "too little": "Too little"}


@app.post("/api/exercises/{exercise_id}/next-weight")
def next_weight(exercise_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    """Sarvam Prism decides the weight for today: increase, hold or reduce."""
    ex = db.exercise_from_row(_exercise_or_404(conn, exercise_id))
    rows = conn.execute(
        """SELECT s.session_id, s.weight_kg, s.reps, s.rir
           FROM sets s JOIN sessions se ON se.id = s.session_id
           WHERE se.user_id = ? AND s.exercise_id = ? AND s.reps IS NOT NULL
           ORDER BY s.id DESC LIMIT 30""",
        (db.who(conn), exercise_id),
    ).fetchall()
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="Log this exercise once and Prism can tell you what weight to try next.",
        )

    latest_id = rows[0]["session_id"]
    latest = [r for r in rows if r["session_id"] == latest_id]
    earlier = [r for r in rows if r["session_id"] != latest_id]
    profile = db.get_profile(conn)

    state = {
        "exercise": ex["name"],
        "goal": profile.get("goal"),
        "level": profile.get("level"),
        "experience_months": profile.get("experience_months"),
        "last_session": {
            "sets": [{"weight_kg": r["weight_kg"], "reps": r["reps"], "rir": r["rir"]} for r in latest],
            "best_weight_kg": max(r["weight_kg"] for r in latest),
            "best_reps": max(r["reps"] for r in latest),
        },
        "earlier_best_weight_kg": max((r["weight_kg"] for r in earlier), default=None),
    }
    questions = {
        "next_weight": {
            "type": "choice",
            "instructions": "What should this person do with the weight on this exercise today?",
            "criteria": {
                "increase": "Last session was comfortable at the top of the rep range — add about 2.5 kg",
                "hold": "Repeat the same weight and try to add a rep",
                "reduce": "Back off the weight a little",
            },
        }
    }
    try:
        answers = sarvam.decide(state, questions)
    except sarvam.SarvamError as e:
        raise HTTPException(
            status_code=502, detail=f"Prism failed ({e.status} {e.code}): {e.message}"
        )
    ans = answers.get("next_weight", {}) or {}
    return {
        "exercise_id": exercise_id,
        "exercise_name": ex["name"],
        "decision": ans.get("choice"),
        "confidence": ans.get("confidence"),
        "probabilities": ans.get("probabilities", {}),
        "last_best": state["last_session"]["best_weight_kg"],
        "last_reps": state["last_session"]["best_reps"],
        "model": "sarvam-prism",
    }


@app.post("/api/plan/review")
def review_plan(body: ReviewIn | None = None, conn: sqlite3.Connection = Depends(get_conn)):
    """Token Factory (GLM-5.3 Flash) reads the week and says whether the load is feasible.

    Mayura translates the verdict and the notes into the language the user picked.
    """
    profile = db.get_profile(conn)
    if profile["level"] is None:
        raise HTTPException(status_code=400, detail="Save your details in the Plan tab first.")
    plan_data = get_plan(conn)
    try:
        result = plan.review_plan(profile, plan_data)
    except sarvam.SarvamError as e:
        raise HTTPException(
            status_code=502, detail=f"Token Factory review failed ({e.status} {e.code}): {e.message}"
        )

    lang = (body.language_code if body else "en-IN") or "en-IN"
    verdict_text = VERDICT_TEXT.get(result["verdict"], result["verdict"])
    if lang != "en-IN":
        if lang not in MAYURA_LANGUAGES:
            raise HTTPException(status_code=400, detail=f"Unsupported language '{lang}'")
        try:
            verdict_text = sarvam.translate(verdict_text, lang)
            result["notes"] = [sarvam.translate(n, lang) for n in result["notes"]]
        except sarvam.SarvamError:
            pass   # keep the English review rather than fail the whole thing
    result["verdict_text"] = verdict_text
    result["language_code"] = lang
    return result


@app.post("/api/plan/mode")
def set_plan_mode(body: PlanModeIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Switch between Badhao's generated plan and the user's own plan."""
    profile = db.get_profile(conn)
    if body.mode == "custom" and not profile["custom_plan"]:
        raise HTTPException(status_code=400, detail="Add your own days first")
    db.set_profile(conn, "plan_mode", body.mode)
    conn.commit()
    return get_plan(conn)


@app.post("/api/plan/day/{day}/focus")
def set_day_focus(day: int, body: DayFocusIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Substep 4: "arms today instead of legs" — re-focus one day and return the rebuilt week."""
    if day < 1 or day > 7:
        raise HTTPException(status_code=400, detail="Day must be 1 to 7")
    focus = body.focus.strip().lower()
    if focus and focus not in plan.DAY_TEMPLATES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown focus '{focus}'. Pick one of: {', '.join(plan.DAY_FOCUSES)}",
        )
    overrides = _plan_day_focus(conn)
    if focus:
        overrides[str(day)] = focus
    else:
        overrides.pop(str(day), None)
    db.set_profile(conn, "plan_day_focus", json.dumps(overrides))
    conn.commit()
    return get_plan(conn)


@app.get("/api/exercises/{exercise_id}/alternatives")
def exercise_alternatives(
    exercise_id: str,
    direction: str = Query(default="easier", pattern="^(easier|harder)$"),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Substep 3: same-pattern lifts that are easier or harder than this one."""
    _exercise_or_404(conn, exercise_id)
    options = plan.alternatives(_all_exercises(conn), exercise_id, direction)
    return {"exercise_id": exercise_id, "direction": direction, "options": options}


@app.post("/api/plan/swap")
def swap_plan_exercise(body: SwapIn, conn: sqlite3.Connection = Depends(get_conn)):
    """Remember a swap ("too hard" / "too easy") and return the rebuilt week."""
    ex = db.exercise_from_row(_exercise_or_404(conn, body.exercise_id))
    rep = db.exercise_from_row(_exercise_or_404(conn, body.replacement_id))
    if ex["id"] == rep["id"]:
        raise HTTPException(status_code=400, detail="Pick a different lift to swap in")
    if ex["pattern"] != rep["pattern"]:
        raise HTTPException(
            status_code=400,
            detail=f"Swap within the same movement: {ex['name']} is '{ex['pattern']}', "
                   f"{rep['name']} is '{rep['pattern']}'",
        )
    swaps = _plan_swaps(conn)
    swaps[ex["id"]] = rep["id"]
    db.set_profile(conn, "plan_swaps", json.dumps(swaps))
    conn.commit()
    return get_plan(conn)


@app.delete("/api/plan/swaps")
def clear_plan_swaps(conn: sqlite3.Connection = Depends(get_conn)):
    """Undo every swap and return the rebuilt week."""
    db.set_profile(conn, "plan_swaps", "")
    conn.commit()
    return get_plan(conn)



# ------------------------------------------------------------------ voice
@app.post("/api/voice/parse")
async def voice_parse(
    file: UploadFile = File(...),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """A short clip -> transcript (Saaras) -> sets to confirm (rules, else 105B)."""
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="Empty audio clip")
    try:
        stt = sarvam.transcribe(
            audio,
            filename=file.filename or "set.webm",
            content_type=(file.content_type or "audio/webm").split(";")[0],
        )
    except sarvam.SarvamError as e:
        raise HTTPException(
            status_code=502, detail=f"Saaras failed ({e.status} {e.code}): {e.message}"
        )

    exercises = [db.exercise_from_row(r) for r in conn.execute("SELECT * FROM exercises")]
    sets, parser_used = voice.parse_log(stt["transcript"], exercises)
    return {
        "transcript": stt["transcript"],
        "language_code": stt["language_code"],
        "sets": sets,
        "parser": parser_used,
    }


_SPEECH_CACHE: dict[str, bytes] = {}
_SPEECH_CACHE_MAX = 64


@app.post("/api/speak")
def speak(body: SpeakIn):
    """Bulbul v3: text -> wav audio (the coach reads the cues, the timer counts down).

    Short repeated phrases ("10 seconds", "Rest over") are cached, so the rest
    timer does not pay Bulbul for the same line every set.
    """
    key = f"{body.language_code}|{body.speaker}|{body.text}"
    if key in _SPEECH_CACHE:
        return Response(content=_SPEECH_CACHE[key], media_type="audio/wav")
    try:
        wav = sarvam.speak(body.text, body.language_code, body.speaker)
    except sarvam.SarvamError as e:
        raise HTTPException(
            status_code=502, detail=f"Bulbul failed ({e.status} {e.code}): {e.message}"
        )
    if len(_SPEECH_CACHE) >= _SPEECH_CACHE_MAX:
        _SPEECH_CACHE.clear()
    _SPEECH_CACHE[key] = wav
    return Response(content=wav, media_type="audio/wav")
