"""Smoke-run SetupRotationStrategy through the real StrategyBacktestAdapter.

Loads the top-N universe, vectorizes the four setups, and prints the run
summary plus a setup/exit breakdown. This is the "does it actually trade"
check for the strategy, not a performance claim.

Usage:
  cd backend && ./venv/bin/python scripts/setup_rotation_smoke.py
  cd backend && ./venv/bin/python scripts/setup_rotation_smoke.py --start 2024-01-01 --end 2024-12-31 --universe 150
"""
import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--end", default="2024-12-31")
    parser.add_argument("--universe", type=int, default=400)
    parser.add_argument("--capital", type=float, default=100_000.0)
    args = parser.parse_args()

    from app.services.strategies.setup_rotation import SetupRotationStrategy
    from app.services.strategy_backtest_adapter import StrategyBacktestAdapter

    strategy = SetupRotationStrategy(universe_size=args.universe)
    adapter = StrategyBacktestAdapter(strategy)
    result = adapter.run(
        as_of=args.start, end=args.end, capital=args.capital
    )

    trades = result.get("trades", [])
    summary = result.get("summary", {})
    sides = Counter(t.get("side", "?") for t in trades)
    exits = Counter(
        t.get("exit_reason", "?") for t in trades if t.get("side") == "SELL"
    )

    print(json.dumps({
        "start": args.start,
        "end": args.end,
        "universe_size": args.universe,
        "trade_rows": len(trades),
        "sides": dict(sides),
        "exit_reasons": dict(exits),
        "warmup_warnings": strategy.get_warmup_warnings(),
        "summary": summary,
    }, indent=2, default=str))
    return 0 if trades else 1


if __name__ == "__main__":
    raise SystemExit(main())
