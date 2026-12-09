"""Where money rushed in the first half hour: each stock's 09:00 to 09:29, and the themes that drew more than usual.

A theme leads a day when the money traded in its stocks in the first half hour is well above its usual first half
hour, several of its stocks drew more than their own usual, and its stocks were up. The amount alone would put the
themes of the largest stocks first every day; against its own usual, a theme leads on the day money comes to it.

The numbers of a stock are kept by day in open_turnovers:

- At 09:30 the theme reading gives each of its stocks the price now times the volume so far (`from_reading`).
- After the close the minute bars give the sum of 09:00 to 09:29 for every stock with bars, and replace it (`collect_due`).

    ./run.sh python -m app.market.open_money --from 2026-06-01       # reads the past days from the minute bars
"""
import argparse
import statistics
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth import now
from ..brokers.base import KST
from ..config import settings
from ..db import session_factory
from ..models import DailyBar, MarketDay, OpenTurnover, ThemeStock

# The usual half hour is the mean of this many trading days before, and is not known with fewer than half of them.
USUAL_DAYS = 20
# A theme leads with its half hour this many times its usual, and with this many of its stocks at twice their own.
THEME_TIMES, STOCK_TIMES, STOCKS = Decimal("1.5"), Decimal("2"), 2
TOP = 3
# Lists of companies the exchange picked, not themes of the day.
NOT_THEMES = frozenset({"코스닥_라이징스타", "코스닥_히든챔피언"})
READ_FROM = time(16, 0)
# The minute bars of a day are taken as whole when this share of the day's stocks have their half hour.
WHOLE = 0.98


def read(day: date, client: httpx.Client) -> list[dict]:
    """Every stock's 09:00 to 09:29 of one day from the minute bars: the money traded and the last price. Empty without them."""
    body = {"size": 0, "query": {"bool": {"filter": [{"term": {"trade_date": day.strftime("%Y%m%d")}}, {"range": {"bar_time.keyword": {"gte": "0900", "lte": "0929"}}}]}},
            "aggs": {"by": {"terms": {"field": "ticker", "size": 5000},
                            "aggs": {"turnover": {"sum": {"script": "doc['close'].value * doc['volume'].value"}},
                                     "last": {"top_hits": {"size": 1, "sort": [{"@timestamp": "desc"}], "_source": ["close"]}}}}}}
    response = client.post(f"/myfin-ohlcv-min-{day.strftime('%Y%m')}/_search", json=body)
    if response.status_code == 404:
        return []
    response.raise_for_status()
    rows = []
    for bucket in response.json().get("aggregations", {}).get("by", {}).get("buckets", []):
        last = bucket["last"]["hits"]["hits"]
        if last and bucket["turnover"]["value"] > 0:
            rows.append({"symbol": bucket["key"], "turnover_krw": round(bucket["turnover"]["value"]), "price_krw": float(last[0]["_source"]["close"])})
    return rows


def _closes_before(db: Session, day: date) -> dict[str, float]:
    before = db.scalar(select(func.max(DailyBar.trade_date)).where(DailyBar.trade_date < day))
    return {s: float(c) for s, c in db.execute(select(DailyBar.symbol, DailyBar.close_krw).where(DailyBar.trade_date == before))} if before else {}


def store(db: Session, day: date, rows: list[dict], source: str) -> int:
    """Keeps the stocks of one day. A reading of the minute bars replaces the 09:30 one; the 09:30 one never replaces the bars."""
    if not rows:
        return 0
    closes = _closes_before(db, day)
    values = {}
    for row in rows:
        change = row.get("change_pct")
        if change is None and closes.get(row["symbol"]):
            change = round((row["price_krw"] / closes[row["symbol"]] - 1) * 100, 2)
        values[row["symbol"]] = {"trade_date": day, "symbol": row["symbol"], "turnover_krw": row["turnover_krw"], "change_pct": change, "source": source, "read_at": now()}
    listed = list(values.values())
    for start in range(0, len(listed), 1000):
        statement = insert(OpenTurnover).values(listed[start:start + 1000])
        replace = {c: statement.excluded[c] for c in ("turnover_krw", "change_pct", "source", "read_at")}
        db.execute(statement.on_conflict_do_update(index_elements=["trade_date", "symbol"], set_=replace,
                                                   where=None if source == "minutes" else OpenTurnover.source != "minutes"))
    db.commit()
    return len(listed)


def _change(text: str | None) -> Decimal | None:
    try:
        return Decimal(str(text).replace("+", "").strip()) if text not in (None, "") else None
    except InvalidOperation:
        return None


def from_reading(db: Session, day: date, themes: list[dict]) -> int:
    """The stocks of the 09:30 theme reading: the price now times the volume so far, with the broker's change of the day."""
    rows = {}
    for theme in themes:
        for m in theme.get("members") or []:
            if m["price_krw"] and m["volume"]:
                rows[m["symbol"]] = {"symbol": m["symbol"], "turnover_krw": m["price_krw"] * m["volume"], "price_krw": float(m["price_krw"]), "change_pct": _change(m.get("change_pct"))}
    return store(db, day, list(rows.values()), "kiwoom_0930")


def collect_due(db: Session, moment: datetime) -> int | None:
    """After the close of an open day, once its daily bars are in, reads the half hours from the minute bars. None when there is nothing to do."""
    local = moment.astimezone(KST)
    day, known = local.date(), db.get(MarketDay, local.date())
    if local.weekday() >= 5 or (known and not known.is_open) or local.time() < READ_FROM:
        return None
    bars = db.scalar(select(func.count()).select_from(DailyBar).where(DailyBar.trade_date == day)) or 0
    done = db.scalar(select(func.count()).select_from(OpenTurnover).where(OpenTurnover.trade_date == day, OpenTurnover.source == "minutes")) or 0
    if not bars or done >= bars * WHOLE:
        return None
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
        return store(db, day, read(day, client), "minutes")


def surges(db: Session, day: date, top: int = TOP) -> list[dict]:
    """The themes that led one day, most above their usual first. Empty when no theme drew enough, or the usual is not known yet."""
    window = list(db.scalars(select(OpenTurnover.trade_date).where(OpenTurnover.trade_date < day).distinct().order_by(OpenTurnover.trade_date.desc()).limit(USUAL_DAYS)))
    if len(window) < USUAL_DAYS // 2:
        return []
    members: dict[str, list[ThemeStock]] = defaultdict(list)
    for row in db.scalars(select(ThemeStock).order_by(ThemeStock.theme_code, ThemeStock.symbol)):
        if row.theme_name not in NOT_THEMES:
            members[row.theme_code].append(row)
    symbols = {r.symbol for rows in members.values() for r in rows}
    today: dict[str, OpenTurnover] = {r.symbol: r for r in db.scalars(select(OpenTurnover).where(OpenTurnover.trade_date == day, OpenTurnover.symbol.in_(symbols or {""})))}
    if not today:
        return []
    past: dict[str, dict[date, Decimal]] = defaultdict(dict)
    for symbol, when, amount in db.execute(select(OpenTurnover.symbol, OpenTurnover.trade_date, OpenTurnover.turnover_krw).where(OpenTurnover.trade_date.in_(window), OpenTurnover.symbol.in_(list(today)))):
        past[symbol][when] = amount
    least = Decimal(settings().leading_theme_min_krw)
    found = []
    for code, rows in members.items():
        # Only a stock with a usual half hour counts, on both sides: the 09:30 reading also lists stocks without minute
        # bars, and their money today against no usual would make a theme look many times above it.
        have = [r for r in rows if r.symbol in today and len(past[r.symbol]) >= USUAL_DAYS // 2]
        amount = sum((today[r.symbol].turnover_krw for r in have), Decimal(0))
        usual = [u for u in (sum((past[r.symbol].get(d, Decimal(0)) for r in have), Decimal(0)) for d in window) if u > 0]
        if not have or amount < least or len(usual) < USUAL_DAYS // 2:
            continue
        times = amount / (sum(usual) / len(usual))
        moves = [today[r.symbol].change_pct for r in have if today[r.symbol].change_pct is not None]
        move = statistics.median(moves) if moves else None
        surged = []
        for r in have:
            own = list(past[r.symbol].values())
            if len(own) >= USUAL_DAYS // 2 and sum(own) > 0 and today[r.symbol].turnover_krw / (sum(own) / len(own)) >= STOCK_TIMES:
                surged.append({"symbol": r.symbol, "name": r.name or r.symbol, "times": round(float(today[r.symbol].turnover_krw / (sum(own) / len(own))), 1),
                               "turnover_krw": float(today[r.symbol].turnover_krw), "change_pct": None if today[r.symbol].change_pct is None else float(today[r.symbol].change_pct)})
        if times < THEME_TIMES or len(surged) < STOCKS or move is None or move <= 0:
            continue
        surged.sort(key=lambda s: (-s["times"], s["symbol"]))
        found.append({"theme_code": code, "name": rows[0].theme_name, "turnover_krw": float(amount), "usual_krw": float(sum(usual) / len(usual)), "times": round(float(times), 2),
                      "change_pct": round(float(move), 2), "stock_count": len(have), "rising_count": sum(1 for m in moves if m > 0), "surged": surged,
                      "main_stocks": ", ".join(s["name"] for s in surged[:3])})
    found.sort(key=lambda t: (-t["times"], t["theme_code"]))
    # Two themes that rose on the same stocks are one move: the one further above its usual stays.
    kept: list[dict] = []
    for theme in found:
        mine = {s["symbol"] for s in theme["surged"]}
        if not any(len(mine & {s["symbol"] for s in k["surged"]}) * 2 >= min(len(mine), len(k["surged"])) for k in kept):
            kept.append(theme)
    return kept[:top]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True, help="first day to read")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, help="last day, today by default")
    args = parser.parse_args()
    end = args.end or now().astimezone(KST).date()
    with session_factory()() as db, httpx.Client(base_url=settings().elasticsearch_url, timeout=60) as client:
        day = args.start
        while day <= end:
            if day.weekday() < 5:
                count = store(db, day, read(day, client), "minutes")
                if count:
                    print(day, count)
            day += timedelta(days=1)


if __name__ == "__main__":
    main()
