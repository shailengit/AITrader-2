"""One-shot DDL for the foundation tables: calendar, evidence, notify, LLM log.

Run once to create the tables in the sp1500_1d database.
Safe to re-run: uses CREATE TABLE IF NOT EXISTS. Idempotent.

Usage:
  cd backend && ./venv/bin/python scripts/create_intel_tables.py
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

CREATE TABLE IF NOT EXISTS market_calendar_day (
  calendar_date  DATE PRIMARY KEY,
  is_trading_day BOOLEAN NOT NULL,
  is_early_close BOOLEAN NOT NULL DEFAULT FALSE,
  close_time     TIME,
  source         TEXT NOT NULL DEFAULT 'rule',
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS evidence_item (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  source_type  TEXT NOT NULL,
  source_uri   TEXT NOT NULL,
  title        TEXT NOT NULL,
  snippet      TEXT NOT NULL DEFAULT '',
  published_at TIMESTAMPTZ,
  as_of_date   DATE,
  content_hash TEXT NOT NULL UNIQUE,
  reliability  REAL NOT NULL DEFAULT 0.5,
  provenance   JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_evidence_as_of ON evidence_item(as_of_date);

CREATE TABLE IF NOT EXISTS evidence_claim (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  evidence_id UUID NOT NULL REFERENCES evidence_item(id) ON DELETE CASCADE,
  claim_key   TEXT NOT NULL,
  claim_text  TEXT NOT NULL,
  confidence  REAL NOT NULL DEFAULT 0.5,
  support     JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_evidence_claim_evidence ON evidence_claim(evidence_id);

CREATE TABLE IF NOT EXISTS notification_event (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  channel    TEXT NOT NULL,
  target     TEXT,
  category   TEXT NOT NULL,
  severity   TEXT NOT NULL,
  dedupe_key TEXT UNIQUE,
  payload    JSONB NOT NULL DEFAULT '{}'::jsonb,
  status     TEXT NOT NULL DEFAULT 'pending',
  attempts   INT NOT NULL DEFAULT 0,
  sent_at    TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_notification_category ON notification_event(category, created_at DESC);

CREATE TABLE IF NOT EXISTS llm_call_log (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  purpose           TEXT NOT NULL,
  model_id          TEXT NOT NULL DEFAULT '',
  prompt_tokens     INT NOT NULL DEFAULT 0,
  completion_tokens INT NOT NULL DEFAULT 0,
  duration_ms       INT NOT NULL DEFAULT 0,
  ok                BOOLEAN NOT NULL DEFAULT TRUE,
  error             TEXT,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_llm_call_purpose ON llm_call_log(purpose, created_at DESC);

CREATE TABLE IF NOT EXISTS intel_query (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_text     TEXT NOT NULL,
  as_of_date     DATE NOT NULL,
  window_days    INT NOT NULL DEFAULT 30,
  sources        TEXT[] NOT NULL DEFAULT '{}',
  schema_version TEXT NOT NULL DEFAULT '1.0',
  status         TEXT NOT NULL DEFAULT 'running',
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS intel_source_result (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_id   UUID NOT NULL REFERENCES intel_query(id) ON DELETE CASCADE,
  source     TEXT NOT NULL,
  status     TEXT NOT NULL,
  n_items    INT NOT NULL DEFAULT 0,
  degraded   BOOLEAN NOT NULL DEFAULT FALSE,
  latency_ms INT NOT NULL DEFAULT 0,
  error      TEXT,
  fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_intel_source_query ON intel_source_result(query_id);

CREATE TABLE IF NOT EXISTS intel_item (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_id     UUID NOT NULL REFERENCES intel_query(id) ON DELETE CASCADE,
  source       TEXT NOT NULL,
  source_id    TEXT NOT NULL,
  url          TEXT NOT NULL,
  title        TEXT NOT NULL,
  snippet      TEXT NOT NULL DEFAULT '',
  author       TEXT NOT NULL DEFAULT '',
  published_at TIMESTAMPTZ,
  in_window    BOOLEAN NOT NULL DEFAULT TRUE,
  source_rank  INT,
  rrf_score    REAL NOT NULL DEFAULT 0,
  metadata     JSONB NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (query_id, source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_intel_item_query ON intel_item(query_id, rrf_score DESC);

CREATE TABLE IF NOT EXISTS intel_digest (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  query_id       UUID NOT NULL UNIQUE REFERENCES intel_query(id) ON DELETE CASCADE,
  claims         JSONB NOT NULL DEFAULT '[]'::jsonb,
  grounding      JSONB NOT NULL DEFAULT '{}'::jsonb,
  freshness      JSONB NOT NULL DEFAULT '[]'::jsonb,
  markdown       TEXT NOT NULL DEFAULT '',
  model_id       TEXT NOT NULL DEFAULT '',
  schema_version TEXT NOT NULL DEFAULT '1.0',
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def main():
    with engine.begin() as conn:
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            conn.execute(text(stmt))
    print("✅ Created foundation tables (idempotent).")


if __name__ == "__main__":
    main()
