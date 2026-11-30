"""Themes of the day: how each of the broker's themes moved, read twice a day and kept raw.

    ./run.sh python -m app.market.themes           # reads the slot that is due now, if any
    ./run.sh python -m app.market.themes --close   # reads now as the close of today

Which themes "led" a day is decided when the rows are read back (`leading`), by one rule for every day. The rule can
change later without collecting anything again.
"""
import argparse
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import brokers, sync
from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import Account, MarketDay, ThemeDay
from ..security import decrypt_json

# 0930 is read from 09:30 for a quarter of an hour. close is read any time after the market has closed.
EARLY = ("09:30", "09:45")
CLOSE_FROM = "15:45"
# A leading theme has at least this many stocks, and at least this share of them rose.
MIN_STOCKS = 5
MIN_RISING = 0.6


def read(db: Session) -> list[dict]:
    """Every theme from Kiwoom, ranked by the change of the day. Empty without a connected Kiwoom account."""
    account = db.scalar(select(Account).where(Account.broker == "kiwoom", Account.connection_status == "connected").order_by(Account.account_id))
    if not account or not account.credential:
        return []
    secret = decrypt_json(account.credential.secret_ciphertext)
    api = brokers.client("kiwoom", account.environment)
    return api.themes(sync._token(db, account, secret, api))


def store(db: Session, day: date, slot: str, rows: list[dict], source: str = "kiwoom") -> int:
    if rows:
        statement = insert(ThemeDay).values([{"trade_date": day, "slot": slot, "source": source, **row} for row in rows])
        db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "slot", "theme_code"], set_={
            c: statement.excluded[c] for c in ("name", "stock_count", "rising_count", "falling_count", "change_pct", "period_return_pct", "main_stocks", "source")}))
        db.commit()
    return len(rows)


def due_slot(db: Session, moment: datetime) -> str | None:
    local = moment.astimezone(KST)
    clock = local.strftime("%H:%M")
    known = db.get(MarketDay, local.date())
    if local.weekday() >= 5 or (known and not known.is_open):
        return None
    slot = "0930" if EARLY[0] <= clock < EARLY[1] else "close" if clock >= CLOSE_FROM else None
    if slot and db.scalar(select(func.count()).select_from(ThemeDay).where(ThemeDay.trade_date == local.date(), ThemeDay.slot == slot)):
        return None
    return slot


def collect_due(db: Session, moment: datetime) -> int:
    slot = due_slot(db, moment)
    if not slot:
        return 0
    try:
        return store(db, moment.astimezone(KST).date(), slot, read(db))
    except BrokerError:
        db.rollback()
        return 0


def leading(rows: list[ThemeDay], top: int = 3) -> list[dict]:
    """The themes that led: broad enough, most of their stocks up, ordered by how far they rose."""
    good = [r for r in rows if r.stock_count >= MIN_STOCKS and r.rising_count >= r.stock_count * MIN_RISING and r.change_pct > 0]
    return [{"theme_code": r.theme_code, "name": r.name, "change_pct": r.change_pct, "stock_count": r.stock_count, "rising_count": r.rising_count, "main_stocks": r.main_stocks}
            for r in sorted(good, key=lambda r: r.change_pct, reverse=True)[:top]]


def leading_by_day(db: Session, start: date, end: date, top: int = 3) -> dict[date, list[dict]]:
    """The leading themes of each day in the range, from the close of the day. A day without a close reading uses its 0930 one."""
    by: dict[tuple[date, str], list[ThemeDay]] = {}
    for row in db.scalars(select(ThemeDay).where(ThemeDay.trade_date >= start, ThemeDay.trade_date <= end)):
        by.setdefault((row.trade_date, row.slot), []).append(row)
    days = {day for day, _ in by}
    return {day: leading(by.get((day, "close")) or by.get((day, "0930"), []), top) for day in days}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--close", action="store_true", help="read now as the close of today")
    forced = parser.parse_args().close
    with session_factory()() as db:
        moment = now()
        print("themes", store(db, moment.astimezone(KST).date(), "close", read(db)) if forced else collect_due(db, moment))


if __name__ == "__main__":
    main()
