"""3-start lever screen for Golden Cross Concentrated.

One lever at a time, against the pinned profile. Signals are precomputed ONCE
over the whole date range and shared by every run (the adapter takes
`precomputed_signals` / `price_cache`, and each variant gets the precompute
instance's close cache), so the per-run cost is the simulation, not the scan.

Why 3 starts and medians: integer share counts make a single backtest path
chaotic on this stack, so levers are ranked on per-year metrics (CAGR, alpha,
Sharpe, max DD) across starts, never on one run and never on raw totals.

Usage:
  cd backend && ./venv/bin/python scripts/gcc_lever_screen.py
  cd backend && ./venv/bin/python scripts/gcc_lever_screen.py \
      --starts 2018-01-01,2020-01-01,2022-01-01 --ladder baseline,bear05,hold5
"""

import argparse
import json
import statistics as stats
import sys
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO / ".env", override=False)

from sqlalchemy import text  # noqa: E402

from app.db.database import engine  # noqa: E402
from app.services.strategy_backtest_adapter import (  # noqa: E402
    StrategyBacktestAdapter,
)
from app.services.strategies.golden_cross_concentrated import (  # noqa: E402
    GoldenCrossConcentrated,
)

OUTPUT = REPO / "docs" / "reports" / "gcc_lever_screen.json"

#: Each entry differs from `baseline` by exactly one lever.
LADDER = {
    "baseline": {},
    "bear05": {"bear_exposure": 0.50},
    "hold5": {"max_holdings": 5, "sizing_pcts": [0.20] * 5},
    "sector2": {"max_sector_count": 2},
    "trail30": {"trailing_stop": 0.30},
    "ts60": {"time_stop_days": 60},
    # Sizing is the one lever the first screen could not test with the others:
    # score-squared concentrates capital in the top-ranked name.
    "sizing_sq": {"sizing_method": "score_squared"},
    # Diagnostic, not a single lever: every reference default except 3 slots.
    # Shows what the profile loses by departing from the measured set.
    "ref_combo": {
        "bear_exposure": 0.50,
        "max_sector_count": 2,
        "trailing_stop": 0.30,
        "time_stop_days": 60,
        "sizing_method": "score_squared",
    },
    # Same measured risk set, equal weight: does the edge survive without
    # concentrating capital in the top-ranked name?
    "ref_equal": {
        "bear_exposure": 0.50,
        "max_sector_count": 2,
        "trailing_stop": 0.30,
        "time_stop_days": 60,
        "sizing_method": "equal",
    },
    # The reference's own profile: 5 slots, score-squared. Benchmark arm.
    "ref_full": {
        "max_holdings": 5,
        "sizing_pcts": [0.20] * 5,
        "bear_exposure": 0.50,
        "max_sector_count": 2,
        "trailing_stop": 0.30,
        "time_stop_days": 60,
        "sizing_method": "score_squared",
    },
}
METRICS = (
    "cagr_pct", "alpha_pct", "sharpe_ratio", "max_drawdown_pct",
    "win_rate", "profit_factor", "total_trades", "total_return_pct",
    "trades_per_year",
)


def spy_dates(start: str, end: str):
    with engine.connect() as conn:
        rows = conn.execute(
            text('SELECT "Date" FROM spy WHERE "Date" >= :s AND "Date" <= :e '
                 'ORDER BY "Date"'),
            {"s": start, "e": end},
        ).fetchall()
    return [str(r[0])[:10] for r in rows]


def run_one(base, cfg_name, overrides, start, end, signals, price_cache, capital):
    strategy = GoldenCrossConcentrated(**overrides)
    # Reuse the precompute instance's caches: score_holding and should_exit read
    # the close series instead of querying the DB per holding per day.
    strategy._close_cache = base._close_cache
    strategy._cap_min = base._cap_min
    strategy._cap_range = base._cap_range
    result = StrategyBacktestAdapter(strategy).run(
        as_of=start, end=end, capital=capital,
        precomputed_signals=signals, price_cache=price_cache,
    )
    summary = result["summary"]
    row = {"config": cfg_name, "start": start, "end": end}
    row.update({m: summary.get(m) for m in METRICS})
    years = max(
        (date.fromisoformat(end) - date.fromisoformat(start)).days / 365.25,
        0.01,
    )
    row["years"] = round(years, 2)
    row["trades_per_year"] = round(
        float(summary.get("total_trades") or 0) / years, 2)
    row["exit_reasons"] = summary.get("exit_reasons", {})
    return row


def summarize(rows):
    by_config = {}
    for row in rows:
        by_config.setdefault(row["config"], []).append(row)
    out = {}
    for cfg, items in by_config.items():
        out[cfg] = {}
        for metric in METRICS:
            values = [float(i[metric]) for i in items if i.get(metric) is not None]
            if values:
                out[cfg][metric] = {
                    "median": round(stats.median(values), 3),
                    "min": round(min(values), 3),
                    "max": round(max(values), 3),
                    "n": len(values),
                }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--starts", default="2018-01-01,2020-01-01,2022-01-01")
    parser.add_argument("--end", default="2026-11-25")
    parser.add_argument("--capital", type=float, default=100_000.0)
    parser.add_argument("--ladder", default="baseline,bear05,hold5,sector2,trail30")
    args = parser.parse_args()

    starts = [s.strip() for s in args.starts.split(",") if s.strip()]
    names = [n.strip() for n in args.ladder.split(",") if n.strip()]
    unknown = [n for n in names if n not in LADDER]
    if unknown:
        raise SystemExit(f"unknown ladder entries: {unknown}; valid: {sorted(LADDER)}")

    # One precompute for the union range; every run and every start reuses it.
    first = min(starts)
    all_dates = spy_dates(first, args.end)
    if not all_dates:
        raise SystemExit("no SPY dates in range")
    print(f"Precomputing signals once over {first} .. {args.end} "
          f"({len(all_dates)} dates)...")
    base = GoldenCrossConcentrated()
    signals = base.precompute_signals(all_dates, engine)
    price_cache = base.get_precomputed_price_cache() or {}

    rows = []
    for start in starts:
        for name in names:
            print(f"  run: {name:<8} start={start} ...", flush=True)
            rows.append(run_one(base, name, LADDER[name], start, args.end,
                                signals, price_cache, args.capital))

    medians = summarize(rows)
    payload = {"starts": starts, "end": args.end, "capital": args.capital,
               "runs": rows, "medians": medians}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2))
    print(f"\nWrote {OUTPUT}")

    # Report per-year metrics; raw totals are not comparable across start dates.
    print(f"\n{'config':<10} {'CAGR%':>8} {'alpha%':>8} {'Sharpe':>7} "
          f"{'maxDD%':>7} {'win%':>6} {'PF':>5} {'tr/yr':>6}")
    for name in names:
        m = medians[name]
        print(f"{name:<10} "
              f"{m['cagr_pct']['median']:>8.2f} "
              f"{m['alpha_pct']['median']:>8.2f} "
              f"{m['sharpe_ratio']['median']:>7.2f} "
              f"{m['max_drawdown_pct']['median']:>7.2f} "
              f"{m['win_rate']['median']:>6.1f} "
              f"{m['profit_factor']['median']:>5.2f} "
              f"{m['trades_per_year']['median']:>6.1f}")
    print("\nMedian across starts. Per-run detail is in the JSON.")


if __name__ == "__main__":
    main()
