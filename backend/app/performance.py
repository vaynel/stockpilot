"""The return of a week, with the money the investor moved in or out taken out of it."""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import cashflow
from .models import AccountDaily


def week(db: Session, account_ids: list[int], monday: date, until: date) -> dict:
    """Monday to `until`, against the last recorded day before Monday.

    A transfer is not profit: it is taken out of the change, and what was moved in is added to the money the change
    is held against. A day counts only when every account has a row for it, so a missing account does not look like a loss.
    """
    ids = account_ids or [0]
    daily = db.execute(select(AccountDaily.trade_date, func.sum(AccountDaily.equity_krw), func.count())
                       .where(AccountDaily.account_id.in_(ids), AccountDaily.trade_date >= monday - timedelta(days=10), AccountDaily.trade_date <= until)
                       .group_by(AccountDaily.trade_date).order_by(AccountDaily.trade_date)).all()
    whole = [(d, equity) for d, equity, count in daily if count == len(ids)]
    base_day, base = next(((d, equity) for d, equity in reversed(whole) if d < monday), (None, None))
    moved = cashflow.net_transfers(db, ids, base_day, until) if base_day else {}
    days = []
    for d, equity in whole:
        if d < monday:
            continue
        net = sum((amount for day, amount in moved.items() if day <= d), Decimal(0))
        put_in = base + max(net, Decimal(0)) if base else None
        days.append({"date": d, "equity_krw": equity, "net_transfer_krw": net, "profit_krw": equity - base - net if base else None,
                     "return_pct": round(float((equity - base - net) / put_in * 100), 2) if put_in else None})
    return {"start": monday, "base_date": base_day, "base_equity_krw": base, "days": days}
