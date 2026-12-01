"""Limits given as a share of the account: the largest order and the budget of an assignment.

An investor may say "30% of the account" in place of an amount. The share is of what the account was worth at its
last reading from the broker (equity). Without a share, and whenever the share can not be worked out, the fixed amount
applies, so an account that never set a share trades exactly as before.
"""
import logging
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import sync
from ..models import AccountRatioLimit, AccountTradingSetting, AssignmentRatioLimit, StrategyAssignment

log = logging.getLogger(__name__)
_failed: list[str] = []


def equity(db: Session, account_id: int) -> Decimal | None:
    snapshot = sync.latest_snapshot(db, account_id)
    return snapshot.equity_krw if snapshot and snapshot.equity_krw and snapshot.equity_krw > 0 else None


def amount_of(base: Decimal, pct: Decimal) -> Decimal:
    """`pct` percent of `base`, in whole won: 30% of 10,000,000 is 3,000,000."""
    return (base * pct / 100).quantize(Decimal(1), rounding=ROUND_DOWN)


def _share(db: Session, statement) -> Decimal | None:
    """A stored share, or nothing. In a savepoint: a database without the tables yet answers as if no share was set."""
    try:
        with db.begin_nested():
            return db.scalar(statement)
    except Exception:  # noqa: BLE001
        if not _failed:  # once a process: this is asked for every order and plan
            log.exception("ratio limits could not be read: the fixed amounts apply")
            _failed.append("ratio")
        return None


def max_order_pct(db: Session, account_id: int) -> Decimal | None:
    return _share(db, select(AccountRatioLimit.max_order_pct).where(AccountRatioLimit.account_id == account_id))


def budget_pct(db: Session, assignment_id: int) -> Decimal | None:
    return _share(db, select(AssignmentRatioLimit.budget_pct).where(AssignmentRatioLimit.assignment_id == assignment_id))


def max_order(db: Session, setting: AccountTradingSetting) -> Decimal:
    """The largest amount of one order of the account, in won."""
    pct = max_order_pct(db, setting.account_id)
    base = equity(db, setting.account_id) if pct is not None else None
    return amount_of(base, pct) if base is not None else setting.max_order_krw


def budget(db: Session, assignment: StrategyAssignment) -> Decimal:
    """The budget of the assignment, in won."""
    pct = budget_pct(db, assignment.assignment_id)
    base = equity(db, assignment.account_id) if pct is not None else None
    return amount_of(base, pct) if base is not None else assignment.budget_krw
