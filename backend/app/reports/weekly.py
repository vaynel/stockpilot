"""The weekly report: did the week reach its goal, and where the profit came from.

`facts` is every number the six cards show. `titles` is the conclusion each card opens with, made by rule from the
same numbers, so the report reads without a language model. Data the server can not read yet is None, never a guess.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from .. import performance
from ..brokers.base import KST
from ..market import series, themes
from ..models import (Account, AccountDaily, AccountStop, BacktestRun, DailyBar, Fill, JournalDay, MarketDay, MarketInvestorDay, MarketQuote, Notification, Order, PositionDaily, RealizedMatch, Stock, Strategy, StrategyVersion, ThemeDay, TradePlan, User,
                      UserSetting)

WEEKS = 8
# How a plan that bought nothing ended, as the report groups it.
MISSED = {"expired": "missed_line", "chase": "chased"}
WEEKDAYS = "월화수목금토일"


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def label(monday: date) -> str:
    """12월 1주: the month the week's Thursday falls in, and which of its weeks."""
    thursday = monday + timedelta(days=3)
    return f"{thursday.month}월 {(thursday.day - 1) // 7 + 1}주"


def _start(day: date) -> datetime:
    return datetime.combine(day, time(), KST)


def _num(value) -> float | None:
    return None if value is None else float(value)


def plain(theme: str | None) -> str | None:
    """The broker writes a theme as 반도체_생산. The report reads it as 반도체 생산."""
    return theme.replace("_", " ") if theme else theme


def expiry_days(start: date, end: date) -> list[dict]:
    """Option expiry days in the range: the second Thursday of each month. In March, June, September and December futures expire too."""
    found = []
    month = start.replace(day=1)
    while month <= end:
        first_thursday = month + timedelta(days=(3 - month.weekday()) % 7)
        day = first_thursday + timedelta(days=7)
        if start <= day <= end:
            found.append({"date": day, "label": "선물옵션 동시 만기일" if day.month % 3 == 0 else "옵션 만기일"})
        month = (month + timedelta(days=32)).replace(day=1)
    return found


def trades_of(db: Session, account_ids: list[int], monday: date, friday: date) -> dict:
    rows = db.scalars(select(RealizedMatch).where(RealizedMatch.account_id.in_(account_ids or [0]), RealizedMatch.exit_at >= _start(monday),
                                                  RealizedMatch.exit_at < _start(friday + timedelta(days=1))).order_by(RealizedMatch.exit_at, RealizedMatch.match_id)).all()
    names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_({r.symbol for r in rows} or {""}))).all())
    wins = [r for r in rows if r.net_pnl_krw > 0]
    losses = [r for r in rows if r.net_pnl_krw <= 0]
    gain = sum((r.net_pnl_krw for r in wins), Decimal(0))
    loss = -sum((r.net_pnl_krw for r in losses), Decimal(0))
    rated = [r for r in rows if r.return_pct is not None]

    def one(r: RealizedMatch | None) -> dict | None:
        return None if r is None else {"symbol": r.symbol, "name": names.get(r.symbol, r.symbol), "return_pct": _num(r.return_pct), "pnl_krw": _num(r.net_pnl_krw),
                                       "date": r.exit_at.astimezone(KST).date(), "method": r.method}

    by_day: dict[date, Decimal] = {}
    for r in rows:
        day = r.exit_at.astimezone(KST).date()
        by_day[day] = by_day.get(day, Decimal(0)) + r.net_pnl_krw
    return {
        "count": len(rows), "wins": len(wins), "losses": len(losses), "results": [r.net_pnl_krw > 0 for r in rows],
        "win_rate_pct": round(len(wins) / len(rows) * 100, 1) if rows else None,
        # Average win over average loss. None without both a win and a loss.
        "payoff": round(float((gain / len(wins)) / (loss / len(losses))), 2) if wins and losses and loss > 0 else None,
        "pnl_krw": _num(gain - loss),
        "auto_pnl_krw": _num(sum((r.net_pnl_krw for r in rows if r.method == "auto"), Decimal(0))),
        "personal_pnl_krw": _num(sum((r.net_pnl_krw for r in rows if r.method != "auto"), Decimal(0))),
        "best": one(max(rated, key=lambda r: r.return_pct, default=None)), "worst": one(min(rated, key=lambda r: r.return_pct, default=None)),
        "rows": [one(r) for r in rows],
        "days": [{"date": monday + timedelta(days=n), "realized_pnl_krw": _num(by_day.get(monday + timedelta(days=n)))} for n in range(5)],
    }


def plans_of(db: Session, account_ids: list[int], user_id: int, monday: date, friday: date) -> dict:
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_(account_ids or [0]), TradePlan.trade_date >= monday, TradePlan.trade_date <= friday)).all()
    bought = [p for p in plans if p.bought_krw > 0]
    idle = [p for p in plans if p.bought_krw <= 0 and p.state == "closed"]
    missed = {"missed_line": 0, "chased": 0, "other": 0}
    for p in idle:
        missed[MISSED.get(p.close_reason or "", "other")] += 1
    exits: dict[str, int] = {}
    for p in bought:
        if p.state == "closed":
            exits[p.close_reason or "manual"] = exits.get(p.close_reason or "manual", 0) + 1
    stops = db.scalar(select(func.count()).select_from(AccountStop).where(AccountStop.account_id.in_(account_ids or [0]), AccountStop.occurred_at >= _start(monday),
                                                                          AccountStop.occurred_at < _start(friday + timedelta(days=1))))
    stalls = db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user_id, Notification.kind == "watcher_stalled", Notification.dedupe_key.like("watcher_stalled:%"),
                                                                            Notification.created_at >= _start(monday), Notification.created_at < _start(friday + timedelta(days=1))))
    return {"total": len(plans), "bought": len(bought), "open": len(plans) - len(bought) - len(idle), **missed, "exits": exits, "account_stops": stops, "watcher_stalls": stalls}


def strategies_of(db: Session, account_ids: list[int], user_id: int, monday: date, friday: date) -> list[dict]:
    """Performance by strategy version in the week, alongside the version's newest succeeded backtest."""
    plans = db.scalars(select(TradePlan).where(TradePlan.account_id.in_(account_ids or [0]), TradePlan.trade_date >= monday, TradePlan.trade_date <= friday,
                                               TradePlan.version_id.is_not(None))).all()
    if not plans:
        return []
    vids = sorted({p.version_id for p in plans if p.version_id is not None})
    meta = {vid: (name, vno) for vid, name, vno in db.execute(select(StrategyVersion.version_id, Strategy.name, StrategyVersion.version_no)
                                                              .join(Strategy, Strategy.strategy_id == StrategyVersion.strategy_id).where(StrategyVersion.version_id.in_(vids)))}
    # Prefer the newest succeeded formal backtest for each version, falling back to any succeeded run.
    runs = db.scalars(select(BacktestRun).where(BacktestRun.user_id == user_id, BacktestRun.version_id.in_(vids), BacktestRun.status == "succeeded")
                      .order_by(BacktestRun.finished_at.desc(), BacktestRun.run_id.desc())).all()
    bt: dict[int, dict] = {}
    for run in runs:
        if run.metrics and (run.version_id not in bt or (run.purpose == "formal" and bt[run.version_id]["purpose"] != "formal")):
            bt[run.version_id] = {"purpose": run.purpose, "return_pct": _num(run.metrics.get("return_pct")), "win_rate_pct": _num(run.metrics.get("win_rate_pct"))}
    grouped: dict[int, list[TradePlan]] = {}
    for plan in plans:
        grouped.setdefault(plan.version_id, []).append(plan)
    found = []
    for vid, items in grouped.items():
        name, vno = meta.get(vid, (f"전략 #{vid}", 1))
        bought = [p for p in items if p.bought_krw > 0]
        closed = [p for p in bought if p.state == "closed"]
        pnl = sum((p.sold_krw - p.bought_krw for p in closed), Decimal(0))
        cost = sum((p.bought_krw for p in closed), Decimal(0))
        wins = sum(1 for p in closed if p.sold_krw > p.bought_krw)
        ref = bt.get(vid, {})
        found.append({
            "version_id": str(vid), "strategy_name": name, "version_no": vno,
            "plans": len(items), "bought": len(bought), "closed": len(closed), "wins": wins, "losses": len(closed) - wins,
            "pnl_krw": _num(pnl) if closed else None,
            "return_pct": round(float(pnl / cost * 100), 2) if closed and cost > 0 else None,
            "backtest_return_pct": ref.get("return_pct"), "backtest_win_rate_pct": ref.get("win_rate_pct"),
        })
    return sorted(found, key=lambda r: (-(r["pnl_krw"] or 0), -r["bought"], r["strategy_name"]))


def movers_of(db: Session, monday: date, friday: date, trades: dict) -> list[dict]:
    """What moved most in the week: the two themes that rose and fell most at the close, and the investor's best and worst trade.

    `why` is the cause the news gives. It stays None until the report reads news.
    """
    total: dict[str, list] = {}
    for row in db.scalars(select(ThemeDay).where(ThemeDay.trade_date >= monday, ThemeDay.trade_date <= friday, ThemeDay.slot == "close")):
        entry = total.setdefault(row.theme_code, [row.name, Decimal(0), None, Decimal(0)])
        entry[1] += row.change_pct
        if abs(row.change_pct) >= abs(entry[3]):
            entry[2], entry[3] = row.trade_date, row.change_pct
    ranked = sorted(total.values(), key=lambda e: e[1])
    picked = ([ranked[-1]] if ranked and ranked[-1][1] > 0 else []) + ([ranked[0]] if len(ranked) > 1 and ranked[0][1] < 0 else [])
    found = [{"kind": "theme", "name": plain(name), "change_pct": round(float(change), 1), "date": day, "mine": None, "why": None} for name, change, day, _ in picked]
    for trade in (trades["best"], trades["worst"]):
        if trade and trade["return_pct"] is not None and not any(m["kind"] == "stock" and m["name"] == trade["name"] for m in found):
            found.append({"kind": "stock", "name": trade["name"], "symbol": trade["symbol"], "change_pct": round(trade["return_pct"], 1), "date": trade["date"], "mine": "traded", "why": None})
    return found


def _closing_themes(db: Session, monday: date, until: date) -> list[dict]:
    total = {}
    for row in db.scalars(select(ThemeDay).where(ThemeDay.trade_date.between(monday, until), ThemeDay.slot == "close").order_by(ThemeDay.trade_date, ThemeDay.theme_code)):
        entry = total.setdefault(row.theme_code, {"code": row.theme_code, "name": plain(row.name), "change": Decimal(0), "stocks": "", "names": set()})
        entry["change"] += row.change_pct
        if row.main_stocks:
            entry["stocks"] = row.main_stocks
            entry["names"].update(_stock_names(row.main_stocks))
    return sorted(total.values(), key=lambda entry: (-entry["change"], entry["code"]))


def _stock_names(raw: str) -> list[str]:
    return [name.strip() for name in raw.split(",") if name.strip()]


def _rank_rows(ranked: list[dict], up: int, down: int) -> dict:
    def one(entry):
        return {"name": entry["name"], "change_pct": round(float(entry["change"]), 1), "stocks": entry["stocks"]}
    return {"up": [one(e) for e in ranked[:up] if e["change"] > 0], "down": [one(e) for e in ranked[::-1][:down] if e["change"] < 0]}


def theme_ranks(db: Session, monday: date, friday: date, up: int = 5, down: int = 3) -> dict:
    return _rank_rows(_closing_themes(db, monday, friday), up, down)


def _auto_activity(db: Session, ids: list[int], monday: date, until: date, trades: dict):
    start, end = _start(monday), _start(until + timedelta(days=1))
    buys = defaultdict(set)
    # Stored single fills and order totals may describe the same purchase. Only its symbol and date count.
    for symbol, at in db.execute(select(Fill.symbol, Fill.executed_at).where(
            Fill.account_id.in_(ids), Fill.side == "buy", Fill.source == "auto", Fill.qty > 0, Fill.executed_at >= start, Fill.executed_at < end)):
        buys[symbol].add(at.astimezone(KST).date())
    for symbol, at in db.execute(select(Order.symbol, Order.filled_at).where(
            Order.account_id.in_(ids), Order.side == "buy", Order.source == "auto", Order.filled_qty > 0, Order.filled_at >= start, Order.filled_at < end)):
        buys[symbol].add(at.astimezone(KST).date())
    # Some imported trades only retain the matched buy. A later week's sale cannot supply evidence for this report.
    for symbol, at in db.execute(select(RealizedMatch.symbol, RealizedMatch.entry_at).where(
            RealizedMatch.account_id.in_(ids), RealizedMatch.method == "auto", RealizedMatch.entry_source == "auto",
            RealizedMatch.entry_at >= start, RealizedMatch.entry_at < end, RealizedMatch.exit_at < end)):
        buys[symbol].add(at.astimezone(KST).date())
    plans = defaultdict(set)
    for symbol, day in db.execute(select(TradePlan.symbol, TradePlan.trade_date).where(
            TradePlan.account_id.in_(ids), TradePlan.trade_date.between(monday, until),
            or_(TradePlan.assignment_id.is_not(None), TradePlan.version_id.is_not(None)))):
        plans[symbol].add(day)
    exits = defaultdict(list)
    for row in trades["rows"]:
        if row["method"] == "auto":
            exits[row["symbol"]].append(row["pnl_krw"])
    return buys, plans, exits


def _stock_comparisons(db: Session, symbols: set[str], monday: date, until: date):
    # Use common market dates so a stock with a stale bar cannot appear to have a full week of returns.
    first = monday - timedelta(days=14)
    sessions = set(db.scalars(select(MarketDay.day).where(MarketDay.day.between(first, until), MarketDay.is_open.is_(True))))
    sessions.update(day for day, _ in series.closes(db, "kospi", first, until))
    base = max((d for d in sessions if d < monday), default=None)
    # A calendar row exists before the day's close. End at the latest actually collected session in the week.
    last = db.scalar(select(func.max(DailyBar.trade_date)).where(DailyBar.trade_date.between(monday, until)))
    if base is None:
        base = db.scalar(select(func.max(DailyBar.trade_date)).where(DailyBar.trade_date >= first, DailyBar.trade_date < monday))
    closes = {}
    if base and last and symbols:
        closes = {(symbol, day): close for symbol, day, close in db.execute(select(DailyBar.symbol, DailyBar.trade_date, DailyBar.close_krw)
                  .where(DailyBar.symbol.in_(symbols), DailyBar.trade_date.in_([base, last])))}
    return base, last, closes


def _review_stock(symbol: str, name: str, base, last, before, after, buys, plans, exits) -> dict:
    change = round(float((after / before - 1) * 100), 2) if before and after and before > 0 and after > 0 else None
    pnl = exits.get(symbol, [])
    return {"symbol": symbol, "name": name, "start_date": base, "end_date": last, "change_pct": change,
            "buy_days": sorted(buys.get(symbol, [])), "plan_days": sorted(plans.get(symbol, [])), "exit_count": len(pnl),
            "realized_pnl_krw": sum(pnl) if pnl else None}


def _market_leaders(db: Session, base, last, buys, plans, exits, selected_themes) -> dict:
    found = {"start_date": base, "end_date": last, "measured_count": 0, "stocks": []}
    if not base or not last:
        return found
    end_bar = aliased(DailyBar)
    rows = db.execute(select(DailyBar.symbol, Stock.name, DailyBar.close_krw, end_bar.close_krw, func.count().over())
                      .join(end_bar, end_bar.symbol == DailyBar.symbol).outerjoin(Stock, Stock.symbol == DailyBar.symbol)
                      .where(DailyBar.trade_date == base, end_bar.trade_date == last, DailyBar.close_krw > 0, end_bar.close_krw > 0)
                      .order_by((end_bar.close_krw / DailyBar.close_krw).desc(), DailyBar.symbol).limit(5))
    for symbol, name, before, after, count in rows:
        found["measured_count"] = count
        if after > before:
            row = _review_stock(symbol, name or symbol, base, last, before, after, buys, plans, exits)
            row["themes"] = [theme["name"] for theme in selected_themes if any(s["symbol"] == symbol for s in theme["stocks"])]
            found["stocks"].append(row)
    return found


def auto_review(db: Session, ids: list[int], monday: date, until: date, leaders: dict, closing: list[dict], trades: dict) -> dict:
    """Cross this week's observed leading names with recorded automation. Neither a buy nor a missed gain is inferred from a plan."""
    themes_seen = {}
    for day, entries in sorted(leaders.items()):
        for item in entries:
            theme = themes_seen.setdefault(item["theme_code"], {"name": plain(item["name"]), "morning_days": [], "close_rank": None, "change_sum_pct": None, "names": set()})
            theme["morning_days"].append(day)
            theme["names"].update(_stock_names(item["main_stocks"]))
    for rank, item in enumerate(closing[:5], 1):
        if item["change"] <= 0:
            break
        theme = themes_seen.setdefault(item["code"], {"name": item["name"], "morning_days": [], "names": set()})
        theme.update(close_rank=rank, change_sum_pct=round(float(item["change"]), 1))
        theme["names"].update(item["names"])
    names = {name for item in themes_seen.values() for name in item["names"]}
    matches = defaultdict(set)
    display_names = {}
    for symbol, name in db.execute(select(Stock.symbol, Stock.name).where(or_(Stock.name.in_(names), Stock.symbol.in_(names)))):
        matches[name].add(symbol)
        matches[symbol].add(symbol)
        display_names[symbol] = name
    resolved = {name: next(iter(matches[name])) for name in names if len(matches[name]) == 1}
    symbols = set(resolved.values())
    base, last, closes = _stock_comparisons(db, symbols, monday, until)
    buys, plans, exits = _auto_activity(db, ids, monday, until, trades)
    stocks = {symbol: _review_stock(symbol, display_names[symbol], base, last, closes.get((symbol, base)), closes.get((symbol, last)), buys, plans, exits)
              for symbol in symbols}
    for item in themes_seen.values():
        recorded = item.pop("names")
        found = [stocks[s] for s in {resolved[n] for n in recorded if n in resolved}]
        item["stocks"] = sorted(found, key=lambda row: (row["change_pct"] is None, -(row["change_pct"] or 0), row["symbol"]))
        item["unmatched_names"] = sorted(recorded - resolved.keys())
    rising = [row for row in stocks.values() if row["change_pct"] is not None and row["change_pct"] > 0]
    bought = sum(bool(row["buy_days"]) for row in rising)
    sample_pnl = [pnl for symbol in symbols for pnl in exits.get(symbol, [])]
    all_pnl = [pnl for amounts in exits.values() for pnl in amounts]
    bought_names = dict(db.execute(select(Stock.symbol, Stock.name).where(Stock.symbol.in_(buys.keys()))).all()) if buys else {}
    bought_stocks = [{"symbol": symbol, "name": bought_names.get(symbol, symbol), "buy_days": sorted(days)}
                     for symbol, days in sorted(buys.items(), key=lambda item: (-max(item[1]).toordinal(), item[0]))]
    return {"themes": list(themes_seen.values()), "market_leaders": _market_leaders(db, base, last, buys, plans, exits, themes_seen.values()),
            "sample": {"named_count": len(symbols) + len(names - resolved.keys()), "matched_count": len(symbols), "rising_count": len(rising),
                       "measured_count": sum(row["change_pct"] is not None for row in stocks.values()),
                       "bought_rising_count": bought, "planned_only_rising_count": sum(bool(row["plan_days"]) and not row["buy_days"] for row in rising),
                       "unbought_rising_count": len(rising) - bought, "closed_count": len(sample_pnl), "realized_pnl_krw": sum(sample_pnl) if sample_pnl else None},
            "auto": {"buy_symbols": len(buys), "bought_stocks": bought_stocks, "plan_symbols": len(plans), "exit_count": len(all_pnl), "realized_pnl_krw": sum(all_pnl) if all_pnl else None}}


def holdings_of(db: Session, account_ids: list[int], monday: date, until: date) -> list[dict]:
    """What was held at the end of the week and how each stock's price moved over it. A stock bought in the week is measured from what was paid."""
    ids = account_ids or [0]
    end = db.scalar(select(func.max(PositionDaily.trade_date)).where(PositionDaily.account_id.in_(ids), PositionDaily.trade_date >= monday, PositionDaily.trade_date <= until))
    if end is None:
        return []
    base = db.scalar(select(func.max(PositionDaily.trade_date)).where(PositionDaily.account_id.in_(ids), PositionDaily.trade_date < monday, PositionDaily.trade_date >= monday - timedelta(days=10)))
    before = {r.symbol: r for r in db.scalars(select(PositionDaily).where(PositionDaily.account_id.in_(ids), PositionDaily.trade_date == base))} if base else {}
    by: dict[str, dict] = {}
    for r in db.scalars(select(PositionDaily).where(PositionDaily.account_id.in_(ids), PositionDaily.trade_date == end, PositionDaily.position_qty > 0)):
        row = by.setdefault(r.symbol, {"symbol": r.symbol, "name": r.name or r.symbol, "value_krw": Decimal(0), "pnl_krw": Decimal(0), "close": r.close_price_krw, "paid": r.avg_price_krw})
        row["value_krw"] += r.value_krw
        row["pnl_krw"] += r.valuation_pnl_krw
    found = []
    for symbol, row in by.items():
        start = before[symbol].close_price_krw if symbol in before else row["paid"]
        found.append({"symbol": symbol, "name": row["name"], "value_krw": _num(row["value_krw"]), "pnl_krw": _num(row["pnl_krw"]), "new": symbol not in before,
                      "change_pct": round(float(row["close"] / start - 1) * 100, 1) if start else None})
    return sorted(found, key=lambda r: -(r["value_krw"] or 0))


def carry_of(db: Session, account_ids: list[int], until: date) -> dict | None:
    """What the week hands to the next: the share of the assets still in cash on the last recorded day."""
    ids = account_ids or [0]
    day = db.scalar(select(func.max(AccountDaily.trade_date)).where(AccountDaily.account_id.in_(ids), AccountDaily.trade_date <= until, AccountDaily.trade_date >= until - timedelta(days=6)))
    if day is None:
        return None
    equity, cash, known = db.execute(select(func.sum(AccountDaily.equity_krw), func.sum(AccountDaily.cash_krw), func.count(AccountDaily.cash_krw)).where(AccountDaily.account_id.in_(ids), AccountDaily.trade_date == day)).one()
    return {"date": day, "equity_krw": _num(equity), "cash_pct": round(float(cash / equity * 100), 1) if known and equity else None}


# The six tiles of the market card: the series, whether its level or its change is the headline, and the unit of the change.
TILES = (("usdkrw", "close", "%"), ("us10y", "close", "%p"), ("kr3y", "close", "%p"), ("nasdaq", "change", "%"), ("sox", "change", "%"))


def _week_change(rows: list[tuple[date, float]], monday: date, unit: str) -> dict | None:
    """The last close of the week against the last close before it. None without both."""
    before = [c for d, c in rows if d < monday]
    inside = [(d, c) for d, c in rows if d >= monday]
    if not before or not inside:
        return None
    base, (day, last) = before[-1], inside[-1]
    change = round(last - base, 3) if unit == "%p" else round((last / base - 1) * 100, 2)
    return {"close": last, "change": change, "unit": unit, "as_of": day, "spark": [base] + [c for _, c in inside]}


def market_of(db: Session, monday: date, until: date) -> dict:
    """Indices, who bought, and the tiles. Each is None when its series has no stored days for the week."""
    read = lambda name: series.closes(db, name, monday - timedelta(days=10), until)  # noqa: E731
    indices = [{"key": key, "name": series.NAMES[key], **change} for key in series.INDICES if (change := _week_change(read(key), monday, "%"))]
    tiles = [{"key": key, "name": series.NAMES[key], "show": show, **change} for key, show, unit in TILES if (change := _week_change(read(key), monday, unit))]
    night = db.scalar(select(MarketQuote).where(MarketQuote.series == series.NIGHT, MarketQuote.trade_date >= monday, MarketQuote.trade_date <= until).order_by(MarketQuote.trade_date.desc()).limit(1))
    if night and night.change_pct is not None:
        tiles.append({"key": series.NIGHT, "name": series.NAMES[series.NIGHT], "show": "change", "close": float(night.close), "change": float(night.change_pct), "unit": "%", "as_of": night.trade_date, "spark": []})
    bought = db.execute(select(func.sum(MarketInvestorDay.foreign_mkrw), func.sum(MarketInvestorDay.institution_mkrw), func.count()).where(
        MarketInvestorDay.trade_date >= monday, MarketInvestorDay.trade_date <= until)).one()
    # Million won to hundred million won (억).
    investors = {"foreign_100m": round(int(bought[0]) / 100), "institution_100m": round(int(bought[1]) / 100)} if bought[2] else None
    by_day = db.execute(select(MarketInvestorDay.trade_date, func.sum(MarketInvestorDay.foreign_mkrw), func.sum(MarketInvestorDay.institution_mkrw)).where(
        MarketInvestorDay.trade_date >= monday, MarketInvestorDay.trade_date <= until).group_by(MarketInvestorDay.trade_date).order_by(MarketInvestorDay.trade_date)).all()
    investor_days = [{"date": day, "foreign_100m": round(int(foreign) / 100), "institution_100m": round(int(institution) / 100)} for day, foreign, institution in by_day]
    return {"indices": indices or None, "investors": investors, "investor_days": investor_days or None, "tiles": tiles or None, "night_futures_pct": float(night.change_pct) if night and night.change_pct is not None else None}


def facts(db: Session, user: User, monday: date, today: date) -> dict:
    friday = monday + timedelta(days=4)
    until = min(friday, today)
    accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    every = [a.account_id for a in accounts]
    connected = [a.account_id for a in accounts if a.credential]
    setting = db.get(UserSetting, user.user_id)
    goal_pct = _num(setting.weekly_goal_pct) if setting else None

    this = performance.week(db, connected, monday, until)
    last = this["days"][-1] if this["days"] else None
    return_pct = last["return_pct"] if last else None
    earlier, previous = [], Decimal(0)
    for day in this["days"]:
        profit = day["profit_krw"]
        earlier.append({"date": day["date"], "profit_krw": _num(profit - previous) if profit is not None else None})
        previous = profit if profit is not None else previous
    weeks = []
    for n in range(WEEKS - 1, -1, -1):
        start = monday - timedelta(days=7 * n)
        days = this["days"] if n == 0 else performance.week(db, connected, start, start + timedelta(days=4))["days"]
        weeks.append({"start": start, "label": label(start), "return_pct": days[-1]["return_pct"] if days else None})
    measured = [w for w in weeks if w["return_pct"] is not None]

    trades = trades_of(db, every, monday, until)
    led = themes.leading_by_day(db, monday, until, top=1)
    closing = _closing_themes(db, monday, until)
    journals = db.scalars(select(JournalDay).where(JournalDay.user_id == user.user_id, JournalDay.trade_date >= monday, JournalDay.trade_date <= until).order_by(JournalDay.trade_date)).all()
    next_monday = monday + timedelta(days=7)
    market = market_of(db, monday, until)
    base_date = this["base_date"]
    as_of = last["date"] if last else None
    kospi_pct = None
    if return_pct is not None and base_date and as_of:
        closes = dict(series.closes(db, "kospi", base_date, as_of))
        if closes.get(base_date) and closes.get(as_of):
            kospi_pct = round((closes[as_of] / closes[base_date] - 1) * 100, 2)
    return {
        "week": {"start": monday, "end": friday, "until": until, "label": label(monday), "complete": today > friday or (today == friday and bool(last) and last["date"] == friday)},
        "goal": {
            "base_date": base_date, "as_of": as_of, "kospi_pct": kospi_pct,
            "excess_pct": round(return_pct - kospi_pct, 2) if kospi_pct is not None else None,
            "return_pct": return_pct, "goal_pct": goal_pct,
            "reached": None if return_pct is None or goal_pct is None else return_pct >= goal_pct,
            "gap_pct": None if return_pct is None or goal_pct is None else round(return_pct - goal_pct, 2),
            "profit_krw": _num(last["profit_krw"]) if last else None, "base_equity_krw": _num(this["base_equity_krw"]),
            "net_transfer_krw": _num(last["net_transfer_krw"]) if last else None, "days": earlier,
        },
        "weeks": {"rows": weeks, "measured": len(measured), "positive": sum(1 for w in measured if w["return_pct"] > 0),
                  "reached": None if goal_pct is None else sum(1 for w in measured if w["return_pct"] >= goal_pct)},
        "market": {
            "themes": [{"date": monday + timedelta(days=n), "name": plain((led.get(monday + timedelta(days=n)) or [{}])[0].get("name"))} for n in range(5)],
            "indices": market["indices"], "investors": market["investors"], "investor_days": market["investor_days"], "tiles": market["tiles"],
            "theme_ranks": _rank_rows(closing, 5, 3),
        },
        "auto_review": auto_review(db, every, monday, until, led, closing, trades),
        "holdings": holdings_of(db, connected, monday, until),
        "movers": movers_of(db, monday, until, trades),
        "trades": trades,
        "plans": plans_of(db, every, user.user_id, monday, until),
        "strategies": strategies_of(db, every, user.user_id, monday, until),
        "journal": [{"date": j.trade_date, "next_action": str(j.content.get("next_action") or "").strip()} for j in journals if str(j.content.get("next_action") or "").strip()],
        "journal_notes": [
            {"date": j.trade_date, "memo": str(j.content.get("memo") or "").strip(), "next_action": str(j.content.get("next_action") or "").strip(),
             "reviews": [r.text.strip() for r in j.reviews if r.text.strip()]}
            for j in journals
            if str(j.content.get("memo") or "").strip() or str(j.content.get("next_action") or "").strip() or any(r.text.strip() for r in j.reviews)
        ],
        "next": {"start": next_monday, "schedule": expiry_days(next_monday, next_monday + timedelta(days=4)), "night_futures_pct": market["night_futures_pct"],
                 "carry": carry_of(db, connected, until)},
    }


def _signed(value: float, digits: int = 1) -> str:
    return f"{value:+.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:+.0f}"


def _gap(value: float) -> str:
    return f"{abs(value):.2f}".rstrip("0").rstrip(".")


def titles(f: dict) -> dict:
    """The conclusion of each card, made by rule from the facts."""
    goal, weeks, trades, plans, nxt = f["goal"], f["weeks"], f["trades"], f["plans"], f["next"]
    if goal["return_pct"] is None:
        first = "이번 주의 자산 기록이 아직 없습니다"
    elif goal["goal_pct"] is None:
        first = f"이번 주 수익률 {_signed(goal['return_pct'], 2)}%"
    elif goal["reached"]:
        first = "목표를 이룬 한 주" if goal["gap_pct"] == 0 else f"목표를 {_gap(goal['gap_pct'])}%p 넘긴 한 주"
    else:
        first = f"목표에 {_gap(goal['gap_pct'])}%p 모자란 한 주"
    second = f"{weeks['measured']}주 가운데 {weeks['positive']}주가 플러스" if weeks["measured"] else "지난 주들의 자산 기록이 없습니다"
    led = [t["name"] for t in f["market"]["themes"] if t["name"]]
    top = max(set(led), key=led.count) if led else None
    moved = ", ".join(f"{i['name']} {_signed(i['change'], 1)}%" for i in f["market"]["indices"] or [])
    third = ", ".join(filter(None, [moved, f"주도 테마는 {led.count(top)}일 동안 {top}" if top else None])) or "이번 주의 증시 기록이 없습니다"
    movers = f["movers"]
    up = next((m for m in movers if m["change_pct"] > 0), None)
    down = next((m for m in movers if m["change_pct"] < 0), None)
    fourth = " ".join(filter(None, [f"{up['name']} 오르고" if up and down else f"{up['name']} 상승" if up else None,
                                    f"{down['name']} 내렸다" if down and up else f"{down['name']} 하락" if down else None])) or "크게 움직인 것이 없습니다"
    if not trades["count"]:
        fifth = "이번 주에 청산한 매매가 없습니다"
    else:
        fifth = f"{trades['wins']}승 {trades['losses']}패"
        if trades["pnl_krw"] and trades["pnl_krw"] > 0 and trades["auto_pnl_krw"] > 0:
            fifth += f", 번 돈의 {round(trades['auto_pnl_krw'] / trades['pnl_krw'] * 100)}%는 자동매매"
        elif plans["total"]:
            fifth += f", 자동매매 계획 {plans['total']}건 가운데 {plans['bought']}건 매수"
    days = [f"{WEEKDAYS[s['date'].weekday()]}요일 {s['label']}" for s in nxt["schedule"]]
    night = nxt["night_futures_pct"]
    sixth = ", ".join(([f"야간선물 {_signed(night, 2)}%"] if night is not None else []) + days) or "다음 주에 정해진 만기일이 없습니다"
    return {"goal": first, "weeks": second, "market": third, "movers": fourth, "trades": fifth, "next": sixth}


def _won(value: float | None) -> str:
    if value is None:
        return "미확인"
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return f"{sign}{abs(round(value)):,}원"


def prose(f: dict) -> dict:
    """One-line summary and four short chapter paragraphs written by rule from the facts."""
    goal, weeks, trades, plans, market, nxt = f["goal"], f["weeks"], f["trades"], f["plans"], f["market"], f["next"]
    kospi = next((i for i in (market.get("indices") or []) if i["key"] == "kospi"), None)

    if goal["return_pct"] is None:
        summary = "이번 주 자산 기록이 없어 수익률을 계산하지 못했습니다. 계좌를 연결하면 날마다 기록됩니다."
    else:
        parts = [f"이번 주 수익률은 {_signed(goal['return_pct'], 2)}%({_won(goal['profit_krw'])})입니다."]
        if goal["goal_pct"] is not None:
            parts.append(f"주간 목표 {goal['goal_pct']}%를 {'달성했습니다' if goal['reached'] else f'{_gap(goal['gap_pct'])}%p 밑돌았습니다'}.")
        if kospi is not None:
            diff = round(goal["return_pct"] - kospi["change"], 1)
            parts.append(f"코스피({_signed(kospi['change'], 1)}%)보다 {abs(diff):.1f}%p {'앞섰습니다' if diff >= 0 else '뒤졌습니다'}." if diff else "코스피와 같은 흐름이었습니다.")
        summary = " ".join(parts)

    # 1. Performance & 8-week trend
    perf_lines = []
    if goal["return_pct"] is not None:
        transfer = f" 주중 순입출금 {_won(goal['net_transfer_krw'])}은 수익률에서 뺐습니다." if goal.get("net_transfer_krw") else ""
        perf_lines.append(f"주초 자산 {abs(round(goal['base_equity_krw'])):,}원 기준 이번 주 손익은 {_won(goal['profit_krw'])}({ _signed(goal['return_pct'], 2)}%)입니다.{transfer}" if goal.get("base_equity_krw") is not None else summary)
    if weeks["measured"]:
        reached_txt = f", 목표를 이룬 주는 {weeks['reached']}주" if weeks["reached"] is not None else ""
        perf_lines.append(f"최근 {weeks['measured']}주 가운데 {weeks['positive']}주가 플러스{reached_txt}입니다.")
    performance_text = " ".join(perf_lines) or "이번 주와 최근 주간의 자산 기록이 아직 없습니다."

    # 2. Trades & strategy review
    trade_lines = []
    if trades["count"]:
        payoff = f", 손익비는 {trades['payoff']}입니다" if trades["payoff"] is not None else "입니다"
        trade_lines.append(f"이번 주 청산한 매매는 {trades['count']}건({trades['wins']}승 {trades['losses']}패, 승률 {trades['win_rate_pct']}%){payoff}.")
        trade_lines.append(f"실현손익은 자동매매 {_won(trades['auto_pnl_krw'])}, 직접 매매 {_won(trades['personal_pnl_krw'])}입니다.")
    else:
        trade_lines.append("이번 주에 청산한 매매는 없습니다.")
    if plans["total"]:
        trade_lines.append(f"자동매매 계획 {plans['total']}건 가운데 {plans['bought']}건이 매수로 이어졌고, {plans['missed_line']}건은 선을 넘지 못했으며 {plans['chased']}건은 추격 상한으로 보류됐습니다.")
    if plans["account_stops"] or plans["watcher_stalls"]:
        trade_lines.append(f"운용 중 자동 중지 {plans['account_stops']}번, 감시 멈춤 {plans['watcher_stalls']}번이 있었습니다.")
    trades_text = " ".join(trade_lines)

    # 3. Holdings & market background
    market_lines = []
    holdings = f.get("holdings") or []
    if holdings:
        moved = [h for h in holdings if h.get("change_pct") is not None]
        if moved:
            best_h = max(moved, key=lambda h: h["change_pct"])
            worst_h = min(moved, key=lambda h: h["change_pct"])
            line = f"주말 보유 {len(holdings)}종목 가운데 가장 많이 오른 종목은 {best_h['name']}({_signed(best_h['change_pct'], 1)}%)입니다."
            if worst_h["symbol"] != best_h["symbol"]:
                line += f" 가장 약했던 종목은 {worst_h['name']}({_signed(worst_h['change_pct'], 1)}%)입니다."
            market_lines.append(line)
        else:
            market_lines.append(f"주말 보유 종목은 {len(holdings)}개입니다.")
    indices = market.get("indices") or []
    if indices:
        idx_str = ", ".join(f"{i['name']} {_signed(i['change'], 1)}%" for i in indices)
        inv = market.get("investors")
        inv_str = f" 외국인은 {inv['foreign_100m']:+,}억, 기관은 {inv['institution_100m']:+,}억 순매매했습니다." if inv else ""
        market_lines.append(f"국내 증시는 {idx_str}로 마감했습니다.{inv_str}")
    market_text = " ".join(market_lines) or "이번 주 보유 종목과 증시 지표 기록이 아직 없습니다."

    # 4. Next week preparation
    next_lines = []
    carry = nxt.get("carry")
    if carry and carry.get("cash_pct") is not None:
        next_lines.append(f"주말 평가자산 {abs(round(carry['equity_krw'])):,}원 가운데 현금 비중은 {carry['cash_pct']}%입니다." if carry.get("equity_krw") is not None else f"주말 현금 비중은 {carry['cash_pct']}%입니다.")
    if nxt.get("night_futures_pct") is not None:
        next_lines.append(f"금요일 밤 야간선물은 {_signed(nxt['night_futures_pct'], 2)}%로 마감했습니다.")
    if nxt.get("schedule"):
        sched = ", ".join(f"{s['date'].month}/{s['date'].day}({WEEKDAYS[s['date'].weekday()]}) {s['label']}" for s in nxt["schedule"])
        next_lines.append(f"다음 주 파생 만기 일정은 {sched}입니다.")
    elif not next_lines:  # The schedule under this text says it already.
        next_lines.append("다음 주에는 선물이나 옵션 만기일이 없습니다.")
    next_text = " ".join(next_lines)

    return {"summary": summary, "chapters": {"performance": performance_text, "trades": trades_text, "market": market_text, "next": next_text}}
