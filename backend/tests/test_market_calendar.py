"""NYSE trading calendar used by the intraday desk, alerts, and settlement.

The platform previously inferred trading days from the SPY price table. That is
enough for a backtest but not for deciding whether to fire an alert at 09:40,
whether today is an early close, or when a day-trade must be flat. These tests
pin the rules down without touching the database.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import date, time

import pytest

from app.services.market_calendar import (
    flat_by_time,
    is_early_close,
    is_trading_day,
    next_trading_day,
    session_bounds,
    session_close,
    trading_days,
)


@pytest.mark.parametrize("day", [
    date(2026, 12, 5),   # Saturday
    date(2026, 12, 6),   # Sunday
])
def test_weekends_are_not_trading_days(day):
    assert is_trading_day(day) is False


@pytest.mark.parametrize("day", [
    date(2026, 1, 1),    # New Year's Day (Thursday)
    date(2026, 1, 19),   # MLK, third Monday
    date(2026, 2, 16),   # Washington's Birthday, third Monday
    date(2026, 4, 3),    # Good Friday
    date(2026, 5, 25),   # Memorial Day, last Monday
    date(2026, 6, 19),   # Juneteenth (Friday)
    date(2026, 7, 3),    # Independence Day observed (Jul 4 is Saturday)
    date(2026, 9, 7),    # Labor Day, first Monday
    date(2026, 11, 26),  # Thanksgiving, fourth Thursday
    date(2026, 12, 25),  # Christmas (Friday)
])
def test_2026_fixed_holidays_are_closed(day):
    assert is_trading_day(day) is False


def test_ordinary_weekday_is_a_trading_day():
    assert is_trading_day(date(2026, 12, 1)) is True


def test_saturday_holiday_is_observed_on_the_preceding_friday():
    # July 4 2020 was a Saturday; NYSE closed Friday July 3 2020.
    assert is_trading_day(date(2020, 7, 3)) is False


def test_saturday_new_years_is_not_observed_on_the_preceding_friday():
    # NYSE traded on Friday Dec 31 2021 even though Jan 1 2022 was a Saturday,
    # and traded again on Monday Jan 3 2022.
    assert is_trading_day(date(2021, 12, 31)) is True
    assert is_trading_day(date(2022, 1, 3)) is True


def test_sunday_new_years_is_observed_on_monday():
    assert is_trading_day(date(2023, 1, 2)) is False


@pytest.mark.parametrize("day", [
    date(2018, 12, 5),   # national day of mourning, George H. W. Bush
    date(2025, 1, 9),    # national day of mourning, Jimmy Carter
])
def test_special_closures_are_closed(day):
    assert is_trading_day(day) is False


def test_next_trading_day_skips_the_weekend():
    assert next_trading_day(date(2026, 12, 4)) == date(2026, 12, 7)


def test_next_trading_day_skips_the_christmas_holiday():
    # Thu 24 Dec 2026 is an early close; Fri 25 is closed; weekend follows.
    assert next_trading_day(date(2026, 12, 24)) == date(2026, 12, 28)


def test_trading_days_excludes_holidays_and_keeps_early_closes():
    got = trading_days(date(2026, 11, 23), date(2026, 11, 30))
    assert got == [
        date(2026, 11, 23),
        date(2026, 11, 24),
        date(2026, 11, 25),
        date(2026, 11, 27),  # early close, still a trading day
        date(2026, 11, 30),
    ]


@pytest.mark.parametrize("day", [
    date(2026, 11, 27),  # day after Thanksgiving
    date(2026, 12, 24),  # Christmas Eve
])
def test_early_closes_are_flagged(day):
    assert is_early_close(day) is True


def test_ordinary_day_is_not_an_early_close():
    assert is_early_close(date(2026, 12, 1)) is False


def test_holiday_is_never_an_early_close():
    assert is_early_close(date(2026, 11, 26)) is False


def test_flat_by_time_is_five_minutes_before_the_close():
    assert flat_by_time(date(2026, 12, 1)) == time(15, 55)
    assert flat_by_time(date(2026, 11, 27)) == time(12, 55)


def test_session_bounds_regular_day():
    assert session_bounds(date(2026, 12, 1)) == (time(9, 30), time(16, 0))


def test_session_bounds_early_close_day():
    assert session_bounds(date(2026, 11, 27)) == (time(9, 30), time(13, 0))


def test_session_close_regular_and_early():
    assert session_close(date(2026, 12, 1)) == time(16, 0)
    assert session_close(date(2026, 11, 27)) == time(13, 0)
