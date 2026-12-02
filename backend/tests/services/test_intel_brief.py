"""The daily brief is a plain-text digest pushed through the notification service."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from datetime import date, datetime, timezone

from app.services.intel.brief import format_brief
from app.services.intel.schema import FusedItem, IntelDigest, IntelItem, SourceStatus


def _fused(title, in_window=True, sources=("hn",)):
    return FusedItem(
        item=IntelItem(
            source="hn", source_id=title, url=f"https://x/{title}", title=title,
            published_at=datetime(2026, 11, 25, tzinfo=timezone.utc),
        ),
        score=0.01,
        in_window=in_window,
        sources=list(sources),
    )


def _digest(query, fused, status=None):
    return IntelDigest(
        query=query,
        as_of=date(2026, 12, 1),
        window_days=30,
        fused=fused,
        source_status=status or {"hn": SourceStatus.OK},
    )


def test_brief_names_each_topic_and_its_item_count():
    text = format_brief([_digest("NVDA", [_fused("GPU demand")])])
    assert "NVDA" in text
    assert "1 item" in text
    assert "GPU demand" in text


def test_brief_reports_degraded_sources():
    text = format_brief([
        _digest("NVDA", [], status={"hn": SourceStatus.OK, "github": SourceStatus.RATE_LIMITED})
    ])
    assert "github: rate_limited" in text


def test_brief_marks_out_of_window_evidence():
    text = format_brief([_digest("NVDA", [_fused("old story", in_window=False)])])
    assert "[older]" in text


def test_brief_caps_the_items_per_topic():
    fused = [_fused(f"story {i}") for i in range(10)]
    text = format_brief([_digest("NVDA", fused)], max_items=3)
    assert text.count("story ") == 3


def test_brief_says_so_when_a_topic_has_no_evidence():
    text = format_brief([_digest("NVDA", [])])
    assert "no evidence in window" in text
