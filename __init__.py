"""OpenCode Go Jev (System One) decision plugin for Hermes Agent."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Literal

from hermes_sdk import Plugin, Services, ToolCall, ToolError, ToolParams
from pydantic import Field, model_validator

from . import client
from .presets import PRESETS

plugin = Plugin()


class EvaluateInput(ToolParams):
    state: str | dict[str, Any] = Field(
        description=(
            "Everything the judgment needs: pasted text, a compact situation summary, "
            "or a JSON object. Put dates, known facts and context here; Jev has no memory "
            "or clock. Do not silently shorten long state."
        )
    )
    questions: dict[str, dict[str, Any]] | None = Field(
        default=None,
        description=(
            "Map of question_id -> {type, instructions, criteria?}. Types: 'noul' "
            "(yes/no), 'choice' (criteria object mapping option -> description, or a list "
            "of options), 'score' (criteria/levels: ordered list of level descriptions, "
            "lowest first). Ask atomic questions and bundle all judgments on the same "
            "state in this one call."
        ),
    )
    preset: Literal["task_triage", "next_step", "relevance"] | None = Field(
        default=None,
        description="Built-in question set to use instead of questions: task_triage, next_step, or relevance.",
    )

    @model_validator(mode="after")
    def _exactly_one_question_source(self) -> "EvaluateInput":
        if (self.questions is None) == (self.preset is None):
            raise ValueError("provide exactly one of questions or preset")
        return self


def _has_key(services: Services) -> bool:
    try:
        return bool((services.secrets.get(client.KEY_ENV) or "").strip())
    except Exception:
        return False


def _int_setting(ctx: ToolCall, key: str, default: int, low: int, high: int) -> int:
    try:
        value = int(ctx.services.settings.get(key, default))
    except Exception:
        value = default
    return max(low, min(high, value))


def _model_name(ctx: ToolCall) -> str:
    try:
        value = ctx.services.settings.get("model_name", client.DEFAULT_MODEL)
    except Exception:
        return client.DEFAULT_MODEL
    return value.strip() if isinstance(value, str) and value.strip() else client.DEFAULT_MODEL


def _log_decision(services: Services, record: dict[str, Any]) -> None:
    try:
        directory = Path(services.data_dir)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "decisions.jsonl"
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
    except Exception:
        # Logging must never turn a successful decision into a failed tool call.
        pass


@plugin.tool(
    available=_has_key,
    summary="Ask Jev (System One) batched typed judgments",
    requires_env=(client.KEY_ENV,),
)
def jev_evaluate(ctx: ToolCall, inputs: EvaluateInput) -> dict[str, Any]:
    """Ask Jev, a System One decision model, typed questions about one state.

    Use Jev for bounded judgments (yes/no gates, classification from fixed options,
    rubric scores, triage batches), not prose or multi-step reasoning. Jev returns
    calibrated probabilities and typed answers; code decides thresholds and actions.

    Ask atomic questions, put all questions about the same state in ONE call, and put
    dates/facts in state because Jev has no clock or memory. Examples:
    questions={"transient": {"type": "noul", "instructions": "Is this failure transient?"},
    "owner": {"type": "choice", "instructions": "Which team owns this?",
    "criteria": {"backend": "APIs and services", "frontend": "Web UI", "infra": "Hosts and CI"}},
    "severity": {"type": "score", "instructions": "How severe is this bug?",
    "criteria": ["Cosmetic", "Minor", "Major", "Blocks release"]}}.
    Or pass preset="task_triage", "next_step", or "relevance".
    """
    key = (ctx.services.secrets.get(client.KEY_ENV) or "").strip()
    if not key:
        return ToolError(
            f"{client.KEY_ENV} is not set for this profile; add it to the profile env or install the plugin with the key.",
            {"reason": "missing_key"},
        )

    model = _model_name(ctx)
    timeout_s = _int_setting(ctx, "timeout_s", 30, 5, 120)
    max_questions = _int_setting(ctx, "max_questions", 20, 1, 64)
    max_payload_bytes = _int_setting(ctx, "max_payload_bytes", 65536, 1024, 1048576)

    try:
        if inputs.preset is not None:
            questions = PRESETS[inputs.preset]
        else:
            questions = inputs.questions or {}
        normalized_questions = client.normalize_questions(questions, max_questions=max_questions)
        payload = client.build_payload(
            model=model,
            state=client.normalize_state(inputs.state),
            questions=normalized_questions,
        )
        body = client.encode_payload(payload)
    except client.JevError as exc:
        return ToolError(str(exc), {"reason": "invalid_argument"})

    if len(body) > max_payload_bytes:
        return ToolError(
            f"request payload is {len(body)} bytes, above max_payload_bytes={max_payload_bytes}; "
            "shorten the state or raise the setting instead of truncating silently",
            {"reason": "payload_too_large"},
        )

    started = time.monotonic()
    try:
        response, latency_ms = client.call_api(body, api_key=key, timeout_s=timeout_s)
    except client.JevError as exc:
        return ToolError(str(exc), {"reason": "upstream_error"})

    answers = response.get("answers")
    if not isinstance(answers, dict):
        return ToolError("OpenCode Go returned no answers object", {"reason": "bad_response"})
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    opencode = usage.get("opencode") if isinstance(usage.get("opencode"), dict) else {}

    result: dict[str, Any] = {
        "ok": True,
        "model": response.get("model") if isinstance(response.get("model"), str) else model,
        "answers": answers,
        "latency_ms": latency_ms if isinstance(latency_ms, int) else int((time.monotonic() - started) * 1000),
    }
    if usage:
        result["usage"] = usage
    if opencode:
        billing: dict[str, Any] = {}
        for key_name, out_name in (
            ("billing_source", "source"),
            ("list_cost", "list_cost_usd"),
            ("allowance", "allowance_usd"),
        ):
            if key_name in opencode:
                billing[out_name] = opencode[key_name]
        if billing:
            result["billing"] = billing

    if ctx.services.settings.get("log_decisions", False) is True:
        _log_decision(
            ctx.services,
            {
                "ts": int(time.time()),
                "model": result["model"],
                "latency_ms": result["latency_ms"],
                "questions": [
                    {"id": qid, "type": qspec.get("type")}
                    for qid, qspec in normalized_questions.items()
                ],
                "answers": answers,
                "billing": result.get("billing", {}),
            },
        )
    return result


plugin.skill(
    "jev-questions",
    "skills/jev-questions/SKILL.md",
    description="Design atomic Jev/System One questions and combine calibrated answers in code.",
)
