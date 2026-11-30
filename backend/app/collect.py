"""Reads every connected account from its broker: balance, recent orders, realized profit and the stock list.

A systemd timer runs this every five minutes on trading days (deploy/stockpilot-collect.timer), so the records stay
current when nobody opens the screens.

    ./run.sh python -m app.collect            reads only inside the hours below
    ./run.sh python -m app.collect --force    reads now
"""
import argparse
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import sync
from .trading import executor
from .auth import now
from .brokers import BrokerError
from .brokers.base import KST
from .db import session_factory
from .models import Account

# Weekdays from before the first session opens (08:00) to after the last one closes (20:00). Holidays are not known here:
# a read on a holiday finds nothing new and costs a few calls.
FIRST, LAST = time(7, 50), time(20, 10)
# An account read this recently, by a screen or an earlier run, is left alone.
FRESH = timedelta(seconds=60)


def open_at(moment: datetime) -> bool:
    local = moment.astimezone(KST)
    return local.weekday() < 5 and FIRST <= local.time() <= LAST


def collect(db: Session) -> dict[str, int]:
    """One pass over the accounts. An account whose key the broker refused is skipped until the investor checks it again."""
    count = {"read": 0, "failed": 0, "skipped": 0}
    accounts = db.scalars(select(Account).where(Account.connection_status == "connected").order_by(Account.account_id)).all()
    for account in accounts:
        if not account.credential or (account.last_sync_attempt_at and account.last_sync_attempt_at > now() - FRESH):
            count["skipped"] += 1
            continue
        try:
            sync.sync_account(db, account)
            count["read"] += 1
            # Orders of trade plans: settle the ones in doubt and count the fills just read. Nothing is sent from here.
            executor.reconcile(db, account)
            executor.apply_fills(db, account)
        except BrokerError as error:
            # sync_account already stored the failure on the account, where the screens show it. The log names it too.
            db.rollback()
            count["failed"] += 1
            print(f"failed account {account.account_id} {account.broker} {error.code}")
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="read outside trading hours too")
    if not parser.parse_args().force and not open_at(now()):
        print("outside trading hours: nothing read")
        return
    with session_factory()() as db:
        print("accounts", collect(db))


if __name__ == "__main__":
    main()
