"""Screener packs: pure evaluation over bars + a small context.

Each pack must fail closed (None) when its data is missing, and PEAD must never
read an earnings period that ends after the run date.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pandas as pd
import pytest

from app.services.screening.packs import get_pack, list_packs
from app.services.screening.packs.canslim import CanslimPack
from app.services.screening.packs.pead import PeadPack
from app.services.screening.packs.stockbee import StockbeeBurstPack
from app.services.screening.packs.vcp import VcpPack


def bars(closes, volumes=None):
    n = len(closes)
    return pd.DataFrame({
        "Open": closes,
        "High": [c * 1.005 for c in closes],
        "Low": [c * 0.995 for c in closes],
        "Close": closes,
        "Volume": volumes or [1_000_000] * n,
    })


def test_registry_lists_the_implemented_packs():
    slugs = {pack["slug"] for pack in list_packs()}
    assert {"vcp", "stockbee", "pead", "canslim"} <= slugs
    assert get_pack("vcp").slug == "vcp"
    assert get_pack("nope") is None


def test_vcp_fires_on_a_trending_name_with_a_tight_range_and_dry_volume():
    closes = [100 + 0.2 * i for i in range(210)]
    volumes = [1_000_000] * 205 + [400_000] * 5
    result = VcpPack().evaluate("AAA", bars(closes, volumes), {})
    assert result is not None
    assert result.ticker == "AAA"
    assert "volume dry-up" in result.reasons


def test_vcp_rejects_a_wide_swinging_range():
    closes = [100 + 0.2 * i for i in range(195)] + [150, 160, 140, 155, 145, 160, 140,
                                                    155, 145, 160, 140, 150, 160, 140, 150]
    volumes = [1_000_000] * 205 + [400_000] * 5
    result = VcpPack().evaluate("AAA", bars(closes, volumes), {})
    assert result is None


def test_vcp_rejects_a_downtrend():
    closes = [200 - 0.2 * i for i in range(210)]
    assert VcpPack().evaluate("AAA", bars(closes), {}) is None


def test_stockbee_fires_on_a_four_percent_move_with_volume_expansion():
    closes = [100.0] * 24 + [105.0]
    volumes = [1_000_000] * 24 + [2_000_000]
    result = StockbeeBurstPack().evaluate("AAA", bars(closes, volumes), {})
    assert result is not None
    assert result.metrics["gain"] == pytest.approx(0.05)


def test_stockbee_rejects_a_two_percent_move():
    closes = [100.0] * 24 + [102.0]
    volumes = [1_000_000] * 24 + [2_000_000]
    assert StockbeeBurstPack().evaluate("AAA", bars(closes, volumes), {}) is None


def test_stockbee_rejects_a_big_move_on_average_volume():
    closes = [100.0] * 24 + [105.0]
    volumes = [1_000_000] * 25
    assert StockbeeBurstPack().evaluate("AAA", bars(closes, volumes), {}) is None


def test_stockbee_ignores_nan_bars():
    closes = [100.0] * 24 + [float("nan")]
    volumes = [1_000_000] * 24 + [2_000_000]
    assert StockbeeBurstPack().evaluate("AAA", bars(closes, volumes), {}) is None


def test_vcp_ignores_nan_bars():
    closes = [100 + 0.2 * i for i in range(210)]
    closes[-1] = float("nan")
    assert VcpPack().evaluate("AAA", bars(closes), {}) is None


def test_pead_uses_a_reported_earnings_period():
    closes = [100 + 0.5 * i for i in range(25)]
    context = {"as_of": "2026-11-30", "earnings": {"period_end": "2026-11-15", "surprise_pct": 10.0}}
    result = PeadPack().evaluate("AAA", bars(closes), context)
    assert result is not None
    assert result.metrics["surprise_pct"] == pytest.approx(10.0)


def test_pead_ignores_an_earnings_period_after_the_run_date():
    closes = [100 + 0.5 * i for i in range(25)]
    context = {"as_of": "2026-11-30", "earnings": {"period_end": "2026-12-15", "surprise_pct": 50.0}}
    assert PeadPack().evaluate("AAA", bars(closes), context) is None


def test_pead_falls_back_to_reported_eps_growth_when_no_estimates_exist():
    closes = [100 + 0.5 * i for i in range(25)]
    context = {
        "as_of": "2026-11-30",
        "earnings": {"period_end": "2026-11-15", "eps_growth_yoy": 12.0},
    }
    result = PeadPack().evaluate("AAA", bars(closes), context)
    assert result is not None
    assert "EPS growth" in result.reasons[0]
    assert result.metrics["surprise_pct"] == pytest.approx(12.0)


def test_canslim_fires_on_a_leader_with_eps_growth_and_a_healthy_market():
    closes = [100 + 0.25 * i for i in range(210)]     # ends at ~152, at the 52-week high
    context = {
        "eps_growth_qoq": 30.0,
        "relative_strength": 0.08,
        "market": {"distribution_status": "NORMAL"},
    }
    result = CanslimPack().evaluate("AAA", bars(closes), context)
    assert result is not None
    assert "new-high proximity" in result.reasons


def test_canslim_rejects_a_name_far_below_its_high():
    closes = [200 - 0.4 * i for i in range(210)]      # ends near 116, well below the high
    context = {
        "eps_growth_qoq": 30.0,
        "relative_strength": 0.08,
        "market": {"distribution_status": "NORMAL"},
    }
    assert CanslimPack().evaluate("AAA", bars(closes), context) is None


def test_canslim_respects_a_hostile_market():
    closes = [100 + 0.25 * i for i in range(210)]
    context = {
        "eps_growth_qoq": 30.0,
        "relative_strength": 0.08,
        "market": {"distribution_status": "SEVERE"},
    }
    assert CanslimPack().evaluate("AAA", bars(closes), context) is None
