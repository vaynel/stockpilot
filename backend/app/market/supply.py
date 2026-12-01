"""Collects what foreigners and institutions bought, several times a day.

The broker publishes a running estimate of the day a few times: about 09:30, 10:00, 11:20, 13:20 and 14:30. A few
minutes after each, and once near the close, the top stocks of both markets are read and stored as they were. Nothing
is derived here. A strategy that wants "stocks both bought by 10:05" reads the 1005 rows, and a backtest of it can use
exactly what was known at that time.

The watcher calls `collect_due` every round.

    ./run.sh python -m app.market.supply            # reads the slot that is due now, if any
"""
import argparse
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import SupplySnapshot
from . import feed

SLOTS = ("0935", "1005", "1125", "1325", "1435", "1535")
MARKETS = ("0001", "1001")  # KOSPI, KOSDAQ
WHO = ("0", "1", "2")  # both together, foreigners, institutions
# A slot is read within this many minutes of its time. Later than that the numbers belong to a later moment.
LATE = 20


def due_slot(db: Session, moment: datetime) -> str | None:
    """The newest slot whose time has come, if it was not read yet and is not too late."""
    local = moment.astimezone(KST)
    clock = local.hour * 60 + local.minute
    passed = [s for s in SLOTS if 0 <= clock - (int(s[:2]) * 60 + int(s[2:])) <= LATE]
    if local.weekday() >= 5 or not passed:
        return None
    slot = passed[-1]
    done = db.scalar(select(func.count()).select_from(SupplySnapshot).where(SupplySnapshot.trade_date == local.date(), SupplySnapshot.slot == slot))
    return None if done else slot


def read(db: Session, moment: datetime, slot: str) -> int:
    """Reads every ranking once and stores the stocks under `slot`. Returns how many stocks were stored."""
    quotes = feed.quote_api(db, "supply_ranking")
    if not quotes:
        return 0
    api, token = quotes
    rows: dict[str, dict] = {}
    for market in MARKETS:
        for who in WHO:
            try:
                for row in api.supply_ranking(token, market, who):
                    rows[row["symbol"]] = row
            except BrokerError:
                continue  # The other rankings still count. A slot with no rows at all is tried again next round.
    day = moment.astimezone(KST).date()
    if rows:
        db.execute(insert(SupplySnapshot).values([{"trade_date": day, "slot": slot, "taken_at": moment, **row} for row in rows.values()]).on_conflict_do_nothing())
        db.commit()
    return len(rows)


def collect_due(db: Session, moment: datetime) -> int:
    slot = due_slot(db, moment)
    return read(db, moment, slot) if slot else 0


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    with session_factory()() as db:
        print("stocks", collect_due(db, now()))


if __name__ == "__main__":
    main()
