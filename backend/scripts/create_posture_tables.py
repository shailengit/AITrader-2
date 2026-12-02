"""One-shot DDL for market posture and screener-pack runs.

Usage:
  cd backend && ./venv/bin/python scripts/create_posture_tables.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from sqlalchemy import text  # noqa: E402

from app.db.database import engine  # noqa: E402

DDL = """
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS market_posture_daily (
  date                DATE PRIMARY KEY,
  breadth_score       REAL NOT NULL DEFAULT 0,
  pct_above_ma20      REAL NOT NULL DEFAULT 0,
  pct_above_ma50      REAL NOT NULL DEFAULT 0,
  pct_above_ma200     REAL NOT NULL DEFAULT 0,
  uptrend_ratio       REAL NOT NULL DEFAULT 0,
  ftd_date            DATE,
  ftd_status          TEXT NOT NULL DEFAULT 'none',
  distribution_count  INT NOT NULL DEFAULT 0,
  top_signal          JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS screener_pack_run (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  pack          TEXT NOT NULL,
  as_of_date    DATE NOT NULL,
  universe_size INT NOT NULL DEFAULT 0,
  n_hits        INT NOT NULL DEFAULT 0,
  config        JSONB NOT NULL DEFAULT '{}'::jsonb,
  results       JSONB NOT NULL DEFAULT '[]'::jsonb,
  status        TEXT NOT NULL DEFAULT 'completed',
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_pack_run_pack ON screener_pack_run(pack, created_at DESC);
"""


def main():
    with engine.begin() as conn:
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            conn.execute(text(stmt))
    print("✅ Created posture and pack tables (idempotent).")


if __name__ == "__main__":
    main()
