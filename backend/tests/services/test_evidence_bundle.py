"""Evidence bundle: stable citable ids, provenance, and figure grounding.

The analyst desk and intel digest must never state a number that isn't in the
evidence they were given. `coach.llm._validate_numbers` already enforces that for
Coach reports; this bundle gives the new surfaces the same guarantee with
explicit ``eN`` citations.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from app.services.decisions.evidence import (
    EvidenceBundle,
    EvidenceItem,
    evidence_numbers,
    figures_grounded,
)


def _item(uri="https://example.com/a", title="Q3 revenue grew 23%", **kw):
    return EvidenceItem(
        source_type=kw.pop("source_type", "web"),
        source_uri=uri,
        title=title,
        snippet=kw.pop("snippet", "Revenue grew 23% to $1.2B"),
        **kw,
    )


def test_ids_are_sequential_and_citable():
    bundle = EvidenceBundle()
    assert bundle.add(_item(uri="https://a")) == "e1"
    assert bundle.add(_item(uri="https://b")) == "e2"
    assert bundle.get("e2").source_uri == "https://b"


def test_identical_content_is_deduplicated():
    bundle = EvidenceBundle()
    first = bundle.add(_item(uri="https://a", title="same"))
    second = bundle.add(_item(uri="https://a", title="same"))
    assert first == second
    assert len(bundle) == 1


def test_different_uri_is_a_new_item():
    bundle = EvidenceBundle()
    assert bundle.add(_item(uri="https://a")) != bundle.add(_item(uri="https://b"))


def test_unknown_id_raises():
    with pytest.raises(KeyError):
        EvidenceBundle().get("e9")


def test_render_is_deterministic_and_carries_ids():
    bundle = EvidenceBundle()
    bundle.add(_item(uri="https://a", title="A"))
    bundle.add(_item(uri="https://b", title="B"))
    rendered = bundle.render()
    assert rendered.splitlines()[0].startswith("e1 ")
    assert "https://b" in rendered
    assert bundle.render() == rendered


def test_figure_present_in_evidence_is_grounded():
    items = [_item()]
    ok, unmatched = figures_grounded("Revenue grew 23% this quarter.", items)
    assert ok is True
    assert unmatched == []


def test_figure_absent_from_evidence_is_rejected():
    ok, unmatched = figures_grounded("Revenue grew 41% this quarter.", [_item()])
    assert ok is False
    assert "41" in unmatched


def test_small_derived_counts_are_allowed():
    # Matches coach.llm's existing heuristic: small integers are counts.
    ok, _ = figures_grounded("3 analysts agree.", [_item()])
    assert ok is True


def test_text_without_numbers_is_grounded():
    ok, unmatched = figures_grounded("No numbers here.", [])
    assert ok is True
    assert unmatched == []


def test_dates_are_not_treated_as_figures():
    ok, unmatched = figures_grounded("As of 2026-11-30 the trend held.", [_item()])
    assert ok is True
    assert unmatched == []


def test_evidence_numbers_include_snippet_and_payload():
    item = _item(snippet="margin was 18.5%")
    nums = evidence_numbers([item])
    assert "18.5" in nums
