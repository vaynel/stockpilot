"""One-minute bars of the regular session, read from Elasticsearch and cached by symbol and month.

A day is five arrays of 391 slots, one per minute from 09:00 to 15:30. A minute without a trade has NaN prices and volume 0.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import httpx
import numpy as np

from ..config import settings

SLOTS = 391  # 09:00 to 15:30
PAGE = 10_000


def slot_of(hhmm: str) -> int:
    """Minutes after 09:00. "0905" and "09:05" are both slot 5."""
    text = hhmm.replace(":", "")
    return (int(text[:2]) - 9) * 60 + int(text[2:])


def clock_of(slot: int) -> str:
    return f"{9 + slot // 60:02d}:{slot % 60:02d}"


@dataclass
class DayBars:
    day: date
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    def traded(self) -> np.ndarray:
        return ~np.isnan(self.close)


def _fetch_month(client: httpx.Client, symbol: str, month: str) -> np.ndarray:
    """Rows of (yyyymmdd, slot, open, high, low, close, volume) for one symbol and month. An absent index gives no rows."""
    rows: list[tuple] = []
    after = None
    while True:
        body = {"size": PAGE, "query": {"term": {"ticker": symbol}}, "sort": [{"@timestamp": "asc"}],
                "_source": ["trade_date", "bar_time", "open", "high", "low", "close", "volume"]}
        if after:
            body["search_after"] = after
        response = client.post(f"/myfin-ohlcv-min-{month}/_search", json=body)
        if response.status_code == 404:
            break
        response.raise_for_status()
        hits = response.json()["hits"]["hits"]
        for hit in hits:
            s = hit["_source"]
            slot = slot_of(s["bar_time"])
            if 0 <= slot < SLOTS:
                rows.append((int(s["trade_date"]), slot, s["open"], s["high"], s["low"], s["close"], s["volume"]))
        if len(hits) < PAGE:
            break
        after = hits[-1]["sort"]
    return np.array(rows, dtype=np.float64).reshape(-1, 7)


# A stock moves 30% a day at most. A larger step from one day's close to the next day's open is not trading: the
# shares were split or merged, or the two days were stored on different price bases.
STEP_LIMIT = 0.31


def breaks(history: list[DayBars]) -> list[bool]:
    """For each day, whether its open is further from the close of the day before than a stock can move."""
    out = [False] * len(history)
    for i in range(1, len(history)):
        before, day = history[i - 1], history[i]
        if before.traded().any() and day.traded().any():
            step = day.open[day.traded()][0] / before.close[before.traded()][-1] - 1
            out[i] = bool(abs(step) > STEP_LIMIT)
    return out


# Tests replace this to answer without Elasticsearch.
transport = None


def last_closes(symbols: list[str], today: date) -> dict[str, tuple[float, str]]:
    """The close of the newest stored minute bar of each symbol within the last ten days, with the time of that bar.

    One search for all the symbols. A symbol without a bar is left out. Without Elasticsearch the answer is empty:
    a screen then shows no price, which is true.
    """
    if not symbols:
        return {}
    months = sorted({today.strftime("%Y%m"), (today - timedelta(days=10)).strftime("%Y%m")})
    body = {"size": 0, "query": {"bool": {"filter": [{"terms": {"ticker": symbols}}, {"range": {"@timestamp": {"gte": (today - timedelta(days=10)).isoformat()}}}]}},
            "aggs": {"by": {"terms": {"field": "ticker", "size": len(symbols)},
                            "aggs": {"last": {"top_hits": {"size": 1, "sort": [{"@timestamp": "desc"}], "_source": ["close", "@timestamp"]}}}}}}
    try:
        with httpx.Client(base_url=settings().elasticsearch_url, timeout=10, transport=transport) as client:
            response = client.post("/" + ",".join(f"myfin-ohlcv-min-{m}" for m in months) + "/_search", params={"ignore_unavailable": "true"}, json=body)
            response.raise_for_status()
            buckets = response.json().get("aggregations", {}).get("by", {}).get("buckets", [])
    except (httpx.HTTPError, ValueError):
        return {}
    found = {}
    for bucket in buckets:
        hits = bucket["last"]["hits"]["hits"]
        if hits:
            found[bucket["key"]] = (float(hits[0]["_source"]["close"]), hits[0]["_source"]["@timestamp"])
    return found


_symbols: dict[date, list[str]] = {}


def symbols(today: date) -> list[str]:
    """Every symbol that has a minute bar within the last forty days, sorted. Empty without Elasticsearch.

    This is the widest universe a backtest can run on: what has no bars can not be simulated. The list is of today, so
    a symbol that was delisted before is not in it.
    """
    if today in _symbols and transport is None:
        return _symbols[today]
    months = sorted({today.strftime("%Y%m"), (today - timedelta(days=40)).strftime("%Y%m")})
    body = {"size": 0, "query": {"range": {"@timestamp": {"gte": (today - timedelta(days=40)).isoformat()}}}, "aggs": {"by": {"terms": {"field": "ticker", "size": 5000}}}}
    try:
        with httpx.Client(base_url=settings().elasticsearch_url, timeout=30, transport=transport) as client:
            response = client.post("/" + ",".join(f"myfin-ohlcv-min-{m}" for m in months) + "/_search", params={"ignore_unavailable": "true"}, json=body)
            response.raise_for_status()
            found = sorted(bucket["key"] for bucket in response.json().get("aggregations", {}).get("by", {}).get("buckets", []))
    except (httpx.HTTPError, ValueError):
        return []
    if found and transport is None:
        _symbols.clear()
        _symbols[today] = found
    return found


def load(symbol: str, start: date, end: date, client: httpx.Client | None = None) -> list[DayBars]:
    """The days of one symbol between two dates, oldest first. Days without a bar are left out."""
    own = client is None
    client = client or httpx.Client(base_url=settings().elasticsearch_url, timeout=60)
    cache = Path(settings().bar_cache_dir)
    this_month = date.today().strftime("%Y%m")
    parts = []
    try:
        year, month = start.year, start.month
        while (year, month) <= (end.year, end.month):
            key = f"{year}{month:02d}"
            path = cache / key / f"{symbol}.npy"
            if path.exists():
                rows = np.load(path)
            else:
                rows = _fetch_month(client, symbol, key)
                # The running month still grows, so it is read again each time.
                if key < this_month:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    np.save(path, rows)
            parts.append(rows)
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    finally:
        if own:
            client.close()
    rows = np.concatenate(parts) if parts else np.empty((0, 7))
    first, last = int(start.strftime("%Y%m%d")), int(end.strftime("%Y%m%d"))
    rows = rows[(rows[:, 0] >= first) & (rows[:, 0] <= last)]
    days = []
    for stamp in np.unique(rows[:, 0]):
        part = rows[rows[:, 0] == stamp]
        slots = part[:, 1].astype(int)
        prices = np.full((4, SLOTS), np.nan)
        volume = np.zeros(SLOTS)
        prices[:, slots] = part[:, 2:6].T
        volume[slots] = part[:, 6]
        text = str(int(stamp))
        days.append(DayBars(date(int(text[:4]), int(text[4:6]), int(text[6:])), prices[0], prices[1], prices[2], prices[3], volume))
    return days
