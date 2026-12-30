"""OpenCode Go System One client and payload validation (standard library only)."""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import time
from typing import Any

API_HOST = "opencode.ai"
API_PATH = "/inference/go/systemone/v1/systemone"
KEY_ENV = "OPENCODE_GO_API_KEY"
DEFAULT_MODEL = "jev-1.16"
SUPPORTED_MODELS = ("jev-1.16", "jev-1.14", "jev-1.13")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_STATE_CHARS = 200_000
MAX_INSTRUCTIONS_CHARS = 32_000
MAX_CHOICE_OPTIONS = 255


class JevError(Exception):
    """Validation, transport, or upstream error safe to show to the model."""


def _text(value: object, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise JevError(f"{field} must be a non-empty string")
    if len(value) > limit:
        raise JevError(f"{field} is longer than {limit} characters")
    return value.strip()


def normalize_state(raw: object) -> str | dict[str, Any]:
    if isinstance(raw, str):
        state = raw.strip()
        if not state:
            raise JevError("state must not be empty")
        if len(state) > MAX_STATE_CHARS:
            raise JevError(f"state is longer than {MAX_STATE_CHARS} characters")
        return state
    if isinstance(raw, dict):
        if not raw:
            raise JevError("state must not be an empty object")
        try:
            encoded = json.dumps(raw, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise JevError(f"state must be JSON-serializable: {exc}") from exc
        if len(encoded) > MAX_STATE_CHARS:
            raise JevError(f"state is longer than {MAX_STATE_CHARS} characters")
        return raw
    raise JevError("state must be a string or a JSON object")


def _normalize_choice_criteria(qid: str, raw: object) -> dict[str, str]:
    if isinstance(raw, list):
        if not 2 <= len(raw) <= MAX_CHOICE_OPTIONS:
            raise JevError(f"{qid}.criteria must have 2-{MAX_CHOICE_OPTIONS} options")
        normalized: dict[str, str] = {}
        for item in raw:
            label = _text(item, f"{qid}.criteria[]", 500)
            if label in normalized:
                raise JevError(f"{qid}.criteria has duplicate option {label!r}")
            normalized[label] = label
        return normalized
    if isinstance(raw, dict):
        if not 2 <= len(raw) <= MAX_CHOICE_OPTIONS:
            raise JevError(f"{qid}.criteria must have 2-{MAX_CHOICE_OPTIONS} options")
        normalized = {}
        for key, value in raw.items():
            label = _text(key, f"{qid}.criteria key", 500)
            description = _text(value, f"{qid}.criteria[{label!r}]", 2000)
            if label in normalized:
                raise JevError(f"{qid}.criteria has duplicate option {label!r}")
            normalized[label] = description
        return normalized
    raise JevError(f"{qid}.criteria must be an object mapping option to description (or a list of options)")


def _normalize_score_criteria(qid: str, raw: object) -> list[str]:
    if not isinstance(raw, list) or not 2 <= len(raw) <= 64:
        raise JevError(f"{qid}.criteria must be an ordered list of 2-64 level descriptions")
    return [_text(item, f"{qid}.criteria[]", 2000) for item in raw]


def normalize_questions(raw: object, *, max_questions: int = 20) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict) or not raw:
        raise JevError("questions must be a non-empty object mapping question id to specification")
    if len(raw) > max_questions:
        raise JevError(f"too many questions ({len(raw)}); max is {max_questions} per call")
    out: dict[str, dict[str, Any]] = {}
    for qid, spec in raw.items():
        if not isinstance(qid, str) or not qid.strip():
            raise JevError("question ids must be non-empty strings")
        if len(qid) > 64:
            raise JevError(f"question id {qid[:20]!r}... is longer than 64 characters")
        if not isinstance(spec, dict):
            raise JevError(f"{qid}: question specification must be an object")
        unknown = set(spec) - {"type", "instructions", "criteria", "options", "levels"}
        if unknown:
            raise JevError(f"{qid}: unknown field(s) {', '.join(sorted(unknown))}")
        qtype = spec.get("type")
        if qtype == "box":
            raise JevError(f"{qid}: box/image questions are not supported by this tool")
        if qtype not in ("noul", "choice", "score"):
            raise JevError(f"{qid}: type must be 'noul', 'choice', or 'score'")
        instructions = _text(spec.get("instructions"), f"{qid}.instructions", MAX_INSTRUCTIONS_CHARS)
        question: dict[str, Any] = {"type": qtype, "instructions": instructions}
        if qtype == "noul":
            extra = [key for key in ("criteria", "options", "levels") if key in spec]
            if extra:
                raise JevError(f"{qid}: noul takes no {', '.join(extra)}")
        elif qtype == "choice":
            if "levels" in spec:
                raise JevError(f"{qid}: choice takes criteria/options, not levels")
            raw_criteria = spec.get("criteria", spec.get("options"))
            question["criteria"] = _normalize_choice_criteria(qid, raw_criteria)
        else:
            if "options" in spec:
                raise JevError(f"{qid}: score takes criteria/levels, not options")
            raw_criteria = spec.get("criteria", spec.get("levels"))
            question["criteria"] = _normalize_score_criteria(qid, raw_criteria)
        out[qid] = question
    return out


def build_payload(model: str, state: str | dict[str, Any], questions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if model not in SUPPORTED_MODELS:
        raise JevError(f"model {model!r} is not supported; use one of {', '.join(SUPPORTED_MODELS)}")
    return {"model": model, "state": state, "questions": questions}


def encode_payload(payload: dict[str, Any]) -> bytes:
    try:
        return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise JevError(f"request is not valid JSON: {exc}") from exc


def _redact(text: str, secret: str) -> str:
    if secret:
        text = text.replace(secret, "[redacted]")
    return text


def _upstream_message(raw: bytes) -> str:
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()[:300]
            return json.dumps(error, ensure_ascii=False)[:300]
        if isinstance(error, str) and error.strip():
            return error.strip()[:300]
        if isinstance(parsed.get("message"), str):
            return parsed["message"].strip()[:300]
    return raw.decode("utf-8", "replace").strip()[:300] or "no error detail"


def call_api(body: bytes, *, api_key: str, timeout_s: float) -> tuple[dict[str, Any], int]:
    """POST to OpenCode Go and return (parsed response, latency_ms). Never follows redirects."""
    started = time.monotonic()
    connection: http.client.HTTPSConnection | None = None
    try:
        connection = http.client.HTTPSConnection(
            API_HOST,
            timeout=max(1.0, float(timeout_s)),
            context=ssl.create_default_context(),
        )
        connection.request(
            "POST",
            API_PATH,
            body=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "hermes-opencode-jev/0.1",
            },
        )
        response = connection.getresponse()
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        status = response.status
    except (socket.timeout, TimeoutError) as exc:
        raise JevError(timeout_message(timeout_s)) from exc
    except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
        raise JevError(f"OpenCode Go request failed: {_redact(str(exc), api_key)}") from exc
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass

    latency_ms = int((time.monotonic() - started) * 1000)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise JevError("OpenCode Go response exceeded the 2 MiB safety limit")
    if status != 200:
        raise JevError(f"OpenCode Go returned HTTP {status}: {_redact(_upstream_message(raw), api_key)}")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JevError(f"OpenCode Go returned invalid JSON: {_redact(str(exc), api_key)}") from exc
    if not isinstance(parsed, dict):
        raise JevError("OpenCode Go returned a non-object JSON response")
    if not isinstance(parsed.get("answers"), dict):
        raise JevError("OpenCode Go returned no answers object")
    return parsed, latency_ms


def timeout_message(timeout_s: float) -> str:
    return f"OpenCode Go request timed out after {float(timeout_s):.1f}s"
