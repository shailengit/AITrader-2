"""Deterministic edge pipeline: hypothesis -> draft -> review -> candidate.

The pipeline does not invent trading rules. A hypothesis becomes a draft with the
open questions left blank, and the reviewer reports exactly what is missing. That
is the point: an idea is not an edge until it is specified and tested.
"""
from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional

from app.services.edge.reviewer import review

logger = logging.getLogger(__name__)


def draft_from_hypothesis(hypothesis: Dict) -> Dict:
    source = str(hypothesis.get("source") or "")
    return {
        "hypothesis": str(hypothesis.get("why") or "").strip(),
        "lookahead_safe": bool(hypothesis.get("lookahead_safe", False)),
        "data_ready": source in {"sectors", "screener", "manual"},
        "entry_rule": str(hypothesis.get("entry_rule") or "").strip(),
        "exit_rule": str(hypothesis.get("exit_rule") or "").strip(),
        "stop_loss": hypothesis.get("stop_loss"),
        "sizing": str(hypothesis.get("sizing") or "").strip(),
        "cost_bps": hypothesis.get("cost_bps"),
        "capacity_note": str(hypothesis.get("capacity_note") or "").strip(),
        "oos_plan": str(hypothesis.get("oos_plan") or "").strip(),
        "ticker": hypothesis.get("ticker"),
        "source": source,
    }


def run_pipeline(limit: int = 20) -> List[Dict]:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id::text, source, why, ticker, sector, regime "
                    "FROM hypotheses WHERE status = 'open' ORDER BY created_at DESC LIMIT :n"
                ),
                {"n": max(1, min(limit, 100))},
            ).mappings().all()
    except Exception as exc:
        logger.warning("edge pipeline read failed: %s", exc)
        return []

    candidates = []
    for row in rows:
        hypothesis = dict(row)
        draft = draft_from_hypothesis(hypothesis)
        verdict = review(draft)
        candidate = {
            "hypothesis_id": hypothesis.get("id"),
            "ticker": hypothesis.get("ticker"),
            "source": hypothesis.get("source"),
            "draft": draft,
            "review": verdict,
        }
        candidates.append(candidate)
        persist_candidate(candidate)

    candidates.sort(key=lambda item: item["review"]["score"], reverse=True)
    return candidates


def persist_candidate(candidate: Dict) -> None:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO edge_candidate "
                    "(source_hint, concept, strategy_spec, reviewer_scores, total_score, verdict) "
                    "VALUES (:source, :concept, CAST(:spec AS jsonb), CAST(:scores AS jsonb), "
                    "        :score, :verdict)"
                ),
                {
                    "source": candidate.get("source"),
                    "concept": candidate["draft"].get("hypothesis"),
                    "spec": json.dumps(candidate["draft"]),
                    "scores": json.dumps(candidate["review"].get("checks", {})),
                    "score": candidate["review"].get("score"),
                    "verdict": candidate["review"].get("verdict"),
                },
            )
    except Exception as exc:
        logger.warning("edge candidate persistence failed: %s", exc)
