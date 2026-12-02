"""Screener pack endpoints."""
from __future__ import annotations

import logging
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.screening.packs import list_packs
from app.services.screening.packs.runner import run_pack

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/screener/packs", tags=["Screener Packs"])


@router.get("")
def packs() -> dict:
    return {"packs": list_packs()}


class PackRunRequest(BaseModel):
    as_of: Optional[date] = None
    tickers: Optional[List[str]] = None
    universe_limit: int = Field(default=200, ge=10, le=1500)


@router.post("/{slug}/run")
def run(slug: str, request: PackRunRequest) -> dict:
    try:
        return run_pack(
            slug,
            as_of=(request.as_of or date.today()).isoformat(),
            tickers=request.tickers,
            universe_limit=request.universe_limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> dict:
    try:
        from sqlalchemy import text

        from app.db.database import engine

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id::text, pack, as_of_date::text, universe_size, n_hits, "
                    "results, status, created_at "
                    "FROM screener_pack_run WHERE id::text = :rid"
                ),
                {"rid": run_id},
            ).mappings().first()
    except Exception as exc:
        logger.warning("pack run read failed: %s", exc)
        raise HTTPException(status_code=503, detail="pack store unavailable") from exc
    if row is None:
        raise HTTPException(status_code=404, detail="run not found")
    return dict(row)
