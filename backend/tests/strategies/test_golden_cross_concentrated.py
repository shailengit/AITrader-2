"""Golden Cross Concentrated: pinned profile, and parity with its reference.

This class duplicates DailyGoldenCrossRotation's logic by design. The parity
test is the guard: both classes run over the same small universe and dates, and
their signals and exit verdicts must agree exactly. If either copy changes
semantically, this fails.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from sqlalchemy import text

from app.services.strategies import daily_golden_cross as ref_mod
from app.services.strategies import golden_cross_concentrated as new_mod
from app.services.strategies.daily_golden_cross import DailyGoldenCrossRotation
from app.services.strategies.golden_cross_concentrated import (
    GoldenCrossConcentrated,
)

UNIVERSE = ["aapl", "msft", "xom", "jpm", "ko"]


# ── Pinned profile ────────────────────────────────────────────────────

def test_defaults_are_the_specified_profile():
    cfg = GoldenCrossConcentrated().config
    assert (cfg["fast_span"], cfg["slow_span"]) == (20, 200)
    assert cfg["slow_ma_type"] == "ema"
    assert cfg["use_volume_filter"] is False
    assert cfg["max_volatility"] == pytest.approx(0.05)
    assert cfg["angle_weight"] == pytest.approx(0.60)
    assert cfg["cap_weight"] == pytest.approx(0.40)
    assert cfg["max_holdings"] == 3
    assert cfg["max_sector_count"] == 2
    assert cfg["bear_exposure"] == pytest.approx(0.50)
    assert cfg["trailing_stop"] == pytest.approx(0.30)
    assert cfg["take_profit"] == pytest.approx(0.30)
    assert cfg["time_stop_days"] == 60
    assert cfg["min_hold_days"] == 7
    assert cfg["hard_stop_loss"] == 0.0
    assert cfg["sizing_method"] == "equal"
    assert cfg["cost_bps"] == pytest.approx(5.0)


def test_sizing_pcts_are_equal_thirds():
    assert GoldenCrossConcentrated().sizing_pcts == pytest.approx([1 / 3] * 3)


def test_rotation_config_maps_every_lever():
    rc = GoldenCrossConcentrated().get_rotation_config()
    assert rc.sizing_method == "equal"
    assert rc.max_sector_count == 2
    assert rc.bear_exposure == pytest.approx(0.50)
    assert rc.trailing_stop == pytest.approx(0.30)
    assert rc.take_profit == pytest.approx(0.30)
    assert rc.time_stop_days == 60
    assert rc.min_hold_days == 7
    assert rc.hard_stop_loss == 0.0
    assert rc.re_score_holdings is True
    assert rc.protect_winners is True
    assert rc.exit_priority == [
        "strategy_exit", "take_profit", "trailing_stop", "time_stop"]


def test_unknown_override_raises():
    with pytest.raises(ValueError, match="Unknown config key"):
        GoldenCrossConcentrated(fast_spam=10)


def test_bad_sizing_method_raises():
    with pytest.raises(ValueError, match="sizing_method"):
        GoldenCrossConcentrated(sizing_method="market")


# ── Parity with the reference implementation ─────────────────────────

def _engine_or_skip():
    from app.db.database import engine

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"database unavailable: {exc}")
    return engine


def _recent_dates(engine, n=30):
    with engine.connect() as conn:
        rows = conn.execute(text(
            'SELECT "Date" FROM spy WHERE "Date" >= \'2025-01-01\' '
            'ORDER BY "Date"'
        )).fetchall()
    dates = [str(r[0])[:10] for r in rows]
    if len(dates) < n:
        pytest.skip(f"not enough SPY dates for parity test ({len(dates)})")
    return dates[-n:]


def _pair(monkeypatch):
    """New class and the reference configured identically, on a small universe."""
    monkeypatch.setattr(new_mod, "get_all_tickers", lambda engine: list(UNIVERSE))
    monkeypatch.setattr(ref_mod, "get_all_tickers", lambda engine: list(UNIVERSE))
    reference = DailyGoldenCrossRotation(
        max_holdings=3, max_sector_count=2, bear_exposure=0.50,
        trailing_stop=0.30, time_stop_days=60,
        sizing_pcts=[1 / 3, 1 / 3, 1 / 3],
    )
    return GoldenCrossConcentrated(), reference


def _sig_key(signal):
    return (
        signal.ticker,
        signal.entry_date,
        round(float(signal.score), 10),
        round(float(signal.angle), 10),
        round(float(signal.price), 6),
    )


def test_precomputed_signals_match_the_reference(monkeypatch):
    engine = _engine_or_skip()
    dates = _recent_dates(engine)
    new, ref = _pair(monkeypatch)

    new_signals = new.precompute_signals(dates, engine)
    ref_signals = ref.precompute_signals(dates, engine)

    assert set(new_signals) == set(ref_signals) == set(dates)
    for date in dates:
        assert [_sig_key(s) for s in new_signals[date]] == \
               [_sig_key(s) for s in ref_signals[date]], date


def test_exit_verdicts_match_the_reference(monkeypatch):
    engine = _engine_or_skip()
    dates = _recent_dates(engine)
    new, ref = _pair(monkeypatch)
    new.precompute_signals(dates, engine)
    ref.precompute_signals(dates, engine)

    for ticker in UNIVERSE:
        for date in dates[::3]:
            a = new.should_exit(ticker.upper(), date, engine)
            b = ref.should_exit(ticker.upper(), date, engine)
            assert (a.should_close, a.reason) == (b.should_close, b.reason), \
                f"{ticker} {date}"


def test_live_signals_match_the_precomputed_path(monkeypatch):
    """The per-day path and the cached path must rank identically."""
    engine = _engine_or_skip()
    dates = _recent_dates(engine)
    new, _ = _pair(monkeypatch)
    precomputed = new.precompute_signals(dates, engine)

    for date in dates[-5:]:
        live = new.get_signals(date, engine)
        assert [_sig_key(s) for s in live] == \
               [_sig_key(s) for s in precomputed[date]], date
