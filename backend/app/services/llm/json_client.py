"""Ask a model for a JSON object, or fail. Never return a partial decision.

Local models are reached through the native Ollama ``/api/chat`` path
(`exit_gate.ollama.make_completer`); the OpenAI ``/v1`` route silently returns
empty content for the qwen3 family, which this repo has already been bitten by.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Callable, Dict, List, Optional, Sequence

from app.services.llm.budget import Budget

logger = logging.getLogger(__name__)

Messages = Sequence[Dict[str, str]]
Completer = Callable[[Messages], str]

_SCHEMA_INSTRUCTION = "Return ONLY a valid JSON object. No prose, no markdown fences."


class JsonResponseError(RuntimeError):
    """The model did not produce a usable JSON object after the allowed retries."""


def _strip_fences(text: str) -> str:
    stripped = (text or "").strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _report(on_call: Optional[Callable[[dict], None]], record: dict) -> None:
    if on_call is None:
        return
    try:
        on_call(record)
    except Exception as exc:  # a usage logger must never break a run
        logger.warning("LLM usage logger failed: %s", exc)


def complete_json(
    prompt: str,
    *,
    completer: Completer,
    purpose: str,
    required_keys: Sequence[str] = (),
    validator: Optional[Callable[[dict], object]] = None,
    budget: Optional[Budget] = None,
    repair_attempts: int = 1,
    model: str = "",
    on_call: Optional[Callable[[dict], None]] = None,
) -> dict:
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": _SCHEMA_INSTRUCTION},
        {"role": "user", "content": prompt},
    ]
    last_error: Optional[Exception] = None
    total_tokens = 0

    for _ in range(repair_attempts + 1):
        if budget is not None:
            budget.check()
        text = completer(messages)
        tokens = max(1, len(text or "") // 4)
        total_tokens += tokens
        if budget is not None:
            budget.record(steps=1, tokens=tokens)

        try:
            data = json.loads(_strip_fences(text))
            if not isinstance(data, dict):
                raise ValueError("response was not a JSON object")
            missing = [key for key in required_keys if key not in data]
            if missing:
                raise ValueError(f"missing required keys: {', '.join(missing)}")
            if validator is not None:
                validator(data)
            _report(
                on_call,
                {
                    "purpose": purpose,
                    "model": model,
                    "tokens": total_tokens,
                    "ok": True,
                    "error": None,
                },
            )
            return data
        except Exception as exc:  # noqa: BLE001 - retry any validation failure
            last_error = exc
            messages = list(messages) + [
                {"role": "assistant", "content": text or ""},
                {
                    "role": "user",
                    "content": (
                        f"That reply was invalid ({exc}). "
                        "Return ONLY valid JSON satisfying the required keys."
                    ),
                },
            ]

    logger.warning("LLM JSON failure for %s: %s", purpose, last_error)
    _report(
        on_call,
        {
            "purpose": purpose,
            "model": model,
            "tokens": total_tokens,
            "ok": False,
            "error": str(last_error),
        },
    )
    raise JsonResponseError(f"{purpose}: {last_error}") from last_error


def from_prompt_completer(complete: Callable[[str], str]) -> Completer:
    """Adapt the existing `complete(prompt) -> str` contract to chat messages."""

    def wrapped(messages: Messages) -> str:
        return complete("\n\n".join(m["content"] for m in messages))

    return wrapped


def local_completer(model: Optional[str] = None, **kwargs) -> Completer:
    """Native Ollama completer for the project's configured model."""
    from app.services.exit_gate.ollama import make_completer

    model_id = model or os.getenv("OLLAMA_MODEL_ID", "glm-5:cloud")
    kwargs.setdefault("max_tokens", 1024)
    kwargs.setdefault("think", False)
    return from_prompt_completer(make_completer(model_id, **kwargs))
