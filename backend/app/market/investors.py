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


def _etc_corp_targets(db: Session, today: date) -> list[str]:
    """Watched symbols plus liquid non-ETF stocks already tracked in investor_daily for evening etc_corp refresh."""
    watched = set(feed.watch_symbols(db))
    tracked = set(db.scalars(select(InvestorDaily.symbol).where(InvestorDaily.etc_corp_mkrw.is_not(None), InvestorDaily.trade_date >= today - timedelta(days=30)).distinct()))
    return sorted(watched | tracked)


def collect_due(db: Session, moment) -> dict[str, int] | None:
    """Once each evening of a weekday: today's numbers for watched and tracked stocks. None when it is not due."""
    local = moment.astimezone(KST)
    if local.weekday() >= 5 or local.strftime("%H:%M") < FINAL_FROM:
        return None
    if db.scalar(select(func.count()).select_from(InvestorDaily).where(InvestorDaily.trade_date == local.date())):
        return None
    watched = feed.watch_symbols(db)
    res = update(db, watched, 7, local.date(), include_today=True)
    update_etc_corp(db, _etc_corp_targets(db, local.date()), 14, local.date(), include_today=True, pages=1)
    return res


def update_etc_corp(db: Session, symbols: list[str], days: int, today: date, include_today: bool, pages: int = 1) -> dict[str, int]:
    """Reads Kiwoom ka10060 daily investor detail and stores etc_corp_mkrw (and base mkrw fields if missing)."""
    quotes = feed.quote_api(db, "investor_daily_detail")
    count = {"symbols": 0, "rows": 0, "failed": 0}
    if not quotes:
        return count
    api, token = quotes
    first = today - timedelta(days=days)
    for symbol in symbols:
        try:
            raw = api.investor_daily_detail(token, symbol, today, pages=pages)
        except BrokerError:
            count["failed"] += 1
            continue
        rows = [
            {
                "trade_date": r["trade_date"],
                "symbol": symbol,
                "close_krw": r["close_krw"],
                "foreign_qty": 0,
                "institution_qty": 0,
                "foreign_mkrw": r["foreign_mkrw"],
                "institution_mkrw": r["institution_mkrw"],
                "etc_corp_mkrw": r["etc_corp_mkrw"],
            }
            for r in raw
            if r["trade_date"] >= first and (include_today or r["trade_date"] < today)
        ]
        if rows:
            statement = insert(InvestorDaily).values(rows)
            db.execute(statement.on_conflict_do_update(
                index_elements=["trade_date", "symbol"],
                set_={
                    "etc_corp_mkrw": statement.excluded.etc_corp_mkrw,
                    "foreign_mkrw": statement.excluded.foreign_mkrw,
                    "institution_mkrw": statement.excluded.institution_mkrw,
                },
            ))
            db.commit()
        count["symbols"] += 1
        count["rows"] += len(rows)
    return count


def flows(db: Session, symbol: str) -> dict[date, tuple[int, int]]:
    """(foreign, institution) net bought shares of a stock by day."""
    return {day: (foreign, institution) for day, foreign, institution in db.execute(
        select(InvestorDaily.trade_date, InvestorDaily.foreign_qty, InvestorDaily.institution_qty).where(InvestorDaily.symbol == symbol))}


def flows_mkrw(db: Session, symbol: str) -> dict[date, tuple[int | None, int | None, int | None]]:
    """(foreign_mkrw, institution_mkrw, etc_corp_mkrw) net bought million KRW of a stock by day."""
    return {
        day: (foreign_m, inst_m, etc_m)
        for day, foreign_m, inst_m, etc_m in db.execute(
            select(InvestorDaily.trade_date, InvestorDaily.foreign_mkrw, InvestorDaily.institution_mkrw, InvestorDaily.etc_corp_mkrw)
            .where(InvestorDaily.symbol == symbol)
        )
    }


def flows_mkrw_many(db: Session, symbols: list[str], since: date) -> dict[str, dict[date, tuple[int | None, int | None, int | None]]]:
    """Batch loader for wide morning screening: symbol -> {date: (foreign_mkrw, institution_mkrw, etc_corp_mkrw)}."""
    if not symbols:
        return {}
    found: dict[str, dict[date, tuple[int | None, int | None, int | None]]] = {}
    for sym, day, foreign_m, inst_m, etc_m in db.execute(
        select(InvestorDaily.symbol, InvestorDaily.trade_date, InvestorDaily.foreign_mkrw, InvestorDaily.institution_mkrw, InvestorDaily.etc_corp_mkrw)
        .where(InvestorDaily.symbol.in_(symbols), InvestorDaily.trade_date >= since)
    ):
        found.setdefault(sym, {})[day] = (foreign_m, inst_m, etc_m)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7, help="calendar days to read back")
    days = parser.parse_args().days
    with session_factory()() as db:
        local = now().astimezone(KST)
        print(update(db, feed.watch_symbols(db), days, local.date(), include_today=local.strftime("%H:%M") >= FINAL_FROM))


if __name__ == "__main__":
    main()
