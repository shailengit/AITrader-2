"""Reciprocal Rank Fusion with source-quality priors and window demotion.

Weighted RRF (K=60) is the same composition the last30days engine uses: each
source contributes ``prior / (k + rank)`` and an item found by several independent
sources accumulates. Out-of-window evidence is demoted below everything in the
window, regardless of how authoritative its source is.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional

from app.services.intel.schema import FusedItem, IntelItem, SourceResult

RRF_K = 60

# Editorial trust priors, not popularity. A filing outranks a forum post.
SOURCE_PRIORS: Dict[str, float] = {
    "sec": 0.95,
    "hn": 0.85,
    "arxiv": 0.90,
    "github": 0.80,
    "youtube": 0.75,
    "web": 0.80,
    "stocktwits": 0.60,
    "reddit": 0.60,
    "x": 0.68,
    "polymarket": 0.50,
}
DEFAULT_PRIOR = 0.50


def _identity(item: IntelItem) -> str:
    url = (item.url or "").rstrip("/").lower()
    return url or f"{item.source}:{item.source_id}"


def reciprocal_rank_fusion(
    results: Iterable[SourceResult],
    k: int = RRF_K,
    priors: Optional[Dict[str, float]] = None,
) -> List[FusedItem]:
    priors = priors or SOURCE_PRIORS
    best: Dict[str, FusedItem] = {}

    for result in results:
        prior = priors.get(result.source, DEFAULT_PRIOR)
        for rank, item in enumerate(result.items, start=1):
            contribution = prior * (1.0 / (k + rank))
            key = _identity(item)
            existing = best.get(key)
            if existing is None:
                best[key] = FusedItem(
                    item=item, score=contribution, sources=[result.source]
                )
            else:
                existing.score += contribution
                if result.source not in existing.sources:
                    existing.sources.append(result.source)

    return sorted(best.values(), key=lambda fused: (-fused.score, fused.item.title))


def mark_window(fused: Iterable[FusedItem], as_of: date, window_days: int) -> None:
    cutoff = as_of - timedelta(days=window_days)
    for entry in fused:
        published = entry.item.published_at
        if published is None:
            entry.in_window = True
        else:
            entry.in_window = published.date() >= cutoff


def sort_with_window(fused: Iterable[FusedItem]) -> List[FusedItem]:
    return sorted(
        fused, key=lambda entry: (not entry.in_window, -entry.score, entry.item.title)
    )
