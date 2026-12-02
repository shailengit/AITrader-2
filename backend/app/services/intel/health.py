"""Per-source circuit breaker.

Three consecutive failures open the circuit for a cooldown; a success resets the
count. The orchestrator then reports the source as DISABLED instead of quietly
returning no results.
"""
from __future__ import annotations

import time
from typing import Callable, Dict


class SourceHealth:
    def __init__(
        self,
        failure_threshold: int = 3,
        cooldown_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.clock = clock
        self._failures: Dict[str, int] = {}
        self._opened_at: Dict[str, float] = {}

    def record(self, source: str, ok: bool) -> None:
        if ok:
            self._failures[source] = 0
            self._opened_at.pop(source, None)
            return
        failures = self._failures.get(source, 0) + 1
        self._failures[source] = failures
        if failures >= self.failure_threshold:
            self._opened_at[source] = self.clock()

    def is_available(self, source: str) -> bool:
        opened_at = self._opened_at.get(source)
        if opened_at is None:
            return True
        if self.clock() - opened_at >= self.cooldown_seconds:
            self._opened_at.pop(source, None)
            self._failures[source] = 0
            return True
        return False
