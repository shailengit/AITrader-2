"""Golden Cross Concentrated — three-slot EMA20/EMA200 rotation.

An independent implementation of the DailyGoldenCrossRotation semantics with a
concentrated, equal-weight profile:

  - 3 holdings, equal weight (1/3 of the portfolio per slot)
  - max 2 per sector; 50% exposure when SPY < SMA(200)
  - 30% trailing stop, 30% take profit, 60-day time stop, 7-day min hold
  - no hard stop; death cross and death-cross warning exit first

The risk set (bear 0.50, sector cap 2, 30% trail, 60-day time stop) is the
measured configuration from the reference lineage. The original spec had these
off; a 3-start screen showed no single lever recovers the edge, and the
6-start confirmation of this profile gives median CAGR 20.20%, Sharpe 1.02,
max DD 27.79%, PF 1.70 — vs 18.88 / 0.88 / 36.30 / 1.48 for the 5-slot
score-squared reference. See docs/strategies/golden_cross_concentrated-spec.md.

This class shares no code with `daily_golden_cross.py` (a user decision), so the
logic is duplicated on purpose. `tests/strategies/
test_golden_cross_concentrated_parity.py` runs both over the same tickers and
dates and asserts identical signals and exit verdicts; if the copies drift, that
test fails.

Correctness rules inherited from the reference lineage:
  - The slow line is EMA, never SMA (validated 6/6 on this stack).
  - The crossover angle is CAUSAL: bars up to and including the cross only. A
    centred window peeked 3 days ahead and reordered candidates.
  - Indicators are only trusted with >= 830 bars behind them (EMA200 needs
    ~830 bars; ewm() yields a plausible-looking value from bar 1).
  - Every date reaches SQL as a bound parameter, never as interpolated text.
"""

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from app.services.strategy_backtest_adapter import read_date_range
from app.services.strategy_base import (
    ExitCheck,
    RotationConfig,
    Signal,
    Strategy,
    get_all_tickers,
)

logger = logging.getLogger(__name__)

# ── Pinned parameters ─────────────────────────────────────────────────
# Any key may be overridden by keyword; an unknown key raises rather than
# silently running the default, so a typo'd sweep key fails loudly.
DEFAULT_CONFIG: Dict[str, Any] = {
    # Signal
    "fast_span": 20,
    "slow_span": 200,
    "slow_ma_type": "ema",          # "ema" | "sma"
    "volume_ma_span": 50,
    "use_volume_filter": False,     # cross-day volume > 50d average
    "angle_lookback": 3,            # bars in the CAUSAL angle window
    "angle_weight": 0.60,
    "cap_weight": 0.40,
    # Universe / risk
    "max_holdings": 3,
    "max_volatility": 0.05,         # 14d daily-return std ceiling
    "max_sector_count": 2,          # measured: caps sector drawdowns
    "bear_exposure": 0.50,          # SPY < SMA200 -> half exposure (measured)
    # Exits
    "take_profit": 0.30,
    "trailing_stop": 0.30,          # measured with protect_winners
    "time_stop_days": 60,           # measured
    "min_hold_days": 7,
    "hard_stop_loss": 0.0,          # disabled
    "dc_warning_spread": 0.005,
    "protect_winners": True,
    "re_score_holdings": True,
    # Sizing
    "sizing_method": "equal",
    "sizing_pcts": [1 / 3, 1 / 3, 1 / 3],
    # Execution
    "cost_bps": 5.0,
}
_PROPERTY_KEYS = {"max_holdings", "sizing_pcts"}

# ── Indicator warmup (non-negotiable) ─────────────────────────────────
# Mirrors daily_golden_cross.py; the parity test catches behavioural drift.
WARMUP_BARS_REQUIRED = 830
WARMUP_CALENDAR_DAYS = 1300
WARMUP_FLOOR = "2008-01-01"
WARMUP_MAX_ROWS = 8000
MAX_WARMUP_WARNINGS = 5


def required_load_start(first_date: str) -> str:
    """Earliest date to load so the slow MA is warm by `first_date`.

    The earlier of the fixed floor and (first_date - warmup buffer): the floor
    alone over-loads late starts, and the buffer alone truncates warmup for
    early starts.
    """
    try:
        cutoff = (
            pd.Timestamp(first_date) - pd.Timedelta(days=WARMUP_CALENDAR_DAYS)
        ).strftime("%Y-%m-%d")
    except Exception:
        return WARMUP_FLOOR
    return min(WARMUP_FLOOR, cutoff)


class GoldenCrossConcentrated(Strategy):
    """Three-slot EMA20/EMA200 golden cross, equal weight.

    Entries fire only on the exact cross bar. Ranking is 60% causal crossover
    angle + 40% market cap, normalized against the whole universe.
    """

    def __init__(self, **overrides):
        super().__init__()
        unknown = set(overrides) - set(DEFAULT_CONFIG)
        if unknown:
            raise ValueError(
                f"Unknown config key(s): {sorted(unknown)}. "
                f"Valid keys: {sorted(DEFAULT_CONFIG)}"
            )
        cfg = dict(DEFAULT_CONFIG)
        cfg.update(overrides)
        if cfg["slow_ma_type"] not in ("ema", "sma"):
            raise ValueError(
                f"slow_ma_type must be 'ema' or 'sma', got {cfg['slow_ma_type']!r}")
        if cfg["fast_span"] < 2 or cfg["slow_span"] < 2:
            raise ValueError("fast_span and slow_span must both be >= 2")
        if cfg["sizing_method"] not in ("equal", "linear", "score_squared"):
            raise ValueError(
                f"Unknown sizing_method {cfg['sizing_method']!r}; "
                "expected 'equal', 'linear' or 'score_squared'")
        self.config = cfg
        for key, value in cfg.items():
            if key not in _PROPERTY_KEYS:
                setattr(self, key, value)

        self._price_cache: Optional[Dict[str, Dict[str, float]]] = None
        self._close_cache: Dict[str, pd.Series] = {}
        self._cap_min: float = 0.0
        self._cap_range: float = 1.0
        self.warmup_warnings: List[str] = []

    # ── Indicator helpers ─────────────────────────────────────────────

    def _fast_line(self, close: pd.Series) -> pd.Series:
        return close.ewm(span=self.fast_span, adjust=False).mean()

    def _slow_line(self, close: pd.Series) -> pd.Series:
        if self.slow_ma_type == "sma":
            return close.rolling(window=self.slow_span).mean()
        return close.ewm(span=self.slow_span, adjust=False).mean()

    @staticmethod
    def _score_for(angle: float, market_cap: float,
                   cap_min: float, cap_range: float,
                   angle_weight: float, cap_weight: float) -> float:
        angle_norm = 1 / (1 + np.exp(-angle * 100))
        cap_norm = (market_cap - cap_min) / cap_range if cap_range > 0 else 0.5
        return angle_weight * angle_norm + cap_weight * cap_norm

    def _crossover_angle(self, fast_ma, slow_ma, cross_idx) -> float:
        """Slope of the (fast - slow) spread over the bars ENDING at the cross.

        Causal by construction: only bars up to and including `cross_idx`.
        """
        lookback = int(self.angle_lookback)
        if cross_idx < lookback:
            return 0.0
        start = cross_idx - lookback
        spread_before = fast_ma.iloc[start] - slow_ma.iloc[start]
        spread_after = fast_ma.iloc[cross_idx] - slow_ma.iloc[cross_idx]
        angle = (spread_after - spread_before) / (cross_idx - start)
        return float(angle) if pd.notna(angle) else 0.0

    def _universe_cap_bounds(self, engine: Engine) -> tuple:
        """Market-cap min and range across the WHOLE universe.

        Both signal paths normalize against the same population, or live
        ranking drifts from the backtest that validated it.
        """
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT market_cap FROM stock_metadata")).fetchall()
            caps = [float(r[0]) for r in rows
                    if r[0] is not None and float(r[0]) > 0]
        except Exception:
            caps = []
        if not caps:
            return 0.0, 1.0
        lo, hi = min(caps), max(caps)
        return lo, (hi - lo) if hi > lo else 1.0

    # ── Identity / config ─────────────────────────────────────────────

    def get_name(self) -> str:
        return "Golden Cross Concentrated"

    @property
    def max_holdings(self) -> int:
        return int(self.config["max_holdings"])

    @property
    def sizing_pcts(self) -> List[float]:
        return list(self.config["sizing_pcts"])

    def get_rotation_config(self) -> RotationConfig:
        return RotationConfig(
            sizing_method=self.sizing_method,
            hard_stop_loss=self.hard_stop_loss,
            trailing_stop=self.trailing_stop,
            take_profit=self.take_profit,
            time_stop_days=self.time_stop_days,
            min_hold_days=self.min_hold_days,
            max_sector_count=self.max_sector_count,
            re_score_holdings=self.re_score_holdings,
            protect_winners=self.protect_winners,
            bear_exposure=self.bear_exposure,
            cost_bps=self.cost_bps,
            exit_priority=[
                "strategy_exit",
                "take_profit",
                "trailing_stop",
                "time_stop",
            ],
        )

    def get_precomputed_price_cache(self) -> Optional[Dict[str, Dict[str, float]]]:
        return self._price_cache

    # ── Warmup reporting ──────────────────────────────────────────────

    def get_warmup_warnings(self) -> List[str]:
        return list(self.warmup_warnings)

    def _record_warmup_warning(self, msg: str) -> None:
        if msg in self.warmup_warnings:
            return
        if len(self.warmup_warnings) >= MAX_WARMUP_WARNINGS:
            return
        self.warmup_warnings.append(msg)
        logger.warning(msg)

    def _warn_on_warmup(self, warm_ok: int, warm_short: int,
                        warm_min: Optional[int], first_date: str) -> None:
        total = warm_ok + warm_short
        if not total or warm_short == 0:
            return
        min_txt = f", shortest {warm_min} bars" if warm_min is not None else ""
        pct = 100.0 * warm_ok / total
        self._record_warmup_warning(
            f"EMA{self.slow_span} warmup shortfall at {first_date}: "
            f"{warm_short} of {total} tickers ({100 - pct:.1f}%) have fewer "
            f"than {WARMUP_BARS_REQUIRED} bars{min_txt} and are skipped — their "
            f"EMA{self.slow_span} is not converged. Move the start date later, "
            f"or extend the database history, to trade them."
        )
        if warm_ok == 0:
            self._record_warmup_warning(
                f"EMA{self.slow_span} warmup FAILED at {first_date}: no ticker "
                f"in the universe has {WARMUP_BARS_REQUIRED} bars of history. "
                f"The start date is earlier than the data supports, so all "
                f"signals are unreliable."
            )

    # ── Signal generation (per-day path) ──────────────────────────────

    def get_signals(self, as_of_date: str, engine: Engine) -> List[Signal]:
        """Scan all stocks for a golden cross on `as_of_date`, ranked by score."""
        from app.utils.security import get_safe_table_name

        tickers = get_all_tickers(engine)
        candidates: List[Dict[str, Any]] = []
        warm_ok = 0
        warm_short = 0
        warm_min = None
        load_start = required_load_start(as_of_date)

        for ticker in tickers:
            try:
                safe = get_safe_table_name(ticker)
            except ValueError:
                continue

            # Same load floor as precompute_signals. An EMA is causal, so an
            # identical start date yields an identical EMA at as_of_date.
            try:
                with engine.connect() as conn:
                    df = read_date_range(
                        conn, safe, ("Date", "Close", "Volume"),
                        load_start, as_of_date,
                        descending=True, limit=WARMUP_MAX_ROWS)
            except Exception:
                continue
            if df.empty:
                continue

            if len(df) < WARMUP_BARS_REQUIRED:
                warm_short += 1
                warm_min = len(df) if warm_min is None else min(warm_min, len(df))
                continue
            warm_ok += 1

            df = df.sort_values("Date").reset_index(drop=True)
            close = df["Close"].astype(float)
            volume = df["Volume"].astype(float)
            fast_ma = self._fast_line(close)
            slow_ma = self._slow_line(close)
            vol_ma50 = volume.rolling(self.volume_ma_span).mean()
            vol_14 = close.pct_change().rolling(14).std()

            i = len(df) - 1
            if not (pd.notna(fast_ma.iloc[i]) and pd.notna(slow_ma.iloc[i]) and
                    pd.notna(fast_ma.iloc[i - 1]) and pd.notna(slow_ma.iloc[i - 1])):
                continue
            if not (fast_ma.iloc[i - 1] <= slow_ma.iloc[i - 1]
                    and fast_ma.iloc[i] > slow_ma.iloc[i]):
                continue

            current_vol = float(vol_14.iloc[i]) if pd.notna(vol_14.iloc[i]) else 0.0
            if current_vol > self.max_volatility:
                continue

            if self.use_volume_filter:
                current_ma50 = vol_ma50.iloc[i]
                if not (pd.notna(current_ma50) and volume.iloc[i] > current_ma50):
                    continue

            angle = self._crossover_angle(fast_ma, slow_ma, i)

            mc = 0.0
            sector = "Unknown"
            try:
                with engine.connect() as conn:
                    row = conn.execute(
                        text("SELECT market_cap, sector FROM stock_metadata "
                             "WHERE ticker = :t"),
                        {"t": ticker.upper()},
                    ).fetchone()
                if row:
                    if row[0] is not None:
                        mc = float(row[0])
                    if row[1] is not None:
                        sector = row[1]
            except Exception:
                pass

            candidates.append({
                "ticker": ticker.upper(),
                "angle": angle,
                "market_cap": mc,
                "sector": sector,
                "price": float(close.iloc[i]),
                "date": str(df["Date"].iloc[i])[:10],
            })

        self._warn_on_warmup(warm_ok, warm_short, warm_min, as_of_date)
        if not candidates:
            return []

        cap_min, cap_range = self._universe_cap_bounds(engine)
        self._cap_min, self._cap_range = cap_min, cap_range

        for c in candidates:
            c["score"] = self._score_for(
                c["angle"], c["market_cap"], cap_min, cap_range,
                self.angle_weight, self.cap_weight)

        candidates.sort(key=lambda x: x["score"], reverse=True)

        selected = []
        sector_counts: Dict[str, int] = {}
        for c in candidates:
            if len(selected) >= self.max_holdings:
                break
            sec = c.get("sector", "Unknown")
            if sector_counts.get(sec, 0) >= self.max_sector_count:
                continue
            selected.append(c)
            sector_counts[sec] = sector_counts.get(sec, 0) + 1

        return [
            Signal(
                ticker=c["ticker"],
                side="long",
                score=round(c["score"], 4),
                angle=round(c["angle"], 4),
                price=c["price"],
                entry_date=c["date"],
                entry_type="golden_cross",
            )
            for c in selected
        ]

    # ── Exit logic ────────────────────────────────────────────────────

    def should_exit(self, ticker: str, as_of_date: str,
                    engine: Engine, side: str = "long") -> ExitCheck:
        """Death cross, death-cross warning, or nothing (time stop is the adapter's)."""
        if side != "long":
            return ExitCheck()

        try:
            close = self._close_cache.get(ticker.lower())
            if close is not None:
                close_up_to = close[close.index <= as_of_date]
                if len(close_up_to) < WARMUP_BARS_REQUIRED:
                    return ExitCheck()
                fast_ma = self._fast_line(close_up_to)
                slow_ma = self._slow_line(close_up_to)
                last_fast = fast_ma.iloc[-1]
                last_slow = slow_ma.iloc[-1]
                if pd.isna(last_fast) or pd.isna(last_slow):
                    return ExitCheck()
                if last_fast < last_slow:
                    return ExitCheck(should_close=True, reason="Death Cross")
                spread_pct = (last_fast - last_slow) / last_slow
                if (spread_pct < self.dc_warning_spread
                        and close_up_to.iloc[-1] < last_fast):
                    return ExitCheck(
                        should_close=True, reason="Death Cross Warning")
                return ExitCheck()

            # Fallback: load from the DB when no precompute cache exists.
            from app.utils.security import get_safe_table_name
            safe = get_safe_table_name(ticker)
            with engine.connect() as conn:
                df = read_date_range(
                    conn, safe, ("Date", "Close"),
                    required_load_start(as_of_date), as_of_date,
                    descending=True, limit=WARMUP_MAX_ROWS)
            if df.empty or len(df) < WARMUP_BARS_REQUIRED:
                return ExitCheck()
            df = df.sort_values("Date").reset_index(drop=True)
            fast_ma = self._fast_line(df["Close"].astype(float))
            slow_ma = self._slow_line(df["Close"].astype(float))
            last_fast = fast_ma.iloc[-1]
            last_slow = slow_ma.iloc[-1]
            if pd.isna(last_fast) or pd.isna(last_slow):
                return ExitCheck()
            if last_fast < last_slow:
                return ExitCheck(should_close=True, reason="Death Cross")
            spread_pct = (last_fast - last_slow) / last_slow
            if (spread_pct < self.dc_warning_spread
                    and df["Close"].iloc[-1] < last_fast):
                return ExitCheck(should_close=True, reason="Death Cross Warning")
        except Exception:
            pass

        return ExitCheck()

    # ── Holding re-scoring (rotation) ─────────────────────────────────

    def score_holding(self, ticker: str, as_of_date: str, engine: Engine,
                      entry_price: float, market_cap: float, sector: str,
                      side: str = "long") -> float:
        """Re-score a holding from its current spread and entry market cap."""
        from app.utils.security import get_safe_table_name
        try:
            cached = self._close_cache.get(ticker.lower())
            if cached is not None:
                close = cached[cached.index <= as_of_date].astype(float)
                if len(close) < WARMUP_BARS_REQUIRED:
                    return 0.0
            else:
                safe = get_safe_table_name(ticker)
                with engine.connect() as conn:
                    df = read_date_range(
                        conn, safe, ("Date", "Close"),
                        required_load_start(as_of_date), as_of_date,
                        descending=True, limit=WARMUP_MAX_ROWS)
                if df.empty or len(df) < WARMUP_BARS_REQUIRED:
                    return 0.0
                close = df.sort_values("Date")["Close"].astype(float)

            fast_ma = self._fast_line(close)
            slow_ma = self._slow_line(close)
            last_fast = float(fast_ma.iloc[-1])
            last_slow = float(slow_ma.iloc[-1])
            if pd.isna(last_fast) or pd.isna(last_slow) or last_slow <= 0:
                return 0.0
            spread_pct = (last_fast - last_slow) / last_slow
            angle_norm = 1 / (1 + np.exp(-spread_pct * 100))
            cap_norm = (
                (market_cap - self._cap_min) / self._cap_range
                if self._cap_range > 0 else 0.5)
            return self.angle_weight * angle_norm + self.cap_weight * cap_norm
        except Exception:
            return 0.0

    # ── Precomputed signals (vectorized backtest path) ────────────────

    def precompute_signals(self, all_dates: List[str],
                           engine: Engine) -> Optional[Dict[str, List[Signal]]]:
        """Detect every golden cross once, vectorized, and score it."""
        from app.utils.security import get_safe_table_name

        tickers = get_all_tickers(engine)
        logger.info(
            "Precomputing signals for %d tickers across %d dates...",
            len(tickers), len(all_dates))

        first_date = all_dates[0]
        last_date = all_dates[-1]
        load_start = required_load_start(first_date)

        meta_cache: Dict[str, tuple] = {}
        try:
            with engine.connect() as conn:
                rows = conn.execute(text(
                    "SELECT ticker, market_cap, sector FROM stock_metadata"
                )).fetchall()
            for row in rows:
                mc = float(row[1]) if row[1] is not None else 0.0
                sec = str(row[2]) if row[2] is not None else "Unknown"
                meta_cache[str(row[0]).lower()] = (mc, sec)
        except Exception:
            pass

        all_candidates: Dict[str, List[Dict[str, Any]]] = {}
        warm_ok = 0
        warm_short = 0
        warm_min: Optional[int] = None

        for ticker in tickers:
            try:
                safe = get_safe_table_name(ticker)
            except ValueError:
                continue

            # Always load from an early floor: starting at the simulation date
            # leaves early dates with an unconverged EMA200.
            try:
                with engine.connect() as conn:
                    df = read_date_range(
                        conn, safe, ("Date", "Close", "Volume"),
                        load_start, last_date,
                        descending=True, limit=WARMUP_MAX_ROWS)
            except Exception:
                continue
            if df.empty or len(df) < self.slow_span + 2:
                continue

            df = df.sort_values("Date").reset_index(drop=True)
            close = df["Close"].astype(float)
            volume = df["Volume"].astype(float)
            fast_ma = self._fast_line(close)
            slow_ma = self._slow_line(close)
            vol_ma50 = volume.rolling(self.volume_ma_span).mean()
            vol_14 = close.pct_change().rolling(14).std()
            dates = df["Date"].astype(str).str[:10].to_numpy()

            n_before_first = int((dates < first_date).sum())
            if n_before_first >= WARMUP_BARS_REQUIRED:
                warm_ok += 1
            else:
                warm_short += 1
                warm_min = (n_before_first if warm_min is None
                            else min(warm_min, n_before_first))

            ticker_lower = ticker.lower()
            if self._price_cache is None:
                self._price_cache = {}
            if ticker_lower not in self._price_cache:
                _c = close.to_numpy()
                _fin = np.isfinite(_c)
                self._price_cache[ticker_lower] = dict(zip(dates[_fin], _c[_fin]))
            self._close_cache[ticker_lower] = pd.Series(
                close.to_numpy(), index=dates)

            mc, sector = meta_cache.get(ticker_lower, (0.0, "Unknown"))

            fast_mav = fast_ma.to_numpy()
            slow_mav = slow_ma.to_numpy()
            vol14v = vol_14.to_numpy()
            vol50v = vol_ma50.to_numpy()
            volumev = volume.to_numpy()
            closev = close.to_numpy()
            prev_ok = ~np.isnan(fast_mav[:-1]) & ~np.isnan(slow_mav[:-1])
            cur_ok = ~np.isnan(fast_mav[1:]) & ~np.isnan(slow_mav[1:])
            cross = (prev_ok & cur_ok
                     & (fast_mav[:-1] <= slow_mav[:-1])
                     & (fast_mav[1:] > slow_mav[1:]))
            in_dates = np.isin(dates[1:], all_dates)
            vol_ok = np.isnan(vol14v[1:]) | (vol14v[1:] <= self.max_volatility)
            if self.use_volume_filter:
                vol_confirm = ~np.isnan(vol50v[1:]) & (volumev[1:] > vol50v[1:])
            else:
                vol_confirm = np.ones(len(cross), dtype=bool)
            idx_cur = np.arange(1, len(dates))
            warm_ok_mask = (idx_cur + 1) >= WARMUP_BARS_REQUIRED
            mask = cross & in_dates & vol_ok & vol_confirm & warm_ok_mask
            hit_idx = np.where(mask)[0] + 1

            for i in hit_idx:
                ds = dates[i]
                angle = self._crossover_angle(fast_ma, slow_ma, int(i))
                all_candidates.setdefault(ds, []).append({
                    "ticker": ticker.upper(),
                    "angle": angle,
                    "market_cap": mc,
                    "sector": sector,
                    "price": float(closev[i]),
                    "date": ds,
                })

        self._warn_on_warmup(warm_ok, warm_short, warm_min, first_date)

        if not all_candidates:
            logger.info("No golden crosses found in date range")
            return {d: [] for d in all_dates}

        cap_min, cap_range = self._universe_cap_bounds(engine)
        self._cap_min = cap_min
        self._cap_range = cap_range

        result: Dict[str, List[Signal]] = {}
        for date_str in all_dates:
            candidates = all_candidates.get(date_str, [])
            if not candidates:
                result[date_str] = []
                continue
            for c in candidates:
                c["score"] = self._score_for(
                    c["angle"], c["market_cap"], cap_min, cap_range,
                    self.angle_weight, self.cap_weight)
            candidates.sort(key=lambda x: x["score"], reverse=True)
            result[date_str] = [
                Signal(
                    ticker=c["ticker"],
                    side="long",
                    score=round(c["score"], 4),
                    angle=round(c["angle"], 4),
                    price=c["price"],
                    entry_date=c["date"],
                    entry_type="golden_cross",
                    market_cap=c.get("market_cap", 0),
                    sector=c.get("sector", "Unknown"),
                )
                for c in candidates
            ]

        logger.info(
            "Precomputed signals: %d dates with signals out of %d total dates",
            sum(1 for v in result.values() if v), len(all_dates))
        return result
