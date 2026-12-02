"""Frozen order mandate — the boundary the agent may propose within.

A mandate is immutable by construction. Callers check an order intent against it
immediately before submission; nothing here can widen the caps at runtime.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class HardCaps:
    max_order_notional: float = 5_000.0
    max_position_pct: float = 0.10
    max_daily_notional: float = 20_000.0
    allowed_sides: Tuple[str, ...] = ("buy", "sell")
    universe: Tuple[str, ...] = ()
    paper_only: bool = True


@dataclass(frozen=True)
class OrderIntent:
    ticker: str
    side: str
    qty: int
    price: float


@dataclass(frozen=True)
class MandateDecision:
    approved: bool
    reasons: List[str] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)


def check_order(
    caps: HardCaps,
    order: OrderIntent,
    *,
    equity: float,
    spent_today: float = 0.0,
) -> MandateDecision:
    notional = float(order.qty) * float(order.price)
    allowed_sides = {side.lower() for side in caps.allowed_sides}
    checks = {
        "side": str(order.side).lower() in allowed_sides,
        "qty": order.qty > 0 and order.price > 0,
        "notional": notional <= caps.max_order_notional,
        "position": equity > 0 and notional <= equity * caps.max_position_pct,
        "daily": spent_today + notional <= caps.max_daily_notional,
        "universe": not caps.universe or order.ticker.upper() in {
            symbol.upper() for symbol in caps.universe
        },
    }
    reasons = [name for name, ok in checks.items() if not ok]
    return MandateDecision(approved=not reasons, reasons=reasons, checks=checks)
