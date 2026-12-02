"""Query-range helper for minute-bar sessions.

`sp1500_1m."Date"` is a timestamp. A session filter of ``>= D AND <= D`` matches
only bars at exactly midnight — i.e. none — which is how the first smoke run
reported "no data" for a day that does have 9,180 one-minute bars.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.services.intraday.service import session_query_range


def test_session_range_ends_at_the_next_midnight():
    assert session_query_range("2026-11-30") == ("2026-11-30", "2026-12-01")


def test_session_range_handles_a_month_boundary():
    assert session_query_range("2026-12-31") == ("2026-12-31", "2027-01-01")
