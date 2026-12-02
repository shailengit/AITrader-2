"""One-shot DDL for the intraday desk tables.

Usage:
  cd backend && ./venv/bin/python scripts/create_intraday_tables.py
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

CREATE TABLE IF NOT EXISTS intraday_scan_run (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  as_of_date    DATE NOT NULL,
  setup         TEXT,
  universe_size INT NOT NULL DEFAULT 0,
  n_candidates  INT NOT NULL DEFAULT 0,
  config        JSONB NOT NULL DEFAULT '{}'::jsonb,
  status        TEXT NOT NULL DEFAULT 'completed',
  started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at  TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS intraday_setup (
  id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  scan_run_id        UUID NOT NULL REFERENCES intraday_scan_run(id) ON DELETE CASCADE,
  as_of_date         DATE NOT NULL,
  ticker             TEXT NOT NULL,
  setup              TEXT NOT NULL,
  side               TEXT NOT NULL DEFAULT 'long',
  score              REAL NOT NULL DEFAULT 0,
  trigger_price      NUMERIC,
  stop_price         NUMERIC,
  target_price       NUMERIC,
  r_multiple         REAL,
  entry_window_start TIME,
  entry_window_end   TIME,
  metadata           JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_intraday_setup_run ON intraday_setup(scan_run_id, score DESC);

CREATE TABLE IF NOT EXISTS intraday_ticket (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  setup_id      UUID REFERENCES intraday_setup(id) ON DELETE SET NULL,
  ticker        TEXT NOT NULL,
  qty           INT NOT NULL,
  entry_type    TEXT NOT NULL DEFAULT 'orb',
  limit_price   NUMERIC,
  stop_price    NUMERIC,
  take_profit   NUMERIC,
  risk_dollars  NUMERIC,
  checks        JSONB NOT NULL DEFAULT '{}'::jsonb,
  approved      BOOLEAN NOT NULL DEFAULT FALSE,
  reasons       JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS intraday_exit_plan (
  id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticket_id UUID UNIQUE REFERENCES intraday_ticket(id) ON DELETE CASCADE,
  or_high   NUMERIC,
  or_mid    NUMERIC,
  or_low    NUMERIC,
  atr_stop  NUMERIC,
  stop_mode TEXT,
  targets   JSONB NOT NULL DEFAULT '[]'::jsonb,
  flat_by   TIME
);

CREATE TABLE IF NOT EXISTS intraday_trade_outcome (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticket_id   UUID REFERENCES intraday_ticket(id) ON DELETE CASCADE,
  trade_date  DATE NOT NULL,
  filled      BOOLEAN NOT NULL DEFAULT FALSE,
  entry_px    NUMERIC,
  exit_px     NUMERIC,
  exit_reason TEXT,
  pnl         NUMERIC,
  r_multiple  REAL,
  mae         NUMERIC,
  mfe         NUMERIC,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS daily_risk_state (
  trade_date     DATE PRIMARY KEY,
  realized_pnl   NUMERIC NOT NULL DEFAULT 0,
  trades_count   INT NOT NULL DEFAULT 0,
  open_risk      NUMERIC NOT NULL DEFAULT 0,
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS monte_carlo_run (
  id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  strategy_ref        TEXT,
  n_paths             INT NOT NULL,
  breakeven_hit_rate  REAL,
  observed_hit_rate   REAL,
  median_final        NUMERIC,
  p05_final           NUMERIC,
  p95_final           NUMERIC,
  params              JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def main():
    with engine.begin() as conn:
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            conn.execute(text(stmt))
    print("✅ Created intraday tables (idempotent).")


if __name__ == "__main__":
    main()
