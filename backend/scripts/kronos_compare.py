"""Compare base Kronos against a fine-tuned checkpoint on held-out dates.

Runs the same matrix twice — once with the pretrained weights, once with
KRONOS_MODEL_PATH — and writes a side-by-side HTML report. The training cutoff
must be before the evaluation dates; use --train-end when fine-tuning.

Usage:
  cd backend && ENABLE_KRONOS=1 PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python \
      scripts/kronos_compare.py --checkpoint data/kronos_finetuned \
      --dates 2026-11-05,2026-11-12,2026-11-19 --horizons 1,5
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from app.services.forecaster.validation import run_validation  # noqa: E402

REPORT_DIR = Path(__file__).resolve().parent.parent.parent / "docs" / "reports"


def render(results: dict, meta: dict) -> str:
    rows = []
    for horizon, variants in sorted(results.items(), key=lambda kv: int(kv[0])):
        base = variants.get("base", {})
        ft = variants.get("ft", {})
        naive = variants.get("naive", {})
        for label, stats in (("naive", naive), ("kronos base", base.get("kronos-small", {})),
                             ("kronos fine-tuned", ft.get("kronos-small", {}))):
            if not stats:
                continue
            rows.append(
                f"<tr><td>{horizon}d</td><td>{label}</td><td>{stats['n']}</td>"
                f"<td>{stats['hit_rate'] * 100:.1f}%</td>"
                f"<td>{stats['coverage'] * 100:.1f}%</td>"
                f"<td>{stats['inside_band_rate'] * 100:.1f}%</td>"
                f"<td>{stats['mae_pct'] * 100:.2f}%</td></tr>"
            )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Kronos base vs fine-tuned</title>
<style>
body{{margin:0;padding:40px;background:#0f1115;color:#e5e7eb;font:14px/1.55 -apple-system,Inter,sans-serif}}
h1{{font-size:24px;margin:0 0 4px}} .muted{{color:#9ca3af}}
table{{width:100%;border-collapse:collapse;margin:20px 0}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #23262d}}
th{{color:#9ca3af;font-weight:600}}
.note{{background:#151820;border:1px solid #23262d;border-radius:8px;padding:14px 16px;margin:16px 0}}
</style></head><body>
<h1>Kronos — base vs fine-tuned</h1>
<div class="muted">generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} ·
tickers {meta['tickers']} · dates {meta['dates']} · seeds {meta['seeds']} ·
samples {meta['samples']} · checkpoint {meta['checkpoint']}</div>
<div class="note">Fine-tuning used data strictly before the evaluation dates. Hit rate near 50% and
band coverage short of ~90% mean the model is not usable for decisions, fine-tuned or not.</div>
<table><thead><tr><th>Horizon</th><th>Model</th><th>n</th><th>Direction hit</th>
<th>Band coverage</th><th>Final in band</th><th>Median error</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</body></html>"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tickers", default="AAPL,MSFT,NVDA,AMZN,GOOGL,META,TSLA,AMD")
    parser.add_argument("--dates", default="2026-11-05,2026-11-12,2026-11-19")
    parser.add_argument("--horizons", default="1,5")
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--seeds", default="19,20")
    parser.add_argument("--checkpoint", default="data/kronos_finetuned")
    parser.add_argument("--experiment", default=f"kronos_compare_{date.today().isoformat()}")
    args = parser.parse_args()

    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    dates = [d.strip() for d in args.dates.split(",") if d.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    horizons = [int(h) for h in args.horizons.split(",") if h.strip()]

    os.environ["ENABLE_KRONOS"] = "1"
    results = {}

    for horizon in horizons:
        for variant in ("base", "ft"):
            if variant == "base":
                os.environ.pop("KRONOS_MODEL_PATH", None)
            else:
                os.environ["KRONOS_MODEL_PATH"] = str(Path(args.checkpoint).resolve())

            models = ("naive", "kronos") if variant == "base" else ("kronos",)
            outcome = run_validation(
                tickers,
                dates,
                horizon=horizon,
                samples=args.samples,
                seeds=seeds,
                models=models,
                experiment=f"{args.experiment}_h{horizon}_{variant}",
            )
            results.setdefault(str(horizon), {})[variant] = outcome["summary"]
            print(
                f"horizon={horizon} {variant}: n={outcome['n']} "
                f"summary={json.dumps(outcome['summary'])}",
                flush=True,
            )
            if variant == "base":
                # Naive does not depend on the checkpoint; keep it for the table.
                results[str(horizon)]["naive"] = outcome["summary"].get("naive_drift", {})

    os.environ.pop("KRONOS_MODEL_PATH", None)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report = REPORT_DIR / f"kronos_compare_{args.experiment}.html"
    report.write_text(
        render(results, {
            "tickers": len(tickers),
            "dates": args.dates,
            "seeds": seeds,
            "samples": args.samples,
            "checkpoint": args.checkpoint,
        }),
        encoding="utf-8",
    )
    payload = {"experiment": args.experiment, "results": results, "report": str(report)}
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
