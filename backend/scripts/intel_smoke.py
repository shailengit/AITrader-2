"""Smoke-test the Research Desk against the real keyless sources.

Usage:
  cd backend && ./venv/bin/python scripts/intel_smoke.py "NVDA"
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.intel.service import IntelService, default_adapters  # noqa: E402


def main() -> int:
    query = sys.argv[1] if len(sys.argv) > 1 else "NVDA"
    digest = IntelService(default_adapters()).search(
        query, as_of=date.today(), window_days=30, limit_per_source=5
    )
    print(
        json.dumps(
            {
                "query": digest.query,
                "as_of": digest.as_of.isoformat(),
                "source_status": {k: v.value for k, v in digest.source_status.items()},
                "n_fused": len(digest.fused),
                "top": [
                    {
                        "title": fused.item.title[:80],
                        "url": fused.item.url,
                        "sources": fused.sources,
                        "score": round(fused.score, 5),
                        "in_window": fused.in_window,
                    }
                    for fused in digest.fused[:5]
                ],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
