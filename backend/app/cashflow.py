"""Deposits and withdrawals: read from the broker where it lists them, entered by hand where it does not.

    ./run.sh python -m app.cashflow --days 1095   # reads the last three years again, a year at a time

A transfer by the investor is not profit. The return of a period takes transfers out: see `net_transfers`.
Kiwoom lists them (kt00015). Korea Investment has no such list in its open API, so its rows are entered by hand.
"""
import argparse
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import brokers, sync
from .auth import now
from .brokers import BrokerError
from .brokers.base import KST
from .db import session_factory
from .models import Account, CashFlow
from .security import decrypt_json

# Words in the broker's remark that mark money the holdings or the broker paid. Everything else is the investor's transfer.
INCOME_WORDS = ("배당", "이자", "이용료", "수수료", "분배금", "환급", "유상", "권리")
# Read again each evening: a row can appear a day or two after its date.
LOOKBACK_DAYS = 14
READ_FROM = "18:00"
# The broker answers a year at most.
WINDOW_DAYS = 360


def category_of(remark: str) -> str:
    return "income" if any(word in remark for word in INCOME_WORDS) else "transfer"


def collect(db: Session, account: Account, start: date, end: date) -> int:
    """Reads the range from the account's broker and stores what is new. 0 for a broker that has no list."""
    api = brokers.client(account.broker, account.environment)
    if not hasattr(api, "cash_flows") or not account.credential:
        return 0
    token = sync._token(db, account, decrypt_json(account.credential.secret_ciphertext), api)
    rows, first = [], start
    while first <= end:
        last = min(first + timedelta(days=WINDOW_DAYS), end)
        rows += api.cash_flows(token, first, last)
        first = last + timedelta(days=1)
    if not rows:
        return 0
    statement = insert(CashFlow).values([{"account_id": account.account_id, "flow_date": r.day, "direction": r.direction, "category": category_of(r.remark), "amount_krw": r.amount_krw,
                                          "remark": r.remark, "source": account.broker, "broker_ref": r.ref} for r in rows])
    made = db.execute(statement.on_conflict_do_nothing(constraint="uq_cash_flows_broker_ref").returning(CashFlow.flow_id)).all()
    db.commit()
    return len(made)


def collect_due(db: Session, moment: datetime) -> int:
    """Each evening, the last two weeks of every connected account whose broker lists its transfers."""
    local = moment.astimezone(KST)
    if local.strftime("%H:%M") < READ_FROM:
        return 0
    made = 0
    for account in db.scalars(select(Account).where(Account.connection_status == "connected")):
        # Once a day an account: a row of today marks that the evening's reading was done, even when it found nothing.
        if _read_today.get(account.account_id) == local.date():
            continue
        try:
            made += collect(db, account, local.date() - timedelta(days=LOOKBACK_DAYS), local.date())
            _read_today[account.account_id] = local.date()
        except BrokerError:
            db.rollback()
    return made


_read_today: dict[int, date] = {}


def net_transfers(db: Session, account_ids: list[int], after: date, until: date) -> dict[date, Decimal]:
    """Money the investor moved in, minus what was moved out, by day, for the days after `after` up to `until`. Income is not counted: it is profit."""
    signed = func.sum(case((CashFlow.direction == "in", CashFlow.amount_krw), else_=-CashFlow.amount_krw))
    rows = db.execute(select(CashFlow.flow_date, signed).where(CashFlow.account_id.in_(account_ids or [0]), CashFlow.category == "transfer", CashFlow.flow_date > after, CashFlow.flow_date <= until)
                      .group_by(CashFlow.flow_date)).all()
    return {day: Decimal(total) for day, total in rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=LOOKBACK_DAYS, help="how many days back to read")
    days = parser.parse_args().days
    with session_factory()() as db:
        today = now().astimezone(KST).date()
        for account in db.scalars(select(Account).where(Account.connection_status == "connected").order_by(Account.account_id)):
            try:
                print(account.broker, "new rows", collect(db, account, today - timedelta(days=days), today))
            except BrokerError as error:
                db.rollback()
                print(account.broker, "failed", error.code)


if __name__ == "__main__":
    main()
