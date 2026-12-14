"""Print freshness status for the TradeCraft market database.

Output is a set of KEY=VALUE lines consumed by scripts/check_data_freshness.sh:

    THRESHOLD=2026-11-04
    PRICES=2026-11-05
    STALE_TICKERS=59
    TOTAL_TICKERS=1521
    VIX=2026-11-05
    FUND_RECENT=1480
    FUND_TOTAL=1521

Credentials come from the repository .env via db_env.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, text

from db_env import database_url
from ticker_tables import is_ticker_table

HOLIDAYS_2026 = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03",
    "2026-05-25", "2026-06-18", "2026-07-03", "2026-09-07",
    "2026-11-26", "2026-12-25",
}


def is_trading_day(day):
    return day.weekday() < 5 and day.strftime("%Y-%m-%d") not in HOLIDAYS_2026


def as_date(value):
    return value.date() if isinstance(value, datetime) else value


def second_previous_trading_day(today):
    day = today
    count = 0
    while count < 2:
        day -= timedelta(days=1)
        if is_trading_day(day):
            count += 1
    return day


def main():
    engine = create_engine(database_url())

    today = date.today()
    threshold = second_previous_trading_day(today)

    with engine.connect() as conn:
        tables = [
            row[0]
            for row in conn.execute(text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            ))
        ]
        tickers = [t for t in tables if is_ticker_table(t)]

        union = " UNION ALL ".join(
            f'SELECT \'{t}\' AS ticker, MAX("Date") AS last_date FROM "{t}"'
            for t in tickers
        )
        rows = conn.execute(text(union)).fetchall() if tickers else []

        vix_max = conn.execute(text('SELECT MAX("Date") FROM vix')).scalar()
        fund_recent = conn.execute(text(
            "SELECT COUNT(*) FROM ("
            "  SELECT ticker, MAX(report_date) AS last_date"
            "  FROM stock_financials_quarterly GROUP BY ticker"
            ") x WHERE last_date >= :cutoff"
        ), {"cutoff": (today - timedelta(days=150)).isoformat()}).scalar()
        fund_total = conn.execute(text(
            "SELECT COUNT(DISTINCT ticker) FROM stock_financials_quarterly"
        )).scalar()

    last_dates = [as_date(r[1]) for r in rows]
    prices_max = max((d for d in last_dates if d is not None), default=None)
    stale = sum(1 for d in last_dates if d is None or d < threshold)

    print(f"THRESHOLD={threshold.isoformat()}")
    print(f"PRICES={prices_max.isoformat() if prices_max else 'never'}")
    print(f"STALE_TICKERS={stale}")
    print(f"TOTAL_TICKERS={len(rows)}")
    print(f"VIX={vix_max.isoformat() if vix_max else 'never'}")
    print(f"FUND_RECENT={fund_recent or 0}")
    print(f"FUND_TOTAL={fund_total or 0}")


if __name__ == "__main__":
    main()
