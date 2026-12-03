"""Small market-price histories shared by every watch group in one response."""
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..brokers.base import KST
from ..models import DailyBar, MarketDay


def watch_trends(db: Session, symbols: set[str], quotes: dict[str, tuple[float, str]], today: date) -> dict:
    if not symbols:
        return {}
    since = today - timedelta(days=45)
    calendar = dict(db.execute(select(MarketDay.day, MarketDay.is_open).where(MarketDay.day.between(since, today))).all())
    prices = defaultdict(dict)
    query = select(DailyBar.symbol, DailyBar.trade_date, DailyBar.close_krw).where(
        DailyBar.symbol.in_(symbols), DailyBar.trade_date.between(since, today), DailyBar.close_krw > 0)
    for symbol, day, close in db.execute(query):
        prices[symbol][day] = float(close)
    for symbol, (price, stamp) in quotes.items():
        instant = datetime.fromisoformat(stamp)
        day = instant.astimezone(KST).date() if instant.tzinfo else instant.date()
        if since <= day <= today and price > 0:
            # A completed daily close takes precedence over the last available minute.
            prices[symbol].setdefault(day, float(price))

    def session_on_or_before(day: date) -> date:
        while day >= since and not calendar.get(day, day.weekday() < 5):
            day -= timedelta(days=1)
        return day

    result = {}
    for symbol, history in prices.items():
        days = sorted(history)[-20:]
        latest = days[-1]
        close = history[latest]
        prev = session_on_or_before(latest - timedelta(days=1))
        week = session_on_or_before(latest - timedelta(days=7))
        result[symbol] = {
            "points": [{"date": d, "price": history[d]} for d in days],
            "today_pct": round((close / history[prev] - 1) * 100, 2) if latest == today and prev in history else None,
            "week_pct": round((close / history[week] - 1) * 100, 2) if week in history else None,
            "week_base": week if week in history else None,
        }
    return result
