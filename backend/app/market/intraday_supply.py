"""Who bought a stock during the day: Kiwoom's intraday investor chart (ka10064), kept before it is gone.

Kiwoom answers with today only, also after the close, until the next day begins. So a day is secured on that day:

1. After the close (from 15:45), the collector reads every stock the investor follows: held, watched, planned, and the
   stocks of the day's supply ranking. A stock that failed is read again at the next run, until 20:10.
2. A screen that asks for today reads the stock at once when it has nothing yet, or only readings from before the
   last estimate could have come.
3. A day that was not read is not readable any more. The screen then says so and the daily totals stand in.

    ./run.sh python -m app.market.intraday_supply                 # secures today now, whatever the time
    ./run.sh python -m app.market.intraday_supply --symbol 005930 # one stock
"""
import argparse
import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import brokers, sync
from ..auth import now
from ..brokers import BrokerError
from ..brokers.base import KST
from ..db import session_factory
from ..models import Account, IntradayInvestor, MarketDay, OrderIntent, PositionSnapshot, AccountSnapshot, SupplySnapshot, TradePlan, WatchItem
from ..security import decrypt_json

log = logging.getLogger(__name__)
# The last estimate of the day comes at about 14:30. A reading after this time holds the whole day.
FINAL_FROM = time(15, 40)
SECURE_FROM, SECURE_UNTIL = time(15, 45), time(20, 10)
# During the market a stock read this recently is not read again for a screen.
FRESH = timedelta(minutes=10)
# Stocks one run of the collector reads at most. Kiwoom takes about four calls a second.
PER_RUN = 150
AMOUNTS = tuple(brokers.BROKERS["kiwoom"].INVESTORS.values())


def _api(db: Session):
    """The client and token of the first connected Kiwoom account, or None: only Kiwoom has this chart."""
    account = db.scalar(select(Account).where(Account.broker == "kiwoom", Account.connection_status == "connected").order_by(Account.account_id))
    if not account or not account.credential:
        return None
    secret = decrypt_json(account.credential.secret_ciphertext)
    api = brokers.client("kiwoom", account.environment)
    if hasattr(api, "use"):
        api.use(secret)
    return api, sync._token(db, account, secret, api)


def store(db: Session, day: date, symbol: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    # The time of the reading is the app's clock, so that "read after the last estimate" means the same everywhere.
    statement = insert(IntradayInvestor).values([{"trade_date": day, "symbol": symbol, "read_at": now(), **row} for row in rows])
    db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "symbol", "at"], set_={c: statement.excluded[c] for c in (*AMOUNTS, "read_at")}))
    db.commit()
    return len(rows)


def series(db: Session, symbol: str, day: date) -> list[IntradayInvestor]:
    return list(db.scalars(select(IntradayInvestor).where(IntradayInvestor.trade_date == day, IntradayInvestor.symbol == symbol).order_by(IntradayInvestor.at)))


def final(moment: datetime) -> bool:
    return moment.astimezone(KST).time() >= FINAL_FROM


def secured(db: Session, day: date) -> set[str]:
    """Stocks of the day read after the last estimate: nothing more will come for them."""
    after = datetime.combine(day, FINAL_FROM, KST)
    return set(db.scalars(select(IntradayInvestor.symbol).where(IntradayInvestor.trade_date == day, IntradayInvestor.read_at >= after).distinct()))


def read_one(db: Session, symbol: str, day: date, api=None) -> int:
    """Reads one stock of today and stores it. 0 when Kiwoom is not connected or had nothing."""
    pair = api or _api(db)
    if not pair:
        return 0
    client, token = pair
    return store(db, day, symbol, client.intraday_investors(token, symbol))


def ensure(db: Session, symbol: str, day: date, moment: datetime | None = None) -> dict:
    """The day of one stock, read now if it is today and what is stored may be missing a later estimate.

    Returns {"rows", "source", "complete"}: source is kiwoom when there are rows, none otherwise. complete is true
    when the rows hold the whole day. A failure to read leaves what is stored.
    """
    moment = moment or now()
    today = moment.astimezone(KST).date()
    rows = series(db, symbol, day)
    if day == today:
        last = max((r.read_at for r in rows), default=None)
        stale = not rows or (final(moment) and last < datetime.combine(day, FINAL_FROM, KST)) or (not final(moment) and last < moment - FRESH)
        if stale:
            try:
                read_one(db, symbol, day)
            except BrokerError as error:
                db.rollback()
                log.warning("intraday investors of %s were not read: %s", symbol, error.code)
            rows = series(db, symbol, day)
    complete = bool(rows) and (day < today or max(r.read_at for r in rows) >= datetime.combine(day, FINAL_FROM, KST))
    return {"rows": rows, "source": "kiwoom" if rows else "none", "complete": complete}


def targets(db: Session, day: date) -> list[str]:
    """The stocks to secure: held in any account by its newest balance, watched, planned or still open, and those of the day's supply ranking."""
    newest = select(AccountSnapshot.account_id, func.max(AccountSnapshot.as_of).label("as_of")).group_by(AccountSnapshot.account_id).subquery()
    held = select(PositionSnapshot.symbol).join(AccountSnapshot, AccountSnapshot.snapshot_id == PositionSnapshot.snapshot_id) \
        .join(newest, (newest.c.account_id == AccountSnapshot.account_id) & (newest.c.as_of == AccountSnapshot.as_of))
    found: dict[str, None] = {}
    for query in (held, select(WatchItem.symbol), select(TradePlan.symbol).where((TradePlan.trade_date == day) | TradePlan.state.in_(("waiting", "entering", "holding", "exiting"))),
                  select(OrderIntent.symbol).where(func.date(OrderIntent.created_at) == day), select(SupplySnapshot.symbol).where(SupplySnapshot.trade_date == day)):
        for symbol in db.scalars(query):
            if symbol and symbol.isalnum() and len(symbol) == 6:
                found[symbol] = None
    return list(found)


def secure(db: Session, day: date, symbols: list[str], limit: int = PER_RUN) -> dict[str, int]:
    """Reads the stocks of the day not yet read after the last estimate, at most `limit` of them."""
    count = {"read": 0, "failed": 0, "left": 0}
    todo = [s for s in symbols if s not in secured(db, day)]
    pair = _api(db) if todo else None
    if todo and not pair:
        return {**count, "left": len(todo), "no_kiwoom": 1}
    for symbol in todo[:limit]:
        try:
            read_one(db, symbol, day, pair)
            count["read"] += 1
        except BrokerError:
            db.rollback()
            count["failed"] += 1
    count["left"] = max(len(todo) - limit, 0)
    return count


def collect_due(db: Session, moment: datetime) -> dict[str, int] | None:
    """After the close of an open day, secures the stocks of the day. None when it is not the time."""
    local = moment.astimezone(KST)
    known = db.get(MarketDay, local.date())
    if local.weekday() >= 5 or (known and not known.is_open) or not SECURE_FROM <= local.time() <= SECURE_UNTIL:
        return None
    done = secure(db, local.date(), targets(db, local.date()))
    return done if done["read"] or done["failed"] or done.get("no_kiwoom") else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--symbol", help="one stock, now")
    args = parser.parse_args()
    with session_factory()() as db:
        day = now().astimezone(KST).date()
        if args.symbol:
            print(args.symbol, read_one(db, args.symbol, day), "readings")
        else:
            print(secure(db, day, targets(db, day), limit=10_000))


if __name__ == "__main__":
    main()
