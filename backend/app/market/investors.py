"""Daily net buying of foreigners and institutions, stock by stock.

The broker reports a day after it has ended. The collector reads the stocks of the watch groups each evening, and a
strategy reads the days before the one it trades, so nothing here is known earlier than it really was.

    ./run.sh python -m app.market.investors              # the last few days of every watched stock
    ./run.sh python -m app.market.investors --days 420   # further back, for backtests
"""
import argparse
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import InvestorDaily
from . import feed

# The day's numbers are final some time after the close. Before this time today is not stored.
FINAL_FROM = "18:00"
_ensured_day: date | None = None
_ensured_symbols: set[str] = set()


def ensure(db: Session, symbol: str, today: date, days: int = 14) -> bool:
    """Fetches recent prior-day investor flows for one symbol at most once per day when missing from DB."""
    global _ensured_day
    if _ensured_day != today:
        _ensured_day = today
        _ensured_symbols.clear()
    if symbol in _ensured_symbols:
        return False
    _ensured_symbols.add(symbol)
    try:
        with session_factory()() as flow_db:
            res = update(flow_db, [symbol], days, today, include_today=False)
            return res["rows"] > 0
    except Exception:  # noqa: BLE001  a missed flow fetch must not break live planning
        return False


def update(db: Session, symbols: list[str], days: int, today: date, include_today: bool) -> dict[str, int]:
    """Reads back `days` calendar days for each symbol and stores what is new or changed."""
    quotes = feed.quote_api(db, "investor_daily")
    count = {"symbols": 0, "rows": 0, "failed": 0}
    if not quotes:
        return count
    api, token = quotes
    first = today - timedelta(days=days)
    for symbol in symbols:
        until, rows = today, []
        try:
            while until >= first:
                page = api.investor_daily(token, symbol, until)
                rows += page
                if not page:
                    break
                until = min(r["trade_date"] for r in page) - timedelta(days=1)
        except BrokerError:
            count["failed"] += 1
            continue
        rows = {r["trade_date"]: r for r in rows if r["trade_date"] >= first and (include_today or r["trade_date"] < today)}
        if rows:
            statement = insert(InvestorDaily).values(list(rows.values()))
            db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "symbol"], set_={c: statement.excluded[c] for c in ("close_krw", "foreign_qty", "institution_qty", "foreign_mkrw", "institution_mkrw")}))
            db.commit()
        count["symbols"] += 1
        count["rows"] += len(rows)
    return count


def collect_due(db: Session, moment) -> dict[str, int] | None:
    """Once each evening of a weekday: today's numbers for the watched stocks. None when it is not due."""
    local = moment.astimezone(KST)
    if local.weekday() >= 5 or local.strftime("%H:%M") < FINAL_FROM:
        return None
    if db.scalar(select(func.count()).select_from(InvestorDaily).where(InvestorDaily.trade_date == local.date())):
        return None
    return update(db, feed.watch_symbols(db), 7, local.date(), include_today=True)


def flows(db: Session, symbol: str) -> dict[date, tuple[int, int]]:
    """(foreign, institution) net bought shares of a stock by day."""
    return {day: (foreign, institution) for day, foreign, institution in db.execute(
        select(InvestorDaily.trade_date, InvestorDaily.foreign_qty, InvestorDaily.institution_qty).where(InvestorDaily.symbol == symbol))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7, help="calendar days to read back")
    days = parser.parse_args().days
    with session_factory()() as db:
        local = now().astimezone(KST)
        print(update(db, feed.watch_symbols(db), days, local.date(), include_today=local.strftime("%H:%M") >= FINAL_FROM))


if __name__ == "__main__":
    main()
