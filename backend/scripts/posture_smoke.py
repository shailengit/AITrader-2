"""Smoke-test market posture and a screener pack against the real database.

Usage:
  cd backend && ./venv/bin/python scripts/posture_smoke.py --limit 100 --pack vcp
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

from app.services.markov.posture_service import (  # noqa: E402
    compute_snapshot,
    persist_snapshot,
)
from app.services.screening.packs.runner import run_pack  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--pack", default="vcp")
    parser.add_argument("--as-of", default=None)
    args = parser.parse_args()

    snapshot = compute_snapshot(args.as_of, universe_limit=args.limit)
    stored = persist_snapshot(snapshot)
    print(json.dumps({"stored": stored, "posture": asdict(snapshot)}, indent=2))

    pack = run_pack(args.pack, as_of=args.as_of, universe_limit=max(20, args.limit // 2))
    summary = {key: pack[key] for key in ("pack", "as_of", "universe_size", "n_hits", "stored")}
    print(json.dumps({"pack_run": summary, "top": pack["results"][:5]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
