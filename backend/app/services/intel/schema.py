"""Pydantic contracts for the Research Desk (schema_version 1.0)."""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SourceStatus(str, Enum):
    OK = "ok"
    PARTIAL = "partial"
    RATE_LIMITED = "rate_limited"
    DISABLED = "disabled"
    ERROR = "error"


class Freshness(str, Enum):
    CURRENT = "current"
    STALE = "stale"
    CONTRADICTED = "contradicted"
    UNSUPPORTED = "unsupported"


class IntelItem(BaseModel):
    source: str
    source_id: str
    url: str
    title: str
    snippet: str = ""
    author: str = ""
    published_at: Optional[datetime] = None
    engagement: float = 0.0
    metadata: Dict[str, Any] = Field(default_factory=dict)


class SourceResult(BaseModel):
    source: str
    status: SourceStatus
    items: List[IntelItem] = Field(default_factory=list)
    error: Optional[str] = None
    latency_ms: int = 0
    degraded: bool = False


class FusedItem(BaseModel):
    item: IntelItem
    score: float
    in_window: bool = True
    sources: List[str] = Field(default_factory=list)


class Claim(BaseModel):
    claim: str
    source_ids: List[str] = Field(default_factory=list)


class FreshnessVerdict(BaseModel):
    claim: str
    verdict: Freshness
    source_ids: List[str] = Field(default_factory=list)


class IntelDigest(BaseModel):
    query: str
    as_of: date
    window_days: int
    schema_version: str = "1.0"
    fused: List[FusedItem] = Field(default_factory=list)
    source_status: Dict[str, SourceStatus] = Field(default_factory=dict)
    claims: List[Claim] = Field(default_factory=list)
    freshness: List[FreshnessVerdict] = Field(default_factory=list)
    markdown: str = ""
