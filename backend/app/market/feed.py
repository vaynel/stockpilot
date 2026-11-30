"""Minute bars from the broker into Elasticsearch, in the documents the backtest reads.

    ./run.sh python -m app.market.feed --backfill 5     # the last 5 days of every stock in a watch group

The running day is collected by the watcher (app/trading/watcher.py). This command fills days it missed.
"""
import argparse
import json
from datetime import date, datetime, timedelta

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

Bar = tuple  # (YYYYMMDD, HHMM, open, high, low, close, volume)


def quote_api(db: Session):
    """A broker client that can read quotes, with a token: the first connected KIS account. None when there is none."""
    for account in db.scalars(select(Account).where(Account.broker == "kis", Account.connection_status == "connected").order_by(Account.account_id)):
        if account.credential:
            secret = decrypt_json(account.credential.secret_ciphertext)
            api = brokers.client(account.broker, account.environment)
            api.use(secret)
            return api, sync._token(db, account, secret, api)
    return None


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
    quotes = quote_api(db)
    if not quotes:
        raise SystemExit("no connected KIS account to read quotes with")
    api, token = quotes
    today = datetime.now(KST).date()
    wanted = [today - timedelta(days=n) for n in range(days) if (today - timedelta(days=n)).weekday() < 5]
    count = {"symbols": 0, "bars": 0, "failed": 0}
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
        for symbol in watch_symbols(db):
            try:
                rows = [bar for day in wanted for bar in day_of(api, token, symbol, day)]
            except BrokerError:
                count["failed"] += 1
                continue
            count["bars"] += store({symbol: rows}, client)
            count["symbols"] += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backfill", type=int, required=True, help="how many calendar days back from today")
    with session_factory()() as db:
        print("backfill", backfill(db, parser.parse_args().backfill))


if __name__ == "__main__":
    main()
