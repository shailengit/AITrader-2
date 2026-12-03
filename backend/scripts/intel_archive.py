"""Archive the Research Desk's sources once per day.

Runs the keyless research fanout for a topic list and persists each digest to
the `intel_*` tables, building a forward-looking historical record. Skips a
topic that was already archived today unless --force is passed.

Usage:
  cd backend && ./venv/bin/python scripts/intel_archive.py
  cd backend && ./venv/bin/python scripts/intel_archive.py --topics NVDA,MSFT --force
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.intel.service import IntelService, default_adapters  # noqa: E402
from app.services.intel.store import persist_digest  # noqa: E402

DEFAULT_TOPICS = (
    "AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AMD,NFLX,AVGO,"
    "JPM,XOM,JNJ,V,MA,COST,HD,PG,UNH,LLY,"
    "ORCL,CRM,ADBE,KO,PEP,WMT,DIS,CSCO,INTC,BA,"
    "AI capex,Federal Reserve"
)


def already_archived(topic: str, as_of: str) -> bool:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT 1 FROM intel_query WHERE query_text = :q AND as_of_date = :d LIMIT 1"
                ),
                {"q": topic, "d": as_of},
            ).first()
        return row is not None
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--topics", default=os.getenv("INTEL_ARCHIVE_TOPICS", DEFAULT_TOPICS))
    parser.add_argument("--window-days", type=int, default=2)
    parser.add_argument("--limit-per-source", type=int, default=10)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    today = date.today().isoformat()
    topics = [t.strip() for t in args.topics.split(",") if t.strip()]
    service = IntelService(default_adapters())

    archived, skipped, failed = [], [], []
    for topic in topics:
        if not args.force and already_archived(topic, today):
            skipped.append(topic)
            continue
        try:
            digest = service.search(
                topic, as_of=date.fromisoformat(today), window_days=args.window_days,
                limit_per_source=args.limit_per_source,
            )
            query_id = persist_digest(digest)
        except Exception as exc:
            failed.append({"topic": topic, "error": str(exc)})
            continue
        archived.append({
            "topic": topic,
            "items": len(digest.fused),
            "status": {name: status.value for name, status in digest.source_status.items()},
            "query_id": query_id,
        })

    print(json.dumps({
        "date": today,
        "archived": archived,
        "skipped": skipped,
        "failed": failed,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
