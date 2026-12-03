"""Extract a large daily-bar corpus from sp1500_1d for Kronos fine-tuning.

Writes one CSV per ticker in the format the Kronos fine-tune pipeline expects:
timestamps,open,high,low,close,volume,amount, plus a manifest with totals.

Usage:
  cd backend && PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python scripts/kronos_build_corpus.py \
      --limit 1000 --start 2005-01-01
"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

import pandas as pd  # noqa: E402

from app.services.data_service import DataService  # noqa: E402
from app.services.forecaster.finetune import to_corpus_frame  # noqa: E402
from app.services.markov.posture_service import filter_supported  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "kronos_corpus"
MIN_BARS = 300
PRICE_COLUMNS = ["open", "high", "low", "close"]


def universe(limit: int) -> list:
    from sqlalchemy import text

    from app.db.database import engine

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT ticker FROM stock_metadata "
                "WHERE ticker IS NOT NULL AND market_cap IS NOT NULL "
                "ORDER BY market_cap DESC LIMIT :n"
            ),
            {"n": limit},
        ).all()
    return filter_supported([row[0] for row in rows])


def fetch(ticker: str, start: str, end: str):
    try:
        frame = DataService.get_ohlcv_data(ticker, start, end, frequency="daily")
    except Exception as exc:
        return ticker, None, str(exc)
    if frame is None or len(frame) < MIN_BARS:
        return ticker, None, "insufficient bars"
    return ticker, frame, None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--start", default="2005-01-01")
    parser.add_argument("--end", default=None)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--out", default=str(OUT_DIR))
    args = parser.parse_args()

    end = args.end or date.today().isoformat()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    tickers = universe(args.limit)
    print(f"universe: {len(tickers)} tickers, {args.start} -> {end}", flush=True)

    manifest = {
        "start": args.start,
        "end": end,
        "requested": len(tickers),
        "files": [],
        "skipped": [],
    }
    total_bars = 0

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for symbol, frame, error in pool.map(
            lambda ticker: fetch(ticker, args.start, end), tickers
        ):
            if frame is None:
                manifest["skipped"].append({"ticker": symbol, "reason": error})
                continue
            corpus = to_corpus_frame(frame)
            corpus.to_csv(out_dir / f"{symbol}.csv", index=False)
            manifest["files"].append(
                {
                    "ticker": symbol,
                    "file": f"{symbol}.csv",
                    "rows": int(len(corpus)),
                    "first": str(corpus["timestamps"].iloc[0])[:10],
                    "last": str(corpus["timestamps"].iloc[-1])[:10],
                }
            )
            total_bars += len(corpus)
            if len(manifest["files"]) % 50 == 0:
                print(f"written {len(manifest['files'])} files, {total_bars} bars", flush=True)

    manifest["n_files"] = len(manifest["files"])
    manifest["n_bars"] = total_bars
    manifest["n_skipped"] = len(manifest["skipped"])
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({
        "files": manifest["n_files"],
        "bars": manifest["n_bars"],
        "skipped": manifest["n_skipped"],
        "dir": str(out_dir),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
