"""Minute bars from the broker into Elasticsearch, in the documents the backtest reads.

    ./run.sh python -m app.market.feed --backfill 5     # the last 5 days of every stock in a watch group
    ./run.sh python -m app.market.feed --wide           # today, for every other stock that has bars
    ./run.sh python -m app.market.feed --wide 2026-11-27 2026-11-30

The running day of the watch groups is collected by the watcher (app/trading/watcher.py). `--backfill` fills days it
missed. The other stocks, about nine hundred, are read once a day after the close by `--wide`
(deploy/stockpilot-widefill.timer): the wide backtests and the wide assignments need their daily bars the next morning.
"""
import argparse
import itertools
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import brokers, sync
from ..brokers import BrokerError
from ..brokers.base import KST
from ..config import settings
from ..db import session_factory
from ..models import Account, WatchItem
from ..security import decrypt_json
from . import bars, daily

Bar = tuple  # (YYYYMMDD, HHMM, open, high, low, close, volume)


# Counts the calls handed out, so that the next one starts at the next account.
_turn = itertools.count()


class Quotes:
    """The connected accounts that can answer one kind of quote call, taken in turn.

    Every broker counts calls per account, so the load is spread over all of them and no single account carries it.
    A call an account can not answer is tried at the next one.
    """

    def __init__(self, db: Session, need: str):
        self.members: list[tuple] = []
        for account in db.scalars(select(Account).where(Account.connection_status == "connected").order_by(Account.account_id)):
            if not account.credential or not hasattr(brokers.BROKERS[account.broker], need):
                continue
            secret = decrypt_json(account.credential.secret_ciphertext)
            api = brokers.client(account.broker, account.environment)
            api.use(secret)
            try:
                self.members.append((api, sync._token(db, account, secret, api)))
            except BrokerError:
                continue  # An account whose token can not be had now answers nothing. The others carry on.

    def __bool__(self) -> bool:
        return bool(self.members)

    def pick(self) -> tuple:
        return self.members[next(_turn) % len(self.members)]

    def call(self, ask):
        """`ask(api, token)` at the account whose turn it is, then at the others when it fails. Raises the last failure."""
        start = next(_turn)
        for n in range(len(self.members)):
            try:
                return ask(*self.members[(start + n) % len(self.members)])
            except BrokerError as error:
                failed = error
        raise failed if self.members else BrokerError("broker_unavailable", "no account can read quotes")


def quote_api(db: Session, need: str = "minute_bars"):
    """A broker client that can answer `need`, with a token: the connected accounts in turn. None when there is none."""
    found = Quotes(db, need)
    return found.pick() if found else None


def prices(db: Session, symbols: list[str]) -> dict[str, dict]:
    """The running day of many stocks: the list is cut into parts and each part goes to the next account."""
    pool = Quotes(db, "prices")
    found: dict[str, dict] = {}
    if not pool or not symbols:
        return found
    size = max(1, -(-len(symbols) // len(pool.members)))
    for start in range(0, len(symbols), size):
        part = symbols[start: start + size]
        found.update(pool.call(lambda api, token: api.prices(token, part)))
    return found


def store(rows: dict[str, list[Bar]], client: httpx.Client | None = None) -> int:
    """Writes bars by their own id, so a bar written twice is one document. Returns how many were sent."""
    lines = []
    for symbol, bars in rows.items():
        for day, clock, open_, high, low, close, volume in bars:
            stamp = day + clock
            lines.append(json.dumps({"index": {"_index": f"myfin-ohlcv-min-{day[:6]}", "_id": f"{symbol}:{stamp}"}}))
            lines.append(json.dumps({"@timestamp": f"{day[:4]}-{day[4:6]}-{day[6:]}T{clock[:2]}:{clock[2:]}:00+09:00", "ticker": symbol, "trade_date": day, "bar_time": clock, "datetime": stamp,
                                     "open": open_, "high": high, "low": low, "close": close, "volume": volume, "interval": 1, "source": "kis"}))
    if not lines:
        return 0
    own = client is None
    client = client or httpx.Client(base_url=settings().elasticsearch_url, timeout=60)
    try:
        response = client.post("/_bulk", content="\n".join(lines) + "\n", headers={"content-type": "application/x-ndjson"})
        response.raise_for_status()
        if response.json().get("errors"):
            raise RuntimeError("elasticsearch refused some bars")
    finally:
        if own:
            client.close()
    return len(lines) // 2


def day_of(api, token: str, symbol: str, day: date, until: str = "153000") -> list[Bar]:
    """Every bar of one past or running day up to a time, read 120 at a time from the end."""
    if hasattr(api, "day_bars"):
        return api.day_bars(token, symbol, day, until)  # Kiwoom gives the whole day at once.
    found: dict[str, Bar] = {}
    cursor = until
    for _ in range(5):
        page = api.minute_bars_of(token, symbol, day, cursor)
        new = [b for b in page if b[1] not in found]
        if not new:
            break
        found.update({b[1]: b for b in new})
        first = min(b[1] for b in page)
        if first <= "0900":
            break
        cursor = (datetime.strptime(first, "%H%M") - timedelta(minutes=1)).strftime("%H%M") + "00"
    return [found[k] for k in sorted(found)]


def watch_symbols(db: Session) -> list[str]:
    return sorted(set(db.scalars(select(WatchItem.symbol))))


def backfill(db: Session, days: int) -> dict[str, int]:
    pool = Quotes(db, "minute_bars")
    if not pool:
        raise SystemExit("no connected account to read quotes with")
    today = datetime.now(KST).date()
    wanted = [today - timedelta(days=n) for n in range(days) if (today - timedelta(days=n)).weekday() < 5]
    count = {"symbols": 0, "bars": 0, "failed": 0}
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
        for symbol in watch_symbols(db):
            try:
                rows = pool.call(lambda api, token: [bar for day in wanted for bar in day_of(api, token, symbol, day)])
            except BrokerError:
                count["failed"] += 1
                continue
            count["bars"] += store({symbol: rows}, client)
            count["symbols"] += 1
    return count


def forget_cached(symbol: str, days: list[date]) -> None:
    """Removes the cached months of a symbol that just got new bars. A finished month is cached once and never read again otherwise."""
    for month in {day.strftime("%Y%m") for day in days}:
        (Path(settings().bar_cache_dir) / month / f"{symbol}.npy").unlink(missing_ok=True)


def fill_wide(db: Session, days: list[date]) -> dict[str, int]:
    """Reads the given days for every stock that has bars and is in no watch group, then builds their daily bars."""
    pool = Quotes(db, "minute_bars")
    if not pool:
        raise SystemExit("no connected account to read quotes with")
    watched = set(watch_symbols(db))
    count = {"symbols": 0, "bars": 0, "failed": 0}
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=60, transport=bars.transport) as client:
        for symbol in bars.symbols(datetime.now(KST).date()):
            if symbol in watched:
                continue
            try:
                rows = pool.call(lambda api, token: [bar for day in days for bar in day_of(api, token, symbol, day)])
            except BrokerError:
                count["failed"] += 1
                continue
            count["bars"] += store({symbol: rows}, client)
            count["symbols"] += 1
            forget_cached(symbol, days)
    count["daily_rows"] = daily.build(db, min(days), max(days))["rows"]
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--backfill", type=int, help="how many calendar days back from today, for the stocks of the watch groups")
    group.add_argument("--wide", nargs="*", type=date.fromisoformat, metavar="DAY", help="the days to read for every other stock; without a day, today")
    args = parser.parse_args()
    with session_factory()() as db:
        if args.wide is not None:
            today = datetime.now(KST).date()
            if not args.wide and today.weekday() >= 5:
                print("wide: no market today")
                return
            print("wide", fill_wide(db, args.wide or [today]))
        else:
            print("backfill", backfill(db, args.backfill))


if __name__ == "__main__":
    main()
