"""Research Desk endpoints."""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.intel.service import IntelService, default_adapters
from app.services.intel.store import persist_digest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/intel", tags=["Research Desk"])

_service: Optional[IntelService] = None


def _service_factory() -> IntelService:
    global _service
    if _service is None:
        _service = IntelService(default_adapters())
    return _service


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    as_of: Optional[date] = None
    window_days: int = Field(default=30, ge=1, le=365)
    limit_per_source: int = Field(default=15, ge=1, le=50)


@router.post("/search")
def search(request: SearchRequest) -> dict:
    digest = _service_factory().search(
        request.query,
        as_of=request.as_of,
        window_days=request.window_days,
        limit_per_source=request.limit_per_source,
    )
    query_id = persist_digest(digest)
    return {
        **digest.model_dump(mode="json"),
        "query_id": query_id,
        "stored": query_id is not None,
    }


@router.get("/sources")
def sources() -> dict:
    return {"sources": [adapter.name for adapter in _service_factory().adapters]}


@router.get("/health")
def health() -> dict:
    service = _service_factory()
    return {
        "health": {
            adapter.name: {
                "available": service.health.is_available(adapter.name),
                "reliability": adapter.reliability,
                "requires_auth": adapter.requires_auth,
            }
            for adapter in service.adapters
        }
    }


@router.get("/queries")
def queries(limit: int = 50) -> dict:
    limit = max(1, min(limit, 200))
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id::text, query_text, as_of_date, window_days, status, created_at "
                    "FROM intel_query ORDER BY created_at DESC LIMIT :n"
                ),
                {"n": limit},
            ).mappings().all()
        return {"queries": [dict(row) for row in rows]}
    except Exception as exc:
        logger.warning("intel_query read failed: %s", exc)
        return {"queries": [], "degraded": True}


@router.get("/queries/{query_id}")
def query_detail(query_id: str) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id::text, query_text, as_of_date, window_days, status, created_at "
                    "FROM intel_query WHERE id::text = :qid"
                ),
                {"qid": query_id},
            ).mappings().first()
            if row is None:
                raise HTTPException(status_code=404, detail="query not found")
            items = conn.execute(
                text(
                    "SELECT source, source_id, url, title, snippet, author, published_at, "
                    "in_window, rrf_score FROM intel_item WHERE query_id::text = :qid "
                    "ORDER BY in_window DESC, rrf_score DESC"
                ),
                {"qid": query_id},
            ).mappings().all()
        return {"query": dict(row), "items": [dict(item) for item in items]}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("intel_query detail failed: %s", exc)
        raise HTTPException(status_code=503, detail="research store unavailable") from exc
