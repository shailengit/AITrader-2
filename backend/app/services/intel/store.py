"""Persist research digests. Failure-isolated: a digest is still returned if the DB is down."""
from __future__ import annotations

import json
import logging
from typing import Optional

from app.services.intel.schema import IntelDigest

logger = logging.getLogger(__name__)


def persist_digest(digest: IntelDigest) -> Optional[str]:
    try:
        from sqlalchemy import text

        from app.db.database import SessionLocal

        with SessionLocal() as session:
            query_id = session.execute(
                text(
                    "INSERT INTO intel_query "
                    "(query_text, as_of_date, window_days, sources, schema_version, status, completed_at) "
                    "VALUES (:query_text, :as_of, :window_days, :sources, :schema_version, 'completed', now()) "
                    "RETURNING id::text"
                ),
                {
                    "query_text": digest.query,
                    "as_of": digest.as_of,
                    "window_days": digest.window_days,
                    "sources": list(digest.source_status),
                    "schema_version": digest.schema_version,
                },
            ).scalar()

            for source, status in digest.source_status.items():
                session.execute(
                    text(
                        "INSERT INTO intel_source_result "
                        "(query_id, source, status, n_items, degraded, fetched_at) "
                        "VALUES (:query_id, :source, :status, "
                        "        (SELECT count(*) FROM intel_item WHERE query_id = :query_id AND source = :source), "
                        "        :degraded, now())"
                    ),
                    {
                        "query_id": query_id,
                        "source": source,
                        "status": status.value,
                        "degraded": status.value in ("partial", "rate_limited", "disabled", "error"),
                    },
                )

            for fused in digest.fused:
                item = fused.item
                session.execute(
                    text(
                        "INSERT INTO intel_item "
                        "(query_id, source, source_id, url, title, snippet, author, published_at, "
                        " in_window, rrf_score, metadata) "
                        "VALUES (:query_id, :source, :source_id, :url, :title, :snippet, :author, "
                        "        :published_at, :in_window, :rrf_score, CAST(:metadata AS jsonb)) "
                        "ON CONFLICT (query_id, source, source_id) DO NOTHING"
                    ),
                    {
                        "query_id": query_id,
                        "source": item.source,
                        "source_id": item.source_id,
                        "url": item.url,
                        "title": item.title,
                        "snippet": item.snippet,
                        "author": item.author,
                        "published_at": item.published_at,
                        "in_window": fused.in_window,
                        "rrf_score": fused.score,
                        "metadata": json.dumps(item.metadata),
                    },
                )

            session.execute(
                text(
                    "INSERT INTO intel_digest "
                    "(query_id, claims, grounding, freshness, markdown, schema_version) "
                    "VALUES (:query_id, CAST(:claims AS jsonb), CAST(:grounding AS jsonb), "
                    "        CAST(:freshness AS jsonb), :markdown, :schema_version) "
                    "ON CONFLICT (query_id) DO NOTHING"
                ),
                {
                    "query_id": query_id,
                    "claims": json.dumps([c.model_dump() for c in digest.claims]),
                    "grounding": json.dumps({}),
                    "freshness": json.dumps([f.model_dump(mode="json") for f in digest.freshness]),
                    "markdown": digest.markdown,
                    "schema_version": digest.schema_version,
                },
            )
            session.commit()
            return query_id
    except Exception as exc:
        logger.warning("intel digest persistence failed: %s", exc)
        return None
