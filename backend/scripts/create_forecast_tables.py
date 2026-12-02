"""One-shot DDL for forecast tables.

Usage:
  cd backend && ./venv/bin/python scripts/create_forecast_tables.py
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

CREATE TABLE IF NOT EXISTS forecast_run (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticker       TEXT NOT NULL,
  as_of_date   DATE NOT NULL,
  model        TEXT NOT NULL,
  context_len  INT NOT NULL DEFAULT 0,
  pred_len     INT NOT NULL DEFAULT 0,
  sample_count INT NOT NULL DEFAULT 0,
  device       TEXT NOT NULL DEFAULT '',
  latency_ms   INT NOT NULL DEFAULT 0,
  cache_key    TEXT,
  status       TEXT NOT NULL DEFAULT 'completed',
  meta         JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_forecast_run_ticker ON forecast_run(ticker, as_of_date DESC);

CREATE TABLE IF NOT EXISTS forecast_path (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id     UUID NOT NULL REFERENCES forecast_run(id) ON DELETE CASCADE,
  path_index INT NOT NULL,
  prices     JSONB NOT NULL,
  UNIQUE (run_id, path_index)
);

CREATE TABLE IF NOT EXISTS forecast_point (
  id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES forecast_run(id) ON DELETE CASCADE,
  step   INT NOT NULL,
  mean   NUMERIC,
  p05    NUMERIC,
  p50    NUMERIC,
  p95    NUMERIC,
  UNIQUE (run_id, step)
);

CREATE TABLE IF NOT EXISTS model_artifact (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name       TEXT NOT NULL,
  version    TEXT,
  hf_repo    TEXT,
  local_path TEXT,
  checksum   TEXT,
  license    TEXT,
  loaded_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS forecast_outcome (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id          UUID NOT NULL UNIQUE REFERENCES forecast_run(id) ON DELETE CASCADE,
  horizon_end     DATE,
  realized_close  NUMERIC,
  mae             NUMERIC,
  direction_hit   BOOLEAN,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS experiment TEXT;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS model TEXT;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS horizon INT;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS seed INT;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS ticker TEXT;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS as_of_date DATE;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS last_close NUMERIC;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS forecast_median NUMERIC;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS forecast_direction_prob REAL;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS realized_return NUMERIC;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS mae_pct NUMERIC;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS inside_band BOOLEAN;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS band_coverage REAL;
ALTER TABLE forecast_outcome ADD COLUMN IF NOT EXISTS evaluated_at TIMESTAMPTZ DEFAULT now();
CREATE INDEX IF NOT EXISTS idx_forecast_outcome_exp ON forecast_outcome(experiment, model, horizon);
"""


def main():
    with engine.begin() as conn:
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            conn.execute(text(stmt))
    print("✅ Created forecast tables (idempotent).")


if __name__ == "__main__":
    main()
