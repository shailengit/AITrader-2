"""Adapter contract shared by every research source."""
from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.services.intel.schema import SourceResult


class SourceAdapter(Protocol):
    name: str
    reliability: float
    requires_auth: bool

    def search(self, query: str, *, since: datetime, limit: int) -> SourceResult:
        ...
