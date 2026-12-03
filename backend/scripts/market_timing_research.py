"""Is there any 60% next-day direction signal at the index level?

Two questions, both evaluated honestly on SPY:
  1. Can a walk-forward model time the market better than its base rate?
  2. Do simple seasonal windows (weekday, month-end, VIX regime) hit 60% with
     enough observations to matter?

A 95% Wilson interval is reported for every base rate. If the upper bound is
below 60%, no amount of model fitting on these features will reach it.
"""
import json
import math
import pickle
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parent.parent
# Local-only cache written by direction_research.py; never accept from an
# external source (pickle can execute code).
PANEL = BACKEND / "data" / "direction_panel_40_2014-01-01.pkl"


def wilson(successes: int, n: int, z: float = 1.96):
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def load_panel():
    with open(PANEL, "rb") as handle:
        return pickle.load(handle)


def build_timing_frame(panel) -> pd.DataFrame:
    spy = panel["spy_close"].astype(float)
    vix = panel["vix_close"].astype(float)
    close = panel["Close"]
    ret = close.pct_change(fill_method=None)
    frame = pd.DataFrame(index=spy.index)
    frame["ret_1"] = spy.pct_change(fill_method=None)
    frame["ret_5"] = spy.pct_change(5, fill_method=None)
    frame["ret_20"] = spy.pct_change(20, fill_method=None)
    frame["ma20_dist"] = spy / spy.rolling(20).mean() - 1
    frame["ma50_dist"] = spy / spy.rolling(50).mean() - 1
    frame["vix_level"] = vix
    frame["vix_change"] = vix.pct_change(fill_method=None)
    vix_min, vix_max = vix.rolling(252).min(), vix.rolling(252).max()
    frame["vix_band"] = (vix - vix_min) / (vix_max - vix_min).replace(0, np.nan)
    frame["breadth"] = (close > close.rolling(20).mean()).mean(axis=1)
    frame["breadth_chg"] = frame["breadth"].diff(5)
    frame["dispersion"] = ret.std(axis=1)
    frame["dow"] = frame.index.dayofweek.astype(float)
    frame["month"] = frame.index.month.astype(float)
    frame["days_to_month_end"] = (frame.index.days_in_month - frame.index.day).astype(float)
    frame["y"] = (spy.shift(-1) > spy).astype(float)
    frame.loc[spy.shift(-1).isna(), "y"] = np.nan
    return frame


def walk_forward(frame: pd.DataFrame, features: list, start_year: int) -> dict:
    from xgboost import XGBClassifier
    from sklearn.metrics import roc_auc_score

    years = frame.index.year
    rows = []
    pooled_p, pooled_y = [], []
    for year in sorted(set(years)):
        if year < start_year:
            continue
        train = frame[(years < year) & frame["y"].notna()]
        test = frame[(years == year) & frame["y"].notna()]
        if len(train) < 500 or len(test) < 100:
            continue
        model = XGBClassifier(
            n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8,
            colsample_bytree=0.8, min_child_weight=30, reg_lambda=2.0,
            tree_method="hist", objective="binary:logistic", eval_metric="logloss",
            n_jobs=8, random_state=19,
        )
        model.fit(train[features], train["y"], verbose=False)
        prob = model.predict_proba(test[features])[:, 1]
        pred = prob >= 0.5
        acc = float((pred == (test["y"] == 1)).mean())
        base = float(max(test["y"].mean(), 1 - test["y"].mean()))
        auc = float(roc_auc_score(test["y"], prob)) if test["y"].nunique() > 1 else float("nan")
        rows.append({"year": int(year), "n": int(len(test)), "accuracy": round(acc, 4),
                     "baseline": round(base, 4), "auc": round(auc, 4)})
        pooled_p.extend(prob.tolist())
        pooled_y.extend(test["y"].tolist())

    pooled_p = np.array(pooled_p)
    pooled_y = np.array(pooled_y)
    return {
        "by_year": rows,
        "n": int(len(pooled_y)),
        "accuracy": round(float(((pooled_p >= 0.5) == (pooled_y == 1)).mean()), 4),
        "baseline": round(float(max(pooled_y.mean(), 1 - pooled_y.mean())), 4),
        "auc": round(float(roc_auc_score(pooled_y, pooled_p)), 4),
    }


def base_rates(frame: pd.DataFrame) -> dict:
    frame = frame[frame["y"].notna()].copy()
    frame["tom"] = frame["days_to_month_end"] <= 2
    frame["bom"] = frame["index_day"] if "index_day" in frame else frame.index.day
    frame["bom3"] = frame["bom"] <= 3
    frame["vix_bucket"] = pd.cut(frame["vix_level"], [-1, 14, 20, 28, 100],
                                 labels=["<14", "14-20", "20-28", ">28"])
    groups = {}
    for key in ("dow", "month", "tom", "bom3", "vix_bucket"):
        table = []
        for value, subset in frame.groupby(key, observed=True):
            n = int(len(subset))
            if n < 100:
                continue
            successes = int(subset["y"].sum())
            low, high = wilson(successes, n)
            table.append({
                "group": str(value),
                "n": n,
                "up_rate": round(successes / n, 4),
                "ci_low": round(low, 4),
                "ci_high": round(high, 4),
            })
        groups[key] = sorted(table, key=lambda row: row["up_rate"], reverse=True)
    return groups


def main() -> int:
    panel = load_panel()
    frame = build_timing_frame(panel)
    features = [
        "ret_1", "ret_5", "ret_20", "ma20_dist", "ma50_dist",
        "vix_level", "vix_change", "vix_band", "breadth", "breadth_chg",
        "dispersion", "dow", "month", "days_to_month_end",
    ]
    usable = frame.dropna(subset=features + ["y"])
    model = walk_forward(usable, features, 2016)
    rates = base_rates(frame)

    print(json.dumps({"model": model, "base_rates": rates}, indent=2, default=float))
    print("\nGroups whose 95% CI lower bound exceeds 60%:")
    found = False
    for key, table in rates.items():
        for row in table:
            if row["ci_low"] >= 0.60 and row["n"] >= 300:
                print(f"  {key}={row['group']}: n={row['n']} up={row['up_rate']:.3f} "
                      f"CI=[{row['ci_low']:.3f}, {row['ci_high']:.3f}]")
                found = True
    if not found:
        print("  none — no seasonal/regime group has a lower bound at 60% with n>=300")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
