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
from .market import daily, disclosures, intraday_supply, investors, open_money, public_offers, themes, series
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
            # A guard over shares bought by hand takes in what was bought or sold by hand since.
            executor.follow_own_holdings(db, account)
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
        failed = run_jobs(db)
    if failed:
        raise SystemExit(1)


def run_jobs(db: Session) -> bool:
    jobs = (
        ("accounts", lambda: collect(db)),
        ("watcher stalled", lambda: check_watcher(db, now())),
        # Before the sending: a stock listed today should be sold at the opening price, so its message must go out before nine.
        ("public offers", lambda: public_offers.tell_due(db, now())),
        ("notifications", lambda: notify.deliver(db)),
        ("themes", lambda: themes.collect_due(db, now())),
        ("daily bars", lambda: daily.collect_due(db, now())),
        ("first half hours", lambda: open_money.collect_due(db, now())),
        ("cash flows", lambda: cashflow.collect_due(db, now())),
        ("market series", lambda: series.collect_due(db, now())),
        ("disclosures", lambda: disclosures.collect_due(db, now())),
        ("report checks", lambda: checks.judge_due(db)),
        ("old skipped candidates removed", lambda: planner.prune_skips(db, now().astimezone(KST).date())),
        ("investor daily", lambda: investors.collect_due(db, now())),
        # Kiwoom gives the intraday investors of today only: the stocks the investor follows are read after the close.
        ("intraday investors", lambda: intraday_supply.collect_due(db, now())),
    )
    failed = False
    for name, run in jobs:
        try:
            result = run()
            if isinstance(result, dict) and result.get("failed") and name != "accounts":
                failed = True
            if name == "disclosures" and result:
                result = {key: result[key] for key in ("read", "failed")}
            if result:
                print(name, result)
        except Exception as error:
            db.rollback()
            report_failure(f"{name} failed", error)
            failed = True
    return failed


if __name__ == "__main__":
    main()
