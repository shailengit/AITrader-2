"""
Golden Cross Concentrated Strategy
==================================
EMA20/EMA200 golden cross, three slots, equal weight.

Ranks by: 60% causal crossover angle + 40% market cap.
Exits: death cross, death-cross warning, take profit, trailing stop, time stop,
or rotation out.
Risk profile: 3 holdings, equal weight, max 2 per sector, 50% exposure when
SPY < SMA(200), 30% trail, 30% take profit, 60d time stop, 7d minimum hold,
no hard stop. The risk set is the measured configuration from the reference
lineage; see docs/strategies/golden_cross_concentrated-spec.md.
Entry filter: 14d daily-return std <= 5%. Volume filter available but OFF.

The banner is generated from the strategy's live config, so it cannot drift
from what the strategy actually does.

Indicators are always loaded from an early fixed date, so EMA200 is converged
before the first simulated day; a shortfall is printed as a WARMUP WARNING.

This is a THIN WRAPPER: it delegates to StrategyBacktestAdapter and the in-app
Strategy class, so the standalone and in-app paths are identical by
construction.

Usage:
  cd backend && ./venv/bin/python ../strategies/golden_cross_concentrated.py
  cd backend && ./venv/bin/python ../strategies/golden_cross_concentrated.py \
      2020-01-01 2026-11-25 100000
"""

import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

# Credentials come from the repo-root .env (single source of truth), not from
# hardcoded fallbacks in the script.
_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")
if os.path.exists(_ENV_PATH):
    try:
        from dotenv import load_dotenv

        load_dotenv(_ENV_PATH, override=False)
    except ImportError:
        pass

from app.services.strategy_backtest_adapter import StrategyBacktestAdapter
from app.services.strategies.golden_cross_concentrated import (
    GoldenCrossConcentrated,
)

# ── Configuration ──
# Override on the command line: <as_of> <end> <capital>
AS_OF = "2020-01-01"
END = "2026-11-25"
CAPITAL = 100_000.0


def main():
    as_of = sys.argv[1] if len(sys.argv) > 1 else AS_OF
    end = sys.argv[2] if len(sys.argv) > 2 else END
    capital = float(sys.argv[3]) if len(sys.argv) > 3 else CAPITAL

    strategy = GoldenCrossConcentrated()
    cfg = strategy.config
    vol_confirm = (
        f"Volume > {cfg['volume_ma_span']}-day avg volume"
        if cfg["use_volume_filter"] else "disabled"
    )

    print("=" * 80)
    print("  GOLDEN CROSS CONCENTRATED")
    print("=" * 80)
    print(f"  Period:      {as_of} -> {end}")
    print(f"  Capital:     ${capital:,.2f}")
    print(f"  Holdings:    Top {cfg['max_holdings']} (rotate daily)")
    print(f"  Ranking:     {cfg['angle_weight']:.0%} angle + "
          f"{cfg['cap_weight']:.0%} market cap")
    print(f"  MAs:         EMA{cfg['fast_span']} fast / "
          f"{cfg['slow_ma_type'].upper()}{cfg['slow_span']} slow")
    print(f"  Trailing:    {cfg['trailing_stop']:.0%}")
    print(f"  Take Profit: {cfg['take_profit']:.0%}")
    print(f"  Time Stop:   {cfg['time_stop_days']} days")
    print(f"  Min Hold:    {cfg['min_hold_days']} days")
    hard_stop = ("off" if cfg["hard_stop_loss"] <= 0
                 else f"{cfg['hard_stop_loss']:.0%}")
    print(f"  Hard Stop:   {hard_stop}")
    print(f"  Max/Sector:  {cfg['max_sector_count']} per sector")
    print(f"  Vol Filter:  >{cfg['max_volatility']:.0%} daily std (skip)")
    print(f"  Vol Confirm: {vol_confirm}")
    print(f"  Sizing:      Equal weight ({cfg['sizing_method']})")
    print(f"  Bear Mode:   {cfg['bear_exposure']:.0%} exposure when SPY < SMA(200)")
    print(f"  DC Warning:  spread < {cfg['dc_warning_spread']:g} (exit)")
    print(f"  Cost:        {cfg['cost_bps']:g} bps/side")
    print(f"  Warmup:      EMA{cfg['slow_span']} converged (>=830 bars before start)")
    print("=" * 80)

    adapter = StrategyBacktestAdapter(strategy)
    result = adapter.run(as_of=as_of, end=end, capital=capital)
    s = result["summary"]

    print(f"\n{'='*80}")
    print("  PORTFOLIO SUMMARY")
    print("=" * 80)
    print(f"  Initial Capital:  ${s['initial_capital']:>12,.2f}")
    print(f"  Final Portfolio:  ${s['final_portfolio']:>12,.2f}")
    print(f"  Total Return:     {s['total_return_pct']:>+11.2f}%")
    print(f"  CAGR:             {s.get('cagr_pct', 0):>+11.2f}%")
    print(f"  SPY Return:       {s['spy_return_pct']:>+11.2f}%")
    print(f"  Alpha:            {s['alpha_pct']:>+11.2f}%")
    print(f"\n  -- Trade Statistics --")
    print(f"  Total Trades:     {s['total_trades']:>11}")
    print(f"  Win Rate:         {s['win_rate']:>10.1f}%")
    print(f"  Profit Factor:    {s['profit_factor']:>11.2f}")
    print(f"  Sharpe:           {s['sharpe_ratio']:>11.2f}")
    print(f"  Max DD:           {s['max_drawdown_pct']:>10.1f}%")

    reasons = s.get("exit_reasons", {})
    if reasons:
        print(f"\n  -- Exit Reasons --")
        for reason, count in sorted(reasons.items(), key=lambda x: -x[1]):
            print(f"  {reason:>22}: {count} trades")

    warmup = result.get("warmup_warnings", [])
    if warmup:
        print(f"\n  -- WARMUP WARNINGS --")
        for w in warmup:
            print(f"  ! {w}")
    else:
        print(f"\n  -- Warmup --")
        print(f"  OK EMA{cfg['slow_span']} converged for every scanned ticker")

    print(f"\n{'='*80}")
    print("  DONE")
    print("=" * 80)

    report_dir = os.path.join(os.path.dirname(__file__), "..", "docs", "reports")
    os.makedirs(report_dir, exist_ok=True)
    out = os.path.join(report_dir, "golden_cross_concentrated_result.json")
    # Full result: the HTML report needs trades and the equity curve, not just
    # the KPIs.
    with open(out, "w") as f:
        json.dump({
            "strategy": strategy.get_name(),
            "as_of": as_of,
            "end": end,
            "capital": capital,
            "config": cfg,
            "summary": s,
            "trades": result["trades"],
            "daily_equity": result["daily_equity"],
            "warmup_warnings": result.get("warmup_warnings", []),
        }, f, indent=2, default=str)
    print(f"  Result written to {out}")

    return result


if __name__ == "__main__":
    main()
