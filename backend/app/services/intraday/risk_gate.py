"""Deterministic, fail-closed pre-trade risk gate.

No network, no clock: the caller passes the account state and the time. Every
check is recorded by name so the UI can show exactly why an order was rejected.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

PDT_EQUITY_FLOOR = 25_000.0


@dataclass(frozen=True)
class RiskConfig:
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


@dataclass(frozen=True)
class Ticket:
    ticker: str
    side: str
    qty: int
    entry: float
    stop: float
    target: float
    stop_attached: bool = True


@dataclass(frozen=True)
class AccountState:
    equity: float
    cash: float
    realized_pnl_today: float = 0.0
    trades_today: int = 0
    orders_today: int = 0
    day_trades_5d: int = 0
    open_tickers: Tuple[str, ...] = ()
    blocked_tickers: Tuple[str, ...] = ()


@dataclass(frozen=True)
class GateDecision:
    approved: bool
    reasons: List[str] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)


def evaluate_ticket(
    ticket: Ticket,
    state: AccountState,
    config: RiskConfig,
    *,
    now: str = "10:15",
) -> GateDecision:
    checks: Dict[str, bool] = {}
    reasons: List[str] = []

    def check(name: str, ok: bool) -> None:
        checks[name] = ok
        if not ok:
            reasons.append(name)

    risk_per_share = ticket.entry - ticket.stop
    notional = ticket.qty * ticket.entry
    reward_risk = (
        (ticket.target - ticket.entry) / risk_per_share if risk_per_share > 0 else 0.0
    )

    check("side", ticket.side == "long" or config.allow_short)
    check("qty", ticket.qty > 0)
    check("not_blocked", ticket.ticker not in state.blocked_tickers)
    check("duplicate", ticket.ticker not in state.open_tickers)
    check(
        "stop_attached",
        ticket.stop_attached or not config.require_stop,
    )
    check("stop_below_entry", ticket.stop < ticket.entry)
    check(
        "risk_per_trade",
        risk_per_share > 0
        and ticket.qty * risk_per_share <= config.max_loss_per_trade_usd,
    )
    check("reward_risk", reward_risk >= config.min_reward_risk)
    check("entry_window", config.entry_start <= now <= config.entry_end)
    check(
        "position_size",
        state.equity > 0 and notional / state.equity <= config.max_position_pct,
    )
    check(
        "cash_buffer",
        notional <= state.cash - state.equity * config.cash_buffer_pct,
    )
    check("order_count", state.orders_today < config.max_orders_per_day)
    check("trade_count", state.trades_today < config.max_trades_per_day)
    check("daily_loss", state.realized_pnl_today > -config.max_daily_loss_usd)
    check(
        "pdt",
        not (
            config.pdt_guard
            and state.equity < PDT_EQUITY_FLOOR
            and state.day_trades_5d >= 3
        ),
    )

    return GateDecision(approved=not reasons, reasons=reasons, checks=checks)
