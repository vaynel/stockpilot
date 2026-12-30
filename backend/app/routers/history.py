"""What the order history and the dashboard read: fills, one order, and the figures of a day, a week and a month."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import performance, sync
from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..market import themes
from ..trading import reasons
from ..models import Account, Fill, JournalDay, Order, OrderIntent, RealizedMatch, User, UserSetting
from .accounts import owned, portfolio

router = APIRouter()
local = lambda column: func.timezone("Asia/Seoul", column)  # noqa: E731


def user_accounts(db: Session, user: User, account_ids: list[str]) -> list[Account]:
    if account_ids:
        return [owned(db, user, account_id) for account_id in account_ids]
    return list(db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)))


def day_start(day: date) -> datetime:
    return datetime.combine(day, time(), KST)


def realized_by_order(db: Session, order_ids: list[int]) -> dict[int, Decimal]:
    """Profit closed by each sale. The broker reports profit per day and stock, not per order: a sale that was the only
    sale of its stock in its account that day takes that day's figure. Sales that share a day get none of it."""
    if not order_ids:
        return {}
    found = dict(db.execute(select(RealizedMatch.exit_order_id, func.sum(RealizedMatch.net_pnl_krw)).where(RealizedMatch.exit_order_id.in_(order_ids)).group_by(RealizedMatch.exit_order_id)).all())
    rest = db.scalars(select(Order).where(Order.order_id.in_([i for i in order_ids if i not in found]), Order.side == "sell", Order.filled_qty > 0)).all()
    for order in rest:
        day = order.ordered_at.astimezone(KST).date()
        window = (day_start(day), day_start(day + timedelta(days=1)))
        sales = db.scalar(select(func.count()).where(Order.account_id == order.account_id, Order.symbol == order.symbol, Order.side == "sell", Order.filled_qty > 0,
                                                     Order.ordered_at >= window[0], Order.ordered_at < window[1]))
        if sales != 1:
            continue
        figure = db.scalar(select(func.sum(RealizedMatch.net_pnl_krw)).where(RealizedMatch.account_id == order.account_id, RealizedMatch.symbol == order.symbol,
                                                                            RealizedMatch.exit_order_id.is_(None), RealizedMatch.exit_at >= window[0], RealizedMatch.exit_at < window[1]))
        if figure is not None:
            found[order.order_id] = figure
    return found


def intents_by_order(db: Session, order_ids: list[int]) -> dict[int, OrderIntent]:
    """The automatic order behind each broker order. Orders the investor placed by hand have none."""
    if not order_ids:
        return {}
    return {i.order_id: i for i in db.scalars(select(OrderIntent).where(OrderIntent.order_id.in_(order_ids)))}


def fill_row(fill: Fill, alias: dict[int, str], realized: dict[int, Decimal], intents: dict[int, OrderIntent] | None = None) -> dict:
    intent = (intents or {}).get(fill.order_id)
    return {"fill_id": str(fill.fill_id), "order_id": str(fill.order_id) if fill.order_id else None, "account_id": str(fill.account_id), "account_alias": alias[fill.account_id],
            "executed_at": fill.executed_at, "symbol": fill.symbol, "name": fill.name or fill.symbol, "side": fill.side, "source": fill.source, "qty": fill.qty,
            "price_krw": fill.price_krw, "amount_krw": fill.amount_krw, "granularity": fill.granularity,
            # Profit closed by this sell, when the sale has been matched to its buys.
            "realized_pnl_krw": realized.get(fill.order_id) if fill.side == "sell" else None,
            # Why StockPilot placed the order. None for an order placed by hand.
            "reason": reasons.of_intent(intent) if intent else None}


@router.get("/fills")
def list_fills(start: date, end: date, account_ids: list[str] = Query(default=[]), source: str | None = Query(default=None, pattern="^(auto|personal|unknown)$"),
               q: str = "", limit: int = Query(default=500, ge=1, le=2000), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Fills of a period, newest first. The period is whole Korean calendar days, both ends included."""
    if end < start:
        raise ApiError(422, "invalid_period", "end")
    accounts = user_accounts(db, user, account_ids)
    alias = {a.account_id: a.account_alias for a in accounts}
    where = [Fill.account_id.in_(alias or [0]), Fill.executed_at >= day_start(start), Fill.executed_at < day_start(end + timedelta(days=1))]
    if source:
        where.append(Fill.source == source)
    term = q.strip()
    if term:
        where.append(or_(Fill.name.ilike(f"%{term}%"), Fill.symbol.ilike(f"{term}%")))
    total, buy, sell = db.execute(select(func.count(), func.coalesce(func.sum(Fill.amount_krw).filter(Fill.side == "buy"), 0), func.coalesce(func.sum(Fill.amount_krw).filter(Fill.side == "sell"), 0)).where(*where)).one()
    fills = db.scalars(select(Fill).where(*where).order_by(Fill.executed_at.desc(), Fill.fill_id.desc()).limit(limit)).all()
    realized = realized_by_order(db, [f.order_id for f in fills if f.order_id and f.side == "sell"])
    intents = intents_by_order(db, [f.order_id for f in fills if f.order_id])
    return {"total": total, "buy_amount_krw": buy, "sell_amount_krw": sell, "fills": [fill_row(f, alias, realized, intents) for f in fills],
            "accounts": [{"account_id": str(a.account_id), "account_alias": a.account_alias} for a in accounts]}


@router.get("/orders/{order_id}")
def order_detail(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.get(Order, int(order_id)) if order_id.isdigit() else None
    account = db.get(Account, order.account_id) if order else None
    if not order or not account or account.user_id != user.user_id:
        raise ApiError(404, "order_not_found", "order_id")
    fills = db.scalars(select(Fill).where(Fill.order_id == order.order_id).order_by(Fill.executed_at)).all()
    matches = db.scalars(select(RealizedMatch).where(RealizedMatch.exit_order_id == order.order_id).order_by(RealizedMatch.match_id)).all()
    # The broker reports profit per day and stock, not per order. Without a match of its own, a sale shows that day's figure for its stock.
    by_day = False
    if not matches and order.side == "sell" and order.filled_qty:
        day = order.ordered_at.astimezone(KST).date()
        matches = db.scalars(select(RealizedMatch).where(RealizedMatch.account_id == order.account_id, RealizedMatch.symbol == order.symbol, RealizedMatch.exit_order_id.is_(None),
                                                         RealizedMatch.exit_at >= day_start(day), RealizedMatch.exit_at < day_start(day + timedelta(days=1))).order_by(RealizedMatch.match_id)).all()
        by_day = bool(matches)
    intent = intents_by_order(db, [order.order_id]).get(order.order_id)
    return {
        "order_id": str(order.order_id), "account_id": str(account.account_id), "account_alias": account.account_alias, "symbol": order.symbol, "name": order.name or order.symbol,
        "side": order.side, "source": order.source, "origin": order.origin, "channel": order.channel, "status": order.status, "ordered_at": order.ordered_at,
        "order_price_krw": order.order_price_krw, "order_qty": order.order_qty, "filled_qty": order.filled_qty, "avg_fill_price_krw": order.avg_fill_price_krw,
        "open_qty": order.order_qty - order.filled_qty if order.status in ("sent", "acceptance_pending", "accepted", "partially_filled", "cancel_pending") else 0,
        "broker_order_no": order.broker_order_no, "broker_order_date": order.broker_order_date,
        "fills": [{"fill_id": str(f.fill_id), "executed_at": f.executed_at, "qty": f.qty, "price_krw": f.price_krw, "amount_krw": f.amount_krw, "granularity": f.granularity} for f in fills],
        "realized": [{"qty": m.qty, "entry_price_krw": m.entry_price_krw, "exit_price_krw": m.exit_price_krw, "net_pnl_krw": m.net_pnl_krw, "fee_krw": m.fee_krw, "tax_krw": m.tax_krw, "method": m.method} for m in matches],
        "realized_pnl_krw": sum((m.net_pnl_krw for m in matches), Decimal(0)) if matches else None,
        # True when the figures cover every sale of this stock on that day, not this order alone.
        "realized_by_day": by_day,
        # Why StockPilot placed it and the plan it belongs to. Both None for an order placed by hand.
        "reason": reasons.of_intent(intent) if intent else None,
        "plan_id": str(intent.plan_id) if intent else None,
    }


class PerformanceQuery(BaseModel):
    start: date = Field(description="시작일(YYYY-MM-DD). 시작일과 종료일을 포함해 최대 400일까지 조회한다.", examples=["2025-01-07"])
    end: date | None = Field(default=None, description="종료일(YYYY-MM-DD). 생략하면 한국 시각으로 오늘이다.", examples=["2025-01-09"])

    @field_validator("start", "end", mode="before")
    @classmethod
    def calendar_date(cls, value, info: ValidationInfo):
        # A plain Pydantic date also accepts timestamps and midnight datetimes.
        if isinstance(value, str):
            try:
                day = date.fromisoformat(value)
            except ValueError:
                raise ApiError(422, "invalid_input", info.field_name) from None
            if day.isoformat() != value:
                raise ApiError(422, "invalid_input", info.field_name)
            return day
        return value


class PerformanceDay(BaseModel):
    date: date
    equity_krw: Decimal
    net_transfer_krw: Decimal
    profit_krw: Decimal | None
    return_pct: float | None


class AccountPerformance(BaseModel):
    account_id: str
    account_alias: str
    base_equity_krw: Decimal = Field(description="전체와 같은 기준일의 평가자산")
    days: list[PerformanceDay] = Field(description="전체의 `days`와 같은 날짜. 계좌별 손익을 더하면 전체 손익이다.")


class PerformanceResponse(BaseModel):
    start: date
    end: date
    base_date: date | None
    base_equity_krw: Decimal | None
    days: list[PerformanceDay]
    accounts: list[AccountPerformance] = Field(description="연결한 계좌마다의 수익률. 기준일이 없으면 비어 있다.")


@router.get("/performance", response_model=PerformanceResponse)
def period_performance(period: PerformanceQuery = Query(), user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = now().astimezone(KST).date()
    start, end = period.start, period.end or today
    if start > end or end > today:
        raise ApiError(400, "invalid_period", "end")
    if (end - start).days + 1 > 400:
        raise ApiError(400, "period_too_long", "start")

    aliases = dict(db.execute(select(Account.account_id, Account.account_alias).where(Account.user_id == user.user_id, Account.credential.has()).order_by(Account.account_id)).all())
    whole = performance.week(db, list(aliases), start, end)
    return {**whole, "end": end, "accounts": performance.by_account(db, aliases, whole)}


@router.get("/dashboard")
def dashboard(month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The dashboard in one answer. Assets come from connected accounts. Trades and profit come from every account of the user."""
    today = now().astimezone(KST).date()
    accounts = user_accounts(db, user, [])
    alias = {a.account_id: a.account_alias for a in accounts}
    ids = list(alias) or [0]
    assets = portfolio(account_ids=[str(a.account_id) for a in accounts if a.credential], user=user, db=db) if any(a.credential for a in accounts) else None

    first = date.fromisoformat((month or today.strftime("%Y-%m")) + "-01")
    after = (first + timedelta(days=32)).replace(day=1)
    exit_day = func.date(local(RealizedMatch.exit_at))
    profit = {d: (pnl, count) for d, pnl, count in db.execute(
        select(exit_day, func.sum(RealizedMatch.net_pnl_krw), func.count()).where(RealizedMatch.account_id.in_(ids), RealizedMatch.exit_at >= day_start(first), RealizedMatch.exit_at < day_start(after)).group_by(exit_day))}
    fill_day = func.date(local(Fill.executed_at))
    traded = dict(db.execute(select(fill_day, func.count()).where(Fill.account_id.in_(ids), Fill.executed_at >= day_start(first), Fill.executed_at < day_start(after)).group_by(fill_day)).all())
    journals = dict(db.execute(select(JournalDay.trade_date, JournalDay.status).where(JournalDay.user_id == user.user_id, JournalDay.trade_date >= first, JournalDay.trade_date < after)).all())
    # journal is "saved", "draft" or null.
    days = [{"date": d, "realized_pnl_krw": profit[d][0] if d in profit else None, "sell_count": profit[d][1] if d in profit else 0, "fill_count": traded.get(d, 0), "journal": journals.get(d)}
            for d in (first + timedelta(days=n) for n in range((after - first).days)) if d in profit or d in traded or d in journals]

    # This week: Monday to today, against the last recorded day before Monday. Money the investor moved in or out
    # is not profit: it is taken out of the change, and what was moved in is added to the money the change is held against.
    # This week: Monday to today. See performance.week for how transfers are taken out.
    monday = today - timedelta(days=today.weekday())
    connected = {a.account_id: a.account_alias for a in accounts if a.credential}
    this_week = performance.week(db, list(connected), monday, today)
    base, week = this_week["base_equity_krw"], this_week["days"]

    goal = db.get(UserSetting, user.user_id)
    today_pnl, today_sells = db.execute(select(func.coalesce(func.sum(RealizedMatch.net_pnl_krw), 0), func.count()).where(
        RealizedMatch.account_id.in_(ids), RealizedMatch.exit_at >= day_start(today), RealizedMatch.exit_at < day_start(today + timedelta(days=1)))).one()
    recent = db.scalars(select(Fill).where(Fill.account_id.in_(ids)).order_by(Fill.executed_at.desc(), Fill.fill_id.desc()).limit(5)).all()
    realized = realized_by_order(db, [f.order_id for f in recent if f.order_id and f.side == "sell"])
    stock_value = sum((p["value_krw"] for p in assets["positions"]), Decimal(0)) if assets else None
    led = themes.leading_by_day(db, first, after - timedelta(days=1))
    return {
        "today": today, "has_accounts": bool(accounts), "has_connected": assets is not None,
        "as_of": assets["as_of"] if assets else None, "equity_krw": assets["equity_krw"] if assets else None, "cash_krw": assets["cash_krw"] if assets else None,
        "stock_value_krw": stock_value, "positions": assets["positions"] if assets else [],
        "today_realized_pnl_krw": today_pnl, "today_sell_count": today_sells,
        "week": {"start": monday, "base_equity_krw": base, "days": week, "goal_pct": goal.weekly_goal_pct if goal else None,
                 "accounts": performance.by_account(db, connected, this_week)},
        "month": first.strftime("%Y-%m"), "days": days,
        # The themes that led each day of the month, for the calendar, and the newest day that has any.
        "themes": [{"date": d, "themes": rows} for d, rows in sorted(led.items()) if rows],
        "recommendations": themes.recommendations(db, today),
        "first_month": (db.scalar(select(func.min(Fill.executed_at)).where(Fill.account_id.in_(ids))) or now()).astimezone(KST).strftime("%Y-%m"),
        "recent_fills": [fill_row(f, alias, realized, intents_by_order(db, [f.order_id for f in recent if f.order_id])) for f in recent],
    }
