"""Stored daily prices and DB-backed summary facts for the stock detail screen."""
from datetime import date, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..models import DailyBar, Stock, User, WatchGroup, WatchItem
from ..reports import stock as stock_report
from ..reports import technical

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


class AveragePoint(BaseModel):
    value_krw: float
    above: bool
    gap_pct: float


class VolatilitySummary(BaseModel):
    daily_pct: float | None = None
    atr_pct: float | None = None


class Range52W(BaseModel):
    high_krw: float
    high_date: date
    low_krw: float
    low_date: date
    position_pct: float | None = None
    from_high_pct: float | None = None
    bars: int
    complete: bool


class TurnoverSummary(BaseModel):
    last_krw: float
    avg20_krw: float | None = None
    ratio: float | None = None


class PriceSummary(BaseModel):
    as_of: date
    bars: int
    close_krw: float
    returns_pct: dict[str, float | None]
    averages: dict[str, AveragePoint | None]
    volatility: VolatilitySummary
    range_52w: Range52W
    turnover: TurnoverSummary


class MarketVersusSummary(BaseModel):
    index: str
    name: str
    as_of: date
    index_returns_pct: dict[str, float | None]
    excess_pct: dict[str, float | None]


class CloudSummary(BaseModel):
    top_krw: float
    bottom_krw: float
    position: str
    gap_pct: float | None = None
    ahead_days: int
    ahead: str


class RsiPoint(BaseModel):
    date: date
    value: float | None = None


class RsiSummary(BaseModel):
    days: int
    value: float
    before5: float | None = None
    high: int
    low: int
    zone: str
    series: list[RsiPoint] = []


class MacdCross(BaseModel):
    kind: str
    days_ago: int


class MacdPoint(BaseModel):
    date: date
    macd: float | None = None
    signal: float | None = None
    hist: float | None = None


class MacdSummary(BaseModel):
    value_krw: float
    signal_krw: float
    hist_krw: float
    above: bool
    cross: MacdCross | None = None
    series: list[MacdPoint] = []


class PriceLevel(BaseModel):
    name: str
    price_krw: float
    gap_pct: float


class LevelsSummary(BaseModel):
    above: PriceLevel | None = None
    below: PriceLevel | None = None


class TechnicalSummary(BaseModel):
    order: str | None = None
    cloud: CloudSummary | None = None
    rsi: RsiSummary | None = None
    macd: MacdSummary | None = None
    levels: LevelsSummary


class SupplySide(BaseModel):
    d5_qty: int
    d20_qty: int
    d5_mkrw: int
    d20_mkrw: int
    streak_days: int


class SupplyDayRow(BaseModel):
    date: date
    foreign_qty: int
    institution_qty: int
    foreign_mkrw: int
    institution_mkrw: int


class SupplySummary(BaseModel):
    as_of: date
    days: int
    foreign: SupplySide
    institution: SupplySide
    rows: list[SupplyDayRow]


class ThemeEntry(BaseModel):
    theme_code: str
    name: str
    change_pct: float | None = None
    stock_count: int | None = None


class ThemesSummary(BaseModel):
    as_of: date
    day: date | None = None
    count: int
    rows: list[ThemeEntry]


class DisclosureEntry(BaseModel):
    rcept_no: str
    date: date
    report_nm: str
    filer_name: str
    is_risk: bool
    risk_words: list[str]
    url: str


class DisclosuresSummary(BaseModel):
    as_of: datetime
    days: int
    count: int
    risk_count: int
    rows: list[DisclosureEntry]


class TradesSummary(BaseModel):
    days: int
    count: int
    wins: int
    losses: int
    win_rate_pct: float | None = None
    avg_return_pct: float | None = None
    pnl_krw: float


class WatchGroupMembership(BaseModel):
    group_id: str
    name: str
    registered_price_krw: float | None = None
    memo: str | None = None


class StockSummary(BaseModel):
    symbol: str
    name: str
    market: str | None = None
    as_of: date
    price: PriceSummary | None = None
    market_versus: MarketVersusSummary | None = None
    technical: TechnicalSummary | None = None
    supply: SupplySummary | None = None
    themes: ThemesSummary | None = None
    disclosures: DisclosuresSummary | None = None
    trades: TradesSummary | None = None
    watch_groups: list[WatchGroupMembership]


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


@router.get("/stocks/{symbol}/summary", response_model=StockSummary)
def stock_summary(symbol: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Stored returns, technical indicators, investor supply, themes, disclosures, and user trade history for one stock."""
    stock = db.get(Stock, symbol)
    if stock is None:
        raise ApiError(404, "unknown_symbol", "symbol")
    today = now().astimezone(KST).date()
    bars = stock_report.bars_of(db, symbol, today)
    raw_price = stock_report.price_of(bars)
    raw_market = stock_report.market_of(db, bars)
    raw_tech = technical.of(bars, raw_price)
    raw_supply = stock_report.supply_of(db, symbol, today)
    raw_themes = stock_report.themes_of(db, symbol)
    raw_disclosures = stock_report.disclosures_of(db, symbol, stock.name, today)
    accounts = stock_report.accounts_of(db, user)
    raw_trades = stock_report.trades_of(db, accounts, symbol, today)

    price_model = None
    if raw_price is not None:
        price_model = PriceSummary(
            as_of=raw_price["as_of"],
            bars=raw_price["bars"],
            close_krw=raw_price["close_krw"],
            returns_pct=raw_price["returns_pct"],
            averages={k: (AveragePoint(**v) if v else None) for k, v in raw_price["averages"].items()},
            volatility=VolatilitySummary(**raw_price["volatility"]),
            range_52w=Range52W(**raw_price["range_52w"]),
            turnover=TurnoverSummary(**raw_price["turnover"]),
        )

    market_model = None
    if raw_market is not None:
        market_model = MarketVersusSummary(
            index=raw_market["index"],
            name=raw_market["name"],
            as_of=raw_market["as_of"],
            index_returns_pct=raw_market["index_returns_pct"],
            excess_pct=raw_market["excess_pct"],
        )

    tech_model = None
    if raw_tech is not None:
        cloud = raw_tech.get("cloud")
        rsi = raw_tech.get("rsi")
        macd = raw_tech.get("macd")
        levels = raw_tech.get("levels") or {}
        tech_model = TechnicalSummary(
            order=raw_tech.get("order"),
            cloud=CloudSummary(top_krw=cloud["top_krw"], bottom_krw=cloud["bottom_krw"], position=cloud["position"],
                               gap_pct=cloud.get("gap_pct"), ahead_days=cloud["ahead_days"], ahead=cloud["ahead"]) if cloud else None,
            rsi=RsiSummary(days=rsi["days"], value=rsi["value"], before5=rsi.get("before5"),
                           high=rsi["high"], low=rsi["low"], zone=rsi["zone"],
                           series=[RsiPoint(**p) for p in rsi.get("series", [])]) if rsi else None,
            macd=MacdSummary(value_krw=macd["value_krw"], signal_krw=macd["signal_krw"], hist_krw=macd["hist_krw"],
                             above=macd["above"], cross=MacdCross(**macd["cross"]) if macd.get("cross") else None,
                             series=[MacdPoint(**p) for p in macd.get("series", [])]) if macd else None,
            levels=LevelsSummary(
                above=PriceLevel(**levels["above"]) if levels.get("above") else None,
                below=PriceLevel(**levels["below"]) if levels.get("below") else None,
            ),
        )

    supply_model = None
    if raw_supply is not None:
        supply_model = SupplySummary(
            as_of=raw_supply["as_of"],
            days=raw_supply["days"],
            foreign=SupplySide(**raw_supply["foreign"]),
            institution=SupplySide(**raw_supply["institution"]),
            rows=[SupplyDayRow(**r) for r in raw_supply["rows"][-20:]],
        )

    themes_model = None
    if raw_themes is not None:
        themes_model = ThemesSummary(
            as_of=raw_themes["as_of"],
            day=raw_themes.get("day"),
            count=raw_themes["count"],
            rows=[ThemeEntry(**r) for r in raw_themes["rows"][:12]],
        )

    disclosures_model = None
    if raw_disclosures is not None:
        disclosures_model = DisclosuresSummary(
            as_of=raw_disclosures["as_of"],
            days=raw_disclosures["days"],
            count=raw_disclosures["count"],
            risk_count=len(raw_disclosures["risk"]),
            rows=[DisclosureEntry(rcept_no=r["rcept_no"], date=r["date"], report_nm=r["report_nm"],
                                  filer_name=r["filer_name"], is_risk=r["is_risk"], risk_words=r["risk_words"], url=r["url"])
                  for r in raw_disclosures["rows"][:10]],
        )

    trades_model = None
    if raw_trades is not None:
        trades_model = TradesSummary(
            days=raw_trades["days"],
            count=raw_trades["count"],
            wins=raw_trades["wins"],
            losses=raw_trades["losses"],
            win_rate_pct=raw_trades.get("win_rate_pct"),
            avg_return_pct=raw_trades.get("avg_return_pct"),
            pnl_krw=raw_trades["pnl_krw"],
        )

    memberships = db.execute(
        select(WatchGroup.group_id, WatchGroup.name, WatchItem.registered_price_krw, WatchItem.memo)
        .join(WatchItem, WatchItem.group_id == WatchGroup.group_id)
        .where(WatchGroup.user_id == user.user_id, WatchItem.symbol == symbol)
        .order_by(WatchGroup.sort_order, WatchGroup.group_id)
    ).all()
    watch_groups = [
        WatchGroupMembership(
            group_id=str(g_id),
            name=g_name,
            registered_price_krw=float(reg) if reg is not None else None,
            memo=memo,
        )
        for g_id, g_name, reg, memo in memberships
    ]

    return StockSummary(
        symbol=symbol,
        name=stock.name,
        market=stock.market,
        as_of=today,
        price=price_model,
        market_versus=market_model,
        technical=tech_model,
        supply=supply_model,
        themes=themes_model,
        disclosures=disclosures_model,
        trades=trades_model,
        watch_groups=watch_groups,
    )
