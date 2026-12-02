"""Stored daily prices for the stock detail screen."""
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..models import DailyBar, Stock, User

router = APIRouter()


class TradingDay(BaseModel):
    date: date
    open_krw: float
    high_krw: float
    low_krw: float
    close_krw: float
    volume: int
    ma20: float | None


class StockPrices(BaseModel):
    symbol: str
    name: str
    market: str | None
    trading_status: str
    is_managed: bool
    caution: str | None
    days: list[TradingDay]
    previous_close_krw: float | None


@router.get("/stocks/{symbol}/daily-prices", response_model=StockPrices)
def daily_prices(symbol: str, start: date | None = None, end: date | None = None, _: User = Depends(current_user), db: Session = Depends(get_db)):
    stock = db.get(Stock, symbol)
    if stock is None:
        raise ApiError(404, "unknown_symbol", "symbol")
    today = now().astimezone(KST).date()
    until = end or today
    if until > today or (start and start > until):
        raise ApiError(422, "invalid_input", "end")
    query = select(DailyBar).where(DailyBar.symbol == symbol)
    visible = query.where(DailyBar.trade_date <= until)
    if start:
        rows = list(db.scalars(visible.where(DailyBar.trade_date >= start).order_by(DailyBar.trade_date)))
    else:
        rows = list(reversed(db.scalars(visible.order_by(DailyBar.trade_date.desc()).limit(60)).all()))
    # Earlier closes contribute to the moving average without appearing in the requested range.
    warmup = list(reversed(db.scalars(query.where(DailyBar.trade_date < rows[0].trade_date)
                                      .order_by(DailyBar.trade_date.desc()).limit(19)).all())) if rows else []
    history = warmup + rows
    days = [TradingDay(date=row.trade_date, open_krw=row.open_krw, high_krw=row.high_krw, low_krw=row.low_krw,
                       close_krw=row.close_krw, volume=row.volume,
                       ma20=sum(r.close_krw for r in history[i-19:i+1]) / 20 if i >= 19 else None)
            for i, row in enumerate(rows, start=len(warmup))]
    return StockPrices(symbol=symbol, name=stock.name, market=stock.market, trading_status=stock.trading_status,
                      is_managed=stock.is_managed, caution=stock.caution, days=days, previous_close_krw=history[-2].close_krw if len(history) >= 2 else None)
