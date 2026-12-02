"""One-shot DDL for the analyst desk and decision tables.

Usage:
  cd backend && ./venv/bin/python scripts/create_decisions_tables.py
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

CREATE TABLE IF NOT EXISTS desk_run (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticker           TEXT NOT NULL,
  as_of_date       DATE NOT NULL,
  mode             TEXT NOT NULL DEFAULT 'desk',
  budget           JSONB NOT NULL DEFAULT '{}'::jsonb,
  steps_used       INT NOT NULL DEFAULT 0,
  tokens_used      INT NOT NULL DEFAULT 0,
  elapsed_ms       INT NOT NULL DEFAULT 0,
  status           TEXT NOT NULL DEFAULT 'completed',
  grounding_status TEXT NOT NULL DEFAULT 'grounded',
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS desk_message (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id      UUID NOT NULL REFERENCES desk_run(id) ON DELETE CASCADE,
  role        TEXT NOT NULL,
  agent       TEXT NOT NULL,
  content     TEXT NOT NULL,
  citations   JSONB NOT NULL DEFAULT '[]'::jsonb,
  token_count INT NOT NULL DEFAULT 0,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_desk_message_run ON desk_message(run_id);

CREATE TABLE IF NOT EXISTS desk_proposal (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id           UUID UNIQUE REFERENCES desk_run(id) ON DELETE CASCADE,
  decision_type    TEXT,
  confidence       TEXT,
  action           TEXT,
  entry            NUMERIC,
  stop             NUMERIC,
  target           NUMERIC,
  horizon          TEXT,
  guardrail_reason TEXT,
  thesis           TEXT,
  risks            JSONB NOT NULL DEFAULT '[]'::jsonb,
  evidence_ids     JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS decision_record (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id            UUID REFERENCES desk_run(id) ON DELETE SET NULL,
  ticker            TEXT NOT NULL,
  as_of_date        DATE NOT NULL,
  sentiment_score   INT NOT NULL,
  trend_prediction  TEXT NOT NULL,
  operation_advice  TEXT NOT NULL,
  decision_type     TEXT NOT NULL,
  confidence        TEXT NOT NULL,
  guardrail_reason  TEXT NOT NULL DEFAULT '',
  core_conclusion   TEXT NOT NULL DEFAULT '',
  data_perspective  TEXT NOT NULL DEFAULT '',
  intelligence      TEXT NOT NULL DEFAULT '',
  battle_plan       JSONB NOT NULL DEFAULT '{}'::jsonb,
  schema_version    TEXT NOT NULL DEFAULT '1.0',
  stale             BOOLEAN NOT NULL DEFAULT FALSE,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_decision_ticker ON decision_record(ticker, as_of_date DESC);

CREATE TABLE IF NOT EXISTS decision_outcome (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  decision_id      UUID NOT NULL UNIQUE REFERENCES decision_record(id) ON DELETE CASCADE,
  sessions         INT NOT NULL DEFAULT 5,
  settle_date      DATE,
  benchmark        TEXT NOT NULL DEFAULT 'SPY',
  decision_return  NUMERIC,
  benchmark_return NUMERIC,
  alpha            NUMERIC,
  hit              BOOLEAN,
  settled_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS memory_lesson (
  id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticker             TEXT NOT NULL,
  sector             TEXT,
  setup              TEXT,
  decision_type      TEXT,
  lesson_text        TEXT NOT NULL,
  tags               TEXT[] NOT NULL DEFAULT '{}',
  as_of_date         DATE NOT NULL,
  source_decision_id UUID REFERENCES decision_record(id) ON DELETE SET NULL,
  model_id           TEXT NOT NULL DEFAULT '',
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_memory_lesson_pit ON memory_lesson(as_of_date DESC, ticker);
"""


def main():
    with engine.begin() as conn:
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            conn.execute(text(stmt))
    print("✅ Created desk and decision tables (idempotent).")


if __name__ == "__main__":
    main()
