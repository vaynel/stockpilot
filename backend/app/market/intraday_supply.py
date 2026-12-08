"""Who bought a stock during the day, kept before the brokers stop giving it.

Two readings of the day, both given for today only:

- The exchange's running estimate of foreigners and institutions, from Korea Investment (HHPTJ04160200, five times a
  day, shares). It is the same estimate as the supply ranking and its direction agrees with the close. This is the
  reading the screens use.
- Kiwoom's intraday chart (ka10064), for the parts of the institutions: trusts, pension funds and the others, in
  million won. Its institutions agree with the estimate. Its foreigners do not, and are not shown.

A day is secured on that day:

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
from ..models import Account, AccountSnapshot, IntradayEstimate, IntradayInvestor, InvestorDaily, MarketDay, OrderIntent, PositionSnapshot, SupplySnapshot, TradePlan, WatchItem
from ..security import decrypt_json
from . import feed

log = logging.getLogger(__name__)
# The last estimate of the day comes at about 14:30. A reading after this time holds the whole day.
FINAL_FROM = time(15, 40)
SECURE_FROM, SECURE_UNTIL = time(15, 45), time(20, 10)
# During the market a stock read this recently is not read again for a screen.
FRESH = timedelta(minutes=10)
# Stocks one run of the collector reads at most. Each stock is two calls, one to each broker.
PER_RUN = 150
AMOUNTS = tuple(brokers.BROKERS["kiwoom"].INVESTORS.values())


class Readers:
    """The two clients with their tokens, found once for a run. Either may be missing."""

    def __init__(self, db: Session):
        self.estimate = feed.quote_api(db, "investor_estimate")
        self.parts = _kiwoom(db)


def _kiwoom(db: Session):
    """The client and token of the first connected Kiwoom account, or None: only Kiwoom has the intraday chart."""
    account = db.scalar(select(Account).where(Account.broker == "kiwoom", Account.connection_status == "connected").order_by(Account.account_id))
    if not account or not account.credential:
        return None
    secret = decrypt_json(account.credential.secret_ciphertext)
    api = brokers.client("kiwoom", account.environment)
    if hasattr(api, "use"):
        api.use(secret)
    return api, sync._token(db, account, secret, api)


def _upsert(db: Session, model, columns: tuple[str, ...], day: date, symbol: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    # The time of the reading is the app's clock, so that "read after the last estimate" means the same everywhere.
    statement = insert(model).values([{"trade_date": day, "symbol": symbol, "read_at": now(), **row} for row in rows])
    db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "symbol", "at"], set_={c: statement.excluded[c] for c in (*columns, "read_at")}))
    db.commit()
    return len(rows)


def estimates(db: Session, symbol: str, day: date) -> list[IntradayEstimate]:
    return list(db.scalars(select(IntradayEstimate).where(IntradayEstimate.trade_date == day, IntradayEstimate.symbol == symbol).order_by(IntradayEstimate.at)))


def parts(db: Session, symbol: str, day: date) -> list[IntradayInvestor]:
    return list(db.scalars(select(IntradayInvestor).where(IntradayInvestor.trade_date == day, IntradayInvestor.symbol == symbol).order_by(IntradayInvestor.at)))


def final(moment: datetime) -> bool:
    return moment.astimezone(KST).time() >= FINAL_FROM


def secured(db: Session, day: date) -> set[str]:
    """Stocks of the day whose estimate was read after the last one was published: nothing more will come for them."""
    after = datetime.combine(day, FINAL_FROM, KST)
    return set(db.scalars(select(IntradayEstimate.symbol).where(IntradayEstimate.trade_date == day, IntradayEstimate.read_at >= after).distinct()))


def read_one(db: Session, symbol: str, day: date, readers: Readers | None = None) -> int:
    """Reads one stock of today from both brokers and stores it. Returns the number of estimates stored.

    The parts from Kiwoom are an extra: a failure there is logged and the estimate is kept.
    """
    readers = readers or Readers(db)
    stored = 0
    if readers.estimate:
        client, token = readers.estimate
        stored = _upsert(db, IntradayEstimate, ("foreign_qty", "institution_qty"), day, symbol, client.investor_estimate(token, symbol))
    if readers.parts:
        client, token = readers.parts
        try:
            _upsert(db, IntradayInvestor, AMOUNTS, day, symbol, client.intraday_investors(token, symbol))
        except BrokerError as error:
            db.rollback()
            log.warning("parts of the institutions of %s were not read: %s", symbol, error.code)
    return stored


def ensure(db: Session, symbol: str, day: date, moment: datetime | None = None) -> dict:
    """The day of one stock, read now if it is today and what is stored may be missing a later estimate.

    Returns {"estimates", "parts", "complete"}. complete is true when the estimates hold the whole day. A failure to
    read leaves what is stored.
    """
    moment = moment or now()
    today = moment.astimezone(KST).date()
    rows = estimates(db, symbol, day)
    if day == today:
        last = max((r.read_at for r in rows), default=None)
        stale = not rows or (final(moment) and last < datetime.combine(day, FINAL_FROM, KST)) or (not final(moment) and last < moment - FRESH)
        if stale:
            try:
                read_one(db, symbol, day)
            except BrokerError as error:
                db.rollback()
                log.warning("the estimate of %s was not read: %s", symbol, error.code)
            rows = estimates(db, symbol, day)
    complete = bool(rows) and (day < today or max(r.read_at for r in rows) >= datetime.combine(day, FINAL_FROM, KST))
    return {"estimates": rows, "parts": parts(db, symbol, day), "complete": complete}


def day_of(db: Session, symbol: str, day: date, moment: datetime | None = None) -> dict:
    """The day of one stock as the screens show it: the estimates, the parts of the institutions, the day's totals.

    Without an estimate of its own, the stock's rows of the supply ranking stand in for the times it was ranked.
    source is kis_estimate, kis_ranking or none, and note says what is missing.
    """
    moment = moment or now()
    today = moment.astimezone(KST).date()
    found = ensure(db, symbol, day, moment)
    source, note, complete = "kis_estimate", None, found["complete"]
    points = [{"at": r.at, "foreign_qty": r.foreign_qty, "institution_qty": r.institution_qty} for r in found["estimates"]]
    if not points:
        ranked = list(db.scalars(select(SupplySnapshot).where(SupplySnapshot.trade_date == day, SupplySnapshot.symbol == symbol).order_by(SupplySnapshot.slot)))
        if ranked:
            source, complete = "kis_ranking", day < today
            points = [{"at": r.slot, "foreign_qty": r.foreign_qty, "institution_qty": r.institution_qty} for r in ranked]
            note = "종목별 추정을 받아 두지 못해, 그 시각 순위에 들었을 때의 같은 추정을 씁니다. 순위에 들지 않은 시각은 빠져 있습니다."
        else:
            source = "none"
            note = "그날 장중 수급을 받아 두지 못했습니다. 증권사가 지난 날의 장중 추정을 주지 않아 다시 받을 수 없습니다." if day < today else "증권사 계좌가 연결돼 있지 않거나 아직 추정이 없습니다."
    total = db.get(InvestorDaily, (day, symbol))
    return {"day": day, "source": source, "complete": complete, "points": points,
            "institution_parts": [{"at": r.at, **{c: getattr(r, c) for c in AMOUNTS}} for r in found["parts"]],
            "day_total": {"foreign_qty": total.foreign_qty, "institution_qty": total.institution_qty, "foreign_mkrw": total.foreign_mkrw, "institution_mkrw": total.institution_mkrw} if total else None,
            "note": note}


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
    if not todo:
        return count
    readers = Readers(db)
    if not readers.estimate:
        return {**count, "left": len(todo), "no_broker": 1}
    for symbol in todo[:limit]:
        try:
            read_one(db, symbol, day, readers)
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
    return done if done["read"] or done["failed"] or done.get("no_broker") else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--symbol", help="one stock, now")
    args = parser.parse_args()
    with session_factory()() as db:
        day = now().astimezone(KST).date()
        if args.symbol:
            print(args.symbol, read_one(db, args.symbol, day), "estimates")
        else:
            print(secure(db, day, targets(db, day), limit=10_000))


if __name__ == "__main__":
    main()
