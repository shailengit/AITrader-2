"""Shared helpers for the TradeCraft database maintenance scripts."""

import re

# Public tables that are not price series for a tradable ticker.
NON_TICKER_TABLES = {
    "ohlcv",
    "vix",
}

# Per-ticker tables are lowercase symbols, optionally with a class suffix.
_TICKER_TABLE_RE = re.compile(r"^[a-z]{1,5}(-[a-z])?$")


def is_ticker_table(name: str) -> bool:
    """Return True when a public table name is a per-ticker price table."""
    lowered = name.lower()
    return bool(_TICKER_TABLE_RE.match(lowered)) and lowered not in NON_TICKER_TABLES
