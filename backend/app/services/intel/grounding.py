"""Claim -> source mapping and freshness verdicts.

``CONTRADICTED`` is deliberately never produced here: deciding that two sources
disagree needs the analyst desk. This module only answers what the evidence can
prove — current, stale, or unsupported.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List

from app.services.intel.schema import (
    Claim,
    Freshness,
    FreshnessVerdict,
    IntelItem,
)


def build_claim_source_map(
    claims: Iterable[Claim], items_by_url: Dict[str, IntelItem]
) -> Dict[str, List[IntelItem]]:
    mapping: Dict[str, List[IntelItem]] = {}
    for claim in claims:
        resolved = [items_by_url[url] for url in claim.source_ids if url in items_by_url]
        mapping[claim.claim] = resolved
    return mapping


def verify_freshness(
    claim: Claim,
    items_by_url: Dict[str, IntelItem],
    *,
    as_of: date,
    window_days: int,
) -> FreshnessVerdict:
    resolved = [items_by_url[url] for url in claim.source_ids if url in items_by_url]
    if not resolved:
        return FreshnessVerdict(
            claim=claim.claim, verdict=Freshness.UNSUPPORTED, source_ids=[]
        )

    cutoff = as_of - timedelta(days=window_days)
    for item in resolved:
        if item.published_at is None:
            return FreshnessVerdict(
                claim=claim.claim,
                verdict=Freshness.CURRENT,
                source_ids=[i.url for i in resolved],
            )
        if item.published_at.date() >= cutoff:
            return FreshnessVerdict(
                claim=claim.claim,
                verdict=Freshness.CURRENT,
                source_ids=[i.url for i in resolved],
            )

    return FreshnessVerdict(
        claim=claim.claim,
        verdict=Freshness.STALE,
        source_ids=[i.url for i in resolved],
    )
