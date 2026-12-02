"""Daily bars made from the minute bars, kept in the database for the factors.

    ./run.sh python -m app.market.daily --from 2025-07-01   # every day from there to today
    ./run.sh python -m app.market.daily                     # today, after the close

One search a day gives every stock of that day: the first open, the highest, the lowest, the last close and the sums.
Only the minutes of the regular session count, 09:00 to 15:30, as in a backtest.
"""
import argparse
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers.base import KST
from ..config import settings
from ..db import session_factory
from ..models import DailyBar, MarketDay
from . import bars

# Read once the closing auction is over and its bars have been stored.
READ_FROM = "16:00"
# A day with this share of the stocks of the day before is taken as whole.
WHOLE = 0.98


def read(day: date, client: httpx.Client) -> list[dict]:
    """Every stock of one day. Empty on a closed day, or without the index of that month."""
    one = lambda order, field: {"top_hits": {"size": 1, "sort": [{"@timestamp": order}], "_source": [field]}}  # noqa: E731
    body = {"size": 0, "query": {"bool": {"filter": [{"term": {"trade_date": day.strftime("%Y%m%d")}}, {"range": {"bar_time.keyword": {"gte": "0900", "lte": "1530"}}}]}},
            "aggs": {"by": {"terms": {"field": "ticker", "size": 5000},
                            "aggs": {"high": {"max": {"field": "high"}}, "low": {"min": {"field": "low"}}, "volume": {"sum": {"field": "volume"}},
                                     "turnover": {"sum": {"script": "doc['close'].value * doc['volume'].value"}}, "first": one("asc", "open"), "last": one("desc", "close")}}}}
    response = client.post(f"/myfin-ohlcv-min-{day.strftime('%Y%m')}/_search", json=body)
    if response.status_code == 404:
        return []
    response.raise_for_status()
    rows = []
    for bucket in response.json().get("aggregations", {}).get("by", {}).get("buckets", []):
        first, last = bucket["first"]["hits"]["hits"], bucket["last"]["hits"]["hits"]
        if first and last and bucket["volume"]["value"] > 0:
            rows.append({"symbol": bucket["key"], "trade_date": day, "open_krw": first[0]["_source"]["open"], "high_krw": bucket["high"]["value"], "low_krw": bucket["low"]["value"],
                         "close_krw": last[0]["_source"]["close"], "volume": int(bucket["volume"]["value"]), "turnover_krw": round(bucket["turnover"]["value"])})
    return rows


def store(db: Session, rows: list[dict]) -> int:
    for start in range(0, len(rows), 1000):
        statement = insert(DailyBar).values(rows[start: start + 1000])
        db.execute(statement.on_conflict_do_update(index_elements=["symbol", "trade_date"], set_={c: statement.excluded[c] for c in ("open_krw", "high_krw", "low_krw", "close_krw", "volume", "turnover_krw")}))
    db.commit()
    return len(rows)


def build(db: Session, start: date, end: date) -> dict[str, int]:
    """Reads and stores every weekday of the range again. A day without bars stores nothing."""
    count = {"days": 0, "rows": 0}
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=120, transport=bars.transport) as client:
        day = start
        # Bars stored a moment ago are not found by a search until the index is refreshed.
        for month in sorted({start.strftime("%Y%m"), end.strftime("%Y%m")}):
            answer = client.post(f"/myfin-ohlcv-min-{month}/_refresh")
            if answer.status_code != 404:
                answer.raise_for_status()
        while day <= end:
            if day.weekday() < 5:
                stored = store(db, read(day, client))
                count["days"] += bool(stored)
                count["rows"] += stored
            day += timedelta(days=1)
    return count


def collect_due(db: Session, moment: datetime) -> int:
    """Stores today after the close. 0 when it is not due or already whole.

    A day with clearly fewer stocks than the trading day before it was read too early. It is read again.
    """
    local = moment.astimezone(KST)
    known = db.get(MarketDay, local.date())
    if local.weekday() >= 5 or (known and not known.is_open) or local.strftime("%H:%M") < READ_FROM:
        return 0
    rows_of = lambda day: db.scalar(select(func.count()).select_from(DailyBar).where(DailyBar.trade_date == day))  # noqa: E731
    have = rows_of(local.date())
    before = db.scalar(select(func.max(DailyBar.trade_date)).where(DailyBar.trade_date < local.date()))
    if have and have >= WHOLE * (rows_of(before) if before else 0):
        return 0
    try:
        # What is new. A day that really has fewer stocks reports nothing.
        return max(build(db, local.date(), local.date())["rows"] - have, 0)
    except httpx.HTTPError:
        db.rollback()
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="start", type=date.fromisoformat, help="the first day to read; without it only today is read")
    start = parser.parse_args().start
    with session_factory()() as db:
        today = now().astimezone(KST).date()
        print("daily bars", build(db, start or today, today))


if __name__ == "__main__":
    main()
