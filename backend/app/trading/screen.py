"""Chooses the stocks a wide assignment may buy today.

A wide assignment trades every stock that has minute bars, about a thousand. Nobody can read a thousand stocks a
minute bar by bar, so each morning the daily bars decide which of them can give a signal today at all, and at what
price: the strategy's `waiting_line`. During the day one call for thirty stocks tells how far each is from its line,
and only a stock that came close gets a trade plan. From there the watcher reads its minute bars as for any plan.
"""
from datetime import date, timedelta

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..market import instruments, investors
from ..market.bars import DayBars
from ..models import DailyBar, StrategyAssignment, TradeCandidate

# A stock gets its plan when its high of the day is within this of its line. Plans are made a round after the reading,
# so the distance has to cover what a stock moves in two minutes.
NEAR_PCT = 3.0
# Plans one wide assignment may have waiting or open at once: each costs a quote call a minute.
PLAN_LIMIT = 60
# Calendar days of daily bars read: enough for the 121 trading days a rule reads at most.
HISTORY_CALENDAR_DAYS = 260


def supports(module) -> bool:
    """Whether a strategy can run wide: it must know its line before the open."""
    return hasattr(module, "waiting_line")


def as_day(day: date, open_: float, high: float, low: float, close: float, volume: float) -> DayBars:
    """One daily bar in the shape the rules read: the first bar carries the open and the range, the last one the close."""
    pair = lambda first, last: np.array([first, last], dtype=float)  # noqa: E731
    return DayBars(day, pair(open_, close), pair(high, close), pair(low, close), pair(open_, close), pair(volume, 0))


def daily_history(db: Session, today: date) -> tuple[date | None, dict[str, list[DayBars]]]:
    """The newest stored day before today, and the days of every stock that has a bar on it, oldest first."""
    last = db.scalar(select(func.max(DailyBar.trade_date)).where(DailyBar.trade_date < today))
    if not last:
        return None, {}
    rows = db.execute(select(DailyBar.symbol, DailyBar.trade_date, DailyBar.open_krw, DailyBar.high_krw, DailyBar.low_krw, DailyBar.close_krw, DailyBar.volume)
                      .where(DailyBar.trade_date >= today - timedelta(days=HISTORY_CALENDAR_DAYS), DailyBar.trade_date < today).order_by(DailyBar.symbol, DailyBar.trade_date)).all()
    found: dict[str, list[DayBars]] = {}
    for symbol, day, open_, high, low, close, volume in rows:
        found.setdefault(symbol, []).append(as_day(day, float(open_), float(high), float(low), float(close), float(volume)))
    return last, {symbol: days for symbol, days in found.items() if days[-1].day == last}


def ready(db: Session, today: date, expected: date) -> bool:
    """Whether the daily bars reach the last trading day before today."""
    last = db.scalar(select(func.max(DailyBar.trade_date)).where(DailyBar.trade_date < today))
    return bool(last and last >= expected)


def choose(db: Session, assignment: StrategyAssignment, module, params, today: date, expected: date | None = None) -> int:
    """Stores today's candidates of one wide assignment and returns how many. -1 when the daily bars are not ready.

    `expected` is the last trading day before today. Daily bars older than that would give yesterday's lines, so
    nothing is chosen from them.
    """
    last, history = daily_history(db, today)
    if not last or (expected and last < expected):
        return -1
    mkrw_n = module.flow_mkrw_days(params) if hasattr(module, "eligible_mkrw") else 0
    excluded_etfs = instruments.etf_products(db, list(history.keys())) if getattr(module, "STOCK_ONLY", False) else set()
    mkrw_map = investors.flows_mkrw_many(db, list(history.keys()), today - timedelta(days=max(mkrw_n * 3, 45))) if mkrw_n > 0 else {}
    scored: list[tuple[float, dict]] = []
    for symbol, days in history.items():
        if symbol in excluded_etfs:
            continue
        line = module.waiting_line(days, params)
        if line is None:
            continue
        score = 0.0
        if mkrw_n > 0:
            known = mkrw_map.get(symbol, {})
            win = [known.get(d.day) for d in days[-mkrw_n:]]
            if not module.eligible_mkrw(win, days, params):
                continue
            if hasattr(module, "flow_score"):
                score = float(module.flow_score(win, days, params) or 0.0)
        scored.append((score, {"assignment_id": assignment.assignment_id, "trade_date": today, "symbol": symbol, "line_krw": line}))
    if mkrw_n > 0 and hasattr(module, "flow_score"):
        scored.sort(key=lambda pair: (-pair[0], pair[1]["symbol"]))
        limit = getattr(module, "WIDE_CANDIDATE_LIMIT", 20)
        scored = scored[:limit]
    rows = [row for _, row in scored]
    for start in range(0, len(rows), 1000):
        db.execute(insert(TradeCandidate).values(rows[start: start + 1000]).on_conflict_do_nothing())
    db.commit()
    return len(rows)


def lines(db: Session, assignment_id: int, today: date) -> dict[str, float]:
    return {symbol: float(line) for symbol, line in db.execute(select(TradeCandidate.symbol, TradeCandidate.line_krw).where(TradeCandidate.assignment_id == assignment_id, TradeCandidate.trade_date == today))}
