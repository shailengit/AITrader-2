"""NYSE trading calendar.

Static rules plus announced national days of mourning. The platform previously
inferred trading days from the SPY price table, which cannot answer "is today an
early close?" or "when must a day-trade be flat?" — questions the intraday desk,
alerts and settlement all need answered before the session starts.

Observed-holiday rules follow the published NYSE schedule:
  * a Saturday holiday moves to the preceding Friday, **except** New Year's Day,
    which the NYSE does not observe on Dec 31;
  * a Sunday holiday moves to the following Monday.

Early closes (13:00 ET) are the day after Thanksgiving, July 3 when it is a
trading day, and Christmas Eve when it is a trading day.
"""
from __future__ import annotations

from datetime import date, time, timedelta

OPEN_TIME = time(9, 30)
REGULAR_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)
FLAT_BY_REGULAR = time(15, 55)
FLAT_BY_EARLY = time(12, 55)

# Closures announced by the exchange outside the regular holiday schedule.
_SPECIAL_CLOSURES = frozenset({
    date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),
    date(2004, 6, 11),   # national day of mourning, Ronald Reagan
    date(2007, 1, 2),    # national day of mourning, Gerald Ford
    date(2012, 10, 29), date(2012, 10, 30),   # Hurricane Sandy
    date(2018, 12, 5),   # national day of mourning, George H. W. Bush
    date(2025, 1, 9),    # national day of mourning, Jimmy Carter
})

_MON, _TUE, _WED, _THU, _FRI, _SAT, _SUN = range(7)

# Juneteenth became an NYSE holiday in 2022.
_JUNETEENTH_FIRST_YEAR = 2022


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), (month % 12) + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    if day.weekday() == _SAT:
        return day - timedelta(days=1)
    if day.weekday() == _SUN:
        return day + timedelta(days=1)
    return day


def holidays(year: int) -> frozenset[date]:
    """Regular NYSE holidays for a calendar year."""
    days = {
        _observed(_nth_weekday(year, 1, _MON, 3)),     # Martin Luther King Jr.
        _nth_weekday(year, 2, _MON, 3),                # Washington's Birthday
        _easter_sunday(year) - timedelta(days=2),      # Good Friday
        _last_weekday(year, 5, _MON),                  # Memorial Day
        _observed(date(year, 7, 4)),                   # Independence Day
        _nth_weekday(year, 9, _MON, 1),                # Labor Day
        _nth_weekday(year, 11, _THU, 4),               # Thanksgiving
        _observed(date(year, 12, 25)),                 # Christmas
    }
    new_year = date(year, 1, 1)
    # The NYSE does not close on the Friday before a Saturday New Year's Day.
    if new_year.weekday() != _SAT:
        days.add(_observed(new_year))
    if year >= _JUNETEENTH_FIRST_YEAR:
        days.add(_observed(date(year, 6, 19)))
    return frozenset(days)


def _is_weekday(day: date) -> bool:
    return day.weekday() < _SAT


def is_trading_day(day: date) -> bool:
    return (
        _is_weekday(day)
        and day not in holidays(day.year)
        and day not in _SPECIAL_CLOSURES
    )


def next_trading_day(day: date) -> date:
    candidate = day + timedelta(days=1)
    while not is_trading_day(candidate):
        candidate += timedelta(days=1)
    return candidate


def early_closes(year: int) -> frozenset[date]:
    """Scheduled 13:00 ET closes for a calendar year."""
    candidates = {
        _nth_weekday(year, 11, _THU, 4) + timedelta(days=1),  # after Thanksgiving
        date(year, 7, 3),
        date(year, 12, 24),
    }
    return frozenset(d for d in candidates if is_trading_day(d))


def is_early_close(day: date) -> bool:
    return is_trading_day(day) and day in early_closes(day.year)


def session_close(day: date) -> time:
    return EARLY_CLOSE if is_early_close(day) else REGULAR_CLOSE


def session_bounds(day: date) -> tuple[time, time]:
    return OPEN_TIME, session_close(day)


def flat_by_time(day: date) -> time:
    """The latest time a day-trade may still be open."""
    return FLAT_BY_EARLY if is_early_close(day) else FLAT_BY_REGULAR


def trading_days(start: date, end: date) -> list[date]:
    """Inclusive list of trading days in ``[start, end]``."""
    if start > end:
        return []
    days: list[date] = []
    day = start
    while day <= end:
        if is_trading_day(day):
            days.append(day)
        day += timedelta(days=1)
    return days
