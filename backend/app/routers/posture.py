"""Market posture endpoints."""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Optional

from fastapi import APIRouter, Query

from app.services.markov import posture_service

router = APIRouter(prefix="/posture", tags=["Market Posture"])


@router.get("/today")
async def today(refresh: bool = False) -> dict:
    if not refresh:
        cached = posture_service.latest_snapshot()
        if cached:
            return {"cached": True, "posture": cached}

    # Loading several hundred tickers is CPU/IO bound; do not block the loop.
    snapshot = await asyncio.to_thread(posture_service.compute_snapshot)
    stored = posture_service.persist_snapshot(snapshot)
    return {"cached": False, "stored": stored, "posture": snapshot.__dict__}


@router.get("/compute")
async def compute(
    as_of: Optional[str] = None,
    universe_limit: int = Query(default=500, ge=50, le=1500),
) -> dict:
    snapshot = await asyncio.to_thread(
        posture_service.compute_snapshot, as_of, universe_limit=universe_limit
    )
    stored = posture_service.persist_snapshot(snapshot)
    return {"stored": stored, "posture": snapshot.__dict__}


@router.get("/history")
def history(days: int = Query(default=90, ge=1, le=1000)) -> dict:
    return {"days": posture_service.history(days)}
