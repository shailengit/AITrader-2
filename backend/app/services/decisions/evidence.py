"""Evidence records the analyst desk and intel digest cite as ``e1``, ``e2`` ...

The bundle is deliberately small: it is the only thing an LLM may treat as fact.
`figures_grounded` reuses `coach.llm._extract_numbers`, the same extractor that
already guards Coach reports, so a generated memo cannot invent a metric.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.services.coach.llm import _extract_numbers

logger = logging.getLogger(__name__)

MAX_SMALL_COUNT = 100


@dataclass(frozen=True)
class EvidenceItem:
    source_type: str
    source_uri: str
    title: str
    snippet: str = ""
    published_at: Optional[datetime] = None
    as_of_date: Optional[date] = None
    reliability: float = 0.5
    provenance: Dict[str, Any] = field(default_factory=dict)
    payload: Dict[str, Any] = field(default_factory=dict)
    id: str = ""

    @property
    def content_hash(self) -> str:
        raw = f"{self.source_type}\x1f{self.source_uri}\x1f{self.title}".encode()
        return hashlib.sha256(raw).hexdigest()


class EvidenceBundle:
    """Insertion-ordered evidence with stable, gap-free citation ids."""

    def __init__(self) -> None:
        self._items: Dict[str, EvidenceItem] = {}
        self._by_hash: Dict[str, str] = {}

    def add(self, item: EvidenceItem) -> str:
        digest = item.content_hash
        existing = self._by_hash.get(digest)
        if existing is not None:
            return existing
        eid = f"e{len(self._items) + 1}"
        self._items[eid] = replace(item, id=eid)
        self._by_hash[digest] = eid
        return eid

    def extend(self, items: Iterable[EvidenceItem]) -> List[str]:
        return [self.add(item) for item in items]

    def get(self, eid: str) -> EvidenceItem:
        return self._items[eid]

    @property
    def ids(self) -> List[str]:
        return list(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self):
        return iter(self._items.values())

    def render(self, max_snippet: int = 280) -> str:
        lines = []
        for item in self._items.values():
            line = f"{item.id} [{item.source_type}] {item.title} — {item.source_uri}"
            if item.snippet:
                line = f"{line}\n    {item.snippet[:max_snippet]}"
            lines.append(line)
        return "\n".join(lines)


def _variants(value: float) -> set:
    rounded = f"{value:.4f}".rstrip("0").rstrip(".")
    return {rounded, f"{value:.2f}", f"{value:.0f}", str(value)}


def _payload_numbers(node: Any, out: set) -> None:
    if isinstance(node, dict):
        for value in node.values():
            _payload_numbers(value, out)
    elif isinstance(node, list):
        for value in node:
            _payload_numbers(value, out)
    elif isinstance(node, bool):
        return
    elif isinstance(node, (int, float)):
        out |= _variants(float(node))
    elif isinstance(node, str):
        out.update(_extract_numbers(node))


def evidence_numbers(items: Iterable[EvidenceItem]) -> set:
    out: set = set()
    for item in items:
        text = " ".join(filter(None, [item.title, item.snippet]))
        out.update(_extract_numbers(text))
        _payload_numbers(item.payload, out)
    return out


def _is_derived_count(token: str, text: str) -> bool:
    """Small integers used as counts are fine; ``41%`` is a figure, not a count."""
    if not re.fullmatch(r"-?\d+", token):
        return False
    value = float(token)
    if not (value.is_integer() and 0 <= value <= MAX_SMALL_COUNT):
        return False
    percent = rf"(?<![0-9a-zA-Z]){re.escape(token)}\s*%"
    return re.search(percent, text) is None


def figures_grounded(text: str, items: Iterable[EvidenceItem]) -> Tuple[bool, List[str]]:
    """Return (ok, unmatched numbers) for generated prose."""
    items = list(items)
    allowed = evidence_numbers(items)
    unmatched: List[str] = []
    for token in _extract_numbers(text):
        if token in allowed:
            continue
        try:
            value = float(token)
        except ValueError:
            unmatched.append(token)
            continue
        if _variants(value) & allowed:
            continue
        if _is_derived_count(token, text):
            continue
        unmatched.append(token)
    return (not unmatched), unmatched


# ---------------------------------------------------------------------------
# Persistence. Thin by design: the pure logic above is what tests exercise.
# ---------------------------------------------------------------------------

def save_bundle(session, bundle: EvidenceBundle, as_of_date: Optional[date] = None) -> int:
    """Insert the bundle's items, tolerating duplicates by content hash."""
    from sqlalchemy import text

    saved = 0
    for item in bundle:
        try:
            result = session.execute(
                text(
                    "INSERT INTO evidence_item "
                    "(source_type, source_uri, title, snippet, published_at, as_of_date, "
                    " content_hash, reliability, provenance) "
                    "VALUES (:source_type, :source_uri, :title, :snippet, :published_at, "
                    "        :as_of_date, :content_hash, :reliability, CAST(:provenance AS jsonb)) "
                    "ON CONFLICT (content_hash) DO NOTHING"
                ),
                {
                    "source_type": item.source_type,
                    "source_uri": item.source_uri,
                    "title": item.title,
                    "snippet": item.snippet,
                    "published_at": item.published_at,
                    "as_of_date": item.as_of_date or as_of_date,
                    "content_hash": item.content_hash,
                    "reliability": item.reliability,
                    "provenance": json.dumps(item.provenance),
                },
            )
            saved += max(result.rowcount or 0, 0)
        except Exception as exc:
            logger.warning("evidence insert failed for %s: %s", item.source_uri, exc)
    return saved
