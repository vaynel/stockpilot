"""What the order history and the dashboard read: fills, one order, and the figures of a day, a week and a month."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import cashflow, sync
from ..auth import current_user, now
from ..brokers.base import KST
from ..db import get_db
from ..errors import ApiError
from ..market import themes
from ..models import Account, AccountDaily, Fill, JournalDay, Order, RealizedMatch, User, UserSetting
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
    if not order_ids:
        return {}
    return dict(db.execute(select(RealizedMatch.exit_order_id, func.sum(RealizedMatch.net_pnl_krw)).where(RealizedMatch.exit_order_id.in_(order_ids)).group_by(RealizedMatch.exit_order_id)).all())


def fill_row(fill: Fill, alias: dict[int, str], realized: dict[int, Decimal]) -> dict:
    return {"fill_id": str(fill.fill_id), "order_id": str(fill.order_id) if fill.order_id else None, "account_id": str(fill.account_id), "account_alias": alias[fill.account_id],
            "executed_at": fill.executed_at, "symbol": fill.symbol, "name": fill.name or fill.symbol, "side": fill.side, "source": fill.source, "qty": fill.qty,
            "price_krw": fill.price_krw, "amount_krw": fill.amount_krw, "granularity": fill.granularity,
            # Profit closed by this sell, when the sale has been matched to its buys.
            "realized_pnl_krw": realized.get(fill.order_id) if fill.side == "sell" else None}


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
    return {"total": total, "buy_amount_krw": buy, "sell_amount_krw": sell, "fills": [fill_row(f, alias, realized) for f in fills],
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
    }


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
    monday = today - timedelta(days=today.weekday())
    connected = [a.account_id for a in accounts if a.credential] or [0]
    daily = db.execute(select(AccountDaily.trade_date, func.sum(AccountDaily.equity_krw), func.count()).where(AccountDaily.account_id.in_(connected), AccountDaily.trade_date >= monday - timedelta(days=10))
                       .group_by(AccountDaily.trade_date).order_by(AccountDaily.trade_date)).all()
    # A day counts only when every connected account has a row for it, so a missing account does not look like a loss.
    whole = [(d, equity) for d, equity, count in daily if count == len(connected)]
    base_day, base = next(((d, equity) for d, equity in reversed(whole) if d < monday), (None, None))
    moved = cashflow.net_transfers(db, connected, base_day, today) if base_day else {}
    week = []
    for d, equity in whole:
        if d < monday:
            continue
        net = sum((amount for day, amount in moved.items() if day <= d), Decimal(0))
        put_in = base + max(net, Decimal(0)) if base else None
        week.append({"date": d, "equity_krw": equity, "net_transfer_krw": net, "profit_krw": equity - base - net if base else None,
                     "return_pct": round(float((equity - base - net) / put_in * 100), 2) if put_in else None})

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
        "week": {"start": monday, "base_equity_krw": base, "days": week, "goal_pct": goal.weekly_goal_pct if goal else None},
        "month": first.strftime("%Y-%m"), "days": days,
        # The themes that led each day of the month, for the calendar, and the newest day that has any.
        "themes": [{"date": d, "themes": rows} for d, rows in sorted(led.items()) if rows],
        # Until the investor gives the rule for recommending stocks, there are none.
        "recommendations": {"ready": False, "stocks": []},
        "first_month": (db.scalar(select(func.min(Fill.executed_at)).where(Fill.account_id.in_(ids))) or now()).astimezone(KST).strftime("%Y-%m"),
        "recent_fills": [fill_row(f, alias, realized) for f in recent],
    }
