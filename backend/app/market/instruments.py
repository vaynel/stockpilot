"""Kinds of listed products that the strategies do not trade.

Rate products are ETFs and ETNs that follow a deposit rate: money market, CD and KOFR rates, very short bonds. Their
price rises a little every day, so it is at a new high almost every day and barely moves. A breakout rule takes that for
a signal, buys interest and holds a position slot for days. They are told apart by name, as the broker's list gives no
kind for them.
"""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Stock

RATE = re.compile(r"머니마켓|CD\d*년?금리|KOFR|SOFR|초단기|단기채권|단기통안|단기자금|변동금리부|금리액티브|금리투자|금리플러스")
ETF = re.compile(r"(?:KODEX|TIGER|KBSTAR|RISE|ACE|SOL|KIWOOM|KOSEF|ARIRANG|PLUS|HANARO|TIMEFOLIO|WOORI|1Q|TIME |ETF|ETN|스팩|리츠)", re.IGNORECASE)


def is_rate_product(name: str | None) -> bool:
    return bool(name and RATE.search(name))


def is_etf(name: str | None) -> bool:
    return bool(name and ETF.search(name))


def rate_products(db: Session, symbols: list[str]) -> set[str]:
    """The rate products among the symbols. A symbol the stock list does not know is not one."""
    return {symbol for symbol, name in db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_(symbols or [""]))) if is_rate_product(name)}


def etf_products(db: Session, symbols: list[str]) -> set[str]:
    """ETFs, ETNs, SPACs and REITs among the symbols, excluded by stock-only strategies such as corporate buybacks."""
    return {symbol for symbol, name in db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_(symbols or [""]))) if is_etf(name)}
