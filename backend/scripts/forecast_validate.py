"""Validate forecast models against realized prices and write an HTML report.

Usage:
  cd backend && ./venv/bin/python scripts/forecast_validate.py \
      --tickers AAPL,MSFT,NVDA,AMZN --dates 2026-11-10,2026-11-17 \
      --horizon 5 --samples 10 --models naive,kronos --experiment pilot

Scale the matrix before drawing conclusions: one date and one ticker prove
nothing. A useful study needs dozens of pairs and several seeds.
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


def render_report(result: dict, meta: dict) -> str:
    summary = result.get("summary") or {}
    rows = result.get("rows") or []
    summary_rows = "".join(
        f"<tr><td>{model}</td><td>{stats['n']}</td>"
        f"<td>{stats['hit_rate'] * 100:.1f}%</td>"
        f"<td>{stats['coverage'] * 100:.1f}%</td>"
        f"<td>{stats['inside_band_rate'] * 100:.1f}%</td>"
        f"<td>{stats['mae_pct'] * 100:.2f}%</td></tr>"
        for model, stats in sorted(summary.items())
    )
    detail_rows = "".join(
        f"<tr><td>{row['ticker']}</td><td>{row['as_of']}</td><td>{row['seed']}</td>"
        f"<td>{row['model']}</td><td>{row['last_close']:.2f}</td>"
        f"<td>{row['forecast_median']:.2f}</td><td>{row['realized_close']:.2f}</td>"
        f"<td>{'hit' if row['direction_hit'] else 'miss'}</td>"
        f"<td>{(row['mae_pct'] or 0) * 100:.2f}%</td>"
        f"<td>{row['band_coverage'] * 100:.0f}%</td></tr>"
        for row in rows
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Forecast validation — {result['experiment']}</title>
<style>
body{{margin:0;padding:40px;background:#0f1115;color:#e5e7eb;font:14px/1.55 -apple-system,Inter,sans-serif}}
h1{{font-size:24px;margin:0 0 4px}} .muted{{color:#9ca3af}}
table{{width:100%;border-collapse:collapse;margin:20px 0}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #23262d}}
th{{color:#9ca3af;font-weight:600}} code{{background:#1b1e25;padding:2px 6px;border-radius:4px}}
.note{{background:#151820;border:1px solid #23262d;border-radius:8px;padding:14px 16px;margin:16px 0}}
</style></head><body>
<h1>Forecast validation — {result['experiment']}</h1>
<div class="muted">generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} ·
horizon {result['horizon']}d · samples {meta['samples']} · seeds {meta['seeds']} ·
models {meta['models']}</div>

<div class="note">
Hit rate is the share of runs whose <em>median</em> moved in the same direction as the realized
close. Coverage is the share of horizon steps where the realized price landed inside the
p05–p95 band — a calibrated 90% band should sit near 90%. Directional hit rate near 50% means no
edge. Small <code>n</code> is noise: scale the matrix before acting on these numbers.
</div>

<h2>Summary</h2>
<table><thead><tr><th>Model</th><th>n</th><th>Direction hit</th><th>Band coverage</th>
<th>Final in band</th><th>Median error</th></tr></thead>
<tbody>{summary_rows or '<tr><td colspan="6" class="muted">no evaluated runs</td></tr>'}</tbody></table>

<h2>Per-run detail</h2>
<table><thead><tr><th>Ticker</th><th>As of</th><th>Seed</th><th>Model</th><th>Last</th>
<th>Median</th><th>Realized</th><th>Direction</th><th>MAE</th><th>Coverage</th></tr></thead>
<tbody>{detail_rows or '<tr><td colspan="10" class="muted">no rows</td></tr>'}</tbody></table>

<p class="muted">{len(result.get('skipped') or [])} pair(s) skipped (insufficient realized data or provider error).</p>
</body></html>"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tickers", default="AAPL,MSFT,NVDA,AMZN")
    parser.add_argument("--dates", default="2026-11-10,2026-11-17")
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--seeds", default="19")
    parser.add_argument("--models", default="naive,kronos")
    parser.add_argument("--model-size", default="small")
    parser.add_argument("--experiment", default=f"kronos_eval_{date.today().isoformat()}")
    parser.add_argument("--max-pairs", type=int, default=None)
    args = parser.parse_args()

    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    dates = [d.strip() for d in args.dates.split(",") if d.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    result = run_validation(
        tickers,
        dates,
        horizon=args.horizon,
        samples=args.samples,
        seeds=seeds,
        models=models,
        model_size=args.model_size,
        experiment=args.experiment,
        max_pairs=args.max_pairs,
    )

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORT_DIR / f"forecast_validation_{args.experiment}.html"
    report_path.write_text(
        render_report(result, {"samples": args.samples, "seeds": seeds, "models": models}),
        encoding="utf-8",
    )

    print(json.dumps({
        "experiment": result["experiment"],
        "n": result["n"],
        "summary": result["summary"],
        "skipped": len(result["skipped"]),
        "report": str(report_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
