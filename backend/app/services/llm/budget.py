"""Hard ceilings for an LLM-driven run."""
from __future__ import annotations

import time
from typing import Callable


class BudgetExceeded(RuntimeError):
    """Raised before a call that would exceed a step, token or time ceiling."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"LLM budget exceeded: {reason}")


class Budget:
    """Steps, tokens and wall-clock time for one bounded run.

    The clock is injectable so tests do not sleep.
    """

    def __init__(
        self,
        max_steps: int = 20,
        max_tokens: int = 100_000,
        max_seconds: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.max_seconds = max_seconds
        self.clock = clock
        self.steps = 0
        self.tokens = 0
        self._started: float | None = None

    def start(self) -> "Budget":
        if self._started is None:
            self._started = self.clock()
        return self

    @property
    def elapsed(self) -> float:
        if self._started is None:
            return 0.0
        return self.clock() - self._started

    def check(self) -> None:
        self.start()
        if self.steps >= self.max_steps:
            raise BudgetExceeded("steps")
        if self.tokens >= self.max_tokens:
            raise BudgetExceeded("tokens")
        if self.elapsed >= self.max_seconds:
            raise BudgetExceeded("seconds")

    def record(self, steps: int = 0, tokens: int = 0) -> None:
        self.start()
        self.steps += steps
        self.tokens += tokens

    def as_dict(self) -> dict:
        return {
            "steps": self.steps,
            "tokens": self.tokens,
            "elapsed": round(self.elapsed, 3),
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "max_seconds": self.max_seconds,
        }
