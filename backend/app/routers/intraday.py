"""Intraday desk endpoints: scan, plan, risk-check, simulate."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.intraday import service as intraday_service
from app.services.intraday.risk_gate import (
    AccountState,
    RiskConfig,
    Ticket,
    evaluate_ticket,
)
from app.services.intraday.store import persist_scan

router = APIRouter(prefix="/intraday", tags=["Intraday Desk"])


class ScanRequest(BaseModel):
    as_of: Optional[date] = None
    tickers: Optional[List[str]] = None
    max_tickers: int = Field(default=200, ge=1, le=800)
    lookback_days: int = Field(default=90, ge=30, le=400)
    min_price: float = Field(default=5.0, ge=0)
    min_avg_volume: float = Field(default=1_000_000.0, ge=0)


@router.post("/scan")
def scan(request: ScanRequest) -> dict:
    as_of = (request.as_of or date.today()).isoformat()
    tickers = request.tickers or intraday_service.default_universe(request.max_tickers)
    if not tickers:
        raise HTTPException(status_code=503, detail="no universe available")

    hits = intraday_service.scan_setups(
        tickers,
        as_of,
        lookback_days=request.lookback_days,
        min_price=request.min_price,
        min_avg_volume=request.min_avg_volume,
    )
    scan_id = persist_scan(
        as_of,
        hits,
        universe_size=len(tickers),
        config=request.model_dump(mode="json"),
    )
    return {
        "scan_id": scan_id,
        "stored": scan_id is not None,
        "as_of": as_of,
        "universe_size": len(tickers),
        "n_candidates": len(hits),
        "setups": [asdict(hit) for hit in hits],
    }


class PlanRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    session_date: Optional[date] = None
    interval: str = "5m"
    stop_mode: str = "or_mid"
    atr_mult: float = Field(default=1.5, gt=0)
    r_targets: List[float] = Field(default_factory=lambda: [1.0, 2.0])


@router.post("/plan")
def plan(request: PlanRequest) -> dict:
    session = (request.session_date or date.today()).isoformat()
    try:
        return intraday_service.build_session_plan(
            request.ticker.upper(),
            session,
            interval=request.interval,
            stop_mode=request.stop_mode,
            atr_mult=request.atr_mult,
            r_targets=tuple(request.r_targets),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class TicketIn(BaseModel):
    ticker: str
    side: str = "long"
    qty: int
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float = Field(gt=0)
    stop_attached: bool = True


class StateIn(BaseModel):
    equity: float
    cash: float
    realized_pnl_today: float = 0.0
    trades_today: int = 0
    orders_today: int = 0
    day_trades_5d: int = 0
    open_tickers: List[str] = Field(default_factory=list)
    blocked_tickers: List[str] = Field(default_factory=list)


class ConfigIn(BaseModel):
    max_loss_per_trade_usd: float = 50.0
    max_daily_loss_usd: float = 150.0
    max_trades_per_day: int = 3
    max_orders_per_day: int = 10
    max_position_pct: float = 0.75
    cash_buffer_pct: float = 0.10
    min_reward_risk: float = 1.0
    require_stop: bool = True
    entry_start: str = "09:45"
    entry_end: str = "15:30"
    allow_short: bool = False
    pdt_guard: bool = True


class RiskCheckRequest(BaseModel):
    ticket: TicketIn
    state: StateIn
    config: ConfigIn = Field(default_factory=ConfigIn)
    now: str = "10:15"


@router.post("/risk/check")
def risk_check(request: RiskCheckRequest) -> dict:
    decision = evaluate_ticket(
        Ticket(**request.ticket.model_dump()),
        AccountState(**request.state.model_dump()),
        RiskConfig(**request.config.model_dump()),
        now=request.now,
    )
    return asdict(decision)


class SimulateRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float = Field(gt=0)
    end_date: Optional[date] = None
    sessions: int = Field(default=40, ge=5, le=200)
    n_paths: int = Field(default=5_000, ge=100, le=50_000)
    seed: int = 19


@router.post("/simulate")
def simulate(request: SimulateRequest) -> dict:
    try:
        result = intraday_service.time_machine(
            request.ticker.upper(),
            entry=request.entry,
            stop=request.stop,
            target=request.target,
            end_date=request.end_date.isoformat() if request.end_date else None,
            sessions=request.sessions,
            n_paths=request.n_paths,
            seed=request.seed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return asdict(result)
