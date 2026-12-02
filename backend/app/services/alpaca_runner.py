"""Generic Alpaca strategy runner — executes any Strategy implementation.

The runner handles all execution, risk management, and Alpaca integration.
The strategy (injected via constructor) answers only two questions:
1. What should I buy/sell?  (get_signals)
2. When should I exit?      (should_exit)

Usage:
    from app.services.strategies.golden_cross_rotation_v2 import GoldenCrossRotationV2
    runner = StrategyRunner(GoldenCrossStrategy())
    result = runner.run_daily()
"""

import os
import logging
import time
from datetime import datetime
from typing import List, Dict, Any, Optional

import pandas as pd
from sqlalchemy import create_engine, text
from app.services.alpaca_client import AlpacaClient
from app.services.strategy_base import Strategy, Signal, ExitCheck

logger = logging.getLogger(__name__)

# Runner-level parameters (shared across all strategies)
MIN_HOLD_DAYS = 10
TRAILING_STOP_PCT = 0.20
TAKE_PROFIT_PCT = 0.20
CRISIS_DRAWDOWN = 0.20


class StrategyRunner:
    """Generic daily strategy runner that connects any Strategy to Alpaca."""

    def __init__(self, strategy: Strategy, prefix: str = "", *, mandate=None):
        self.strategy = strategy
        self.alpaca = AlpacaClient(prefix=prefix)
        #: Optional frozen order mandate. None (the default) preserves the
        #: existing behaviour exactly; when present, new entries are checked
        #: against it immediately before submission.
        self.mandate = mandate
        # Honor the strategy's RotationConfig for exits/protection/min-hold so
        # the live runner trades the same parameters the backtest used (instead
        # of always using these module-level defaults).
        try:
            _cfg = self.strategy.get_rotation_config()
            self.min_hold_days = int(getattr(_cfg, "min_hold_days", MIN_HOLD_DAYS) or MIN_HOLD_DAYS)
            self.trailing_stop = float(getattr(_cfg, "trailing_stop", TRAILING_STOP_PCT) or 0.0)
            self.take_profit = float(getattr(_cfg, "take_profit", TAKE_PROFIT_PCT) or 0.0)
            self.hard_stop_loss = float(getattr(_cfg, "hard_stop_loss", 0.0) or 0.0)
            self.protect_winners = bool(getattr(_cfg, "protect_winners", False))
            self.trailing_stop_min_hold_days = int(
                getattr(_cfg, "trailing_stop_min_hold_days", 0) or 0)
        except Exception:
            self.min_hold_days = MIN_HOLD_DAYS
            self.trailing_stop = TRAILING_STOP_PCT
            self.take_profit = TAKE_PROFIT_PCT
            self.hard_stop_loss = 0.0
            self.protect_winners = False
            self.trailing_stop_min_hold_days = 0
        self.db_url = (
            f"postgresql://{os.getenv('DB_USER', 'postgres')}:"
            f"{os.getenv('DB_PASSWORD')}@"
            f"{os.getenv('DB_HOST', '127.0.0.1')}:"
            f"{os.getenv('DB_PORT', '5431')}/"
            f"{os.getenv('DB_NAME', 'sp1500_1d')}"
        )
        self.engine = create_engine(self.db_url)

    # ── DB Helpers ─────────────────────────────────────────────────────

    def get_latest_date(self) -> str:
        """Get the latest trading date from the database."""
        with self.engine.connect() as conn:
            result = conn.execute(text('SELECT MAX("Date") FROM aapl')).scalar()
            return str(result)[:10] if result else datetime.now().strftime("%Y-%m-%d")

    # ── Risk Management ───────────────────────────────────────────────

    def check_crisis_override(self, as_of_date: str) -> bool:
        """Check if SPY has dropped >20% from its 200-day high."""
        try:
            with self.engine.connect() as conn:
                # Bound parameter: as_of_date is a caller-supplied string.
                spy = pd.read_sql(
                    text('SELECT "Date", "Close" FROM spy '
                         'WHERE "Date" <= :as_of_date '
                         'ORDER BY "Date" DESC LIMIT 200'),
                    conn,
                    params={"as_of_date": as_of_date},
                )
            if spy.empty or len(spy) < 200:
                return False
            spy = spy.sort_values("Date")
            spy_high = spy["Close"].max()
            spy_current = spy["Close"].iloc[-1]
            drawdown = (spy_high - spy_current) / spy_high
            return drawdown >= CRISIS_DRAWDOWN
        except Exception:
            return False

    # ── Protection ─────────────────────────────────────────────────────

    def _entry_protection_args(self) -> tuple[float, float]:
        """Return `(trailing_stop_pct, hard_stop_pct)` for an entry bracket.

        A postponed trailing stop is only safe when the bracket carries a FIXED
        stop in the meantime. With no hard stop configured there is nothing to
        postpone the trail into, so the bracket keeps the trailing stop -- a
        position must never be opened with no stop at all.
        """
        if self.trailing_stop_min_hold_days > 0 and self.hard_stop_loss > 0:
            return 0.0, self.hard_stop_loss
        return self.trailing_stop, 0.0

    def _attach_fixed_stop(self, ticker: str, qty: int,
                           position: Dict[str, Any],
                           protection_orders: List[Dict[str, Any]]) -> bool:
        """Submit a standalone fixed stop. Returns True when it was placed."""
        if self.hard_stop_loss <= 0:
            return False
        entry_px = float(position.get("avg_entry_price") or 0.0)
        if entry_px <= 0:
            logger.error(
                "No entry price for %s; cannot place a fixed stop", ticker)
            return False
        stop_px = entry_px * (1 - self.hard_stop_loss)
        order = self.alpaca.submit_stop_loss(
            symbol=ticker, qty=qty, side="sell", stop_price=stop_px)
        protection_orders.append({
            "ticker": ticker, "qty": qty,
            "stop_price": round(stop_px, 2),
            "order_id": order["id"],
            "kind": "fixed_stop",
        })
        logger.info(
            "ATTACH HARD STOP %s: %d shares @ %.2f (trail waits %d days)",
            ticker, qty, stop_px, self.trailing_stop_min_hold_days)
        return True

    def re_attach_protection(self, current_positions: List[Dict[str, Any]],
                             as_of_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """Keep every position protected, honouring any trailing-stop delay.

        With `trailing_stop_min_hold_days > 0` a young position keeps a FIXED
        hard stop and gets no trail; once it is old enough the fixed stop is
        cancelled and replaced by the trailing stop. With 0 this is the
        historical behaviour (attach a trail to anything missing a stop).

        If the delay is enabled but no hard stop is configured, the trail is
        attached immediately instead: a postponed trail with nothing to cover
        the gap would leave the position with no stop.
        """
        protection_orders = []
        min_age = int(getattr(self, "trailing_stop_min_hold_days", 0) or 0)

        for pos in current_positions:
            ticker = pos["ticker"]
            qty = abs(pos["qty"])

            try:
                status = self.alpaca.get_position_protection_status(ticker)
                delayed = min_age > 0 and as_of_date is not None

                if delayed:
                    age = self._get_hold_calendar_days(ticker, as_of_date)
                    if age < min_age and self.hard_stop_loss > 0:
                        # The trail is deliberately postponed. A young position
                        # must never be left naked, so place the fixed hard stop
                        # if the bracket's leg is missing.
                        if not status["has_sl"]:
                            self._attach_fixed_stop(
                                ticker, qty, pos, protection_orders)
                        continue
                    if age < min_age:
                        logger.warning(
                            "%s is %d days old and no hard stop is configured; "
                            "attaching the trailing stop rather than leaving the "
                            "position unprotected", ticker, age)
                    elif any(o.get("type") == "trailing_stop"
                             for o in status.get("sl_orders", [])):
                        logger.debug("Trailing stop already active for %s", ticker)
                        continue
                elif status["has_sl"]:
                    logger.debug("Trailing stop already active for %s", ticker)
                    continue

                # Replace the STOP leg only. Cancelling every order for the
                # symbol also killed the take-profit limit leg.
                for o in status.get("all_orders", []):
                    if o.get("type") not in ("stop", "trailing_stop"):
                        continue
                    try:
                        self.alpaca.api.cancel_order(o["id"])
                    except Exception:
                        pass

                # Alpaca reserves the position qty while an order is open, and a
                # cancel doesn't release it instantly. Submitting immediately
                # after a cancel can fail with "insufficient qty available
                # (requested: N, available: 0)". Retry with a short delay so the
                # cancel propagates and the trailing stop actually lands.
                order = None
                last_error: Optional[Exception] = None
                for attempt in range(3):
                    try:
                        order = self.alpaca.submit_trailing_stop(
                            symbol=ticker,
                            qty=qty,
                            side="sell",
                            trail_percent=self.trailing_stop * 100,
                        )
                        break
                    except Exception as e:
                        last_error = e
                        if attempt < 2:
                            logger.warning(
                                "Trailing stop submit for %s failed (attempt %d/3): %s — retrying",
                                ticker, attempt + 1, e,
                            )
                            time.sleep(2)
                if order is None:
                    # The old stop was cancelled above, so restore a fixed stop
                    # before surfacing the failure: never leave a position naked.
                    if self._attach_fixed_stop(
                            ticker, qty, pos, protection_orders):
                        logger.error(
                            "Trailing stop submit for %s failed; restored the "
                            "fixed stop instead", ticker)
                    else:
                        logger.error(
                            "CRITICAL: %s has no stop after a failed "
                            "trailing-stop submit", ticker)
                    raise last_error
                protection_orders.append({
                    "ticker": ticker,
                    "qty": qty,
                    "trail_percent": self.trailing_stop,
                    "order_id": order["id"],
                })
                logger.info("ATTACH TRAILING STOP %s: %d shares @ %.0f%% trail",
                            ticker, qty, self.trailing_stop * 100)

            except Exception as e:
                logger.error("Failed to re-attach trailing stop for %s: %s", ticker, e)

        return protection_orders

    # ── Hold Days ──────────────────────────────────────────────────────

    def _get_hold_calendar_days(self, ticker: str, as_of_date: str) -> int:
        """Calendar days since entry. Unknown entry date counts as 0 (young).

        Deliberately different from `_get_hold_days` (trading days): the
        trailing-stop delay is expressed in calendar days everywhere else in
        the system, and treating an unknown age as "young" errs toward keeping
        the hard stop rather than arming the trail early.
        """
        entry_date = self.alpaca.get_entry_date(ticker)
        if not entry_date:
            return 0
        try:
            ed = datetime.strptime(str(entry_date)[:10], "%Y-%m-%d")
            ad = datetime.strptime(str(as_of_date)[:10], "%Y-%m-%d")
            return max(0, (ad - ed).days)
        except Exception:
            return 0

    def _get_hold_days(self, ticker: str, as_of_date: str) -> int:
        """Estimate how many trading days a position has been held."""
        entry_date = self.alpaca.get_entry_date(ticker)
        if not entry_date:
            return 999  # Unknown age — don't force-close

        try:
            from app.utils.security import get_safe_table_name
            safe = get_safe_table_name(ticker)
            with self.engine.connect() as conn:
                row = conn.execute(
                    text(f'SELECT COUNT(*) FROM "{safe}" '
                         f'WHERE "Date" > \'{entry_date}\' AND "Date" <= \'{as_of_date}\'')
                ).scalar()
                return int(row) if row else 0
        except Exception:
            try:
                ed = datetime.strptime(entry_date[:10], "%Y-%m-%d")
                ad = datetime.strptime(as_of_date[:10], "%Y-%m-%d")
                return (ad - ed).days
            except Exception:
                return 999

    # ── Main Pipeline ──────────────────────────────────────────────────

    def run_daily(self) -> Dict[str, Any]:
        """Execute the daily strategy pipeline."""
        as_of_date = self.get_latest_date()
        logger.info("Running %s strategy for %s", self.strategy.get_name(), as_of_date)

        result = {
            "date": as_of_date,
            "status": "running",
            "strategy": self.strategy.get_name(),
            "orders_placed": [],
            "positions_closed": [],
            "protection_attached": [],
            "errors": [],
            "crisis_mode": False,
        }

        # ── Step 0: Kill switch ──
        # Deliberately checked before anything else: no crisis liquidation, no
        # exits, no entries. The switch is file/env based so it works when the
        # database or the broker API is unhealthy.
        try:
            from app.services.live.kill_switch import status as kill_status

            halt_state = kill_status()
        except Exception:
            halt_state = {"halted": False, "reason": ""}
        if halt_state.get("halted"):
            logger.warning(
                "KILL SWITCH ACTIVE — no orders placed (%s)", halt_state.get("reason")
            )
            result["status"] = "halted"
            result["halt_reason"] = halt_state.get("reason", "")
            return result

        # ── Step 1: Crisis override ──
        if self.check_crisis_override(as_of_date):
            logger.warning("CRISIS OVERRIDE ACTIVE — going to cash")
            result["crisis_mode"] = True
            positions = self.alpaca.get_positions()
            for pos in positions:
                try:
                    self.alpaca.submit_market_order(pos["ticker"], pos["qty"], "sell")
                    result["positions_closed"].append({
                        "ticker": pos["ticker"], "qty": pos["qty"], "reason": "Crisis Override",
                    })
                except Exception as e:
                    result["errors"].append(f"Failed to close {pos['ticker']}: {e}")
            result["status"] = "completed_crisis"
            return result

        # ── Step 2: Get signals from strategy ──
        logger.info("Generating signals via %s...", self.strategy.get_name())
        signals = self.strategy.get_signals(as_of_date, self.engine)
        logger.info("Top %d signals: %s", len(signals), [s.ticker for s in signals])

        if not signals:
            result["status"] = "no_candidates"
            return result

        # ── Step 3: Get current positions ──
        current_positions = self.alpaca.get_positions()
        current_tickers = {p["ticker"] for p in current_positions}
        signal_tickers = {s.ticker for s in signals}

        # ── Step 4: Re-attach protection ──
        if current_positions:
            logger.info("Checking protection on %d existing positions...", len(current_positions))
            result["protection_attached"] = self.re_attach_protection(
                current_positions, as_of_date)

        # ── Step 5: Close positions that should exit ──
        for pos in current_positions:
            ticker = pos["ticker"]
            side = "long" if pos["qty"] > 0 else "short"

            # Ask the strategy if this position should exit
            exit_check = self.strategy.should_exit(ticker, as_of_date, self.engine, side)
            rotated_out = ticker not in signal_tickers

            if rotated_out and not exit_check.should_close:
                # Enforce minimum hold days before closing for rotation
                hold_days = self._get_hold_days(ticker, as_of_date)
                if hold_days < self.min_hold_days:
                    logger.info("HOLD %s: held %d/%d days, skipping rotation close",
                                ticker, hold_days, self.min_hold_days)
                    continue
                if self.protect_winners:
                    # Keep a holding that drops out of the top-N if it is still
                    # above its entry price (mirrors the backtest adapter's
                    # protect_winners behavior so winners can run).
                    cprice = pos.get("current_price")
                    eprice = pos.get("avg_entry_price")
                    if cprice and eprice and cprice > eprice:
                        logger.info("PROTECT %s: above entry ($%.2f > $%.2f), keeping despite rotation",
                                    ticker, cprice, eprice)
                        continue
                exit_check = ExitCheck(should_close=True, reason="Rotated Out")

            if exit_check.should_close:
                try:
                    close_side = "sell" if side == "long" else "buy"
                    self.alpaca.submit_market_order(ticker, abs(pos["qty"]), close_side)
                    result["positions_closed"].append({
                        "ticker": ticker, "qty": abs(pos["qty"]),
                        "reason": exit_check.reason,
                    })
                    logger.info("CLOSE %s: %d shares (%s)", ticker, abs(pos["qty"]), exit_check.reason)
                except Exception as e:
                    result["errors"].append(f"Failed to close {ticker}: {e}")

        # ── Step 6: Open new positions ──
        remaining_positions = self.alpaca.get_positions()
        remaining_tickers = {p["ticker"] for p in remaining_positions}
        # Account for pending (unfilled) buy orders so we don't duplicate
        # entries when the market is closed / orders are still open. A slot
        # with an open buy order is already "reserved".
        pending_buys = [o for o in self.alpaca.get_open_orders() if o.get("side") == "buy"]
        pending_tickers = {o.get("symbol") for o in pending_buys}
        remaining_tickers |= pending_tickers
        slots_available = self.strategy.max_holdings - len(remaining_positions) - len(pending_buys)

        if slots_available <= 0:
            logger.info("Portfolio full (%d positions), no new entries", len(remaining_positions))
        else:
            account = self.alpaca.get_account()
            portfolio_value = float(account["equity"])
            sizing = self.strategy.sizing_pcts

            opened = 0
            spent_today = 0.0
            for rank, signal in enumerate(signals):
                if opened >= slots_available:
                    break

                if signal.ticker in remaining_tickers:
                    continue

                target_pct = sizing[rank] if rank < len(sizing) else 0.10
                target_value = portfolio_value * target_pct
                qty = max(1, int(target_value / signal.price))

                try:
                    side = "buy" if signal.side == "long" else "sell"
                    if self.mandate is not None:
                        from app.services.live.mandate import OrderIntent, check_order

                        decision = check_order(
                            self.mandate,
                            OrderIntent(
                                ticker=signal.ticker,
                                side=side,
                                qty=qty,
                                price=float(signal.price),
                            ),
                            equity=portfolio_value,
                            spent_today=spent_today,
                        )
                        if not decision.approved:
                            result["errors"].append(
                                f"Mandate blocked {signal.ticker}: "
                                + ", ".join(decision.reasons)
                            )
                            logger.warning(
                                "Mandate blocked %s: %s", signal.ticker, decision.reasons
                            )
                            continue
                        spent_today += qty * float(signal.price)

                    # When the trail is postponed the entry bracket carries a
                    # FIXED hard stop instead; the runner attaches the trail
                    # once the position is old enough. Without a hard stop
                    # there is nothing to postpone into, so the bracket keeps
                    # the trailing stop rather than opening unprotected.
                    trailing_pct, hard_pct = self._entry_protection_args()
                    self.alpaca.submit_bracket_order(
                        symbol=signal.ticker,
                        qty=qty,
                        side=side,
                        take_profit_pct=self.take_profit,
                        trailing_stop_pct=trailing_pct,
                        hard_stop_pct=hard_pct,
                        entry_price=signal.price,
                    )
                    result["orders_placed"].append({
                        "ticker": signal.ticker, "qty": qty, "price": signal.price,
                        "score": signal.score, "angle": signal.angle,
                        "entry_type": signal.entry_type,
                    })
                    logger.info(
                        "BUY %s: %d shares @ ~$%.2f (score=%.2f, angle=%.4f) [slot %d/%d]",
                        signal.ticker, qty, signal.price, signal.score, signal.angle,
                        opened + 1, slots_available,
                    )
                    opened += 1
                except Exception as e:
                    result["errors"].append(f"Failed to buy {signal.ticker}: {e}")

        result["status"] = "completed"
        return result


def _load_active_strategy_class() -> Strategy:
    """Load the active strategy from the deployments registry.

    Falls back to the default Golden Cross strategy when the registry has no
    active deployment, so the production cron keeps working.
    """
    from importlib.util import spec_from_file_location, module_from_spec

    from app.services.deployments_registry import get_active_deployment
    from app.db.database import SessionLocal

    db = SessionLocal()
    try:
        d = get_active_deployment(db)
        if d is None:
            from app.services.strategies.golden_cross_rotation_original import GoldenCrossRotationOriginal
            return GoldenCrossRotationOriginal()

        path = d.strategy_path
        spec = spec_from_file_location("active_strategy", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not create import spec for {path}")
        mod = module_from_spec(spec)
        spec.loader.exec_module(mod)

        # Find the Strategy subclass exported by the file (only classes DEFINED
        # in this module, so v2/v3 variants that subclass another strategy load
        # the right class instead of the imported base).
        cls = None
        for name in dir(mod):
            obj = getattr(mod, name)
            if (
                isinstance(obj, type)
                and issubclass(obj, Strategy)
                and obj is not Strategy
                and getattr(obj, "__module__", "") == mod.__name__
            ):
                cls = obj
                break
        if cls is None:
            raise ImportError(f"No Strategy subclass found in {path}")
        return cls()
    finally:
        db.close()


def main():
    """Entry point — runs the active strategy (default Golden Cross if none deployed)."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    strategy = _load_active_strategy_class()
    runner = StrategyRunner(strategy)
    result = runner.run_daily()

    print(f"\n{'='*60}")
    print(f"  {strategy.get_name()} — DAILY RUN")
    print(f"  Date:   {result['date']}")
    print(f"  Status: {result['status']}")
    print("=" * 60)

    if result.get("crisis_mode"):
        print("  🛑 CRISIS OVERRIDE — All positions closed, staying in cash")
    else:
        print(f"  Orders placed: {len(result['orders_placed'])}")
        for o in result["orders_placed"]:
            print(f"    BUY  {o['ticker']:>6}  {o['qty']:>4} shares  "
                  f"score={o['score']:.2f}  angle={o['angle']:.4f}")

        print(f"  Positions closed: {len(result['positions_closed'])}")
        for c in result["positions_closed"]:
            print(f"    SELL {c['ticker']:>6}  {c['qty']:>4} shares  reason={c['reason']}")

    if result["errors"]:
        print(f"  Errors: {len(result['errors'])}")
        for e in result["errors"]:
            print(f"    ❌ {e}")

    print("=" * 60)
    return result


if __name__ == "__main__":
    main()
