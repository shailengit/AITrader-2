"""Refresh quarterly fundamentals in sp1500_1d.

Fetches the latest quarters for every ticker that has a per-ticker price
table, inserts only rows that are not already stored, and leaves older
history untouched. Run without arguments for the incremental daily
refresh; use --all for a full pass after a long outage.
"""

import argparse
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import yfinance as yf
from sqlalchemy import create_engine, text
from tqdm import tqdm

from ticker_tables import is_ticker_table
from db_env import load_env

load_env()

DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = os.getenv("DB_PORT", "5431")
DB_NAME = os.getenv("DB_NAME", "sp1500_1d")
DB_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
engine = create_engine(DB_URL)

TABLE = "stock_financials_quarterly"
STAGING = "_stg_stock_financials_quarterly"
KEY_INDEX = "uq_stock_financials_quarterly_ticker_date"


def fetch_quarterly_history(ticker):
    """Fetch the latest quarterly statements for one ticker."""
    time.sleep(0.5)  # protect against 3x API calls per ticker

    try:
        t = yf.Ticker(ticker)
        inc = t.quarterly_income_stmt.transpose()
        bal = t.quarterly_balance_sheet.transpose()
        cf = t.quarterly_cashflow.transpose()

        if inc.empty and bal.empty and cf.empty:
            return None

        df = pd.concat([inc, bal, cf], axis=1)
        df = df.loc[:, ~df.columns.duplicated()].copy()
        df["ticker"] = ticker.upper()
        df["report_date"] = pd.to_datetime(df.index).strftime("%Y-%m-%d")
        return df
    except Exception:
        return None


def normalize_columns(df):
    df.columns = [
        re.sub(r"[^0-9a-z_]", "_", str(c).lower().replace(" ", "_"))
        for c in df.columns
    ]
    return df


def _latest_report_dates(conn):
    return {
        row[0].upper(): row[1]
        for row in conn.execute(text(
            f"SELECT ticker, MAX(report_date) FROM {TABLE} GROUP BY ticker"
        ))
    }


def _needs_refresh(ticker, latest, cutoff):
    last = latest.get(ticker)
    if not last:
        return True
    try:
        return date.fromisoformat(last) <= cutoff
    except ValueError:
        return True


def build_quarterly_fundamentals(max_age_days=120, refresh_all=False, limit=None):
    with engine.connect() as conn:
        tables = [
            row[0]
            for row in conn.execute(text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            ))
        ]
        target_columns = {
            row[0]: row[1]
            for row in conn.execute(text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name = :t"
            ), {"t": TABLE})
        }

    all_tickers = sorted({t.upper() for t in tables if is_ticker_table(t)})

    try:
        with engine.connect() as conn:
            latest = _latest_report_dates(conn)
    except Exception:
        latest = {}

    cutoff = date.today() - timedelta(days=max_age_days)
    if refresh_all:
        tickers_to_process = all_tickers
    else:
        tickers_to_process = [
            t for t in all_tickers if _needs_refresh(t, latest, cutoff)
        ]

    print(
        f"📂 {len(all_tickers)} ticker tables; "
        f"{len(tickers_to_process)} need a fundamentals refresh"
    )
    if limit:
        tickers_to_process = tickers_to_process[:limit]

    if not tickers_to_process:
        print("✅ Quarterly fundamentals are already up to date!")
        return

    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(tqdm(
            executor.map(fetch_quarterly_history, tickers_to_process),
            total=len(tickers_to_process),
        ))

    valid = [
        normalize_columns(r)
        for r in results
        if r is not None and not r.empty
    ]
    if not valid:
        print("⚠️ No quarterly fundamentals data was retrieved.")
        return

    df = pd.concat(valid, ignore_index=True)
    df = df.drop_duplicates(subset=["ticker", "report_date"], keep="last")

    insert_columns = [c for c in df.columns if c in target_columns]
    missing = [c for c in df.columns if c not in target_columns]
    if missing:
        print(f"⚠️ Ignoring {len(missing)} columns not present in {TABLE}: {missing[:5]}")

    df.to_sql(STAGING, engine, if_exists="replace", index=False, chunksize=1000)

    quoted = ", ".join(f'"{c}"' for c in insert_columns)
    selected = ", ".join(
        f'CAST("{c}" AS {target_columns[c]})' for c in insert_columns
    )
    with engine.begin() as conn:
        conn.execute(text(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {KEY_INDEX} "
            f"ON {TABLE} (ticker, report_date)"
        ))
        inserted = conn.execute(text(
            f"INSERT INTO {TABLE} ({quoted}) "
            f"SELECT {selected} FROM {STAGING} "
            "ON CONFLICT (ticker, report_date) DO NOTHING"
        )).rowcount
        conn.execute(text(f"DROP TABLE IF EXISTS {STAGING}"))

    print(
        f"✅ Stored {inserted} new quarterly rows; "
        f"{len(df) - inserted} already present."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true",
                        help="refresh every ticker, not only stale ones")
    parser.add_argument("--max-age-days", type=int, default=120,
                        help="refresh tickers whose latest quarter is older than this")
    parser.add_argument("--limit", type=int, default=None,
                        help="process at most N tickers (for testing)")
    args = parser.parse_args()
    build_quarterly_fundamentals(
        max_age_days=args.max_age_days,
        refresh_all=args.all,
        limit=args.limit,
    )
