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


@router.get("/stocks/{symbol}/daily-prices", response_model=StockPrices)
def daily_prices(symbol: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    stock = db.get(Stock, symbol)
    if stock is None:
        raise ApiError(404, "unknown_symbol", "symbol")
    # Keep 19 preceding closes to calculate the first visible 20-day average.
    query = select(DailyBar).where(DailyBar.symbol == symbol, DailyBar.trade_date <= now().astimezone(KST).date())
    rows = list(reversed(db.scalars(query.order_by(DailyBar.trade_date.desc()).limit(79)).all()))
    days = [TradingDay(date=row.trade_date, open_krw=row.open_krw, high_krw=row.high_krw, low_krw=row.low_krw,
                       close_krw=row.close_krw, volume=row.volume,
                       ma20=sum(r.close_krw for r in rows[i-19:i+1]) / 20 if i >= 19 else None)
            for i, row in enumerate(rows) if i >= len(rows) - 60]
    return StockPrices(symbol=symbol, name=stock.name, market=stock.market, trading_status=stock.trading_status,
                      is_managed=stock.is_managed, caution=stock.caution, days=days)
