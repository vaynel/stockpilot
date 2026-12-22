"""Collect adjusted market bars or daily investor flows outside trading hours."""
import argparse
import json
import math
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import DailyBar, DartCorp, InvestorDaily, MarketDailyBar, MarketDay, MarketQuote, Stock
from . import feed

HOLDOUT_FILE = Path("/srv/stockpilot-infra/holdout-symbols.json")
DAY = timedelta(days=1)
FAILURE_LIMIT = 20
RETRY_WAITS = (2, 5)


class CollectionError(RuntimeError):
    pass


class OutsideWindow(CollectionError):
    pass


def _cutoff(daily: bool) -> date:
    local = now().astimezone(KST)
    clock = (local.hour, local.minute)
    if daily and clock < (20, 10):
        raise OutsideWindow("일별 갱신은 한국 시각 20:10부터 자정 전까지만 가능합니다.")
    if local.weekday() < 5 and (7, 50) <= clock < (20, 10):
        raise OutsideWindow("평일 한국 시각 07:50부터 20:10 전까지 전 종목 수집을 중단합니다.")
    return local.date() if clock >= (20, 10) else local.date() - DAY


def _holdout() -> set[str]:
    try:
        codes = json.loads(HOLDOUT_FILE.read_text())["holdout"]
        if isinstance(codes, list) and codes and all(isinstance(s, str) and s.strip() for s in codes):
            return {s.strip() for s in codes}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise CollectionError("검증용 종목 목록을 확인할 수 없어 수집을 중단합니다.")


def _sessions(db: Session, first: date, last: date, excluded: set[str]) -> set[date]:
    """Prefer the exchange calendar. Older history predates the calendar, so use market-wide trading dates."""
    calendar = dict(db.execute(select(MarketDay.day, MarketDay.is_open).where(MarketDay.day.between(first, last))).all())
    history = set(db.scalars(select(DailyBar.trade_date).where(
        DailyBar.trade_date.between(first, last), DailyBar.symbol.not_in(excluded)).distinct()))
    history.update(db.scalars(select(MarketQuote.trade_date).where(
        MarketQuote.series.in_(("kospi", "kosdaq")), MarketQuote.trade_date.between(first, last))))
    start, end = min(history, default=date.max), max(history, default=date.min)
    days = set()
    day = first
    while day <= last:
        if calendar.get(day, day in history if start <= day <= end else day.weekday() < 5):
            days.add(day)
        day += DAY
    return days


@dataclass(frozen=True)
class Job:
    symbol: str
    first: date
    last: date
    pages: int


def _plan(db: Session, first: date | None, last: date, investors: bool) -> tuple[int, list[Job]]:
    excluded = _holdout()
    symbols = list(db.scalars(select(Stock.symbol).where(Stock.symbol.not_in(excluded))
                              .order_by(Stock.is_trading.desc(), Stock.symbol)))
    # No history yet in daily mode means one completed session, including newly listed stocks.
    if first is None:
        while last.weekday() >= 5 or db.scalar(select(MarketDay.is_open).where(MarketDay.day == last)) is False:
            last -= DAY
        latest = dict(db.execute(select(MarketDailyBar.symbol, func.max(MarketDailyBar.trade_date))
                                 .where(MarketDailyBar.symbol.not_in(excluded))
                                 .group_by(MarketDailyBar.symbol)).all())
        jobs = []
        for symbol in symbols:
            start = latest[symbol] + DAY if symbol in latest else last
            if start <= last:
                jobs.append(Job(symbol, start, last, math.ceil(((last - start).days + 1) / 600)))
        return len(symbols), jobs

    sessions = _sessions(db, first, last, excluded)
    if not sessions:
        return len(symbols), []
    model = InvestorDaily if investors else MarketDailyBar
    # Keep just the bounds of each gap in memory. A min/max check alone misses holes in the middle.
    query = (select(model.symbol, func.array_agg(model.trade_date))
             .where(model.trade_date.between(first, last), model.symbol.not_in(excluded)).group_by(model.symbol))
    if not investors:
        query = query.where(MarketDailyBar.adjusted.is_(True))
    jobs_by_symbol = {}
    page_size = 30 if investors else 600
    begin, end = min(sessions), max(sessions)
    for symbol, saved in db.execute(query.execution_options(yield_per=100)):
        missing = sessions.difference(saved)
        if not missing:
            jobs_by_symbol[symbol] = None
            continue
        # KIS can start at the newest gap. Kiwoom needs the latest adjustment basis.
        start, until = min(missing), max(missing) if investors else end
        size = sum(start <= day <= until for day in sessions)
        jobs_by_symbol[symbol] = Job(symbol, start, until, math.ceil(size / page_size))
    jobs = []
    for symbol in symbols:
        if symbol not in jobs_by_symbol:
            jobs.append(Job(symbol, begin, end, math.ceil(len(sessions) / page_size)))
        elif jobs_by_symbol[symbol]:
            jobs.append(jobs_by_symbol[symbol])
    return len(symbols), jobs


@dataclass
class Progress:
    total: int
    skipped: int
    processed: int = 0
    calls: int = 0
    rows: int = 0
    empty: int = 0
    failed: list[str] = field(default_factory=list)
    stopped: str = ""

    def report(self, label: str) -> None:
        remaining = self.total - self.skipped - self.processed
        print(f"{label} 대상 {self.total} 건너뜀 {self.skipped} 처리 {self.processed} 남음 {remaining} "
              f"호출 {self.calls} 저장 {self.rows} 빈 응답 {self.empty} 실패 {len(self.failed)} {self.stopped}", flush=True)


def _retry(read, *args):
    for wait in (*RETRY_WAITS, None):
        try:
            return read(*args)
        except BrokerError as error:
            if not error.retryable or wait is None:
                raise
            time.sleep(wait)


def _flows(api, token: str, job: Job) -> list[dict]:
    until = job.last
    found = {}
    while until >= job.first:
        page = _retry(api.investor_daily, token, job.symbol, until)
        if not page:
            break
        oldest = min(row["trade_date"] for row in page)
        if oldest > until:
            raise BrokerError("broker_response_invalid", "investor dates did not advance")
        for row in page:
            if job.first <= row["trade_date"] <= until:
                found[row["trade_date"]] = row
        until = oldest - DAY
    return list(found.values())


def _past(api, token: str, job: Job) -> list[dict]:
    """Every bar of a stock that left the exchange, a hundred at a time from its last day back."""
    until = job.last
    found = {}
    while until >= job.first:
        page = _retry(api.past_daily_bars, token, job.symbol, job.first, until)
        if not page:
            break
        oldest = min(row["trade_date"] for row in page)
        if oldest > until:
            raise BrokerError("broker_response_invalid", "daily bars did not advance")
        found.update({row["trade_date"]: row for row in page if job.first <= row["trade_date"] <= until})
        until = oldest - DAY
    return list(found.values())


def _delisted_plan(db: Session, first: date, last: date) -> tuple[int, list[Job]]:
    """Codes DART knows and the exchange list no longer has, and listed ones marked gone, that have no bar yet."""
    excluded = _holdout()
    known = set(db.scalars(select(Stock.symbol).where(Stock.is_trading.is_(True))))
    codes = set(db.scalars(select(DartCorp.symbol))) | set(db.scalars(select(Stock.symbol).where(Stock.is_trading.is_(False))))
    codes -= known | excluded
    # The first backfill began in June 2025 and Kiwoom answered for a few of these. Bars from before that mean this
    # job has read the stock, so a run that stopped goes on where it was.
    have = dict(db.execute(select(MarketDailyBar.symbol, func.min(MarketDailyBar.trade_date)).group_by(MarketDailyBar.symbol)).all())
    todo = sorted(code for code in codes if code not in have or have[code] >= date(2025, 6, 1))
    return len(codes), [Job(code, first, last, 1) for code in todo]


def _store(db: Session, rows: list[dict], investors: bool) -> int:
    model = InvestorDaily if investors else MarketDailyBar
    count = 0
    for offset in range(0, len(rows), 1000):
        stmt = insert(model).values(rows[offset:offset + 1000])
        if investors:
            # Leave the watch collector's values, including etc_corp_mkrw, intact.
            stmt = stmt.on_conflict_do_nothing()
        else:
            stmt = stmt.on_conflict_do_update(
                index_elements=["symbol", "trade_date"],
                set_={c.name: stmt.excluded[c.name] for c in model.__table__.columns if not c.primary_key},
            )
        count += len(db.scalars(stmt.returning(model.trade_date)).all())
    db.commit()
    return count


def collect_investors(db: Session, days: int, interval: float = 0.5) -> Progress:
    """Backfill all eligible stocks without changing the watch group collector."""
    last = _cutoff(False)
    if not 0 < days < last.toordinal():
        raise CollectionError("수급 조회 일수를 확인하세요.")
    return _run(db, last - timedelta(days=days), last, interval, investors=True)


def collect(db: Session, *, first: date | None = None, interval: float = 0.5) -> Progress:
    """Backfill adjusted bars from first, or append since each symbol's last saved day."""
    last = _cutoff(first is None)
    if first and first > last:
        raise CollectionError("시작일이 마지막 수집 가능일보다 늦습니다.")
    return _run(db, first, last, interval, investors=False)


def collect_delisted(db: Session, first: date, interval: float = 0.5) -> Progress:
    """Backfill the stocks that left the exchange, which a study of the past has to hold."""
    return _run(db, first, _cutoff(False), interval, investors=False, delisted=True)


def _run(db: Session, first: date | None, last: date, interval: float, *, investors: bool, delisted: bool = False) -> Progress:
    # KIS takes twenty quotes a second. Kiwoom takes three, and a trading process shares its token.
    fastest = 0.2 if investors or delisted else 0.5
    if not fastest <= interval <= 5:
        raise CollectionError(f"호출 간격은 {fastest}초부터 5초까지 지정하세요.")
    daily = first is None
    total, jobs = _delisted_plan(db, first, last) if delisted else _plan(db, first, last, investors)
    db.commit()
    progress = Progress(total, total - len(jobs))
    expected = sum(job.pages for job in jobs)
    print(f"시작 대상 {total} 조회 {len(jobs)} 예상 호출 {expected} "
          f"예상 시간 {math.ceil(expected * interval)}초 (응답 지연과 재시도 제외)", flush=True)
    if not jobs:
        progress.report("종료")
        return progress

    def before_request(request):
        # Runs after shared pacing, including continuation pages and retry attempts.
        _cutoff(daily)
        progress.calls += 1

    _cutoff(daily)
    quotes = feed.quote_api(db, "investor_daily" if investors else "past_daily_bars" if delisted else "market_daily_bars")
    if not quotes:
        raise CollectionError("수집에 필요한 증권사 계좌를 사용할 수 없습니다.")
    api, token = quotes
    db.commit()
    # Only this client gets the longer shared pacing interval and one bounded retry loop.
    if investors or delisted:
        api.QUOTE_PAUSE = interval
        api.BUSY_WAITS = ()
    else:
        api.PAUSE = interval
        api.RETRIES = 1
    api.http.event_hooks["request"].append(before_request)
    consecutive = 0
    with closing(api.http):
        for job in jobs:
            try:
                rows = (_flows(api, token, job) if investors else _past(api, token, job) if delisted else
                        _retry(api.market_daily_bars, token, job.symbol, job.first, job.last))
                if rows:
                    progress.rows += _store(db, rows, investors)
                else:
                    progress.empty += 1
                    print(f"자료 없음 {job.symbol}", flush=True)
                consecutive = 0
            except OutsideWindow as error:
                progress.stopped = str(error)
                break
            except (BrokerError, DataError, ValueError, TypeError, KeyError, OverflowError) as error:
                db.rollback()
                progress.failed.append(job.symbol)
                consecutive += 1
                reason = error.code if isinstance(error, BrokerError) else type(error).__name__
                print(f"실패 {job.symbol} {reason}", flush=True)
            progress.processed += 1
            if consecutive >= FAILURE_LIMIT:
                progress.stopped = f"{consecutive}종목 연속 실패로 중단"
                break
            if divmod(progress.processed, 100)[1] == 0:
                progress.report("진행")
    progress.report("종료")
    return progress


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--from", dest="first", type=date.fromisoformat, help="일봉 시작일")
    mode.add_argument("--daily", action="store_true", help="종목마다 마지막 저장일 이후 일봉")
    mode.add_argument("--investors", action="store_true", help="전 종목 투자자별 수급")
    mode.add_argument("--delisted", type=date.fromisoformat, metavar="FROM", help="상장폐지 종목의 일봉 시작일")
    parser.add_argument("--days", type=int, help="수급을 조회할 달력 일수")
    parser.add_argument("--interval", type=float, default=0.5, help="호출 간격(초)")
    args = parser.parse_args()
    if args.investors != (args.days is not None):
        parser.error("--investors와 --days를 함께 지정하세요.")
    try:
        with session_factory()() as db:
            if args.investors:
                result = collect_investors(db, args.days, args.interval)
            elif args.delisted:
                result = collect_delisted(db, args.delisted, args.interval)
            else:
                result = collect(db, first=args.first, interval=args.interval)
    except CollectionError as error:
        parser.exit(1, f"{error}\n")
    if result.stopped or result.failed:
        parser.exit(1)


if __name__ == "__main__":
    main()
