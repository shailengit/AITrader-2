"""Walk-forward research: predict next-day close direction for a liquid universe.

Target: sign(close[t+1] - close[t]). Features use only information available at
the close on day t. Evaluation is strictly out of sample by calendar year.

Leakage controls built in:
  * a deliberately leaking feature must score ~100% (proves the harness can see leakage);
  * shuffled labels in training must score ~50% on test;
  * labels shifted one extra day forward must degrade the model.

Usage:
  cd backend && PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python scripts/direction_research.py \
      --limit 400 --start 2010-01-01 --test-start 2016
"""
import argparse
import json
import os
import pickle
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent
# Local-only cache written and read by this script; never accept this file from
# an external source (pickle can execute code).
CACHE_TEMPLATE = "direction_panel_{limit}_{start}.pkl"
REPORT_DIR = BACKEND.parent / "docs" / "reports"


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def universe(limit: int) -> list:
    from sqlalchemy import text

    from app.db.database import engine
    from app.services.markov.posture_service import filter_supported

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


def _load_one(ticker: str, start: str, end: str):
    from app.services.data_service import DataService

    try:
        frame = DataService.get_ohlcv_data(ticker, start, end, frequency="daily")
    except Exception:
        return ticker, None
    if frame is None or len(frame) < 250:
        return ticker, None
    return ticker, frame


def build_panel(limit: int, start: str, end: str, workers: int = 6) -> dict:
    tickers = universe(limit)
    print(f"loading {len(tickers)} tickers {start}..{end}", flush=True)

    price = {key: {} for key in ("Open", "High", "Low", "Close", "Volume")}
    kept = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for ticker, frame in pool.map(lambda t: _load_one(t, start, end), tickers):
            if frame is None:
                continue
            kept.append(ticker)
            for key in price:
                price[key][ticker] = frame[key].astype(float)
            if len(kept) % 50 == 0:
                print(f"  {len(kept)} loaded", flush=True)

    panel = {
        key: pd.DataFrame(values).sort_index() for key, values in price.items()
    }
    common = panel["Close"].dropna(how="all").index
    for key in panel:
        panel[key] = panel[key].reindex(common)

    from app.services.data_service import DataService

    spy = DataService.get_ohlcv_data("SPY", start, end, frequency="daily")
    vix = DataService.get_ohlcv_data("VIX", start, end, frequency="daily")
    panel["spy_close"] = spy["Close"].astype(float).reindex(common).ffill() if spy is not None else pd.Series(index=common, dtype=float)
    panel["vix_close"] = vix["Close"].astype(float).reindex(common).ffill() if vix is not None else pd.Series(index=common, dtype=float)
    panel["tickers"] = [t for t in kept if t in panel["Close"].columns]
    panel["start"], panel["end"] = start, end
    print(f"panel: {panel['Close'].shape[0]} dates x {len(panel['tickers'])} tickers", flush=True)
    return panel


def load_or_build(args) -> dict:
    cache = BACKEND / "data" / CACHE_TEMPLATE.format(limit=args.limit, start=args.start)
    if cache.exists() and not args.rebuild:
        with open(cache, "rb") as handle:
            panel = pickle.load(handle)
        if panel.get("start") == args.start and len(panel.get("tickers", [])) >= min(args.limit, 100):
            print(f"loaded cached panel: {panel['Close'].shape}", flush=True)
            return panel
    panel = build_panel(args.limit, args.start, args.end)
    cache.parent.mkdir(parents=True, exist_ok=True)
    with open(cache, "wb") as handle:
        pickle.dump(panel, handle)
    return panel


# ---------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------

def _rsi(close: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta).clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def build_features(panel: dict) -> dict:
    close, open_, high, low, volume = (
        panel["Close"], panel["Open"], panel["High"], panel["Low"], panel["Volume"]
    )
    ret = close.pct_change(fill_method=None)
    features = {
        "ret_1": ret,
        "ret_2": close.pct_change(2, fill_method=None),
        "ret_3": close.pct_change(3, fill_method=None),
        "ret_5": close.pct_change(5, fill_method=None),
        "ret_10": close.pct_change(10, fill_method=None),
        "ret_20": close.pct_change(20, fill_method=None),
        "ret_60": close.pct_change(60, fill_method=None),
        "gap": open_ / close.shift(1) - 1,
        "intraday": close / open_ - 1,
        "rsi_14": _rsi(close),
        "vol_5": ret.rolling(5).std(),
        "vol_20": ret.rolling(20).std(),
        "atr_pct": ((high - low) / close).rolling(14).mean(),
        "ma20_dist": close / close.rolling(20).mean() - 1,
        "ma50_dist": close / close.rolling(50).mean() - 1,
        "ma200_dist": close / close.rolling(200).mean() - 1,
        "range_20": ((high - low) / close).rolling(20).mean(),
        "clv": (close - low) / (high - low).replace(0, np.nan),
        "vol_ratio": volume.rolling(5).mean() / volume.rolling(20).mean(),
        "dollar_vol": (close * volume).rolling(20).mean(),
        "high_52w": close / close.rolling(250).max() - 1,
        "mom_quality": close.pct_change(20, fill_method=None) / ret.rolling(20).std(),
    }
    # Market context, available at the close.
    spy = panel["spy_close"]
    vix = panel["vix_close"]
    spy_ret = spy.pct_change(fill_method=None)
    for name, series in {
        "spy_ret_1": spy_ret,
        "spy_ret_5": spy.pct_change(5, fill_method=None),
        "spy_ret_20": spy.pct_change(20, fill_method=None),
        "vix_level": vix,
        "vix_change": vix.pct_change(fill_method=None),
    }.items():
        features[name] = pd.DataFrame({ticker: series for ticker in close.columns})
    spy_pct5 = spy.pct_change(5, fill_method=None)
    spy_ma20 = spy / spy.rolling(20).mean() - 1
    spy_ma50 = spy / spy.rolling(50).mean() - 1
    vix_min, vix_max = vix.rolling(252).min(), vix.rolling(252).max()
    vix_band = (vix - vix_min) / (vix_max - vix_min).replace(0, np.nan)
    breadth = (close > close.rolling(20).mean()).mean(axis=1)
    breadth_chg = breadth.diff(5)
    dispersion = ret.std(axis=1)
    rel_ret_1 = ret.sub(ret.mean(axis=1), axis=0)
    rel_ret_5 = close.pct_change(5, fill_method=None).sub(ret.mean(axis=1) * 0, axis=0)
    rel_ret_5 = close.pct_change(5, fill_method=None).sub(spy_pct5, axis=0)
    calendar = {
        "dow": pd.Series(close.index.dayofweek, index=close.index, dtype=float),
        "days_to_month_end": pd.Series(close.index.days_in_month - close.index.day, index=close.index, dtype=float),
    }
    for name, series in {
        "spy_ma20_dist": spy_ma20,
        "spy_ma50_dist": spy_ma50,
        "vix_band_252": vix_band,
        "breadth_ma20": breadth,
        "breadth_chg_5": breadth_chg,
        "xs_dispersion": dispersion,
    }.items():
        features[name] = pd.DataFrame({ticker: series for ticker in close.columns})
    features["rel_ret_1"] = rel_ret_1
    features["rel_ret_5"] = rel_ret_5
    for name, series in calendar.items():
        features[name] = pd.DataFrame({ticker: series for ticker in close.columns})

    # Cross-sectional ranks (same close, across tickers) are legitimate.
    for name in list(features):
        features[f"rank_{name}"] = features[name].rank(axis=1, pct=True)
    return features


def build_target(panel: dict, kind: str) -> pd.DataFrame:
    close, open_ = panel["Close"], panel["Open"]
    if kind == "open_to_close":
        raw = close.shift(-1) > open_.shift(-1)
        valid = close.shift(-1).notna()
    elif kind == "relative_to_market":
        ret_next = close.shift(-1) / close - 1.0
        spy = panel["spy_close"]
        bench_next = spy.shift(-1) / spy - 1.0
        diff = ret_next.sub(bench_next, axis=0)
        raw = diff > 0
        valid = diff.notna()
    else:  # close_to_close
        raw = close.shift(-1) > close
        valid = close.shift(-1).notna()
    target = raw.astype(float)
    target[~valid] = np.nan
    return target


def to_long(panel: dict, features: dict, target_kind: str = "close_to_close") -> pd.DataFrame:
    close = panel["Close"]
    target = build_target(panel, target_kind)
    frames = []
    dates = close.index
    tickers = panel["tickers"]
    base = pd.DataFrame({
        "date": np.repeat(dates, len(tickers)),
        "ticker": np.tile(tickers, len(dates)),
    })
    for name, frame in features.items():
        values = frame.reindex(index=dates, columns=tickers).to_numpy(dtype=np.float32)
        base[name] = values.reshape(-1)
    base["y"] = target.reindex(index=dates, columns=tickers).to_numpy(dtype=np.float32).reshape(-1)
    return base.dropna()


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def metrics(y_true, prob, dates) -> dict:
    y_true = np.asarray(y_true)
    prob = np.asarray(prob)
    pred = prob >= 0.5
    accuracy = float((pred == (y_true == 1)).mean())
    baseline = float(max(y_true.mean(), 1 - y_true.mean()))
    frame = pd.DataFrame({"date": dates, "y": y_true, "p": prob, "hit": pred == (y_true == 1)})
    daily = frame.groupby("date").agg(hit=("hit", "mean"), y=("y", "mean"), p=("p", "mean"))
    confident = frame[(frame["p"] >= 0.6) | (frame["p"] <= 0.4)]
    return {
        "n": int(len(y_true)),
        "dates": int(frame["date"].nunique()),
        "accuracy": round(accuracy, 4),
        "baseline": round(baseline, 4),
        "auc": round(float(_auc(y_true, prob)), 4),
        "daily_accuracy_mean": round(float(daily["hit"].mean()), 4),
        "calibration_gap": round(float((daily["p"] - daily["y"]).abs().mean()), 4),
        "confident_n": int(len(confident)),
        "confident_accuracy": round(float((confident["p"].ge(0.5) == (confident["y"] == 1)).mean()), 4) if len(confident) else None,
    }


def _auc(y_true, prob) -> float:
    from sklearn.metrics import roc_auc_score

    try:
        return roc_auc_score(y_true, prob)
    except Exception:
        return float("nan")


def walk_forward(df: pd.DataFrame, feature_names: list, test_start: int) -> dict:
    from xgboost import XGBClassifier

    df = df.sort_values(["date", "ticker"]).reset_index(drop=True)
    years = df["date"].dt.year
    folds = []
    all_pred = []
    params = dict(
        n_estimators=600,
        max_depth=5,
        learning_rate=0.03,
        subsample=0.8,
        colsample_bytree=0.8,
        min_child_weight=100,
        reg_lambda=2.0,
        tree_method="hist",
        objective="binary:logistic",
        eval_metric="logloss",
        n_jobs=8,
        random_state=19,
    )

    for year in sorted(years.unique()):
        if year < test_start:
            continue
        train = df[years < year]
        test = df[years == year]
        if len(train) < 50_000 or len(test) < 5_000:
            continue
        # Last 60 dates of the training window are the early-stopping validation.
        cutoff = sorted(train["date"].unique())[-60]
        fit = train[train["date"] < cutoff]
        val = train[train["date"] >= cutoff]
        model = XGBClassifier(early_stopping_rounds=50, **params)
        model.fit(
            fit[feature_names], fit["y"],
            eval_set=[(val[feature_names], val["y"])],
            verbose=False,
        )
        prob = model.predict_proba(test[feature_names])[:, 1]
        fold = metrics(test["y"], prob, test["date"])
        fold["year"] = int(year)
        folds.append(fold)
        all_pred.append(pd.DataFrame({
            "date": test["date"].to_numpy(),
            "ticker": test["ticker"].to_numpy(),
            "y": test["y"].to_numpy(),
            "p": prob,
        }))
        print(f"  {year}: acc={fold['accuracy']:.4f} n={fold['n']} auc={fold['auc']:.4f}", flush=True)

    if not all_pred:
        raise SystemExit("no folds produced predictions")
    pooled = pd.concat(all_pred, ignore_index=True)
    overall = metrics(pooled["y"], pooled["p"], pooled["date"])
    overall["folds"] = folds
    return overall, pooled


def leakage_checks(df: pd.DataFrame, feature_names: list, pooled: pd.DataFrame) -> dict:
    from xgboost import XGBClassifier

    checks = {}
    train_year = int(df["date"].dt.year.max()) - 2
    train = df[df["date"].dt.year <= train_year]
    test = df[df["date"].dt.year == train_year + 1]
    if len(train) < 50_000 or len(test) < 5_000:
        return {"error": "insufficient data for leakage checks"}

    params = dict(
        n_estimators=150, max_depth=4, learning_rate=0.05, tree_method="hist",
        objective="binary:logistic", eval_metric="logloss", n_jobs=8,
        random_state=19, subsample=0.8, colsample_bytree=0.8,
    )

    # 1. Shuffled labels in training: test accuracy must collapse to baseline.
    rng = np.random.default_rng(19)
    shuffled = train.copy()
    shuffled["y"] = rng.permutation(shuffled["y"].to_numpy())
    model = XGBClassifier(**params).fit(shuffled[feature_names], shuffled["y"], verbose=False)
    prob = model.predict_proba(test[feature_names])[:, 1]
    checks["shuffle"] = metrics(test["y"], prob, test["date"])

    # 2. Deliberately leaking feature: must score far above 0.5.
    leak = test.copy()
    leak["leak"] = leak["y"]
    model = XGBClassifier(**params).fit(
        pd.concat([train[feature_names], train["y"].rename("leak")], axis=1)[
            feature_names + ["leak"]
        ], train["y"], verbose=False
    )
    prob = model.predict_proba(leak[feature_names + ["leak"]])[:, 1]
    checks["leak_canary"] = metrics(leak["y"], prob, leak["date"])

    # 3. Shifted evaluation: the year's predictions applied one day later.
    shifted = pooled.copy()
    shifted["y"] = shifted.groupby("ticker")["y"].shift(-1)
    shifted = shifted.dropna()
    checks["label_shift"] = metrics(shifted["y"], shifted["p"], shifted["date"])
    return checks


def confidence_table(pooled: pd.DataFrame) -> list:
    rows = []
    y = pooled["y"].to_numpy() == 1
    p = pooled["p"].to_numpy()
    for threshold in (0.50, 0.55, 0.60, 0.65, 0.70):
        selected = (p >= threshold) | (p <= 1 - threshold)
        n = int(selected.sum())
        accuracy = float(((p[selected] >= 0.5) == y[selected]).mean()) if n else None
        rows.append({
            "threshold": threshold,
            "n": n,
            "share": round(n / len(p), 4) if len(p) else 0.0,
            "accuracy": round(accuracy, 4) if accuracy is not None else None,
        })
    return rows


def render(overall: dict, checks: dict, meta: dict) -> str:
    fold_rows = "".join(
        f"<tr><td>{f['year']}</td><td>{f['n']}</td><td>{f['accuracy'] * 100:.1f}%</td>"
        f"<td>{f['baseline'] * 100:.1f}%</td><td>{f['auc'] * 100:.1f}%</td>"
        f"<td>{f['daily_accuracy_mean'] * 100:.1f}%</td>"
        f"<td>{(f['confident_accuracy'] or 0) * 100:.1f}%</td></tr>"
        for f in overall["folds"]
    )
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>Next-day direction research</title>
<style>
body{{margin:0;padding:40px;background:#0f1115;color:#e5e7eb;font:14px/1.55 -apple-system,Inter,sans-serif}}
h1{{font-size:24px;margin:0 0 4px}} .muted{{color:#9ca3af}}
table{{width:100%;border-collapse:collapse;margin:20px 0}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #23262d}}
th{{color:#9ca3af;font-weight:600}}
.note{{background:#151820;border:1px solid #23262d;border-radius:8px;padding:14px 16px;margin:16px 0}}
.bad{{color:#f87171}} .good{{color:#34d399}}
</style></head><body>
<h1>Next-day close direction — walk-forward research</h1>
<div class="muted">{meta['universe']} tickers · {meta['dates']} dates · target <strong>{meta['label']}</strong> · pooled out-of-sample
{overall['n']:,} ticker-days · accuracy target {meta['target'] * 100:.0f}%</div>
<div class="note">Features use only the close on day t. close_to_close: close[t+1] &gt; close[t]. open_to_close: close[t+1] &gt; open[t+1]. relative_to_market: the ticker beats SPY next day.
Training is strictly before each test year. A feature named <code>leak</code> is added as a
canary — if the harness can see leakage it must score ~100%; shuffled-label training must collapse
to the baseline.</div>
<h2>Overall out-of-sample</h2>
<table><tr><th>Accuracy</th><th>Baseline</th><th>AUC</th><th>Daily mean</th>
<th>Confident n</th><th>Confident acc.</th><th>Calibration gap</th></tr>
<tr><td>{overall['accuracy'] * 100:.2f}%</td><td>{overall['baseline'] * 100:.2f}%</td>
<td>{overall['auc'] * 100:.1f}%</td><td>{overall['daily_accuracy_mean'] * 100:.1f}%</td>
<td>{overall['confident_n']:,}</td>
<td>{(overall['confident_accuracy'] or 0) * 100:.1f}%</td>
<td>{overall['calibration_gap']:.3f}</td></tr></table>
<h2>Per year</h2>
<table><tr><th>Year</th><th>n</th><th>Accuracy</th><th>Baseline</th><th>AUC</th>
<th>Daily mean</th><th>Confident acc.</th></tr>{fold_rows}</table>
<h2>Confidence thresholds</h2>
<table><tr><th>Threshold</th><th>n</th><th>Share of rows</th><th>Accuracy</th></tr>
{''.join(
    f"<tr><td>{row['threshold']:.2f}</td><td>{row['n']:,}</td>"
    f"<td>{row['share'] * 100:.1f}%</td>"
    f"<td>{(row['accuracy'] or 0) * 100:.1f}%</td></tr>"
    for row in meta['confidence']
)}</table>
<h2>Leakage controls</h2>
<table><tr><th>Check</th><th>Accuracy</th><th>Baseline</th><th>n</th></tr>
<tr><td>Shuffled training labels</td><td>{checks.get('shuffle', {}).get('accuracy', 0) * 100:.1f}%</td>
<td>{checks.get('shuffle', {}).get('baseline', 0) * 100:.1f}%</td>
<td>{checks.get('shuffle', {}).get('n', 0):,}</td></tr>
<tr><td>Leak canary feature</td><td>{checks.get('leak_canary', {}).get('accuracy', 0) * 100:.1f}%</td>
<td>{checks.get('leak_canary', {}).get('baseline', 0) * 100:.1f}%</td>
<td>{checks.get('leak_canary', {}).get('n', 0):,}</td></tr>
<tr><td>Labels shifted one day</td><td>{checks.get('label_shift', {}).get('accuracy', 0) * 100:.1f}%</td>
<td>{checks.get('label_shift', {}).get('baseline', 0) * 100:.1f}%</td>
<td>{checks.get('label_shift', {}).get('n', 0):,}</td></tr></table>
</body></html>"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=400)
    parser.add_argument("--start", default="2010-01-01")
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--test-start", type=int, default=2016)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--target", type=float, default=0.60, help="accuracy goal for the report")
    parser.add_argument("--label", default="close_to_close", choices=["close_to_close", "open_to_close", "relative_to_market"])
    parser.add_argument("--report", default=None)
    args = parser.parse_args()

    started = time.time()
    panel = load_or_build(args)
    features = build_features(panel)
    print("building long frame...", flush=True)
    long = to_long(panel, features, args.label)
    feature_names = list(features)
    print(f"rows: {len(long):,}, features: {len(feature_names)}", flush=True)

    overall, pooled = walk_forward(long, feature_names, args.test_start)
    print("running leakage checks...", flush=True)
    checks = leakage_checks(long, feature_names, pooled)

    confidence = confidence_table(pooled)
    meta = {
        "universe": len(panel["tickers"]),
        "dates": int(long["date"].nunique()),
        "target": args.target,
        "label": args.label,
        "confidence": confidence,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report = Path(args.report) if args.report else REPORT_DIR / f"direction_research_{args.label}_{date.today().isoformat()}.html"
    report.write_text(render(overall, checks, meta), encoding="utf-8")

    summary = {
        "overall": {k: v for k, v in overall.items() if k != "folds"},
        "by_year": overall["folds"],
        "confidence": confidence,
        "leakage": checks,
        "report": str(report),
        "elapsed_s": round(time.time() - started, 1),
    }
    print(json.dumps(summary, indent=2, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
