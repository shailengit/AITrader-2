"""Daily research brief: fan out over a topic list, format, and push.

Usage:
  cd backend && ./venv/bin/python scripts/intel_brief.py --dry-run
  cd backend && ./venv/bin/python scripts/intel_brief.py
"""
import argparse
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services import market_calendar as cal  # noqa: E402
from app.services.intel.brief import format_brief  # noqa: E402
from app.services.intel.service import IntelService, default_adapters  # noqa: E402
from app.services.notify import notify  # noqa: E402

DEFAULT_TOPICS = "SPY,QQQ,NVDA"


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily research brief")
    parser.add_argument("--dry-run", action="store_true", help="print without sending")
    parser.add_argument("--topics", default=os.getenv("INTEL_BRIEF_TOPICS", DEFAULT_TOPICS))
    args = parser.parse_args()

    today = date.today()
    if not cal.is_trading_day(today) and not args.dry_run:
        print(f"{today} is not a trading day; no brief sent.")
        return 0

    topics = [topic.strip() for topic in args.topics.split(",") if topic.strip()]
    service = IntelService(default_adapters())
    digests = [service.search(topic, as_of=today, window_days=7, limit_per_source=8) for topic in topics]
    text = format_brief(digests, max_items=5)

    print(text)
    if args.dry_run:
        return 0

    result = notify(
        category="intel_brief",
        text=text,
        dedupe_key=f"intel_brief:{today.isoformat()}",
    )
    print(f"\ndelivered={result.delivered} reason={result.reason} channels={result.channels_sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
