"""Capped fixed-fractional sizing for a day-trade ticket."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TicketSize:
    shares: int
    risk_dollars: float
    notional: float
    capped_by: str


def size_ticket(
    *,
    equity: float,
    cash: float,
    entry: float,
    stop: float,
    max_loss_usd: float,
    max_position_pct: float = 0.15,
    max_order_usd: float = 25_000.0,
    cash_buffer_pct: float = 0.10,
    lot: int = 1,
) -> TicketSize:
    if entry <= 0 or stop >= entry or max_loss_usd <= 0:
        return TicketSize(shares=0, risk_dollars=0.0, notional=0.0, capped_by="none")

    risk_per_share = entry - stop
    available_cash = max(0.0, cash - equity * cash_buffer_pct)

    limits = [
        ("risk", int(max_loss_usd // risk_per_share)),
        ("position", int((equity * max_position_pct) // entry)),
        ("order", int(max_order_usd // entry)),
        ("cash", int(available_cash // entry)),
    ]
    capped_by, shares = min(limits, key=lambda item: item[1])
    shares = (shares // max(lot, 1)) * max(lot, 1)
    if shares <= 0:
        return TicketSize(shares=0, risk_dollars=0.0, notional=0.0, capped_by="none")

    return TicketSize(
        shares=shares,
        risk_dollars=round(shares * risk_per_share, 2),
        notional=round(shares * entry, 2),
        capped_by=capped_by,
    )
