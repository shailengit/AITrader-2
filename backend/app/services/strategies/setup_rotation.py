"""Setup Rotation — the intraday desk's daily setups as a Strategy Lab strategy.

The four detectors in :mod:`app.services.intraday.setups` answer "does this fire
today?" one row at a time. A backtest needs the same rules across ~400 names and
thousands of days, so this module re-expresses them as vectorized boolean masks
and hands the result to ``StrategyBacktestAdapter``, which already fills at the
NEXT open and charges ``RotationConfig.cost_bps``.

Setups (weight = contribution to the ranking score):

    breakout_20d   1.0   close clears the prior 20-bar closing high
    bull_flag      0.8   >=10% run over 10 bars, then a 5-bar range under 5%
    reclaim_ma20   0.6   close crosses back above its 20-day SMA
    oversold_rsi   0.4   Wilder RSI(14) below 30

A stock's score is the weighted sum of the setups firing on that date, so it is
also the natural re-score for an existing holding: a name whose setup has decayed
falls down the rotation ranking.

The masks are deliberately written against CLOSE only: a wick through a level is
not a signal in the row-level detectors, and it is not one here either.

Universe: the top ``universe_size`` names by market cap from ``stock_metadata``.
That table is a PRESENT-DAY snapshot, so historical runs are survivorship-biased
— a run's universe is "today's liquid names", not the universe as of the run
date. Label results accordingly; do not read the edge of a 2015 run as a 2015
universe result.

Indicator warmup comes from loading ~90 calendar days before the simulation
start (see ``_load_bars``), plus a per-ticker minimum-bars check, so the first
simulated day already has a full 20-bar lookback.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from app.services.strategy_base import (
    ExitCheck,
    RotationConfig,
    Signal,
    Strategy,
    get_all_tickers,
)

logger = logging.getLogger(__name__)

SETUP_WEIGHTS: Dict[str, float] = {
    "breakout_20d": 1.0,
    "bull_flag": 0.8,
    "reclaim_ma20": 0.6,
    "oversold_rsi": 0.4,
}

DEFAULT_CONFIG: Dict[str, Any] = {
    # Universe
    "universe_size": 400,
    # Setup parameters — mirror app/services/intraday/setups.py
    "breakout_lookback": 20,
    "ma_period": 20,
    "rsi_period": 14,
    "rsi_threshold": 30.0,
    "bull_run_window": 10,
    "bull_flag_window": 5,
    "bull_min_run": 0.10,
    "bull_max_range": 0.05,
    # Rotation / risk
    "max_holdings": 8,
    "sizing_pcts": [0.20, 0.16, 0.14, 0.13, 0.12, 0.10, 0.08, 0.07],
    "max_sector_count": 2,
    "min_hold_days": 3,
    "take_profit": 0.25,
    "trailing_stop": 0.15,
    "time_stop_days": 30,
    "bear_exposure": 1.0,
    "cost_bps": 5.0,
    # No simulation-start block: pre-history loaded by _load_bars warms every
    # indicator, and _min_bars skips names without enough bars.
    "warmup_bars": 0,
}

_PROPERTY_KEYS = {"max_holdings", "sizing_pcts"}

# Calendar days loaded before the first simulated date. 90 days ~ 63 trading
# bars, comfortably beyond the longest lookback (20 bars).
WARMUP_CALENDAR_DAYS = 90
MAX_WARMUP_WARNINGS = 5


# ── Vectorized setup masks ────────────────────────────────────────────
# Each takes an ascending Close Series and returns a boolean Series aligned to
# its index. NaN comparisons are False, so insufficient history never fires.

def breakout_20d_mask(close: pd.Series, lookback: int = 20) -> pd.Series:
    """Close above the highest close of the PREVIOUS ``lookback`` bars."""
    prior_high = close.rolling(lookback, min_periods=lookback).max().shift(1)
    return (close > prior_high).fillna(False).astype(bool)


def bull_flag_mask(
    close: pd.Series,
    run_window: int = 10,
    flag_window: int = 5,
    min_run: float = 0.10,
    max_range: float = 0.05,
) -> pd.Series:
    """A >= ``min_run`` advance, then a tight ``flag_window``-bar consolidation.

    Mirrors ``intraday.setups.bull_flag``: the run is measured from the close
    ``run_window + flag_window - 1`` bars back to the close ``flag_window`` bars
    back, and the flag is the last ``flag_window`` closes (inclusive).
    """
    run_end = close.shift(flag_window)
    run_start = close.shift(run_window + flag_window - 1)
    gain = run_end / run_start - 1.0

    flag_mean = close.rolling(flag_window, min_periods=flag_window).mean()
    flag_max = close.rolling(flag_window, min_periods=flag_window).max()
    flag_min = close.rolling(flag_window, min_periods=flag_window).min()
    spread = (flag_max - flag_min) / flag_mean

    ok = (
        (run_start > 0)
        & (gain >= min_run)
        & (spread <= max_range)
    )
    return ok.fillna(False).astype(bool)


def reclaim_ma20_mask(close: pd.Series, period: int = 20) -> pd.Series:
    """Close crossed from below its ``period``-day SMA to above it."""
    sma = close.rolling(period, min_periods=period).mean()
    below_yesterday = close.shift(1) < sma.shift(1)
    above_today = close > sma
    return (below_yesterday & above_today).fillna(False).astype(bool)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder RSI. 50 when price is flat, 100 when it only rises.

    NaN until ``period`` deltas exist — an under-warmed RSI is not a number.
    """
    delta = close.diff()
    gains = delta.clip(lower=0.0)
    losses = (-delta).clip(lower=0.0)
    avg_gain = gains.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss
    out = 100.0 - 100.0 / (1.0 + rs)
    # avg_loss == 0: all up -> 100; no movement at all -> 50.
    out = out.where(avg_loss != 0, np.where(avg_gain > 0, 100.0, 50.0))
    return out.where(avg_gain.notna())


def oversold_rsi_mask(close: pd.Series, period: int = 14,
                      threshold: float = 30.0) -> pd.Series:
    return (rsi(close, period) < threshold).fillna(False).astype(bool)


def setup_score(masks: Dict[str, pd.Series]) -> pd.Series:
    """Weighted sum of the fired setup masks; 0.0 where nothing fires."""
    score: Optional[pd.Series] = None
    for name, weight in SETUP_WEIGHTS.items():
        mask = masks.get(name)
        if mask is None:
            continue
        term = mask.astype(float) * float(weight)
        score = term if score is None else score + term
    if score is None:
        return pd.Series(dtype=float)
    return score


class SetupRotationStrategy(Strategy):
    """Rotate into the strongest daily setups; re-score holdings every day."""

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
        self._validate(cfg)
        self.config = cfg
        for key, value in cfg.items():
            if key not in _PROPERTY_KEYS:
                setattr(self, key, value)

        # Longest lookback any mask needs before it can produce a signal.
        self._min_bars = max(
            int(cfg["breakout_lookback"]) + 1,
            int(cfg["ma_period"]) + 1,
            int(cfg["bull_run_window"]) + int(cfg["bull_flag_window"]),
            int(cfg["rsi_period"]) + 1,
        )
        self._price_cache: Optional[Dict[str, Dict[str, float]]] = None
        # Date-indexed score series per ticker, populated by precompute_signals
        # and get_signals, so score_holding() needs no DB round trip.
        self._score_cache: Dict[str, pd.Series] = {}
        self._warmup_warnings: List[str] = []

    # ── Validation / properties ────────────────────────────────────────

    @staticmethod
    def _validate(cfg: Dict[str, Any]) -> None:
        for key in ("breakout_lookback", "ma_period", "rsi_period",
                    "bull_run_window", "bull_flag_window"):
            if int(cfg[key]) < 1:
                raise ValueError(f"{key} must be >= 1")
        if len(cfg["sizing_pcts"]) != int(cfg["max_holdings"]):
            raise ValueError("sizing_pcts must have one entry per max_holdings slot")

    @property
    def max_holdings(self) -> int:
        return int(self.config["max_holdings"])

    @property
    def sizing_pcts(self) -> List[float]:
        return list(self.config["sizing_pcts"])

    def get_name(self) -> str:
        return "Setup Rotation (Breakout / Bull Flag / MA20 Reclaim / Oversold)"

    def get_rotation_config(self) -> RotationConfig:
        return RotationConfig(
            sizing_method="linear",
            hard_stop_loss=0.0,
            trailing_stop=self.trailing_stop,
            take_profit=self.take_profit,
            time_stop_days=self.time_stop_days,
            min_hold_days=self.min_hold_days,
            max_sector_count=self.max_sector_count,
            re_score_holdings=True,
            protect_winners=False,
            bear_exposure=self.bear_exposure,
            cost_bps=self.cost_bps,
            warmup_bars=self.warmup_bars,
            exit_priority=[
                "strategy_exit",
                "take_profit",
                "trailing_stop",
                "time_stop",
            ],
        )

    def get_precomputed_price_cache(self) -> Optional[Dict[str, Dict[str, float]]]:
        return self._price_cache

    def get_warmup_warnings(self) -> List[str]:
        return list(self._warmup_warnings)

    def _record_warmup_warning(self, msg: str) -> None:
        if msg in self._warmup_warnings or len(self._warmup_warnings) >= MAX_WARMUP_WARNINGS:
            return
        self._warmup_warnings.append(msg)
        logger.warning(msg)

    # ── Indicator helpers ──────────────────────────────────────────────

    def _masks(self, close: pd.Series) -> Dict[str, pd.Series]:
        return {
            "breakout_20d": breakout_20d_mask(close, int(self.breakout_lookback)),
            "bull_flag": bull_flag_mask(
                close,
                run_window=int(self.bull_run_window),
                flag_window=int(self.bull_flag_window),
                min_run=float(self.bull_min_run),
                max_range=float(self.bull_max_range),
            ),
            "reclaim_ma20": reclaim_ma20_mask(close, int(self.ma_period)),
            "oversold_rsi": oversold_rsi_mask(
                close, int(self.rsi_period), float(self.rsi_threshold)
            ),
        }

    def _scores(self, close: pd.Series) -> pd.Series:
        return setup_score(self._masks(close))

    def _dominant_setup(self, masks: Dict[str, pd.Series], idx: int) -> str:
        fired = [name for name in SETUP_WEIGHTS if bool(masks[name].iloc[idx])]
        if not fired:
            return "setup"
        return max(fired, key=lambda name: SETUP_WEIGHTS[name])

    # ── Data access ────────────────────────────────────────────────────

    @staticmethod
    def _load_bars(engine: Engine, ticker: str, start: str, end: str) -> pd.DataFrame:
        from app.utils.security import get_safe_table_name

        try:
            safe = get_safe_table_name(ticker)
        except ValueError:
            return pd.DataFrame()

        query = text(
            f'SELECT "Date", "Open", "High", "Low", "Close", "Volume" '
            f'FROM "{safe}" WHERE "Date" >= :start AND "Date" <= :end '
            f'ORDER BY "Date"'
        )
        try:
            with engine.connect() as conn:
                df = pd.read_sql(query, conn, params={"start": start, "end": end})
        except Exception as exc:
            logger.debug("bars load failed for %s: %s", ticker, exc)
            return pd.DataFrame()
        if df.empty:
            return df
        df = df[df["Close"].notna()].copy()
        if df.empty:
            return df
        df["Close"] = df["Close"].astype(float)
        return df[df["Close"].apply(np.isfinite)].reset_index(drop=True)

    def _metadata(self, engine: Engine) -> Dict[str, tuple]:
        meta: Dict[str, tuple] = {}
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT ticker, market_cap, sector FROM stock_metadata")
                ).fetchall()
            for row in rows:
                cap = float(row[1]) if row[1] is not None else 0.0
                sector = str(row[2]) if row[2] is not None else "Unknown"
                meta[str(row[0]).lower()] = (cap, sector)
        except Exception:
            pass
        return meta

    @staticmethod
    def _universe(size: int) -> List[str]:
        try:
            from app.services.markov.posture_service import universe

            tickers = universe(int(size))
            if tickers:
                return tickers
        except Exception as exc:
            logger.warning("posture universe unavailable: %s", exc)
        return []

    @staticmethod
    def _load_start(first_date: str) -> str:
        try:
            return (
                pd.Timestamp(first_date) - pd.Timedelta(days=WARMUP_CALENDAR_DAYS)
            ).strftime("%Y-%m-%d")
        except Exception:
            return first_date

    # ── Live (per-day) signal path ─────────────────────────────────────

    def get_signals(self, as_of_date: str, engine: Engine) -> List[Signal]:
        tickers = self._universe(self.universe_size)
        if not tickers:
            self._record_warmup_warning(
                f"No universe available at {as_of_date}; nothing to scan."
            )
            return []
        meta = self._metadata(engine)
        load_start = self._load_start(as_of_date)
        signals: List[Signal] = []
        short = 0

        for ticker in tickers:
            df = self._load_bars(engine, ticker, load_start, as_of_date)
            if len(df) < self._min_bars:
                short += 1
                continue
            close = df["Close"]
            score = self._scores(close)
            dates = df["Date"].astype(str).str[:10]
            # Keep a small history of scores for score_holding().
            self._score_cache[ticker.lower()] = pd.Series(
                score.to_numpy(), index=dates.to_numpy()
            )
            last_score = float(score.iloc[-1])
            if last_score <= 0:
                continue
            masks = self._masks(close)
            cap, sector = meta.get(ticker.lower(), (0.0, "Unknown"))
            signals.append(Signal(
                ticker=ticker.upper(),
                side="long",
                score=round(last_score, 4),
                angle=round(last_score, 4),
                price=float(close.iloc[-1]),
                entry_date=str(dates.iloc[-1]),
                entry_type=self._dominant_setup(masks, len(close) - 1),
                market_cap=cap,
                sector=sector,
            ))

        if short:
            self._record_warmup_warning(
                f"{short} of {len(tickers)} names had fewer than {self._min_bars} "
                f"bars at {as_of_date} and were skipped."
            )
        signals.sort(key=lambda s: s.score, reverse=True)
        return signals

    # ── Exit / re-score ────────────────────────────────────────────────

    def should_exit(self, ticker: str, as_of_date: str,
                    engine: Engine, side: str = "long") -> ExitCheck:
        """No setup-specific exit; stops and time stops come from RotationConfig."""
        return ExitCheck()

    def score_holding(self, ticker: str, as_of_date: str, engine: Engine,
                      entry_price: float, market_cap: float, sector: str,
                      side: str = "long") -> float:
        """Current setup score. A decayed setup (no hits today) scores ~0, so the
        holding rotates out rather than keeping its entry score forever.

        ``0.0`` is reserved by the contract for "no re-score available", hence
        the tiny floor for a known ticker.
        """
        key = ticker.lower()
        series = self._score_cache.get(key)
        if series is not None:
            try:
                value = float(series.loc[as_of_date])
            except (KeyError, TypeError):
                value = float(series.iloc[-1]) if len(series) else 0.0
            return max(value, 1e-6)

        df = self._load_bars(
            engine, ticker, self._load_start(as_of_date), as_of_date
        )
        if len(df) < self._min_bars:
            return 0.0
        score = self._scores(df["Close"])
        values = pd.Series(
            score.to_numpy(), index=df["Date"].astype(str).str[:10].to_numpy()
        )
        self._score_cache[key] = values
        return max(float(values.iloc[-1]), 1e-6)

    # ── Precomputed (backtest) signal path ─────────────────────────────

    def precompute_signals(self, all_dates: List[str],
                           engine: Engine) -> Optional[Dict[str, List[Signal]]]:
        """Load each name once, compute all four masks once, scan every date."""
        if not all_dates:
            return {}
        tickers = self._universe(self.universe_size)
        if not tickers:
            self._record_warmup_warning(
                "No universe available; precompute produced no signals."
            )
            return {d: [] for d in all_dates}

        first_date, last_date = all_dates[0], all_dates[-1]
        load_start = self._load_start(first_date)
        date_set = np.asarray(all_dates)
        meta = self._metadata(engine)
        self._price_cache = {}

        hits: Dict[str, List[Signal]] = {}
        short = 0
        loaded = 0

        for ticker in tickers:
            df = self._load_bars(engine, ticker, load_start, last_date)
            if len(df) < self._min_bars:
                short += 1
                continue
            loaded += 1

            close = df["Close"]
            masks = self._masks(close)
            score = setup_score(masks)
            dates = df["Date"].astype(str).str[:10].to_numpy()
            score_v = score.to_numpy(dtype=float)

            # Caches: next-open fills and holding re-scores read these.
            key = ticker.lower()
            closes = close.to_numpy(dtype=float)
            finite = np.isfinite(closes)
            self._price_cache[key] = dict(zip(dates[finite], closes[finite]))
            self._score_cache[key] = pd.Series(score_v, index=dates)

            hit_idx = np.where((score_v > 0) & np.isin(dates, date_set))[0]
            if not len(hit_idx):
                continue

            cap, sector = meta.get(key, (0.0, "Unknown"))
            for i in hit_idx:
                ds = str(dates[i])
                value = float(score_v[i])
                hits.setdefault(ds, []).append(Signal(
                    ticker=ticker.upper(),
                    side="long",
                    score=round(value, 4),
                    angle=round(value, 4),
                    price=float(closes[i]),
                    entry_date=ds,
                    entry_type=self._dominant_setup(masks, int(i)),
                    market_cap=cap,
                    sector=sector,
                ))

        if short:
            self._record_warmup_warning(
                f"{short} of {len(tickers)} names had fewer than {self._min_bars} "
                f"bars before {first_date} and were skipped."
            )
        if not self._score_cache:
            # get_all_tickers() is the full-table fallback, kept only to make an
            # empty universe loud in the logs rather than silent.
            logger.warning(
                "SetupRotation loaded 0 of %d universe names; %d exist in the DB.",
                len(tickers), len(get_all_tickers(engine)),
            )

        result: Dict[str, List[Signal]] = {}
        for ds in all_dates:
            candidates = hits.get(ds, [])
            candidates.sort(key=lambda s: s.score, reverse=True)
            result[ds] = candidates
        logger.info(
            "SetupRotation precompute: %d names loaded, %d dates with signals",
            loaded, sum(1 for v in result.values() if v),
        )
        return result
