"""Content-addressed cache for forecast runs."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "..", "cache", "forecast")


class ForecastCache:
    def __init__(self, root: Optional[str] = None) -> None:
        self.root = os.path.abspath(root or DEFAULT_ROOT)

    @staticmethod
    def key(
        ticker: str,
        as_of: str,
        model: str,
        horizon: int,
        sample_count: int,
        seed: int,
    ) -> str:
        raw = f"{ticker.upper()}|{as_of}|{model}|{horizon}|{sample_count}|{seed}"
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    def _path(self, key: str) -> str:
        return os.path.join(self.root, f"{key}.json")

    def get(self, key: str) -> Optional[dict]:
        try:
            with open(self._path(key), "r", encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError:
            return None
        except Exception as exc:
            logger.warning("forecast cache read failed: %s", exc)
            return None

    def set(self, key: str, payload: dict) -> None:
        try:
            os.makedirs(self.root, exist_ok=True)
            with open(self._path(key), "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
        except Exception as exc:
            logger.warning("forecast cache write failed: %s", exc)
