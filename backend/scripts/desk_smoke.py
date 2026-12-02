"""Smoke-test the analyst desk against the configured local/cloud model.

Usage:
  cd backend && ./venv/bin/python scripts/desk_smoke.py --ticker AAPL --as-of 2026-11-30
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.decisions.service import run_desk  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", default="AAPL")
    parser.add_argument("--as-of", default="2026-11-30")
    parser.add_argument("--rounds", type=int, default=0)
    args = parser.parse_args()

    result = run_desk(args.ticker, as_of=args.as_of, rounds=args.rounds)
    summary = {
        "ticker": result.get("ticker"),
        "as_of": result.get("as_of"),
        "run_id": result.get("run_id"),
        "stored": result.get("stored"),
        "grounded": result.get("grounded"),
        "budget": result.get("budget"),
        "error": result.get("error"),
        "memo": (result.get("memo") or "")[:400],
        "dashboard": result.get("dashboard"),
    }
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
