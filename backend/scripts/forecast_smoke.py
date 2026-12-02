"""Smoke-test the forecast surface.

Usage:
  cd backend && ./venv/bin/python scripts/forecast_smoke.py --ticker AAPL --model naive
  ENABLE_KRONOS=1 ./venv/bin/python scripts/forecast_smoke.py --model kronos --horizon 5 --samples 2
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.forecaster.service import run_forecast  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", default="AAPL")
    parser.add_argument("--as-of", default="2026-11-30")
    parser.add_argument("--horizon", type=int, default=20)
    parser.add_argument("--model", default="naive", choices=["auto", "naive", "kronos"])
    parser.add_argument("--samples", type=int, default=None)
    parser.add_argument("--seed", type=int, default=19)
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    result = run_forecast(
        args.ticker,
        as_of=args.as_of,
        horizon=args.horizon,
        model=args.model,
        sample_count=args.samples,
        seed=args.seed,
        use_cache=not args.no_cache,
    )
    summary = {
        "ticker": result.get("ticker"),
        "as_of": result.get("as_of"),
        "model": result.get("model"),
        "device": result.get("device"),
        "run_id": result.get("run_id"),
        "stored": result.get("stored"),
        "cached": result.get("cached"),
        "last_close": result.get("last_close"),
        "direction_prob": result.get("direction_prob"),
        "horizon": result.get("horizon"),
        "latency_ms": result.get("latency_ms"),
        "n_paths": len(result.get("paths") or []),
        "p50_head": (result.get("p50") or [])[:5],
        "p05_head": (result.get("p05") or [])[:5],
        "p95_head": (result.get("p95") or [])[:5],
        "error": result.get("error"),
    }
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
