"""Fusion and grounding for the Research Desk.

Reciprocal Rank Fusion is the one piece of ranking logic worth pinning down: it
combines independent rankings without letting a single prolific source dominate,
and it must be deterministic. Grounding then answers the only question that
matters for a trader: *is this claim still true, or is it stale?*
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import date, datetime, timedelta

import pytest

from app.services.intel.fusion import (
    mark_window,
    reciprocal_rank_fusion,
    sort_with_window,
)
from app.services.intel.grounding import build_claim_source_map, verify_freshness
from app.services.intel.schema import (
    Claim,
    Freshness,
    FreshnessVerdict,
    IntelItem,
    SourceResult,
    SourceStatus,
)


def _item(url, source="hn", title=None, published=None):
    return IntelItem(
        source=source,
        source_id=url,
        url=url,
        title=title or url,
        published_at=published,
    )


def _result(source, items, status=SourceStatus.OK):
    return SourceResult(source=source, status=status, items=items)


def test_an_item_found_by_two_sources_outranks_single_source_items():
    fused = reciprocal_rank_fusion([
        _result("hn", [_item("https://a", "hn"), _item("https://b", "hn")]),
        _result("github", [_item("https://a", "github")]),
    ])
    assert fused[0].item.url == "https://a"
    assert set(fused[0].sources) == {"hn", "github"}


def test_a_higher_quality_source_wins_at_the_same_rank():
    fused = reciprocal_rank_fusion([
        _result("reddit", [_item("https://reddit", "reddit")]),
        _result("sec", [_item("https://sec", "sec")]),
    ])
    assert fused[0].item.url == "https://sec"


def test_duplicate_urls_are_merged_not_repeated():
    fused = reciprocal_rank_fusion([
        _result("hn", [_item("https://a", "hn")]),
        _result("github", [_item("https://a/", "github")]),
    ])
    assert len(fused) == 1
    assert fused[0].sources == ["hn", "github"]


def test_ties_are_broken_deterministically_by_title():
    fused = reciprocal_rank_fusion([
        _result("hn", [_item("https://z", "hn", title="Zulu")]),
        _result("hn", [_item("https://a", "hn", title="Alpha")]),
    ])
    assert [f.item.title for f in fused] == ["Alpha", "Zulu"]


def test_window_marks_recent_items_and_flags_old_ones():
    as_of = date(2026, 12, 1)
    fused = reciprocal_rank_fusion([
        _result("hn", [
            _item("https://recent", published=datetime(2026, 11, 20)),
            _item("https://old", published=datetime(2026, 6, 1)),
        ]),
    ])
    mark_window(fused, as_of=as_of, window_days=30)
    by_url = {f.item.url: f for f in fused}
    assert by_url["https://recent"].in_window is True
    assert by_url["https://old"].in_window is False


def test_an_item_exactly_on_the_cutoff_is_in_window():
    fused = reciprocal_rank_fusion([
        _result("hn", [_item("https://edge", published=datetime(2026, 11, 1, 12))]),
    ])
    mark_window(fused, as_of=date(2026, 12, 1), window_days=30)
    assert fused[0].in_window is True


def test_undated_items_stay_in_window():
    fused = reciprocal_rank_fusion([_result("hn", [_item("https://undated")])])
    mark_window(fused, as_of=date(2026, 12, 1), window_days=30)
    assert fused[0].in_window is True


def test_out_of_window_evidence_is_demoted_below_in_window_evidence():
    as_of = date(2026, 12, 1)
    fused = reciprocal_rank_fusion([
        _result("sec", [_item("https://old-but-authoritative", "sec",
                              published=datetime(2026, 1, 1))]),
        _result("hn", [_item("https://fresh", "hn", published=datetime(2026, 11, 25))]),
    ])
    mark_window(fused, as_of=as_of, window_days=30)
    ordered = sort_with_window(fused)
    assert ordered[0].item.url == "https://fresh"
    assert ordered[-1].item.url == "https://old-but-authoritative"


def test_claim_citing_a_current_source_is_current():
    as_of = date(2026, 12, 1)
    item = _item("https://a", published=datetime(2026, 11, 25))
    verdict = verify_freshness(
        Claim(claim="AI capex is accelerating", source_ids=["https://a"]),
        {"https://a": item},
        as_of=as_of,
        window_days=30,
    )
    assert verdict.verdict is Freshness.CURRENT


def test_claim_citing_only_stale_sources_is_stale():
    as_of = date(2026, 12, 1)
    item = _item("https://a", published=datetime(2026, 1, 1))
    verdict = verify_freshness(
        Claim(claim="AI capex is accelerating", source_ids=["https://a"]),
        {"https://a": item},
        as_of=as_of,
        window_days=30,
    )
    assert verdict.verdict is Freshness.STALE


def test_claim_with_no_resolvable_source_is_unsupported():
    verdict = verify_freshness(
        Claim(claim="something unreferenced", source_ids=["https://missing"]),
        {},
        as_of=date(2026, 12, 1),
        window_days=30,
    )
    assert verdict.verdict is Freshness.UNSUPPORTED


def test_claim_source_map_only_resolves_known_sources():
    item = _item("https://a")
    mapping = build_claim_source_map(
        [Claim(claim="x", source_ids=["https://a", "https://missing"])],
        {"https://a": item},
    )
    assert mapping["x"] == [item]
