"""Smoke-test the intraday desk against the real databases.

Usage:
  cd backend && ./venv/bin/python scripts/intraday_smoke.py --session 2026-11-30
"""
import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.intraday.service import (  # noqa: E402
    build_session_plan,
    scan_setups,
    time_machine,
)

TICKERS = ["AAPL", "MSFT", "NVDA", "AMD", "TSLA", "AMZN", "META", "GOOGL", "NFLX", "AVGO"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", default="2026-11-30")
    parser.add_argument("--ticker", default="AAPL")
    args = parser.parse_args()

    hits = scan_setups(TICKERS, args.session)
    print(json.dumps({"daily_setups": [asdict(hit) for hit in hits]}, indent=2, default=str))

    plan = build_session_plan(args.ticker, args.session)
    print(json.dumps(plan, indent=2, default=str))

    if plan.get("triggered") and plan.get("plan"):
        state = plan["state"]
        exit_plan = plan["plan"]
        result = time_machine(
            args.ticker,
            entry=float(state["trigger_price"]),
            stop=float(exit_plan["stop_price"]),
            target=float(exit_plan["targets"][0]),
            end_date=args.session,
            sessions=30,
            n_paths=1000,
        )
        print(json.dumps({"time_machine": asdict(result)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
