"""Universe construction and daily setup detection.

All pure functions over bars — no database and no clock. The tests use synthetic
frames so the rules, not the data, are what is being verified.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.intraday.setups import (
    bull_flag,
    breakout_20d,
    oversold_rsi,
    reclaim_ma20,
    scan_daily,
)
from app.services.intraday.universe import build_universe


def frame(closes, volumes=None):
    n = len(closes)
    return pd.DataFrame({
        "Date": pd.date_range("2026-01-01", periods=n).strftime("%Y-%m-%d"),
        "Open": closes,
        "High": [c * 1.01 for c in closes],
        "Low": [c * 0.99 for c in closes],
        "Close": closes,
        "Volume": volumes or [2_000_000] * n,
    })


# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------

def _row(ticker, close, avg_volume, name="Example Corp", sector="Tech"):
    return {"ticker": ticker, "name": name, "sector": sector,
            "close": close, "avg_volume": avg_volume}


def test_universe_drops_penny_stocks():
    rows = [_row("AAA", 3.0, 5_000_000), _row("BBB", 25.0, 5_000_000)]
    tickers = [row.ticker for row in build_universe(rows)]
    assert tickers == ["BBB"]


def test_universe_drops_illiquid_names():
    rows = [_row("AAA", 25.0, 100_000), _row("BBB", 25.0, 5_000_000)]
    tickers = [row.ticker for row in build_universe(rows)]
    assert tickers == ["BBB"]


@pytest.mark.parametrize("name", [
    "Acme Acquisition Corp Warrant",
    "Acme Holdings Units",
    "Acme Rights",
    "Acme Preferred Depositary Shares",
])
def test_universe_drops_warrants_units_rights_and_preferred(name):
    rows = [_row("AAA", 25.0, 5_000_000, name=name)]
    assert build_universe(rows) == []


def test_universe_sorts_by_dollar_volume_and_truncates():
    rows = [
        _row("LOW", 10.0, 1_000_000),     # $10M
        _row("HIGH", 100.0, 5_000_000),   # $500M
        _row("MID", 50.0, 2_000_000),     # $100M
    ]
    universe = build_universe(rows, max_tickers=2)
    assert [row.ticker for row in universe] == ["HIGH", "MID"]
    assert universe[0].dollar_volume == pytest.approx(500_000_000)


def test_universe_keeps_the_sector():
    universe = build_universe([_row("AAA", 25.0, 5_000_000, sector="Energy")])
    assert universe[0].sector == "Energy"


# ---------------------------------------------------------------------------
# Setups
# ---------------------------------------------------------------------------

def test_breakout_requires_closing_above_the_prior_high():
    hit = breakout_20d(frame([100.0] * 20 + [110.0]))
    assert hit is not None
    assert hit.setup == "breakout_20d"
    assert hit.trigger_price == pytest.approx(110.0)


def test_breakout_ignores_a_flat_series():
    assert breakout_20d(frame([100.0] * 21)) is None


def test_breakout_needs_enough_history():
    assert breakout_20d(frame([100.0] * 5)) is None


def test_bull_flag_needs_a_prior_run_then_a_tight_range():
    run = [100 + 1.5 * i for i in range(15)]          # +22.5% over 15 sessions
    flag = [121.0, 122.0, 121.5, 122.2, 121.8]        # tight last five
    hit = bull_flag(frame(run + flag))
    assert hit is not None
    assert hit.setup == "bull_flag"


def test_bull_flag_rejects_a_wide_last_five():
    run = [100 + 1.5 * i for i in range(15)]
    wide = [110.0, 125.0, 112.0, 128.0, 115.0]
    assert bull_flag(frame(run + wide)) is None


def test_reclaim_ma20_requires_yesterday_below_and_today_above():
    closes = [100.0] * 17 + [95.0, 92.0, 90.0, 120.0]
    hit = reclaim_ma20(frame(closes))
    assert hit is not None
    assert hit.setup == "reclaim_ma20"


def test_reclaim_ma20_rejects_a_name_already_above_the_average():
    closes = [100.0 + 0.5 * i for i in range(25)]
    assert reclaim_ma20(frame(closes)) is None


def test_oversold_rsi_detects_a_relentless_decline():
    closes = [100.0 - i for i in range(25)]
    hit = oversold_rsi(frame(closes))
    assert hit is not None
    assert hit.setup == "oversold_rsi"


def test_oversold_rsi_rejects_a_strong_uptrend():
    closes = [100.0 + i for i in range(25)]
    assert oversold_rsi(frame(closes)) is None


def test_scan_daily_collects_every_setup_that_fires():
    hit_frame = frame([100.0] * 20 + [110.0])
    hits = scan_daily("AAA", hit_frame)
    assert any(hit.setup == "breakout_20d" for hit in hits)
    assert all(hit.ticker == "AAA" for hit in hits)
