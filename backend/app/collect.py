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

from . import cashflow, notify, sync
from .market import daily, disclosures, investors, themes, series
from .reports import checks
from .trading import executor, planner
from .auth import now
from .brokers import BrokerError
from .brokers.base import KST
from .db import session_factory
from .models import Account, NotificationChannel

# Weekdays from before the first session opens (08:00) to after the last one closes (20:00). Holidays are not known here:
# a read on a holiday finds nothing new and costs a few calls.
FIRST, LAST = time(7, 50), time(20, 10)
# An account read this recently, by a screen or an earlier run, is left alone.
FRESH = timedelta(seconds=60)
# The watcher works in these hours on weekdays and finishes a round every minute. Quiet for longer than this, it has stopped.
WATCH_FIRST, WATCH_LAST = time(9, 0), time(15, 40)
WATCH_QUIET = timedelta(minutes=3)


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


def check_watcher(db: Session, moment: datetime) -> bool:
    """Stores a notification when the watcher has stopped during the market. One per stop, however long it lasts."""
    local = moment.astimezone(KST)
    if local.weekday() >= 5 or not WATCH_FIRST <= local.time() <= WATCH_LAST:
        return False
    seen = executor.control(db).watcher_seen_at
    if seen and moment - seen <= WATCH_QUIET:
        db.commit()
        return False
    last = seen.astimezone(KST).strftime("%m월 %d일 %H:%M") if seen else "없음"
    for user_id in set(db.scalars(select(NotificationChannel.user_id).where(NotificationChannel.enabled))):
        notify.emit(db, user_id, "watcher_stalled", f"감시 프로세스가 멈췄습니다. 마지막 실행 {last}. 보유 중인 계획의 손절과 청산이 돌지 않습니다. 서버에서 stockpilot-trader 서비스를 확인하세요.",
                    dedupe=f"watcher_stalled:{user_id}:{seen.isoformat() if seen else local.date().isoformat()}")
    db.commit()
    return True


def report_failure(job: str, error: Exception) -> None:
    sqlstate = getattr(getattr(error, "orig", None), "sqlstate", None)
    print(job, type(error).__name__, *(["sqlstate", sqlstate] if sqlstate else []))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="read outside trading hours too")
    if not parser.parse_args().force and not open_at(now()):
        print("outside trading hours: nothing read")
        return
    with session_factory()() as db:
        print("accounts", collect(db))
        if check_watcher(db, now()):
            print("watcher stalled")
        print("notifications", notify.deliver(db))
        try:
            themes_read = themes.collect_due(db, now())
            if themes_read:
                print("themes", themes_read)
        except Exception as error:  # noqa: BLE001  research data must not fail the collection of accounts
            db.rollback()
            report_failure("themes failed", error)
        for name, job in (("daily bars", daily.collect_due), ("cash flows", cashflow.collect_due), ("market series", series.collect_due)):
            try:
                done = job(db, now())
                if done:
                    print(name, done)
            except Exception as error:  # noqa: BLE001  one job must not fail the collection of accounts
                db.rollback()
                report_failure(f"{name} failed", error)
        try:  # filings of the held and watched stocks: a stock is asked again six hours after its last reading
            filed = disclosures.collect_due(db, now())
            if filed and (filed["read"] or filed["failed"]):
                print("disclosures", {name: len(value) if name == "new_risk" else value for name, value in filed.items()})
        except Exception as error:  # noqa: BLE001  research data must not fail the collection of accounts
            db.rollback()
            report_failure("disclosures failed", error)
        try:  # conditions of stock reports whose day has come. On a database without the table yet this fails and the run goes on.
            judged = checks.judge_due(db)
            if judged:
                print("report checks", judged)
        except Exception as error:  # noqa: BLE001  research data must not fail the collection of accounts
            db.rollback()
            report_failure("report checks failed", error)
        try:  # the record of passed-over candidates is kept for a while and then goes
            pruned = planner.prune_skips(db, now().astimezone(KST).date())
            if pruned:
                print("old skipped candidates removed", pruned)
        except Exception as error:  # noqa: BLE001  housekeeping must not fail the collection of accounts
            db.rollback()
            report_failure("skipped candidates not pruned", error)
        try:
            read = investors.collect_due(db, now())
            if read:
                print("investor daily", read)
        except Exception as error:  # noqa: BLE001  research data must not fail the collection of accounts
            db.rollback()
            report_failure("investor daily failed", error)


if __name__ == "__main__":
    main()
