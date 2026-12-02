"""File/env kill switch for live runners.

Set `TRADE_KILL_SWITCH=1` (or create the flag file) to stop new orders. A global
stop is the one control that must work even when the database or the API is
unhealthy, so it is deliberately file-based and dependency-free.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Dict, Optional

DEFAULT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "runtime", "halt.flag"
)


def _path(path: Optional[str] = None) -> str:
    return os.path.abspath(path or os.getenv("TRADE_KILL_SWITCH_PATH") or DEFAULT_PATH)


def _env_halt() -> bool:
    return os.getenv("TRADE_KILL_SWITCH", "").strip().lower() in {"1", "true", "yes", "on"}


def is_halted(path: Optional[str] = None) -> bool:
    return _env_halt() or os.path.exists(_path(path))


def status(path: Optional[str] = None) -> Dict[str, object]:
    resolved = _path(path)
    env_halt = _env_halt()
    file_halt = os.path.exists(resolved)
    reason = ""
    if file_halt:
        try:
            with open(resolved, "r", encoding="utf-8") as handle:
                reason = handle.read().strip()
        except Exception:
            reason = "unreadable halt flag"
    if env_halt:
        reason = reason or "TRADE_KILL_SWITCH=1"
    return {"halted": env_halt or file_halt, "reason": reason, "path": resolved}


def halt(reason: str, path: Optional[str] = None) -> bool:
    resolved = _path(path)
    try:
        os.makedirs(os.path.dirname(resolved), exist_ok=True)
        with open(resolved, "w", encoding="utf-8") as handle:
            handle.write(f"{datetime.utcnow().isoformat()}Z {reason}\n")
        return True
    except Exception:
        return False


def resume(path: Optional[str] = None) -> bool:
    resolved = _path(path)
    try:
        if os.path.exists(resolved):
            os.remove(resolved)
        return True
    except Exception:
        return False
