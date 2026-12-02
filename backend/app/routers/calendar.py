"""Trading-calendar endpoints.

The UI and the intraday desk both need to know whether the session is open, when
it closes, and the latest time a day-trade may still be open.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app.services import market_calendar as cal

router = APIRouter(prefix="/calendar", tags=["Calendar"])


def _describe(day: date) -> dict:
    open_at, close_at = cal.session_bounds(day)
    return {
        "date": day.isoformat(),
        "is_trading_day": cal.is_trading_day(day),
        "is_early_close": cal.is_early_close(day),
        "open": open_at.strftime("%H:%M"),
        "close": close_at.strftime("%H:%M"),
        "flat_by": cal.flat_by_time(day).strftime("%H:%M"),
    }


@router.get("/today")
def today() -> dict:
    return _describe(date.today())


@router.get("/days")
def days(
    start: str = Query(..., description="ISO date, inclusive"),
    end: str = Query(..., description="ISO date, inclusive"),
) -> dict:
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="dates must be ISO YYYY-MM-DD") from exc
    if start_date > end_date:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    return {"days": [_describe(day) for day in cal.trading_days(start_date, end_date)]}
