"""The stock report: one stock read from what is stored, the sentences a rule writes from it, and the conditions to judge later.

`facts` is every number the report shows. A part the server can not read is None and is named in the warnings: it is
never a guess. `text` writes the report by rule, so it reads without a language model. `conditions` are made by rule
too, in a shape the server can judge from daily bars (app/reports/checks.py).

The sentences are short and few: `lines` holds three or fewer for each part, and leaves out what a chart or the table
of returns already shows. The technical part is technical.py, the company's statement finance.py, and what a filing
says filings.py.

A chosen language model may rewrite the conclusion and add one sentence to each condition (`write`).
It gets prices, returns and names. It does not get what the investor holds in money, and it gets no account. A sentence
of its own with a number it was not given, or with advice or a forecast, is thrown away.
"""
import json
import re
import statistics
from datetime import date, timedelta

import httpx
import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import ai, external
from ..backtest import service as strategies
from ..brokers.base import KST
from ..config import settings
from ..market import bars as minutes
from ..market import disclosures, intraday_supply, series, themes
from ..models import (Account, AccountSnapshot, DailyBar, DartCorp, InvestorDaily, RealizedMatch, Report, ReportCheck, Stock, Strategy, StrategyAssignment, StrategyVersion, ThemeDay, ThemeStock,
                      User, WatchItem)
from ..trading import screen
from . import checks, news, portfolio, technical, weekly, writer

# Calendar days of daily bars read: a year of trading days and a little more.
BACK_DAYS = 400
YEAR_BARS = 250
RETURNS = (1, 5, 20, 60, 120)
AVERAGES = (5, 20, 60, 120)
VERSUS = (5, 20, 60)
CHART_DAYS = 60
SUPPLY_DAYS = 20
FILING_ROWS = 30
TRADE_DAYS = 90
NEWS_DAYS, NEWS_ROWS = 14, 5
INDEX = "kospi"
MAX_SENTENCE = 120
# A theme says something about a stock when this many of its stocks have bars, and the report lists this many of them.
PEERS_MIN, PEER_ROWS, PEER_DAYS = 3, 6, 20
# The day's line of the market is the ETF of its large stocks, and the line of the theme the median of this many of its stocks.
MARKET_ETFS = {"KOSPI": "069500", "KOSDAQ": "229200"}
THEME_MINUTES = 20
# A gap to the 20-day average this wide, and a row of net buying or selling this long, is a signal.
WIDE_GAP_PCT, STREAK_DAYS = 7.0, 3
MAX_SIGNALS = 4
# Words of advice and forecast. The report says what happened and what to check, never what to do.
ADVICE = re.compile(r"(?<!순)매수하|(?<!순)매도하|사라|팔아라|추천|유망|전망|목표가|예상된다|오를 것|내릴 것|것으로 보인다")
SYSTEM = (
    "너는 개인 투자자가 읽는 종목 분석 리포트의 편집자다. 서버가 계산한 사실과, 서버의 규칙이 쓴 결론을 받는다.\n"
    "규칙:\n"
    "1. 숫자는 받은 사실에 있는 것만 그대로 쓴다. 새로 계산하거나 어림하지 않는다.\n"
    "2. 사라, 팔라, 유망하다 같은 권유와 앞으로의 전망을 쓰지 않는다. 일어난 일과 확인할 것만 쓴다.\n"
    "3. 값이 null인 사실은 모르는 것이다. 지어내지 않는다.\n"
    "4. conclusion은 결론 한 문장이다. signals의 받치는 것(for)과 걸리는 것(against)을 묶어 말한다. 100자 안쪽이고 '올랐다', '엇갈린다'로 끝나는 보고서체다. 가운뎃점과 줄표, 인터넷 주소를 쓰지 않는다.\n"
    "5. checks에는 받은 확인할 조건마다 그 조건을 왜 보는지 한 문장으로 쓴다. 키는 받은 조건의 key다. 조건을 새로 만들거나 바꾸지 않는다. 조건이 맞을지 틀릴지 말하지 않는다.\n"
    "6. 뉴스를 받았으면 news.lines에 뉴스가 말한 것을 두 문장까지 쓰고 news.refs에 근거가 된 뉴스의 번호(no)를 적는다. 뉴스가 없으면 news를 쓰지 않는다.\n"
    '7. JSON 객체 하나만 답한다. 모양은 {"conclusion": "...", "checks": {"<key>": "..."}, "news": {"lines": ["..."], "refs": [1]}}이다. 다른 글을 붙이지 않는다.'
)
_f = portfolio._f


def bars_of(db: Session, symbol: str, today: date) -> list[DailyBar]:
    return list(db.scalars(select(DailyBar).where(DailyBar.symbol == symbol, DailyBar.trade_date >= today - timedelta(days=BACK_DAYS), DailyBar.trade_date <= today).order_by(DailyBar.trade_date)))


def price_of(bars: list[DailyBar]) -> dict | None:
    """Returns, where the close sits against its averages and its year, how far it swings, and the money traded. None with fewer than two bars."""
    if len(bars) < 2:
        return None
    close = [float(b.close_krw) for b in bars]
    last = close[-1]
    mean = lambda n, end: sum(close[end - n:end]) / n if end >= n else None  # noqa: E731
    averages = {}
    for n in AVERAGES:
        value = mean(n, len(close))
        averages[f"ma{n}"] = None if value is None else {"value_krw": _f(value, 0), "above": last > value, "gap_pct": _f((last / value - 1) * 100)}
    moves = [close[i] / close[i - 1] - 1 for i in range(max(1, len(close) - 20), len(close))]
    ranges = [max(float(b.high_krw) - float(b.low_krw), abs(float(b.high_krw) - close[i - 1]), abs(float(b.low_krw) - close[i - 1])) for i, b in enumerate(bars) if i][-14:]
    year = bars[-YEAR_BARS:]
    high, low = max(year, key=lambda b: b.high_krw), min(year, key=lambda b: b.low_krw)
    top, bottom = float(high.high_krw), float(low.low_krw)
    before = [float(b.turnover_krw) for b in bars[-21:-1]]
    usual = sum(before) / len(before) if len(before) == 20 else None
    return {
        "as_of": bars[-1].trade_date, "bars": len(bars), "close_krw": last,
        "returns_pct": {f"d{n}": _f((last / close[-1 - n] - 1) * 100) if len(close) > n else None for n in RETURNS},
        "averages": averages,
        "volatility": {"daily_pct": _f(statistics.pstdev(moves) * 100) if len(moves) == 20 else None, "atr_pct": _f(sum(ranges) / len(ranges) / last * 100) if len(ranges) == 14 else None},
        # The range of the stored bars when a year of them is not there: `complete` says which.
        "range_52w": {"high_krw": top, "high_date": high.trade_date, "low_krw": bottom, "low_date": low.trade_date, "position_pct": _f((last - bottom) / (top - bottom) * 100, 1) if top > bottom else None,
                      "from_high_pct": _f((last / top - 1) * 100), "bars": len(year), "complete": len(bars) >= 240},
        "turnover": {"last_krw": float(bars[-1].turnover_krw), "avg20_krw": _f(usual, 0), "ratio": _f(float(bars[-1].turnover_krw) / usual) if usual else None},
        "series": [{"date": b.trade_date, "close_krw": close[i], "volume": b.volume, "ma20": _f(mean(20, i + 1), 0), "ma60": _f(mean(60, i + 1), 0)} for i, b in enumerate(bars)][-CHART_DAYS:],
    }


def market_of(db: Session, bars: list[DailyBar]) -> dict | None:
    """The stock's return against KOSPI's over the same days. None when the index was not stored for the stock's last day."""
    if len(bars) < 2:
        return None
    index = dict(series.closes(db, INDEX, bars[0].trade_date, bars[-1].trade_date))
    last = bars[-1]
    if last.trade_date not in index:
        return None
    found: dict = {"index": INDEX, "name": series.NAMES[INDEX], "as_of": last.trade_date, "index_close": index[last.trade_date], "index_returns_pct": {}, "excess_pct": {}}
    for n in VERSUS:
        base = bars[-1 - n] if len(bars) > n else None
        if base is None or base.trade_date not in index:
            found["index_returns_pct"][f"d{n}"] = found["excess_pct"][f"d{n}"] = None
            continue
        mine, its = (float(last.close_krw) / float(base.close_krw) - 1) * 100, (index[last.trade_date] / index[base.trade_date] - 1) * 100
        # The difference of the two rounded returns, so the three numbers the report shows add up.
        found["index_returns_pct"][f"d{n}"], found["excess_pct"][f"d{n}"] = _f(its), _f(_f(mine) - _f(its))
    shown = [b for b in bars[-CHART_DAYS:] if b.trade_date in index]
    # Both lines start at 100 on the first day shown.
    found["series"] = [{"date": b.trade_date, "stock": _f(float(b.close_krw) / float(shown[0].close_krw) * 100), "index": _f(index[b.trade_date] / index[shown[0].trade_date] * 100)} for b in shown]
    return found


def _streak(values: list[int]) -> int:
    """Days in a row, newest first, of net buying (positive) or net selling (negative)."""
    count = 0
    for value in values:
        if value == 0 or (count and (value > 0) != (count > 0)):
            break
        count += 1 if value > 0 else -1
    return count


def supply_of(db: Session, symbol: str, today: date) -> dict | None:
    """What foreigners and institutions net bought of the stock, from the stored days. None when no day is stored."""
    rows = list(db.scalars(select(InvestorDaily).where(InvestorDaily.symbol == symbol, InvestorDaily.trade_date <= today).order_by(InvestorDaily.trade_date.desc()).limit(SUPPLY_DAYS)))
    if not rows:
        return None
    side = lambda who: {"d5_qty": sum(getattr(r, who + "_qty") for r in rows[:5]), "d20_qty": sum(getattr(r, who + "_qty") for r in rows), "d5_mkrw": sum(getattr(r, who + "_mkrw") for r in rows[:5]),  # noqa: E731
                        "d20_mkrw": sum(getattr(r, who + "_mkrw") for r in rows), "streak_days": _streak([getattr(r, who + "_qty") for r in rows])}
    return {"as_of": rows[0].trade_date, "days": len(rows), "foreign": side("foreign"), "institution": side("institution"),
            "rows": [{"date": r.trade_date, "foreign_qty": r.foreign_qty, "institution_qty": r.institution_qty, "foreign_mkrw": r.foreign_mkrw, "institution_mkrw": r.institution_mkrw} for r in rows[::-1]]}


def themes_of(db: Session, symbol: str) -> dict | None:
    """The broker's themes that hold the stock, each with its change on the newest day read. None before the themes' stocks were ever read."""
    as_of = themes.members_as_of(db)
    if as_of is None:
        return None
    mine = themes.themes_of(db, [symbol])
    day = db.scalar(select(func.max(ThemeDay.trade_date)).where(ThemeDay.slot == "close"))
    moved = {t.theme_code: t for t in db.scalars(select(ThemeDay).where(ThemeDay.trade_date == day, ThemeDay.slot == "close", ThemeDay.theme_code.in_(list(mine) or [""])))} if day else {}
    rows = [{"theme_code": code, "name": weekly.plain(m["name"]), "change_pct": _f(moved[code].change_pct) if code in moved else None, "stock_count": moved[code].stock_count if code in moved else None}
            for code, m in mine.items()]
    return {"as_of": as_of, "day": day if moved else None, "count": len(rows), "rows": sorted(rows, key=lambda r: (-(r["change_pct"] if r["change_pct"] is not None else -999), r["name"]))}


def disclosures_of(db: Session, symbol: str, name: str, today: date) -> dict | None:
    """The stock's filings of the last 30 days. None when they were never read: no DART key, or DART does not know the stock."""
    corp = db.get(DartCorp, symbol)
    if not corp or not corp.checked_at:
        return None
    rows = disclosures.between(db, [symbol], today - timedelta(days=disclosures.RISK_DAYS), today)
    listed = [{**portfolio.filing(r), "name": name} for r in rows]
    return {"as_of": corp.checked_at, "days": disclosures.RISK_DAYS, "risk_words": list(disclosures.RISK_WORDS), "count": len(listed), "rows": listed[:FILING_ROWS], "risk": [r for r in listed if r["is_risk"]]}


def accounts_of(db: Session, user: User) -> list[int]:
    return [a.account_id for a in db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)) if a.credential]


def holding_of(db: Session, account_ids: list[int], symbol: str) -> dict | None:
    """What the investor holds of the stock across the connected accounts, by the newest balance of each. None when it is not held."""
    qty, cost, value, pnl, equity, price = 0, 0.0, 0.0, 0.0, 0.0, None
    for account_id in account_ids:
        snapshot = db.scalar(select(AccountSnapshot).where(AccountSnapshot.account_id == account_id).order_by(AccountSnapshot.as_of.desc()).limit(1))
        if not snapshot:
            continue
        equity += float(snapshot.equity_krw)
        for p in snapshot.positions:
            if p.symbol == symbol and p.position_qty > 0:
                qty, cost, value, pnl, price = qty + p.position_qty, cost + float(p.avg_price_krw) * p.position_qty, value + float(p.value_krw), pnl + float(p.valuation_pnl_krw), float(p.price_krw)
    if not qty:
        return None
    average = cost / qty
    return {"qty": qty, "avg_price_krw": _f(average), "price_krw": price, "value_krw": value, "pnl_krw": pnl, "return_pct": _f((price / average - 1) * 100) if average else None,
            "weight_pct": _f(value / equity * 100) if equity else None}


def trades_of(db: Session, account_ids: list[int], symbol: str, today: date) -> dict | None:
    """The investor's closed trades of the stock in the last 90 days. None when there is none."""
    rows = db.scalars(select(RealizedMatch).where(RealizedMatch.account_id.in_(account_ids or [0]), RealizedMatch.symbol == symbol, RealizedMatch.exit_at >= weekly._start(today - timedelta(days=TRADE_DAYS)))
                      .order_by(RealizedMatch.exit_at, RealizedMatch.match_id)).all()
    if not rows:
        return None
    rated = [float(r.return_pct) for r in rows if r.return_pct is not None]
    wins = sum(1 for r in rows if r.net_pnl_krw > 0)
    return {"days": TRADE_DAYS, "count": len(rows), "wins": wins, "losses": len(rows) - wins, "win_rate_pct": _f(wins / len(rows) * 100, 1), "avg_return_pct": _f(sum(rated) / len(rated)) if rated else None,
            "pnl_krw": float(sum(r.net_pnl_krw for r in rows)),
            "rows": [{"date": r.exit_at.astimezone(KST).date(), "return_pct": weekly._num(r.return_pct), "pnl_krw": float(r.net_pnl_krw), "qty": r.qty, "method": r.method} for r in rows]}


def _filled(day: "minutes.DayBars") -> np.ndarray:
    """The closes of a day with each minute without a trade holding the last price before it (NaN before the first trade)."""
    close = day.close.copy()
    for slot in range(1, len(close)):
        if np.isnan(close[slot]):
            close[slot] = close[slot - 1]
    return close


def _minutes_of(symbol: str, day: date, client: httpx.Client):
    try:
        found = minutes.load(symbol, day, day, client)
    except (httpx.HTTPError, KeyError, ValueError):
        return None
    return found[-1] if found and found[-1].day == day and found[-1].traded().any() else None


def intraday_of(db: Session, symbol: str, bars: list[DailyBar], theme_code: str | None = None) -> dict | None:
    """The report's day by its stored minute bars. None without them.

    The open, the range, where the close sits in it, and a close every five minutes. `compare` puts the stock beside
    its market's ETF and the median of its theme, each as the change from its own close of the day before, at the same
    minutes. A line that can not be drawn is None.
    """
    if len(bars) < 2:
        return None
    day, before = bars[-1].trade_date, bars[-2].trade_date
    with httpx.Client(base_url=settings().elasticsearch_url, timeout=15, transport=minutes.transport) as client:
        mine = _minutes_of(symbol, day, client)
        if mine is None:
            return None
        stock = db.get(Stock, symbol)
        etf = MARKET_ETFS.get(stock.market if stock else None, MARKET_ETFS["KOSPI"])
        members = [s for s in db.scalars(select(ThemeStock.symbol).where(ThemeStock.theme_code == theme_code).order_by(ThemeStock.symbol)) if s != symbol][:THEME_MINUTES] if theme_code else []
        closes = dict(db.execute(select(DailyBar.symbol, DailyBar.close_krw).where(DailyBar.trade_date == before, DailyBar.symbol.in_([etf, *members]))).all())
        others = {s: _minutes_of(s, day, client) for s in [etf, *members] if s in closes}
    slots, close = np.flatnonzero(mine.traded()), mine.close
    first, last = float(mine.open[slots[0]]), float(close[slots[-1]])
    high, low = float(np.nanmax(mine.high)), float(np.nanmin(mine.low))
    kept = [int(s) for n, s in enumerate(slots) if n == len(slots) - 1 or s % 5 == 4]
    base = float(bars[-2].close_krw)
    change = lambda prices, prior: (prices / float(prior) - 1) * 100  # noqa: E731
    market = change(_filled(others[etf]), closes[etf]) if others.get(etf) is not None else None
    peers = np.array([change(_filled(others[s]), closes[s]) for s in members if others.get(s) is not None])
    found = {"date": day, "open_krw": first, "high_krw": high, "low_krw": low, "close_krw": last, "before_krw": base,
             "position_pct": _f((last - low) / (high - low) * 100, 1) if high > low else None, "series": [{"time": minutes.clock_of(s), "close_krw": float(close[s])} for s in kept],
             "compare": None}
    if market is None and len(peers) < PEERS_MIN:
        return found

    def median(slot: int) -> float | None:
        known = peers[:, slot][~np.isnan(peers[:, slot])] if len(peers) >= PEERS_MIN else []
        return _f(float(np.median(known))) if len(known) >= PEERS_MIN else None

    mine_change = change(_filled(mine), base)
    found["compare"] = {
        "market": {"symbol": etf, "name": db.get(Stock, etf).name if db.get(Stock, etf) else etf} if market is not None else None,
        "theme": {"code": theme_code, "count": len(peers)} if len(peers) >= PEERS_MIN else None,
        "series": [{"time": minutes.clock_of(s), "stock": _f(float(mine_change[s])), "market": _f(float(market[s])) if market is not None and not np.isnan(market[s]) else None,
                    "theme": median(s)} for s in kept],
    }
    return found


def day_supply_of(db: Session, symbol: str, bars: list[DailyBar]) -> dict | None:
    """Who bought the stock during the report's day, by the exchange's estimates. None when nothing of that day was kept."""
    if not bars:
        return None
    found = intraday_supply.day_of(db, symbol, bars[-1].trade_date)
    if found["source"] == "none":
        return None
    return {key: found[key] for key in ("day", "source", "complete", "points", "day_total")} | {"parts": found["institution_parts"][-1] if found["institution_parts"] else None}


def peers_of(db: Session, symbol: str, bars: list[DailyBar]) -> dict | None:
    """The stock among the stocks of one of its themes, by the return of 20 trading days. The theme with the most stocks that have bars. None without such a theme."""
    if len(bars) <= PEER_DAYS:
        return None
    start, end = bars[-1 - PEER_DAYS].trade_date, bars[-1].trade_date
    mine = list(themes.themes_of(db, [symbol]))
    members: dict[str, list[ThemeStock]] = {}
    for row in db.scalars(select(ThemeStock).where(ThemeStock.theme_code.in_(mine or [""])).order_by(ThemeStock.theme_code, ThemeStock.symbol)):
        members.setdefault(row.theme_code, []).append(row)
    symbols = {r.symbol for rows in members.values() for r in rows}
    closes: dict[str, dict[date, float]] = {}
    for s, day, close in db.execute(select(DailyBar.symbol, DailyBar.trade_date, DailyBar.close_krw).where(DailyBar.symbol.in_(symbols or {""}), DailyBar.trade_date.in_([start, end]))):
        closes.setdefault(s, {})[day] = float(close)
    # Only a stock with a bar on both days can be held against the others.
    moved = {s: (c[end] / c[start] - 1) * 100 for s, c in closes.items() if len(c) == 2 and c[start]}
    ranked = sorted(((sum(1 for r in rows if r.symbol in moved), code) for code, rows in members.items()), key=lambda x: (-x[0], x[1]))
    if not ranked or ranked[0][0] < PEERS_MIN or symbol not in moved:
        return None
    rows = sorted((r for r in members[ranked[0][1]] if r.symbol in moved), key=lambda r: (-moved[r.symbol], r.symbol))
    place = next(n for n, r in enumerate(rows, 1) if r.symbol == symbol)
    # The best ones, with the stock itself in the last row when it is not among them.
    shown = rows[:PEER_ROWS] if place <= PEER_ROWS else rows[:PEER_ROWS - 1] + [rows[place - 1]]
    return {"theme_code": ranked[0][1], "theme": weekly.plain(rows[0].theme_name), "days": PEER_DAYS, "count": len(rows), "listed": len(members[ranked[0][1]]), "place": place,
            "median_pct": _f(statistics.median(moved[r.symbol] for r in rows), 1),
            "rows": [{"symbol": r.symbol, "name": r.name or r.symbol, "return_pct": _f(moved[r.symbol], 1), "mine": r.symbol == symbol} for r in shown]}


def strategy_of(db: Session, account_ids: list[int], symbol: str, bars: list[DailyBar]) -> list[dict] | None:
    """Whether the stock meets the rules of the strategies put to work on it, and how far the line to break is. None when no strategy covers the stock.

    The line is the one of the next session. What the rules are is never in a report: only whether they hold.
    """
    found = []
    days = [screen.as_day(b.trade_date, float(b.open_krw), float(b.high_krw), float(b.low_krw), float(b.close_krw), float(b.volume)) for b in bars]
    rows = db.execute(select(StrategyAssignment, StrategyVersion, Strategy).join(StrategyVersion, StrategyVersion.version_id == StrategyAssignment.version_id)
                      .join(Strategy, Strategy.strategy_id == StrategyVersion.strategy_id).where(StrategyAssignment.account_id.in_(account_ids or [0]), StrategyAssignment.enabled)
                      .order_by(StrategyAssignment.assignment_id)).all()
    seen = set()
    for assignment, version, strategy in rows:
        covered = assignment.universe == "bars_all" or bool(db.scalar(select(WatchItem.symbol).where(WatchItem.group_id == assignment.watch_group_id, WatchItem.symbol == symbol).limit(1)))
        if not covered or version.version_id in seen or not bars or not strategies.STRATEGIES.has(strategy.key):
            continue
        module = strategies.STRATEGIES[strategy.key]
        if not screen.supports(module):
            continue  # Its line is only known during the day.
        seen.add(version.version_id)
        line = module.waiting_line(days, module.Params(**version.params))
        found.append({"name": strategy.name, "version_no": version.version_no, "passed": line is not None, "line_krw": _f(line, 0),
                      "gap_pct": _f((line / float(bars[-1].close_krw) - 1) * 100) if line is not None else None})
    return found or None


def past_of(db: Session, user: User, symbol: str, today: date) -> dict | None:
    """How the conditions of the last earlier report on the stock turned out. None until one of them was judged."""
    for report in db.scalars(select(Report).where(Report.user_id == user.user_id, Report.kind == "stock", Report.symbol == symbol, Report.period_end < today).order_by(Report.period_end.desc())):
        tally = checks.tally(list(db.scalars(select(ReportCheck.status).where(ReportCheck.report_id == report.report_id))))
        if tally["met"] + tally["missed"]:
            return {"report_id": str(report.report_id), "date": report.period_end, "met": tally["met"], "missed": tally["missed"]}
    return None


def weekdays_after(day: date, count: int) -> date:
    while count:
        day += timedelta(days=1)
        count -= day.weekday() < 5
    return day


def conditions(found: dict) -> list[dict]:
    """The conditions to judge later, made by rule from the facts. Each one can be judged from daily bars alone, or from them and the index."""
    price, market = found["price"], found["market"]
    if not price:
        return []
    made_on, close = price["as_of"], price["close_krw"]
    one = lambda key, kind, horizon, label, **more: {"key": key, "kind": kind, "horizon_days": horizon, "made_on": made_on, "due_on": weekdays_after(made_on, horizon), "base_close_krw": close,  # noqa: E731
                                                     "threshold_krw": None, "ma_days": None, "index_name": None, "base_index": None, "label": label, **more}
    made = []
    if price["averages"]["ma20"]:
        made.append(one("ma20_5d", "above_ma", 5, "5거래일 뒤의 종가가 20일 이동평균선 위에 있다", ma_days=20))
    made.append(one("close_20d", "close_above", 20, f"20거래일 뒤의 종가가 기준일 종가 {portfolio.won(close)}보다 높다", threshold_krw=close))
    if market:
        made.append(one("kospi_20d", "beats_index", 20, f"20거래일 동안의 수익률이 {market['name']}의 수익률보다 높다", index_name=market["index"], base_index=market["index_close"]))
    return made


def facts(db: Session, user: User, symbol: str, today: date) -> dict:
    stock = db.get(Stock, symbol)
    name = stock.name if stock else symbol
    bars = bars_of(db, symbol, today)
    accounts = accounts_of(db, user)
    peers = peers_of(db, symbol, bars)
    found = {
        "as_of": today,
        "stock": {"symbol": symbol, "name": name, "market": stock.market if stock else None, "trading_status": stock.trading_status if stock else None, "is_managed": stock.is_managed if stock else None,
                  "caution": stock.caution if stock else None},
        "price": price_of(bars), "market": market_of(db, bars), "supply": supply_of(db, symbol, today), "themes": themes_of(db, symbol), "disclosures": disclosures_of(db, symbol, name, today),
        "held": False, "holding": holding_of(db, accounts, symbol), "trades": trades_of(db, accounts, symbol, today),
        "intraday": intraday_of(db, symbol, bars, peers["theme_code"] if peers else None), "day_supply": day_supply_of(db, symbol, bars), "peers": peers, "strategy": strategy_of(db, accounts, symbol, bars), "past": past_of(db, user, symbol, today),
        "finance": None,  # read from DART when the report is written
    }
    found["technical"] = technical.of(bars, found["price"])
    found["held"] = found["holding"] is not None
    found["checks"] = conditions(found)
    return found


def missing(found: dict) -> list[str]:
    """The parts that could not be read, as warnings. Not holding the stock and not having traded it are not missing data."""
    return [name for name, key in (("bars", "price"), ("kospi", "market"), ("supply", "supply"), ("themes", "themes"), ("disclosures", "disclosures"), ("minutes", "intraday")) if found[key] is None]


def _signed(value: float | None) -> str:
    return "미확인" if value is None else f"{value:+.1f}%"


def _day(day) -> str:
    day = date.fromisoformat(str(day)[:10])
    return f"{day.month}월 {day.day}일"


def _net(qty: int) -> str:
    return f"{abs(qty):,}주를 {'순매수' if qty >= 0 else '순매도'}"


def _amount(value: float) -> str:
    """Won in 억 or 조: 4120000000 is 41억 원."""
    return f"{value / 1e12:,.2f}조 원" if abs(value) >= 1e12 else f"{value / 1e8:,.0f}억 원"


LIMITS = {"bars": "저장된 일봉이 모자라 가격과 추세를 계산하지 못했다.", "kospi": "코스피 지수를 읽지 못해 시장과 견주지 못했다.", "supply": "저장된 투자자별 수급이 없다.",
          "themes": "테마의 구성 종목을 읽은 적이 없어 속한 테마를 알 수 없다.", "disclosures": "이 종목의 공시를 읽지 못했다. DART 키가 없거나 DART에 회사 코드가 없는 종목이다.",
          "news": "Tavily 키가 없어 뉴스를 읽지 않았다.", "minutes": "저장된 1분봉이 없어 하루의 흐름을 그리지 못했다.",
          "finance": "사업보고서의 재무를 읽지 못했다. DART 키가 없거나 DART에 없는 종목이다.", "value": "상장 주식 수를 읽지 못해 PER과 PBR을 계산하지 못했다.",
          "indicators": "일봉이 모자라 계산하지 못한 지표가 있다"}


def compare_line(compare: dict) -> str:
    """Where the stock ended the day against the market's ETF and its theme, each from its own close of the day before."""
    last = compare["series"][-1]
    beside = [f"{name}({_signed(last[key])})보다 {'높다' if last['stock'] > last[key] else '낮다' if last['stock'] < last[key] else '같다'}"
              for name, key in ((compare["market"]["name"] if compare["market"] else None, "market"), ("테마 중간값" if compare["theme"] else None, "theme")) if name and last[key] is not None]
    if not beside:
        return f"전날 종가보다 {_signed(last['stock'])}로 마쳤다."
    # "높다, 테마 중간값..." reads "높고 테마 중간값...".
    return f"전날 종가보다 {_signed(last['stock'])}로 마쳐 " + ", ".join(beside).replace("다, ", "고 ") + "."


def trend_lines(f: dict) -> list[str]:
    price, tech = f["price"], f["technical"]
    order = {"rising": "5일, 20일, 60일, 120일선이 차례로 놓인 정배열이다.", "falling": "120일, 60일, 20일, 5일선이 차례로 놓인 역배열이다.", "mixed": "이동평균선의 차례가 섞여 있다."}.get(tech["order"])
    ma20 = price["averages"]["ma20"]
    if not order and ma20:
        order = f"종가는 20일선 {'위' if ma20['above'] else '아래'}에 있다."
    ratio = price["turnover"]["ratio"]
    lines = [" ".join(x for x in (order, f"기준일의 거래대금은 직전 20일 평균의 {ratio:.1f}배다." if ratio is not None else None) if x)]
    cloud = tech["cloud"]
    if cloud:
        where = {"above": f"종가는 구름대 상단({portfolio.won(cloud['top_krw'])})보다 {abs(cloud['gap_pct'] or 0):.1f}% 위에 있고", "below": f"종가는 구름대 하단({portfolio.won(cloud['bottom_krw'])})보다 {abs(cloud['gap_pct'] or 0):.1f}% 아래에 있고",
                 "inside": f"종가는 구름대({portfolio.won(cloud['bottom_krw'])}에서 {portfolio.won(cloud['top_krw'])}) 안에 있고"}[cloud["position"]]
        lines.append(f"{where}, {cloud['ahead_days']}일 뒤 자리의 구름은 {'양운' if cloud['ahead'] == 'rising' else '음운'}이다.")
    near = [f"{side} {x['name']} {portfolio.won(x['price_krw'])}" for side, x in (("위로", tech["levels"]["above"]), ("아래로", tech["levels"]["below"])) if x]
    swing = price["volatility"]["atr_pct"]
    last = ([f"가까운 자리는 {', '.join(near)}이다."] if near else []) + ([f"14일 ATR은 종가의 {swing:.1f}%다."] if swing is not None else [])
    if last:
        lines.append(" ".join(last))
    return [line for line in lines if line]


def rsi_lines(rsi: dict) -> list[str]:
    zone = {"high": f"{rsi['high']}을 넘어 과열로 보는 구간이다", "low": f"{rsi['low']}보다 낮아 침체로 보는 구간이다", "middle": f"{rsi['low']}과 {rsi['high']} 사이의 중립 구간이다"}[rsi["zone"]]
    lines = [f"RSI는 {rsi['value']:.1f}이고 {zone}."]
    if rsi["before5"] is not None and rsi["before5"] != rsi["value"]:
        lines.append(f"5거래일 전의 {rsi['before5']:.1f}에서 {'올랐다' if rsi['value'] > rsi['before5'] else '내렸다'}.")
    return lines


def macd_lines(macd: dict) -> list[str]:
    lines = [f"MACD는 {portfolio.won(macd['value_krw'])}으로 시그널 {portfolio.won(macd['signal_krw'])}보다 {'높다' if macd['above'] else '낮다'}."]
    if macd["cross"]:
        ago = macd["cross"]["days_ago"]
        lines.append(f"시그널을 {'넘어선 골든크로스' if macd['cross']['kind'] == 'golden' else '밑돈 데드크로스'}가 {'기준일에' if ago == 0 else f'{ago}거래일 전에'} 있었다.")
    if macd["widening"] is not None:
        lines.append(f"둘의 차이는 전날보다 {'벌어졌다' if macd['widening'] else '좁혀졌다'}.")
    return lines


def finance_lines(fin: dict) -> list[str]:
    grew = lambda name, value: None if value is None else f"{name} {abs(value):.1f}% {'늘었' if value >= 0 else '줄었'}"  # noqa: E731
    parts = [x for x in (grew("매출은", fin["revenue_growth_pct"]), grew("영업이익은", fin["operating_growth_pct"])) if x]
    lines = []
    if parts:
        lines.append(f"{fin['year']}년 " + "고 ".join(parts) + "다.")
    last = fin["years"][-1]
    if last["operating_krw"] is not None and fin["operating_growth_pct"] is None:
        lines.append(f"{fin['year']}년 {'영업이익은' if last['operating_krw'] >= 0 else '영업손실은'} {_amount(abs(last['operating_krw']))}이다.")
    ratios = [f"{name} {value:.1f}%" for name, value in (("영업이익률", fin["margin_pct"]), ("ROE", fin["roe_pct"]), ("부채비율", fin["debt_ratio_pct"])) if value is not None]
    if ratios:
        lines.append(", ".join(ratios) + "다.")
    value = fin.get("value")
    if value:
        priced = [x for x in (f"지난 순이익의 {value['per']:.1f}배(PER)" if value["per"] is not None else None, f"자본의 {value['pbr']:.1f}배(PBR)" if value["pbr"] is not None else None) if x]
        if priced:
            lines.append(f"시가총액은 {_amount(value['market_cap_krw'])}이고 " + ", ".join(priced) + "다.")
    return lines[:3]


def filing_lines(filed: dict) -> list[str]:
    risk = filed["risk"]
    lines = [f"최근 {filed['days']}일에 위험 공시는 없다." if not risk else f"최근 {filed['days']}일에 위험 공시가 {len(risk)}건 있다: " + ", ".join(f"{r['report_nm']}({_day(r['date'])})" for r in risk[:3]) + "."]
    for row in filed["rows"]:
        detail = row.get("detail")
        if detail and len(lines) < 3:
            if detail["kind"] == "contract":
                share = f" 최근 매출액의 {detail['of_sales_pct']:.1f}%다." if detail["of_sales_pct"] is not None else ""
                lines.append(f"{_day(row['date'])} 공급계약은 {_amount(detail['amount_krw'])}이다.{share}")
            else:
                lines.append(f"{_day(row['date'])} 유상증자는 새 주식 {detail['new_shares']:,}주로 늘리기 전의 {detail['of_shares_pct']:.1f}%다.")
    return lines


def signals_of(f: dict) -> dict:
    """What speaks for the stock's rise going on and what speaks against it, each as a few words. A signal is a fact with a line drawn under it, not advice."""
    tech, price, supply, fin = f["technical"], f["price"], f["supply"], f["finance"]
    good, bad = [], []
    if tech:
        if tech["order"] in ("rising", "falling"):
            (good if tech["order"] == "rising" else bad).append("이동평균 정배열" if tech["order"] == "rising" else "이동평균 역배열")
        if tech["cloud"] and tech["cloud"]["position"] != "inside":
            (good if tech["cloud"]["position"] == "above" else bad).append("구름대 위" if tech["cloud"]["position"] == "above" else "구름대 아래")
        if tech["rsi"] and tech["rsi"]["zone"] != "middle":
            bad.append(f"RSI {tech['rsi']['value']:.1f} {'과열' if tech['rsi']['zone'] == 'high' else '침체'}")
        if tech["macd"]:
            (good if tech["macd"]["above"] else bad).append("MACD가 시그널 위" if tech["macd"]["above"] else "MACD가 시그널 아래")
        ma20 = price["averages"]["ma20"]
        if ma20 and abs(ma20["gap_pct"]) >= WIDE_GAP_PCT:
            bad.append(f"20일선과 {abs(ma20['gap_pct']):.1f}% 벌어짐")
    if supply:
        for who, side in (("외국인", supply["foreign"]), ("기관", supply["institution"])):
            if abs(side["streak_days"]) >= STREAK_DAYS:
                (good if side["streak_days"] > 0 else bad).append(f"{who} {abs(side['streak_days'])}일 연속 {'순매수' if side['streak_days'] > 0 else '순매도'}")
    if fin and fin["operating_growth_pct"] is not None:
        (good if fin["operating_growth_pct"] >= 0 else bad).append(f"영업이익 {abs(fin['operating_growth_pct']):.1f}% {'증가' if fin['operating_growth_pct'] >= 0 else '감소'}")
    if f["disclosures"] and f["disclosures"]["risk"]:
        bad.insert(0, f"위험 공시 {len(f['disclosures']['risk'])}건")
    return {"for": good[:MAX_SIGNALS], "against": bad[:MAX_SIGNALS]}


def conclusion_of(f: dict, signals: dict) -> str:
    """One sentence that puts the signals together: the trend, and whether the others agree with it."""
    name, tech = f["stock"]["name"], f["technical"]
    if not tech:
        said = f"{name}의 저장된 일봉이 모자라 가격을 확인하지 못했다."
    else:
        place, zone = (tech["cloud"] or {}).get("position"), (tech["rsi"] or {}).get("zone")
        up, down = tech["order"] == "rising" and place != "below", tech["order"] == "falling" and place != "above"
        others = signals["against"] if up else signals["for"]
        if not (up or down):
            said = f"{portfolio.j(name, '은', '는')} 추세가 뚜렷하지 않고 신호가 엇갈린다." if signals["for"] and signals["against"] else f"{portfolio.j(name, '은', '는')} 추세가 뚜렷하지 않다."
        else:
            trend = "상승 추세" if up else "하락 추세"
            extreme = "단기 과열이라" if up and zone == "high" else "단기 침체라" if down and zone == "low" else None
            said = f"{portfolio.j(name, '은', '는')} {trend}지만 {extreme} 신호가 엇갈린다." if extreme else \
                f"{portfolio.j(name, '은', '는')} {trend}지만 엇갈리는 신호가 있다." if others else f"{portfolio.j(name, '은', '는')} {trend}이고 신호가 같은 쪽이다."
    if f["disclosures"] and f["disclosures"]["risk"]:
        said += f" 최근 {f['disclosures']['days']}일에 위험 공시가 {len(f['disclosures']['risk'])}건 있다."
    return said


def title_of(name: str, report_date: date) -> str:
    return f"{name} {report_date:%y.%m.%d} 종목분석"


def text(f: dict) -> dict:
    """The report by rule: a conclusion, the signals for and against, three or fewer sentences for each part that was read, the conditions, and what could not be read."""
    tech, supply, filed, holding, day, peers = f["technical"], f["supply"], f["disclosures"], f["holding"], f["intraday"], f["peers"]
    lines: dict = {key: [] for key in ("trend", "rsi", "macd", "intraday", "finance", "peers", "supply", "day_supply", "disclosures", "news", "strategy", "holding")}
    limits = [LIMITS[name] for name in missing(f)]
    if tech:
        lines["trend"] = trend_lines(f)
        lines["rsi"] = rsi_lines(tech["rsi"]) if tech["rsi"] else []
        lines["macd"] = macd_lines(tech["macd"]) if tech["macd"] else []
        short = [name for name, key in (("이동평균 배열", "order"), ("구름대", "cloud"), ("RSI", "rsi"), ("MACD", "macd")) if tech[key] is None]
        if short:
            limits.append(f"{LIMITS['indicators']}: {', '.join(short)}.")
    if day:
        lines["intraday"] = [f"시가 {portfolio.won(day['open_krw'])}, 저가 {portfolio.won(day['low_krw'])}, 고가 {portfolio.won(day['high_krw'])}이다."]
        if day["position_pct"] is not None:
            lines["intraday"].append(f"마지막 가격은 하루 범위의 {day['position_pct']:.1f}% 자리다.")
        if day.get("compare"):
            lines["intraday"].append(compare_line(day["compare"]))
    if f["finance"]:
        lines["finance"] = finance_lines(f["finance"])
    if peers:
        lines["peers"] = [f"{peers['theme']} 테마에서 일봉이 있는 {peers['count']}종목 가운데 {peers['days']}일 수익률이 {peers["place"]}위다.", f"중간값은 {_signed(peers['median_pct'])}다."]
    if supply:
        lines["supply"] = [f"{who}은 {supply['days']}일 동안 {_net(side['d20_qty'])}했다." for who, side in (("외국인", supply["foreign"]), ("기관", supply["institution"]))]
    if f.get("day_supply") and f["day_supply"]["points"]:
        point = f["day_supply"]["points"][-1]
        lines["day_supply"].append(f"{_day(f['day_supply']['day'])} 장중 마지막 추정({point['at'][:2]}:{point['at'][2:]})에서 외국인은 {_net(point['foreign_qty'])}, 기관은 {_net(point['institution_qty'])}했다.")
    if filed:
        lines["disclosures"] = filing_lines(filed)
    for one in (f["strategy"] or [])[:3]:
        lines["strategy"].append(f"배정한 {one['name']}의 조건을 " + (f"모두 통과했다. 사는 선은 {portfolio.won(one['line_krw'])}이고 {_signed(one['gap_pct'])} 거리다." if one["passed"] else "통과하지 못했다."))
    if holding:
        lines["holding"] = [f"{holding['qty']:,}주를 보유 중이고 평균 매입가 {portfolio.won(holding['avg_price_krw'])} 대비 {_signed(holding['return_pct'])}다."]
        if holding["weight_pct"] is not None:
            lines["holding"].append(f"평가자산의 {holding['weight_pct']:.1f}%다.")
    signals = signals_of(f)
    return {"conclusion": conclusion_of(f, signals), "signals": signals, "lines": lines,
            "checks": [{"key": c["key"], "label": c["label"], "due_on": c["due_on"], "note": None} for c in f["checks"]], "limits": limits}


def read_news(db: Session, user: User, f: dict, today: date) -> tuple[list[dict] | None, list[str]]:
    """The stock's news of the last 14 days from Tavily. None without a key. The name and the code of the stock go out in the search."""
    key = external.key_of(db, user.user_id, "tavily")
    if not key:
        return None, ["news"]
    try:
        # The query of MyFin that brings news and not quote pages.
        found = news.search(key, f"{f['stock']['name']} {f['stock']['symbol']} 실적 공시 수주 이슈", today - timedelta(days=NEWS_DAYS), today, limit=NEWS_ROWS)
    except news.NewsError as error:
        return [], ["news:" + error.code]
    return found, ([] if found else ["news:empty"])


def brief(f: dict, body: dict, read: list[dict] | None) -> dict:
    """What the model is given: prices, returns, counts and names. Not the quantity, the cost or the profit of what is held, and no account."""
    price, supply, filed, trades, tech, fin, peers = f["price"], f["supply"], f["disclosures"], f["trades"], f["technical"], f["finance"], f["peers"]
    return {
        "stock": f["stock"], "as_of": str(f["as_of"]),
        "price": price and {k: price[k] for k in ("as_of", "close_krw", "returns_pct", "averages", "volatility", "range_52w")} | {"turnover_ratio": price["turnover"]["ratio"]},
        "technical": tech and {"order": tech["order"], "levels": tech["levels"], **{key: tech[key] and {k: v for k, v in tech[key].items() if k != "series"} for key in ("cloud", "rsi", "macd")}},
        "finance": fin and {k: fin[k] for k in ("year", "basis", "revenue_growth_pct", "operating_growth_pct", "margin_pct", "roe_pct", "debt_ratio_pct")} | {"per": (fin["value"] or {}).get("per"), "pbr": (fin["value"] or {}).get("pbr")},
        "peers": peers and {k: peers[k] for k in ("theme", "count", "place", "median_pct")},
        "signals": body["signals"],
        "market": f["market"] and {k: f["market"][k] for k in ("name", "index_returns_pct", "excess_pct")},
        "supply": supply and {who: {k: supply[who][k] for k in ("d5_qty", "d20_qty", "streak_days")} for who in ("foreign", "institution")},
        "themes": f["themes"] and [{"name": r["name"], "change_pct": r["change_pct"]} for r in f["themes"]["rows"][:8]],
        "disclosures": filed and {"days": filed["days"], "count": filed["count"], "risk": [{"report_nm": r["report_nm"], "date": r["date"], "risk_words": r["risk_words"]} for r in filed["risk"]],
                                  "recent": [{"report_nm": r["report_nm"], "date": r["date"]} for r in filed["rows"][:10]]},
        "holding": {"held": f["held"], "return_pct": f["holding"]["return_pct"] if f["holding"] else None},
        "my_trades": trades and {k: trades[k] for k in ("days", "count", "wins", "losses", "win_rate_pct", "avg_return_pct")},
        "checks": [{"key": c["key"], "label": c["label"], "due_on": c["due_on"]} for c in f["checks"]],
        "news": [{"no": n, "title": x["title"], "summary": x["snippet"], "date": str(x["date"]) if x["date"] else "날짜 미확인", "source": x["source"]} for n, x in enumerate(read or [], 1)],
        "by_rule": {"conclusion": body["conclusion"]},
        # Spans the report names. They are words, not measurements.
        "terms": ["1일", "5일", "9일", "12일", "14일", "26일", "20일", "30일", "60일", "90일", "120일", "52주", "5거래일", "20거래일", "60거래일"],
    }


def _numbers(written: str) -> list[str]:
    """The numbers in a sentence, with 84,500 read as one number."""
    return writer.NUMBER.findall(re.sub(r"(?<=\d),(?=\d{3})", "", written))


def _allowed(sheet: str) -> set[str]:
    found = writer.numbers(re.sub(r"(?<=\d),(?=\d{3})", "", sheet))
    # A day of a date is given as 09 and written as 9.
    return found | {str(int(n)) for n in found if n.isdigit()}


def refused(sentence: object, allowed: set[str]) -> str | None:
    """Why a sentence of the model is not kept: unusable, ai_number or ai_advice. None when it holds."""
    if not isinstance(sentence, str) or not writer.clean(sentence) or len(writer.clean(sentence)) > MAX_SENTENCE or "http" in sentence or "www." in sentence:
        return "ai_unusable"
    if any(n not in allowed for n in _numbers(sentence)):
        return "ai_number"
    return "ai_advice" if ADVICE.search(sentence) else None


def write(db: Session, user: User, f: dict, body: dict, read: list[dict] | None) -> tuple[ai.Answer | None, list[str]]:
    """Has the chosen model rewrite the conclusion, explain each condition, and say what the news said. Puts what holds into `body`.

    Returns who wrote and what was thrown away. No model chosen: the rule's text stays and nothing is warned.
    """
    sheet = json.dumps(brief(f, body, read), ensure_ascii=False, default=str)
    try:
        answer = ai.ask(db, user, SYSTEM, "사실:\n" + sheet)
    except ai.AiError as error:
        return None, ["ai:" + error.code]
    if answer is None:
        return None, []
    try:
        written = writer._object(answer.text)
    except ValueError:
        return None, ["ai:not_json"]
    allowed, warnings, kept = _allowed(sheet), [], 0
    why = refused(written.get("conclusion"), allowed)
    if why:
        warnings.append(f"{why}:conclusion")
    else:
        body["conclusion"], kept = writer.clean(written["conclusion"]) + ".", kept + 1
    notes = written.get("checks") if isinstance(written.get("checks"), dict) else {}
    for check in body["checks"]:
        if check["key"] in notes:
            why = refused(notes[check["key"]], allowed)
            if why:
                warnings.append(f"{why}:check:{check['key']}")
            else:
                check["note"], kept = writer.clean(notes[check["key"]]) + ".", kept + 1
    told = written.get("news") if isinstance(written.get("news"), dict) else {}
    if read and told.get("lines"):
        said = [line for line in told["lines"] if isinstance(line, str)][:2]
        refs = [n for n in told.get("refs") or [] if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(read)]
        bad = next((refused(line, allowed) for line in said if refused(line, allowed)), None)
        if bad or not said:
            warnings.append(f"{bad or 'ai_unusable'}:news")
        elif not refs:
            warnings.append("ai_news_no_source")
        else:
            body["lines"]["news"], kept = [writer.clean(line) + "." for line in said], kept + 1
            for n in refs:
                read[n - 1]["used"] = True
    return (answer if kept else None), warnings


def sources(f: dict, read: list[dict] | None) -> list[dict]:
    """The filings and the headlines the report read."""
    filed = f["disclosures"] or {"rows": []}
    name = f["stock"]["name"]
    return [{"kind": "disclosure", "title": f"{name} {d['report_nm']}", "url": d["url"], "date": d["date"], "source": "DART", "symbol": d["symbol"]} for d in filed["rows"]] \
        + [{"kind": "news", "title": x["title"], "url": x["url"], "date": x["date"], "source": x["source"], "about": name, "used": bool(x.get("used"))} for x in read or []]
