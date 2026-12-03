"""Scheduled check: does the news archive add predictive value for direction?

Runs unattended (launchd). Before there is enough history it reports coverage and
does nothing else. Once there are enough archived dates and matched rows, it
compares the technical model with and without news features on a time-ordered
split, writes an HTML report, and notifies.

Usage:
  cd backend && ./venv/bin/python scripts/news_feature_check.py
  cd backend && ./venv/bin/python scripts/news_feature_check.py --force-eval
"""
import argparse
import json
import os
import pickle
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent
# Local-only cache written by direction_research.py; never accept from an
# external source (pickle can execute code).
PANEL = BACKEND / "data" / "direction_panel_400_2010-01-01.pkl"
REPORT_DIR = BACKEND.parent / "docs" / "reports"
MIN_DATES = 60
MIN_TICKERS = 20
MIN_ROWS = 300


def archive_coverage() -> dict:
    from sqlalchemy import text

    from app.db.database import engine

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT q.as_of_date::text AS d, q.query_text AS topic, i.source "
                "FROM intel_item i JOIN intel_query q ON q.id = i.query_id"
            )
        ).mappings().all()
    if not rows:
        return {"n_dates": 0, "n_topics": 0, "n_items": 0, "dates": [], "topics": [], "rows": []}
    frame = pd.DataFrame(rows)
    return {
        "n_dates": int(frame["d"].nunique()),
        "n_topics": int(frame["topic"].nunique()),
        "n_items": int(len(frame)),
        "dates": sorted(frame["d"].unique().tolist()),
        "topics": sorted(frame["topic"].unique().tolist()),
        "rows": frame.to_dict("records"),
    }


def news_features(rows: list) -> pd.DataFrame:
    from app.services.intel.fusion import SOURCE_PRIORS

    frame = pd.DataFrame(rows)
    if frame.empty:
        return pd.DataFrame()
    frame["prior"] = frame["source"].map(SOURCE_PRIORS).fillna(0.5)
    per_day = (
        frame.groupby(["d", "topic"])
        .agg(total=("source", "size"), weighted=("prior", "sum"),
             diversity=("source", "nunique"))
        .reset_index()
    )
    per_source = (
        frame.groupby(["d", "topic", "source"]).size().unstack(fill_value=0).reset_index()
    )
    per_source.columns.name = None
    merged = per_day.merge(per_source, on=["d", "topic"], how="left")

    all_dates = sorted(frame["d"].unique())
    out = []
    for topic, group in merged.groupby("topic"):
        series = group.set_index(pd.to_datetime(group["d"])).drop(columns=["d", "topic"])
        series = series.reindex(pd.to_datetime(all_dates)).fillna(0.0)
        rolling = series.rolling(3, min_periods=1).sum()
        rolling["diversity"] = series["diversity"].rolling(3, min_periods=1).max()
        rolling["date"] = rolling.index.strftime("%Y-%m-%d")
        rolling["topic"] = topic
        out.append(rolling.reset_index(drop=True))
    return pd.concat(out, ignore_index=True)


def render(payload: dict) -> str:
    coverage = payload["coverage"]
    ready = payload.get("ready")
    result = payload.get("evaluation")
    body = "".join(
        f"<tr><td>{row['topic']}</td><td>{row['items']}</td></tr>"
        for row in coverage.get("by_topic", [])
    )
    eval_block = ""
    if result:
        eval_block = f"""
<h2>Evaluation</h2>
<table><tr><th>Model</th><th>n test</th><th>Accuracy</th><th>Baseline</th><th>AUC</th></tr>
<tr><td>technical only</td><td>{result['test_rows']}</td>
<td>{result['base']['accuracy'] * 100:.2f}%</td>
<td>{result['base']['baseline'] * 100:.2f}%</td><td>{result['base']['auc']:.3f}</td></tr>
<tr><td>technical + news</td><td>{result['test_rows']}</td>
<td>{result['news']['accuracy'] * 100:.2f}%</td>
<td>{result['news']['baseline'] * 100:.2f}%</td><td>{result['news']['auc']:.3f}</td></tr>
</table>
<div class="note">Shuffle control: {result['shuffle_accuracy'] * 100:.2f}%.</div>"""
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>News feature check — {payload['checked_at']}</title>
<style>
body{{margin:0;padding:40px;background:#0f1115;color:#e5e7eb;font:14px/1.55 -apple-system,Inter,sans-serif}}
h1{{font-size:24px}} .muted{{color:#9ca3af}} table{{width:100%;border-collapse:collapse;margin:16px 0}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #23262d}} th{{color:#9ca3af}}
.note{{background:#151820;border:1px solid #23262d;border-radius:8px;padding:14px 16px;margin:16px 0}}
</style></head><body>
<h1>News feature check</h1>
<div class="muted">{payload['checked_at']} · {coverage['n_dates']} archived dates ·
{coverage['n_topics']} topics · {coverage['n_items']} items · ready: {ready}</div>
<div class="note">{payload['summary']}</div>
<h2>Coverage by topic</h2>
<table><tr><th>Topic</th><th>Items</th></tr>{body}</table>
{eval_block}
</body></html>"""


def evaluate_news(rows: list) -> dict:
    from direction_research import build_features, to_long

    with open(PANEL, "rb") as handle:
        panel = pickle.load(handle)
    news = news_features(rows)
    ticker_topics = [t for t in news["topic"].unique() if t in panel["Close"].columns]
    if len(ticker_topics) < MIN_TICKERS:
        return {"error": f"only {len(ticker_topics)} archived tickers are in the panel"}

    sub = {
        "Close": panel["Close"][ticker_topics],
        "Open": panel["Open"][ticker_topics],
        "High": panel["High"][ticker_topics],
        "Low": panel["Low"][ticker_topics],
        "Volume": panel["Volume"][ticker_topics],
        "spy_close": panel["spy_close"],
        "vix_close": panel["vix_close"],
        "tickers": ticker_topics,
    }
    long = to_long(sub, build_features(sub), "close_to_close")
    archived_dates = set(news["date"].unique())
    long = long[long["date"].dt.strftime("%Y-%m-%d").isin(archived_dates)]
    ticker_news = news[news["topic"].isin(ticker_topics)].rename(columns={"topic": "ticker"})
    merged = long.merge(ticker_news, on=["date", "ticker"], how="inner")
    if len(merged) < MIN_ROWS or merged["date"].nunique() < 20:
        return {"error": "insufficient matched rows"}

    feature_cols = [c for c in long.columns if c not in ("date", "ticker", "y")]
    news_cols = [c for c in merged.columns if c not in feature_cols + ["date", "ticker", "y"]]

    dates = sorted(merged["date"].unique())
    split = dates[int(len(dates) * 0.7)]
    train = merged[merged["date"] < split]
    test = merged[merged["date"] >= split]
    if len(train) < 200 or len(test) < 100:
        return {"error": "split too small"}

    from sklearn.metrics import roc_auc_score
    from xgboost import XGBClassifier

    params = dict(n_estimators=300, max_depth=4, learning_rate=0.05,
                  subsample=0.8, colsample_bytree=0.8, min_child_weight=20,
                  tree_method="hist", objective="binary:logistic",
                  eval_metric="logloss", n_jobs=8, random_state=19)

    def fit_score(cols):
        model = XGBClassifier(**params).fit(train[cols], train["y"], verbose=False)
        prob = model.predict_proba(test[cols])[:, 1]
        pred = prob >= 0.5
        return {
            "accuracy": float((pred == (test["y"] == 1)).mean()),
            "baseline": float(max(test["y"].mean(), 1 - test["y"].mean())),
            "auc": float(roc_auc_score(test["y"], prob)),
        }

    base = fit_score(feature_cols)
    with_news = fit_score(feature_cols + news_cols)

    rng = np.random.default_rng(19)
    shuffled = train.copy()
    shuffled["y"] = rng.permutation(shuffled["y"].to_numpy())
    model = XGBClassifier(**params).fit(shuffled[feature_cols + news_cols], shuffled["y"], verbose=False)
    prob = model.predict_proba(test[feature_cols + news_cols])[:, 1]
    shuffle_acc = float(((prob >= 0.5) == (test["y"] == 1)).mean())

    return {
        "test_rows": int(len(test)),
        "test_dates": int(test["date"].nunique()),
        "base": base,
        "news": with_news,
        "shuffle_accuracy": shuffle_acc,
        "delta_accuracy": round(with_news["accuracy"] - base["accuracy"], 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force-eval", action="store_true")
    parser.add_argument("--no-notify", action="store_true")
    args = parser.parse_args()

    coverage = archive_coverage()
    rows = coverage.pop("rows")
    counts = pd.DataFrame(rows).groupby("topic").size().reset_index(name="items") if rows else pd.DataFrame(columns=["topic", "items"])
    coverage["by_topic"] = counts.sort_values("items", ascending=False).to_dict("records")

    ready_reasons = []
    if coverage["n_dates"] < MIN_DATES:
        ready_reasons.append(f"{coverage['n_dates']}/{MIN_DATES} archived trading dates")
    if coverage["n_topics"] < MIN_TICKERS:
        ready_reasons.append(f"{coverage['n_topics']}/{MIN_TICKERS} topics")
    ready = not ready_reasons

    payload = {
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "coverage": coverage,
        "ready": ready,
        "summary": "Ready to evaluate." if ready else "Not enough history yet: " + "; ".join(ready_reasons),
    }
    if ready or args.force_eval:
        try:
            payload["evaluation"] = evaluate_news(rows)
        except Exception as exc:
            payload["evaluation"] = {"error": str(exc)}

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report = REPORT_DIR / f"news_feature_check_{date.today().isoformat()}.html"
    report.write_text(render(payload), encoding="utf-8")

    if not args.no_notify:
        try:
            from app.services.notify import notify

            notify(
                category="news_check",
                text=f"News feature check: {payload['summary']} "
                     f"({coverage['n_dates']} dates, {coverage['n_items']} items). "
                     f"Report: {report.name}",
                dedupe_key=f"news_check:{date.today().isoformat()}",
            )
        except Exception:
            pass

    print(json.dumps({k: v for k, v in payload.items() if k != "coverage"}, indent=2))
    print(json.dumps({k: coverage[k] for k in ("n_dates", "n_topics", "n_items")}, indent=2))
    print(f"report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
