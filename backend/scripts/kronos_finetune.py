"""Fine-tune Kronos on the local daily-bar corpus.

Usage:
  cd backend && PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python scripts/kronos_finetune.py \
      --steps 1000 --max-files 200 --batch 16 --out data/kronos_finetuned
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.forecaster.finetune import FineTuneConfig, finetune  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default=str(BACKEND / "data" / "kronos_corpus"))
    parser.add_argument("--out", default=str(BACKEND / "data" / "kronos_finetuned"))
    parser.add_argument("--size", default="small", choices=["mini", "small", "base"])
    parser.add_argument("--lookback", type=int, default=90)
    parser.add_argument("--predict", type=int, default=10)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--steps", type=int, default=500)
    parser.add_argument("--eval-every", type=int, default=100)
    parser.add_argument("--max-files", type=int, default=200)
    parser.add_argument("--train-end", default="2025-12-31", help="exclude rows on/after this date")
    parser.add_argument("--device", default=None)
    parser.add_argument("--seed", type=int, default=19)
    args = parser.parse_args()

    config = FineTuneConfig(
        corpus_dir=args.corpus,
        output_dir=args.out,
        model_size=args.size,
        lookback=args.lookback,
        predict=args.predict,
        batch_size=args.batch,
        lr=args.lr,
        steps=args.steps,
        eval_every=args.eval_every,
        max_files=args.max_files,
        train_end=args.train_end,
        device=args.device,
        seed=args.seed,
    )
    result = finetune(config)
    print(json.dumps({k: v for k, v in result.items() if k != "history"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
