"""Accounts: password hashing, sign-up, sign-in and the session token."""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
PBKDF2_ROUNDS = 120_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ROUNDS).hex()
    return f"pbkdf2${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
    except (ValueError, AttributeError):
        return False
    if scheme != "pbkdf2":
        return False
    got = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ROUNDS).hex()
    return secrets.compare_digest(got, digest)


def public(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "email": row["email"], "username": row["username"]}


def create_user(conn: sqlite3.Connection, email: str, username: str, password: str) -> sqlite3.Row:
    """Insert a user. Raises sqlite3.IntegrityError if the email or username is taken."""
    row = conn.execute(
        "INSERT INTO users (email, username, password_hash, created_at) VALUES (?, ?, ?, ?) RETURNING id",
        (email, username, hash_password(password), datetime.now(timezone.utc).isoformat()),
    ).fetchone()
    return conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()


def find_user(conn: sqlite3.Connection, identifier: str) -> sqlite3.Row | None:
    """Look a user up by email or username."""
    ident = identifier.strip().lower()
    return conn.execute(
        "SELECT * FROM users WHERE lower(email) = ? OR lower(username) = ?", (ident, ident)
    ).fetchone()


def new_token(conn: sqlite3.Connection, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO auth_tokens (token, user_id, created_at) VALUES (?, ?, ?)",
        (token, user_id, datetime.now(timezone.utc).isoformat()),
    )
    return token


def user_for_token(conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    return conn.execute(
        "SELECT u.* FROM auth_tokens t JOIN users u ON u.id = t.user_id WHERE t.token = ?",
        (token,),
    ).fetchone()


# ------------------------------------------------------------------ Google sign-in
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


def google_configured() -> bool:
    return bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"))


def google_exchange(code: str, redirect_uri: str) -> dict:
    """Trade the ?code for a token, then read the Google profile (email, name)."""
    import httpx

    client_id = os.environ["GOOGLE_CLIENT_ID"]
    client_secret = os.environ["GOOGLE_CLIENT_SECRET"]
    with httpx.Client(timeout=30.0) as client:
        tok = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if tok.status_code != 200:
            raise ValueError(
                f"Google token exchange failed ({tok.status_code}): {tok.text[:200]} "
                f"[redirect_uri sent: {redirect_uri}]"
            )
        access_token = tok.json().get("access_token")
        if not access_token:
            raise ValueError("Google returned no access token")
        info = client.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
        if info.status_code != 200:
            raise ValueError(f"Google profile fetch failed: {info.status_code}")
        data = info.json()
    if not data.get("email"):
        raise ValueError("Google account has no email")
    return {"email": data["email"], "name": data.get("name", "")}


def unique_username(conn: sqlite3.Connection, base: str) -> str:
    """A free username made from an email's local part."""
    cleaned = re.sub(r"[^a-z0-9_]", "", base.lower())[:16] or "user"
    if len(cleaned) < 3:
        cleaned = f"{cleaned}_user"
    name = cleaned
    i = 1
    while conn.execute("SELECT 1 FROM users WHERE lower(username) = ?", (name,)).fetchone():
        i += 1
        name = f"{cleaned[:16]}{i}"
    return name


def find_or_create_google_user(conn: sqlite3.Connection, email: str, name: str) -> sqlite3.Row:
    """Sign in an existing account by email, or make one (no password) for a new Google user."""
    email = email.strip().lower()
    row = conn.execute("SELECT * FROM users WHERE lower(email) = ?", (email,)).fetchone()
    if row:
        return row
    username = unique_username(conn, email.split("@")[0])
    row = conn.execute(
        "INSERT INTO users (email, username, password_hash, created_at) VALUES (?, ?, ?, ?) RETURNING id",
        (email, username, "google$", datetime.now(timezone.utc).isoformat()),
    ).fetchone()
    return conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
