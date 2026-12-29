"""Thin Sarvam API client for Badhao.

Four calls, one key (SARVAM_API_KEY, sent as `api-subscription-key`):
  - Saaras v4  : speech -> text  (POST /speech-to-text, multipart, <= 30 s clips)
  - Bulbul v3  : text -> speech  (POST /text-to-speech, returns base64 wav)
  - Sarvam 105B: chat            (POST /v2/chat/completions)
  - Mayura v1  : translate       (POST /translate)
"""
from __future__ import annotations

import base64
import json
import os

import httpx

BASE = "https://api.sarvam.ai"
TIMEOUT = 60.0
CHAT_TIMEOUT = 90.0


class SarvamError(RuntimeError):
    def __init__(self, status: int, code: str, message: str, request_id: str = ""):
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        super().__init__(f"Sarvam {status} {code}: {message}")


def api_key() -> str:
    return os.environ.get("SARVAM_API_KEY", "").strip()


def has_key() -> bool:
    return bool(api_key())


def _headers() -> dict[str, str]:
    key = api_key()
    return {"api-subscription-key": key} if key else {}


def _fail(resp: httpx.Response) -> None:
    try:
        err = (resp.json() or {}).get("error") or {}
    except ValueError:
        err = {}
    raise SarvamError(
        resp.status_code,
        err.get("code", "http_error"),
        err.get("message", resp.text[:200]),
        err.get("request_id", ""),
    )


def transcribe(
    audio: bytes,
    filename: str = "set.webm",
    content_type: str = "audio/webm",
    mode: str = "codemix",
    language_code: str = "unknown",
) -> dict:
    """Saaras v4: a clip of 30 s or less -> transcript."""
    files = {"file": (filename, audio, content_type)}
    data = {"model": "saaras:v4", "mode": mode, "language_code": language_code}
    with httpx.Client(timeout=TIMEOUT) as client:
        resp = client.post(f"{BASE}/speech-to-text", files=files, data=data, headers=_headers())
    if resp.status_code != 200:
        _fail(resp)
    body = resp.json()
    return {
        "transcript": (body.get("transcript") or "").strip(),
        "language_code": body.get("language_code") or "",
    }


def chat(
    messages: list[dict],
    max_tokens: int = 500,
    temperature: float = 0.1,
    model: str = "sarvam-105b",
    reasoning_effort: str | None = "none",
) -> str:
    """Chat completions on /v2 — Sarvam 105B by default, or a Token Factory model."""
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    with httpx.Client(timeout=CHAT_TIMEOUT) as client:
        resp = client.post(f"{BASE}/v2/chat/completions", json=payload, headers=_headers())
    if resp.status_code != 200:
        _fail(resp)
    try:
        return resp.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError) as exc:  # odd reply shape
        raise SarvamError(resp.status_code, "bad_response", f"Unexpected chat reply: {exc}") from exc


def chat_tool(
    messages: list[dict],
    tools: list[dict],
    tool_choice: str | dict = "required",
    model: str = "sarvam-105b",
    max_tokens: int = 500,
) -> dict:
    """Chat completions with a tool call: returns the parsed arguments of the first call."""
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "tools": tools,
        "tool_choice": tool_choice,
    }
    with httpx.Client(timeout=CHAT_TIMEOUT) as client:
        resp = client.post(f"{BASE}/v2/chat/completions", json=payload, headers=_headers())
    if resp.status_code != 200:
        _fail(resp)
    try:
        message = resp.json()["choices"][0]["message"]
        calls = message.get("tool_calls") or []
        if not calls:
            raise SarvamError(resp.status_code, "no_tool_call", "the model did not call the tool")
        args = calls[0]["function"]["arguments"]
        return json.loads(args) if isinstance(args, str) else (args or {})
    except (KeyError, IndexError, ValueError) as exc:
        raise SarvamError(resp.status_code, "bad_response", f"Unexpected tool reply: {exc}") from exc


def decide(state, questions: dict, model: str = "sarvam-prism") -> dict:
    """Sarvam Prism: one state + typed questions -> calibrated probabilities (no text)."""
    payload = {"model": model, "state": state, "questions": questions}
    with httpx.Client(timeout=TIMEOUT) as client:
        resp = client.post(f"{BASE}/v2/systemone", json=payload, headers=_headers())
    if resp.status_code != 200:
        _fail(resp)
    return resp.json().get("answers", {})


def translate(text: str, target_language_code: str, source_language_code: str = "en-IN") -> str:
    """Mayura v1: one string -> another Indian language (or English)."""
    payload = {
        "input": text,
        "source_language_code": source_language_code,
        "target_language_code": target_language_code,
        "model": "mayura:v1",
    }
    with httpx.Client(timeout=TIMEOUT) as client:
        resp = client.post(f"{BASE}/translate", json=payload, headers=_headers())
    if resp.status_code != 200:
        _fail(resp)
    return (resp.json().get("translated_text") or "").strip()


def speak(text: str, language_code: str = "en-IN", speaker: str = "shubh") -> bytes:
    """Bulbul v3: text -> wav bytes."""
    payload = {
        "text": text,
        "language_code": language_code,
        "model": "bulbul:v3",
        "speaker": speaker,
        "output_audio_codec": "wav",
        "pace": 1.0,
    }
    with httpx.Client(timeout=TIMEOUT) as client:
        resp = client.post(f"{BASE}/text-to-speech", json=payload, headers=_headers())
    if resp.status_code != 200:
        _fail(resp)
    audios = resp.json().get("audios") or []
    if not audios:
        raise SarvamError(resp.status_code, "bad_response", "No audio in the text-to-speech reply")
    return base64.b64decode("".join(audios))
