"""One-shot DDL for factor and edge tables.

Usage:
  cd backend && ./venv/bin/python scripts/create_factors_tables.py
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

CREATE TABLE IF NOT EXISTS factor_definition (
  name        TEXT PRIMARY KEY,
  family      TEXT NOT NULL,
  expression  TEXT,
  direction   INT NOT NULL DEFAULT 1,
  description TEXT,
  version     TEXT NOT NULL DEFAULT '1'
);

CREATE TABLE IF NOT EXISTS factor_ic (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  factor     TEXT NOT NULL,
  universe   TEXT NOT NULL DEFAULT 'sp1500',
  start_date DATE,
  end_date   DATE,
  horizon    INT NOT NULL DEFAULT 5,
  ic_mean    REAL,
  ic_std     REAL,
  icir       REAL,
  n          INT NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_factor_ic_factor ON factor_ic(factor, created_at DESC);

CREATE TABLE IF NOT EXISTS edge_candidate (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  source_hint     TEXT,
  concept         TEXT,
  strategy_spec   JSONB NOT NULL DEFAULT '{}'::jsonb,
  reviewer_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
  total_score     REAL,
  verdict         TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS edge_residual (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  candidate_id UUID REFERENCES edge_candidate(id) ON DELETE CASCADE,
  factor       TEXT NOT NULL,
  beta         REAL,
  tstat        REAL,
  hac_lag      INT,
  r2           REAL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS validation_ledger (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id      UUID,
  check_name  TEXT NOT NULL,
  passed      BOOLEAN NOT NULL,
  evidence    JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def main():
    with engine.begin() as conn:
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            conn.execute(text(stmt))
    print("✅ Created factor and edge tables (idempotent).")


if __name__ == "__main__":
    main()
