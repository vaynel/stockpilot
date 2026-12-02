"""The portfolio report: what every connected account holds as one bundle, where its risk sits, and what to trim.

`facts` is every number the report shows. `text` is the sentences, made by rule from the same numbers, so the report
reads without a language model. What the server can not read (theme membership before the first reading of the themes, or disclosures without a DART key) is None, never a guess.

The thresholds are lines drawn to make something stand out. They are not an industry standard.
"""
import math
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import cashflow, performance
from ..market import disclosures, series, themes
from ..models import Account, AccountDaily, AccountSnapshot, AccountTradingSetting, DailyBar, DartCorp, Stock, StrategyAssignment, TradePlan, User
from . import weekly

DAYS = 60  # trading days the risk numbers look back
WEEKS = 8
LIMIT_DAYS = 20
LIMIT_DOWN_PCT = 30  # the most a Korean stock may fall in a day
THEME_DROP_PCT = 10  # the fall of the largest theme the scenario assumes
THEME_ROWS = 12  # themes the report lists, largest first
THRESHOLDS = {"top_stock_pct": 30, "top_theme_pct": 40, "correlation": 0.8, "correlated_pct": 40, "swing_pct": 2, "drawdown_pct": 10, "beta": 1.3,
              "scenario_limit_multiple": 3, "liquidation_days": 1, "limit_use_pct": 80, "min_adjust_pct": 1}
# The share of a day's volume a sale is taken to be able to use.
SELL_SHARE = 0.1
# The filings of the last 7 days the report keeps: a large company files several a day.
RECENT_LIMIT = 60


def _f(value, digits: int = 2) -> float | None:
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return None
    return round(float(value), digits)


def holdings_of(db: Session, account_ids: list[int]) -> dict:
    """The newest balance of each account, added up by stock."""
    by: dict[str, dict] = {}
    cash = equity = Decimal(0)
    buying_power, as_of = None, None
    for account_id in account_ids:
        snapshot = db.scalar(select(AccountSnapshot).where(AccountSnapshot.account_id == account_id).order_by(AccountSnapshot.as_of.desc()).limit(1))
        if not snapshot:
            continue
        cash, equity = cash + snapshot.cash_krw, equity + snapshot.equity_krw
        if snapshot.buying_power_krw is not None:
            buying_power = (buying_power or Decimal(0)) + snapshot.buying_power_krw
        as_of = snapshot.as_of if as_of is None else min(as_of, snapshot.as_of)
        for p in snapshot.positions:
            if p.position_qty <= 0:
                continue
            row = by.setdefault(p.symbol, {"symbol": p.symbol, "name": p.name, "qty": 0, "value_krw": Decimal(0), "pnl_krw": Decimal(0), "price_krw": p.price_krw})
            row["qty"] += p.position_qty
            row["value_krw"] += p.value_krw
            row["pnl_krw"] += p.valuation_pnl_krw
    rows = sorted(by.values(), key=lambda r: -r["value_krw"])
    return {"rows": rows, "cash_krw": cash, "equity_krw": equity, "buying_power_krw": buying_power, "as_of": as_of}


def frames_of(db: Session, symbols: list[str], today: date) -> dict:
    """Daily bars of the held stocks as tables, days down and stocks across. A stock whose bars stopped long ago is left out."""
    rows = db.execute(select(DailyBar.symbol, DailyBar.trade_date, DailyBar.high_krw, DailyBar.low_krw, DailyBar.close_krw, DailyBar.volume)
                      .where(DailyBar.symbol.in_(symbols or [""]), DailyBar.trade_date >= today - timedelta(days=150), DailyBar.trade_date <= today)).all()
    if not rows:
        return {"close": pd.DataFrame(), "high": pd.DataFrame(), "low": pd.DataFrame(), "volume": pd.DataFrame()}
    table = pd.DataFrame(rows, columns=["symbol", "day", "high", "low", "close", "volume"]).astype({"high": float, "low": float, "close": float, "volume": float})
    fresh = [s for s, g in table.groupby("symbol") if g["day"].max() >= today - timedelta(days=7) and len(g) > 20]
    table = table[table["symbol"].isin(fresh)]
    return {name: table.pivot(index="day", columns="symbol", values=name).sort_index().tail(DAYS + 15) for name in ("close", "high", "low", "volume")}


def theme_weights(weights: dict[str, float], members: dict[str, dict] | None) -> list[tuple[float, int, str]]:
    """(weight, held stocks, theme code) of every theme that holds a held stock, largest first. A stock counts in each of its themes."""
    found = [(sum(weights[s] for s in m["symbols"] if s in weights), sum(1 for s in m["symbols"] if s in weights), code) for code, m in (members or {}).items()]
    return sorted((x for x in found if x[1]), key=lambda x: (-x[0], -x[1], x[2]))


def risk(qty: dict[str, int], value: dict[str, float], equity: float, frames: dict, kospi: pd.Series | None, members: dict[str, dict] | None = None) -> dict:
    """The risk numbers of a set of holdings. Called for what is held now and again for what a proposal would leave."""
    weights = {s: value[s] / equity * 100 for s in qty if qty[s] > 0} if equity else {}
    by_theme = theme_weights(weights, members)
    ranked = sorted(weights.values(), reverse=True)
    stock_total = sum(value[s] for s in weights)
    found: dict = {
        "top_stock_pct": _f(ranked[0]) if ranked else None, "top3_pct": _f(sum(ranked[:3])) if ranked else None,
        "effective_count": _f(1 / sum((value[s] / stock_total) ** 2 for s in weights), 1) if stock_total else None,
        "correlated_pct": None, "swing_krw": None, "swing_pct": None, "var_krw": None, "beta": None, "market_drop_krw": None,
        "top_stock_drop_krw": _f(max((value[s] for s in weights), default=0) * LIMIT_DOWN_PCT / 100, 0) if weights else None,
        # None until the themes have been read once: no theme is not the same as no concentration.
        "top_theme_pct": (_f(by_theme[0][0]) if by_theme else 0.0) if members and weights else None, "top_theme": weekly.plain(members[by_theme[0][2]]["name"]) if by_theme else None,
        "top_theme_drop_krw": (_f(by_theme[0][0] / 100 * equity * THEME_DROP_PCT / 100, 0) if by_theme else 0.0) if members and weights else None,
    }
    close = frames["close"]
    priced = [s for s in weights if s in close.columns]
    if not priced or not equity:
        return found
    correlation = correlation_of(frames, list(weights))
    if len(weights) == 1:
        found["correlated_pct"] = 0.0
    elif correlation and len(correlation["pairs"]) == len(weights) * (len(weights) - 1) // 2:
        tied = {s for pair in correlation["high"] for s in (pair["a"], pair["b"])}
        found["correlated_pct"] = _f(sum(weights[s] for s in tied))
    if len(priced) != len(weights):
        return found
    previous = close[priced].shift(1)
    high, low = frames["high"][priced], frames["low"][priced]
    true_range = pd.concat([high - low, (high - previous).abs(), (low - previous).abs()]).groupby(level=0).max()
    observed = true_range.where(high.notna() & low.notna() & previous.notna()).tail(14)
    if len(observed) == 14 and observed.notna().all().all():
        swing = sum(float(observed[s].mean()) * qty[s] for s in priced)
        found["swing_krw"], found["swing_pct"] = _f(swing, 0), _f(swing / equity * 100)
    # An incomplete basket cannot represent a day of profit for the current holdings.
    quantities = pd.Series({s: qty[s] for s in priced})
    moved = (close[priced].diff().tail(DAYS) * quantities).sum(axis=1, min_count=len(priced)).dropna()
    if len(moved) >= 30:
        found["var_krw"] = _f(max(0.0, -float(np.percentile(moved, 5))), 0)
    if kospi is not None:
        held = (previous * quantities).sum(axis=1, min_count=len(priced))
        market = kospi.reindex(close.index).pct_change(fill_method=None)
        both = pd.concat([(moved / held).rename("mine"), market.rename("market")], axis=1).dropna()
        if len(both) >= 30 and both["market"].var() > 0:
            beta = float(both["mine"].cov(both["market"]) / both["market"].var()) * stock_total / equity
            found["beta"], found["market_drop_krw"] = _f(beta), _f(max(0.0, beta) * 0.05 * equity, 0)
    return found


def correlation_of(frames: dict, symbols: list[str]) -> dict | None:
    close = frames["close"]
    priced = [s for s in symbols if s in close.columns]
    if len(priced) < 2:
        return None
    corr = close[priced].pct_change(fill_method=None).tail(DAYS).corr(min_periods=40)
    pairs = [{"a": a, "b": b, "value": _f(corr.at[a, b])} for i, a in enumerate(priced) for b in priced[i + 1:] if not math.isnan(corr.at[a, b])]
    if not pairs:
        return None
    return {"symbols": priced, "pairs": pairs, "high": [p for p in pairs if corr.at[p["a"], p["b"]] > THRESHOLDS["correlation"]]}


def liquidity_of(frames: dict, rows: list[dict]) -> list[dict]:
    volume = frames["volume"]
    found = []
    for r in rows:
        average = float(volume[r["symbol"]].tail(20).mean()) if r["symbol"] in volume.columns else None
        days = r["qty"] / (average * SELL_SHARE) if average else None
        found.append({"symbol": r["symbol"], "name": r["name"], "qty": r["qty"], "avg_volume": _f(average, 0), "days": _f(days, 2) if days is not None else None})
    return found


def equity_days(db: Session, account_ids: list[int], today: date) -> list[dict]:
    """Assets by day with what the investor moved in or out taken off, and how far each day is below the highest day before it."""
    ids = account_ids or [0]
    daily = db.execute(select(AccountDaily.trade_date, func.sum(AccountDaily.equity_krw), func.count()).where(AccountDaily.account_id.in_(ids), AccountDaily.trade_date <= today)
                       .group_by(AccountDaily.trade_date).order_by(AccountDaily.trade_date.desc()).limit(DAYS + 1)).all()
    whole = sorted((d, equity) for d, equity, count in daily if count == len(ids))
    if not whole:
        return []
    moved = cashflow.net_transfers(db, ids, whole[0][0], today)
    found, peak = [], None
    for day, equity in whole:
        adjusted = equity - sum((amount for d, amount in moved.items() if d <= day), Decimal(0))
        peak = adjusted if peak is None else max(peak, adjusted)
        found.append({"date": day, "equity_krw": float(adjusted), "drawdown_pct": _f((adjusted / peak - 1) * 100) if peak else None})
    return found


def versus_of(db: Session, account_ids: list[int], monday: date, today: date) -> dict | None:
    """Eight weeks of the investor against KOSPI, both starting at 100."""
    first = monday - timedelta(days=7 * (WEEKS - 1))
    kospi = dict(series.closes(db, "kospi", first - timedelta(days=10), today))
    first_date = previous_end = None
    points, mine = [], 100.0
    for n in range(WEEKS):
        start = first + timedelta(days=7 * n)
        end = min(start + timedelta(days=4), today)
        week = performance.week(db, account_ids, start, end)
        days = week["days"]
        if not days or days[-1]["return_pct"] is None:
            if points:
                return None  # a week without a record in the middle: the line would lie
            continue
        if previous_end is not None and week["base_date"] != previous_end:
            return None
        first_date = first_date or week["base_date"]
        previous_end = days[-1]["date"]
        mine *= 1 + days[-1]["return_pct"] / 100
        base, last = kospi.get(first_date), kospi.get(previous_end)
        points.append({"label": weekly.label(start), "mine": _f(mine), "kospi": _f(last / base * 100) if base and last else None})
    if not points:
        return None
    market = points[-1]["kospi"]
    return {"points": points, "base_date": first_date, "as_of": previous_end, "mine_pct": _f(points[-1]["mine"] - 100), "kospi_pct": _f(market - 100) if market is not None else None,
            "excess_pct": _f(points[-1]["mine"] - market) if market is not None else None}


def limits_of(db: Session, account_ids: list[int], today: date, buying_power) -> dict:
    """How close a day's loss came to the daily loss limit, in the accounts that have one. An account without a limit would make every loss look over it."""
    limited = db.scalars(select(AccountTradingSetting.account_id).where(AccountTradingSetting.account_id.in_(account_ids or [0]), AccountTradingSetting.daily_loss_limit_krw.is_not(None))).all()
    limit = db.scalar(select(func.sum(AccountTradingSetting.daily_loss_limit_krw)).where(AccountTradingSetting.account_id.in_(limited or [0])))
    days = equity_days(db, list(limited), today) if limited else []
    budget = db.scalar(select(func.sum(StrategyAssignment.budget_krw)).where(StrategyAssignment.account_id.in_(account_ids or [0]), StrategyAssignment.enabled.is_(True)))
    used = []
    for before, day in list(zip(days, days[1:]))[-LIMIT_DAYS:]:
        loss = max(0.0, before["equity_krw"] - day["equity_krw"])
        used.append({"date": day["date"], "loss_krw": _f(loss, 0), "used_pct": _f(loss / float(limit) * 100, 1) if limit else None})
    worst = max((u["used_pct"] for u in used if u["used_pct"] is not None), default=None)
    return {"daily_loss_limit_krw": _f(limit, 0), "limited_accounts": len(limited), "days": used, "worst_used_pct": worst, "assigned_budget_krw": _f(budget or 0, 0), "buying_power_krw": _f(buying_power, 0)}


def filing(row) -> dict:
    """One stored disclosure as the report keeps it."""
    return {"rcept_no": row.rcept_no, "date": row.rcept_dt, "symbol": row.symbol, "report_nm": row.report_nm, "filer_name": row.filer_name, "is_risk": row.is_risk,
            "risk_words": row.risk_words.split(", ") if row.risk_words else [], "url": disclosures.VIEWER + row.rcept_no}


def filing_topic(title: str) -> str:
    compact = "".join(title.split())
    if "조회공시" in compact:
        return "거래소 조회공시"
    if any(word in compact for word in ("대량보유", "소유상황", "소유주식", "소유권변동")):
        return "주식 보유 보고"
    if any(word in compact for word in ("유상증자", "무상증자", "감자결정", "전환사채", "신주인수권부사채")):
        return "자본과 자금 조달"
    if any(word in compact for word in ("공급계약", "판매계약")):
        return "판매 및 공급계약"
    if any(word in compact for word in ("사업보고서", "반기보고서", "분기보고서", "기업집단현황공시")):
        return "정기 보고"
    return "기타 공시"


def disclosure_digest(recent: list, names: dict[str, str]) -> dict:
    """Group the entire period, before the limit on raw rows returned to the client."""
    groups = Counter()
    picked = {}
    for index, row in enumerate(recent):  # newest first within each topic
        topic = filing_topic(row.report_nm)
        groups[topic] += 1
        note = row.report_nm.strip()
        if topic == "거래소 조회공시":
            if "미확정" in note:
                note = "거래소 조회에 대한 답변을 냈고, 해당 사안은 아직 미확정입니다."
            elif "답변" in note:
                note = "거래소가 조회를 요구한 사안에 대해 답변을 냈습니다."
            else:
                note = "거래소가 회사에 사실 관계를 확인해 달라고 요구했습니다."
        if row.is_risk and row.risk_words:
            note = f"공시 제목에서 '{row.risk_words}' 관련 내용을 확인할 수 있습니다."
        priority = 0 if row.is_risk else 1 if topic in ("거래소 조회공시", "자본과 자금 조달", "판매 및 공급계약") else 2
        key = (row.symbol, topic)
        if key not in picked or picked[key][0] > priority:
            picked[key] = (priority, index, row, note)
    ordered = sorted(picked.values(), key=lambda item: (item[0], item[1]))
    return {"groups": [{"label": label, "count": count} for label, count in groups.most_common()],
            "highlights": [{"symbol": row.symbol, "name": names[row.symbol], "report_nm": row.report_nm, "date": row.rcept_dt,
                            "url": disclosures.VIEWER + row.rcept_no, "note": note} for _, _, row, note in ordered[:2]]}


def disclosures_of(db: Session, rows: list[dict], today: date) -> dict | None:
    """What the held stocks filed at DART: every filing of the last 7 days and the risk disclosures of the last 30.

    None when no held stock has had its filings read, which is the case without a DART key.
    """
    names = {r["symbol"]: r["name"] for r in rows}
    checked = {c.symbol: c.checked_at for c in db.scalars(select(DartCorp).where(DartCorp.symbol.in_(list(names) or [""]))) if c.checked_at}
    if not checked:
        return None
    named = lambda row: {**filing(row), "name": names[row.symbol]}  # noqa: E731
    recent = disclosures.between(db, list(checked), today - timedelta(days=disclosures.RECENT_DAYS), today)
    risk = disclosures.between(db, list(checked), today - timedelta(days=disclosures.RISK_DAYS), today, risk_only=True)
    return {"as_of": min(checked.values()), "recent_days": disclosures.RECENT_DAYS, "risk_days": disclosures.RISK_DAYS, "risk_words": list(disclosures.RISK_WORDS),
            "checked": [{"symbol": s, "name": names[s]} for s in names if s in checked], "unchecked": [{"symbol": s, "name": names[s]} for s in names if s not in checked],
            "recent_count": len(recent), "digest": disclosure_digest(recent, names), "recent": [named(r) for r in recent[:RECENT_LIMIT]], "risk": [named(r) for r in risk],
            "by_stock": [{"symbol": s, "name": names[s], "recent_count": sum(1 for r in recent if r.symbol == s), "risk_count": sum(1 for r in risk if r.symbol == s)} for s in names if s in checked]}


def themes_of(rows: list[dict], members: dict[str, dict] | None, as_of) -> dict | None:
    """The weight of the holdings by theme, largest first. None when no theme has been read."""
    if not members:
        return None
    by = {r["symbol"]: r for r in rows}
    weights = {r["symbol"]: r["weight_pct"] or 0.0 for r in rows}
    found = []
    for weight, _, code in theme_weights(weights, members):
        held = sorted((s for s in members[code]["symbols"] if s in by), key=lambda s: -weights[s])
        found.append({"theme_code": code, "name": weekly.plain(members[code]["name"]), "weight_pct": _f(weight), "value_krw": _f(sum(by[s]["value_krw"] for s in held), 0),
                      "stocks": [{"symbol": s, "name": by[s]["name"], "weight_pct": by[s]["weight_pct"]} for s in held]})
    themed = {s["symbol"] for t in found for s in t["stocks"]}
    return {"as_of": as_of, "count": len(found), "rows": found[:THEME_ROWS], "top": found[0] if found else None, "unmapped": [r["name"] for r in rows if r["symbol"] not in themed]}


def specific_of(db: Session, rows: list[dict], filed: dict | None = None) -> list[dict]:
    """Held stocks the exchange has stopped, put under management, or warned about, and held stocks with a risk disclosure in the last 30 days."""
    stocks = {s.symbol: s for s in db.scalars(select(Stock).where(Stock.symbol.in_([r["symbol"] for r in rows] or [""])))}
    found = []
    for r in rows:
        stock = stocks.get(r["symbol"])
        states = (([{"halted": "거래정지", "delisted": "상장폐지"}.get(stock.trading_status, stock.trading_status)] if stock.trading_status != "normal" else [])
                  + (["관리종목"] if stock.is_managed else []) + ([stock.caution] if stock.caution else [])) if stock else []
        risk = [d for d in (filed or {}).get("risk", []) if d["symbol"] == r["symbol"]]
        words = list(dict.fromkeys(word for d in risk for word in d["risk_words"]))
        if states or risk:
            found.append({"symbol": r["symbol"], "name": r["name"], "reasons": states + ([f"위험 공시({', '.join(words)})"] if risk else []), "weight_pct": r["weight_pct"], "pnl_krw": r["pnl_krw"],
                          "states": states, "risk_disclosures": risk})
    return found


def proposal_of(rows: list[dict], equity: float, correlation: dict | None, blocked: set[str], planned: dict[str, int], members: dict[str, dict] | None = None) -> list[dict]:
    """What to trim so the weight lines hold: only the part over a line, in whole shares, from the largest first.

    Three lines are held: one stock, the stocks that move together, and one theme. A theme over its line is trimmed
    from its largest stock first.

    Shares a trade plan holds are left alone, and so are stocks the exchange flagged: those go to the things to check.
    """
    left = {r["symbol"]: r["qty"] for r in rows}
    by = {r["symbol"]: r for r in rows}
    cut: dict[str, int] = {}

    def trim(symbol: str, excess_krw: float) -> float:
        """Sells enough whole shares of one stock to take the excess off, as far as its free shares go. Returns what it took off."""
        price = float(by[symbol]["price_krw"])
        free = left[symbol] - planned.get(symbol, 0)
        shares = min(max(free, 0), math.ceil(excess_krw / price)) if price > 0 and symbol not in blocked else 0
        if shares <= 0:
            return 0.0
        left[symbol] -= shares
        cut[symbol] = cut.get(symbol, 0) + shares
        return shares * price

    weight = lambda s: left[s] * float(by[s]["price_krw"]) / equity * 100  # noqa: E731
    for r in rows:
        over = weight(r["symbol"]) - THRESHOLDS["top_stock_pct"]
        if over > 0:
            trim(r["symbol"], over / 100 * equity)
    tied = {s for p in (correlation or {}).get("high", []) for s in (p["a"], p["b"])}
    over = sum(weight(s) for s in tied) - THRESHOLDS["correlated_pct"]
    for symbol in sorted(tied, key=lambda s: -weight(s)):
        if over <= 0:
            break
        over -= trim(symbol, over / 100 * equity) / equity * 100
    stuck: set[str] = set()  # themes still over the line whose stocks have no share left to sell
    for _ in range((len(rows) + 1) * len(members or {}) + 1):
        ranked = theme_weights({s: weight(s) for s in left if left[s] > 0}, {code: m for code, m in (members or {}).items() if code not in stuck})
        if not ranked or ranked[0][0] <= THRESHOLDS["top_theme_pct"]:
            break
        over, code = ranked[0][0] - THRESHOLDS["top_theme_pct"], ranked[0][2]
        if not any(trim(symbol, over / 100 * equity) for symbol in sorted((s for s in members[code]["symbols"] if s in left), key=lambda s: -weight(s))):
            stuck.add(code)
    found = []
    for symbol, shares in cut.items():
        amount = shares * float(by[symbol]["price_krw"])
        if amount / equity * 100 >= THRESHOLDS["min_adjust_pct"]:
            found.append({"symbol": symbol, "name": by[symbol]["name"], "sell_qty": shares, "amount_krw": _f(amount, 0), "weight_pct": by[symbol]["weight_pct"],
                          "after_weight_pct": _f((by[symbol]["qty"] - shares) * float(by[symbol]["price_krw"]) / equity * 100)})
    return found


def judge(now: dict, specific: list[dict], liquidity: list[dict], drawdown: float | None, limits: dict) -> list[dict]:
    """The six risks, each with whether it is over its line. `unknown` when the number could not be made."""
    t = THRESHOLDS
    limit = limits["daily_loss_limit_krw"]

    def status(*tests) -> str:
        known = [x for x in tests if x is not None]
        return "caution" if any(known) else "ok" if known else "unknown"

    over = lambda value, line: None if value is None or line is None else value > line  # noqa: E731
    slowest = max((x["days"] for x in liquidity if x["days"] is not None), default=None)
    worst_case = max((x for x in (now["market_drop_krw"], now["top_stock_drop_krw"], now.get("top_theme_drop_krw")) if x is not None), default=None)
    correlation_status = status(over(now["correlated_pct"], t["correlated_pct"]),
                                None if now["effective_count"] is None else now["effective_count"] < now["count"] / 2)
    if now["correlated_pct"] is None and correlation_status == "ok":
        correlation_status = "unknown"
    return [
        {"key": "concentration", "status": status(over(now["top_stock_pct"], t["top_stock_pct"]), over(now.get("top_theme_pct"), t["top_theme_pct"]))},
        {"key": "correlation", "status": correlation_status},
        {"key": "volatility", "status": status(over(now["swing_pct"], t["swing_pct"]), over(now["var_krw"], limit), None if drawdown is None else -drawdown > t["drawdown_pct"])},
        {"key": "market", "status": status(over(now["beta"], t["beta"]), over(worst_case, limit * t["scenario_limit_multiple"] if limit else None))},
        {"key": "liquidity", "status": status(over(slowest, t["liquidation_days"]))},
        {"key": "specific", "status": "caution" if specific else "ok"},
    ]


def facts(db: Session, user: User, today: date) -> dict:
    accounts = db.scalars(select(Account).where(Account.user_id == user.user_id).order_by(Account.account_id)).all()
    connected = [a.account_id for a in accounts if a.credential]
    held = holdings_of(db, connected)
    equity = float(held["equity_krw"])
    rows = [{"symbol": r["symbol"], "name": r["name"], "qty": r["qty"], "price_krw": float(r["price_krw"]), "value_krw": float(r["value_krw"]), "pnl_krw": float(r["pnl_krw"]),
             "weight_pct": _f(float(r["value_krw"]) / equity * 100) if equity else None} for r in held["rows"]]
    symbols = [r["symbol"] for r in rows]
    frames = frames_of(db, symbols, today)
    start = frames["close"].index.min() if len(frames["close"]) else today
    market = series.closes(db, "kospi", start - timedelta(days=5), today)
    kospi = pd.Series({d: c for d, c in market}) if len(market) >= 30 else None
    qty, value = {r["symbol"]: r["qty"] for r in rows}, {r["symbol"]: r["value_krw"] for r in rows}
    members = themes.themes_of(db, symbols)
    now = {**risk(qty, value, equity, frames, kospi, members), "count": len(rows)}
    correlation = correlation_of(frames, symbols)
    liquidity = liquidity_of(frames, rows)
    days = equity_days(db, connected, today)
    drawdown = min((d["drawdown_pct"] for d in days if d["drawdown_pct"] is not None), default=None)
    limits = limits_of(db, connected, today, held["buying_power_krw"])
    filed = disclosures_of(db, rows, today)
    specific = specific_of(db, rows, filed)
    risks = judge(now, specific, liquidity, drawdown, limits)

    planned: dict[str, int] = {}
    for plan in db.scalars(select(TradePlan).where(TradePlan.account_id.in_(connected or [0]), TradePlan.state != "closed", TradePlan.held_qty > 0)):
        planned[plan.symbol] = planned.get(plan.symbol, 0) + plan.held_qty
    needed = any(r["status"] == "caution" for r in risks if r["key"] != "specific")
    trades = proposal_of(rows, equity, correlation, {s["symbol"] for s in specific}, planned, members) if needed and equity else []
    freed = sum(t["amount_krw"] for t in trades)
    sold = {t["symbol"]: t["sell_qty"] for t in trades}
    after_qty = {s: qty[s] - sold.get(s, 0) for s in qty}
    after_value = {s: after_qty[s] * next(r["price_krw"] for r in rows if r["symbol"] == s) for s in qty}
    after = {**risk(after_qty, after_value, equity, frames, kospi, members), "count": sum(1 for s in after_qty if after_qty[s] > 0)} if trades else None
    after_risks = judge(after, specific, liquidity, drawdown, limits) if after else None
    cash = float(held["cash_krw"])
    return {
        "as_of": held["as_of"], "accounts": len(connected), "thresholds": THRESHOLDS,
        "totals": {"equity_krw": equity, "stock_krw": _f(sum(value.values()), 0), "cash_krw": cash, "pnl_krw": _f(sum(r["pnl_krw"] for r in rows), 0),
                   "stock_pct": _f(sum(value.values()) / equity * 100) if equity else None, "cash_pct": _f(cash / equity * 100) if equity else None},
        "holdings": rows, "unpriced": [r["name"] for r in rows if r["symbol"] not in frames["close"].columns],
        "versus": versus_of(db, connected, weekly.monday_of(today), today),
        "risk": now, "risks": risks, "themes": themes_of(rows, members, themes.members_as_of(db)), "correlation": correlation, "liquidity": liquidity, "specific": specific, "disclosures": filed,
        "equity_days": days, "max_drawdown_pct": drawdown, "limits": limits,
        "rebalance": {"needed": needed, "trades": trades, "freed_krw": _f(freed, 0), "cash_pct_after": _f((cash + freed) / equity * 100) if equity and trades else None,
                      "after": after, "after_risks": after_risks, "planned": planned,
                      "unresolved": [r["key"] for r in (after_risks or risks) if r["status"] == "caution"]},
    }


RISK_NAMES = {"concentration": "집중", "correlation": "동조", "volatility": "변동", "market": "시장", "liquidity": "유동성", "specific": "종목 고유"}


def j(word: str, with_final: str, without: str) -> str:
    """The word with the particle that fits its last sound: 삼성전자가, 현금이."""
    last = word[-1:] if word else ""
    final = (ord(last) - 0xAC00) % 28 != 0 if "가" <= last <= "힣" else last in "013678LMNlmn"
    return word + (with_final if final else without)


def won(value: float | None) -> str:
    return "미확인" if value is None else f"{value:,.0f}원"


def pct(value: float | None, digits: int = 1) -> str:
    return "미확인" if value is None else f"{value:.{digits}f}%"


def risk_rows(f: dict) -> list[dict]:
    """The risk table of the summary: what each risk reads now, the line it is held against, and the verdict."""
    r, t, limits = f["risk"], f["thresholds"], f["limits"]
    slowest = max((x for x in f["liquidity"] if x["days"] is not None), key=lambda x: x["days"], default=None)
    worst = max((x for x in (r["market_drop_krw"], r["top_stock_drop_krw"], r.get("top_theme_drop_krw")) if x is not None), default=None)
    limit = limits["daily_loss_limit_krw"]
    now = {
        "concentration": f"가장 큰 종목 {pct(r['top_stock_pct'])}, 가장 큰 테마 {pct(r.get('top_theme_pct'))}",
        "correlation": f"상관 {t['correlation']} 이상인 쌍의 비중 합 {pct(r['correlated_pct'])}, 실질 종목 수 {r['effective_count'] if r['effective_count'] is not None else '미확인'}개",
        "volatility": f"95% 하루 손실 {won(r['var_krw'])}, 고점 대비 최대 하락 {pct(None if f['max_drawdown_pct'] is None else -f['max_drawdown_pct'])}",
        "market": f"베타 {r['beta'] if r['beta'] is not None else '미확인'}, 가장 큰 시나리오 {won(worst)}",
        "liquidity": f"가장 오래 걸리는 종목 {slowest['days']}일" if slowest else "미확인",
        "specific": ", ".join(f"{s['name']} {' '.join(s['reasons'])}" for s in f["specific"]) or "해당 종목 없음",
    }
    line = {
        "concentration": f"종목 {t['top_stock_pct']}%, 테마 {t['top_theme_pct']}%", "correlation": f"비중 합 {t['correlated_pct']}%, 보유 종목 수의 절반",
        "volatility": f"하루 손실 한도 {won(limit)}, 하락 {t['drawdown_pct']}%" if limit else f"하루 변동 {t['swing_pct']}%, 하락 {t['drawdown_pct']}%",
        "market": f"베타 {t['beta']}" + (f", 한도의 {t['scenario_limit_multiple']}배 {won(limit * t['scenario_limit_multiple'])}" if limit else ""),
        "liquidity": f"{t['liquidation_days']}일", "specific": "거래정지, 관리종목, 거래소 경고" + (", 위험 공시(30일)" if f["disclosures"] else ""),
    }
    return [{"key": x["key"], "name": RISK_NAMES[x["key"]], "now": now[x["key"]], "line": line[x["key"]], "status": x["status"]} for x in f["risks"]]


def theme_text(f: dict) -> str:
    """The sentences about themes in the concentration chapter."""
    found, line = f.get("themes"), f["thresholds"]["top_theme_pct"]
    if not found:
        return "종목과 테마의 연결을 아직 읽지 않아 테마 쏠림은 계산하지 못했다."
    top = found["top"]
    if not top:
        return "보유 종목이 증권사의 어느 테마에도 들어 있지 않아 테마 쏠림은 없는 것으로 본다."
    return (f"가장 큰 테마는 {j(top['name'], '이고', '고')} 이 테마에 든 보유 종목 {', '.join(s['name'] for s in top['stocks'])}의 비중 합은 {pct(top['weight_pct'])}다. 기준 {line}%" + ("를 넘었다. " if top["weight_pct"] > line else " 안이다. ")
            + "증권사가 나눈 테마이고 한 종목이 여러 테마에 든다. 테마들의 비중을 더하면 100%를 넘을 수 있다."
            + (f" {j(', '.join(found['unmapped']), '은', '는')} 어느 테마에도 들어 있지 않다." if found["unmapped"] else ""))


def priority(f: dict) -> str:
    """The first issue to examine, with its observed stock, exposure or loss."""
    top = f["holdings"][0]
    r, t = f["risk"], f["thresholds"]
    for row in f["specific"]:
        if row["states"]:
            return f"{j(row['name'], '은', '는')} {', '.join(row['states'])} 상태입니다."
        if row["risk_disclosures"]:
            filing = row["risk_disclosures"][0]
            return f"{row['name']}의 최근 공시에서 ‘{filing['report_nm']}’의 내용을 먼저 확인하세요."
    if r["top_stock_pct"] is not None and r["top_stock_pct"] > t["top_stock_pct"]:
        return f"{top['name']} 비중이 평가자산의 {pct(r['top_stock_pct'])}로 단일 종목 기준을 넘었습니다."
    if r["top_theme_pct"] is not None and r["top_theme_pct"] > t["top_theme_pct"]:
        return f"{r['top_theme']} 테마에 평가자산의 {pct(r['top_theme_pct'])}가 모여 있습니다."
    limit = f["limits"]["daily_loss_limit_krw"]
    if limit and r["var_krw"] is not None and r["var_krw"] > limit:
        return f"현재 보유량으로 추정한 하루 손실 {won(r['var_krw'])}이 설정한 한도 {won(limit)}을 넘습니다."
    cautions = [RISK_NAMES[row["key"]] for row in f["risks"] if row["status"] == "caution"]
    if cautions:
        return f"{cautions[0]} 위험이 점검 기준을 넘었습니다."
    if any(row["status"] == "unknown" for row in f["risks"]) or f["unpriced"] or not f["disclosures"]:
        return "측정한 항목은 기준 안이지만 일부 위험은 확인할 자료가 부족합니다."
    return "확인한 위험은 모두 점검 기준 안에 있습니다."


def text(f: dict) -> dict:
    """The report's sentences, made by rule from the facts. Each chapter is one short paragraph."""
    rows, r, t, totals, reb, limits = f["holdings"], f["risk"], f["thresholds"], f["totals"], f["rebalance"], f["limits"]
    if not rows:
        empty = "보유한 주식이 없습니다. 평가자산은 모두 현금입니다." if totals["equity_krw"] else "연결된 계좌의 잔고 기록이 없습니다."
        return {"priority": empty, "conclusion": "보유한 주식이 없습니다" if totals["equity_krw"] else "잔고 기록이 없습니다", "summary": empty, "verdict": "리밸런싱이 필요하지 않습니다.", "risks": [], "chapters": {}, "checks": []}
    names = {x["symbol"]: x["name"] for x in rows}
    top = rows[0]
    cautions = [RISK_NAMES[x["key"]] for x in f["risks"] if x["status"] == "caution"]
    unknown = [RISK_NAMES[x["key"]] for x in f["risks"] if x["status"] == "unknown"]
    high = (f["correlation"] or {}).get("high", [])
    chapters: dict[str, str] = {}

    chapters["composition"] = (f"{len(rows)} 종목에 {won(totals['stock_krw'])}, 현금 {won(totals['cash_krw'])}을 들고 있다. 가장 큰 종목은 {j(top['name'], '이고', '고')} 비중은 {pct(top['weight_pct'])}다. "
                               f"상위 세 종목의 합은 {pct(r['top3_pct'])}, 현금의 비중은 {pct(totals['cash_pct'])}다.")
    gains = sorted(rows, key=lambda x: -x["pnl_krw"])
    best, worst = gains[0], gains[-1]
    chapters["sources"] = f"평가손익은 {totals['pnl_krw']:+,.0f}원이다." + (f" 가장 많이 번 종목은 {j(best['name'], '으로', '로')} {best['pnl_krw']:+,.0f}원이다." if best["pnl_krw"] > 0 else "") \
        + (f" 가장 많이 깎은 종목은 {j(worst['name'], '으로', '로')} {worst['pnl_krw']:+,.0f}원이다." if worst["pnl_krw"] < 0 else "")
    v = f["versus"]
    if v and v["kospi_pct"] is not None:
        chapters["versus"] = (f"{len(v['points'])}주 동안 이체를 뺀 수익률은 {v['mine_pct']:+.1f}%이고 코스피는 {v['kospi_pct']:+.1f}%다. "
                              + (f"{abs(v['excess_pct']):.1f}%p {'앞섰다' if v['excess_pct'] >= 0 else '뒤졌다'}." if v["excess_pct"] else "차이가 없다."))
    elif v:
        chapters["versus"] = f"{len(v['points'])}주 동안 이체를 뺀 수익률은 {v['mine_pct']:+.1f}%다. 코스피의 기록을 읽지 못해 견주지 못했다."
    else:
        chapters["versus"] = "주간 자산 기록이 이어지지 않아 시장과 견주지 못했다."

    over_top = r["top_stock_pct"] is not None and r["top_stock_pct"] > t["top_stock_pct"]
    chapters["concentration"] = (f"{top['name']} 한 종목이 평가자산의 {pct(r['top_stock_pct'])}다. 기준 {t['top_stock_pct']}%" + ("를 넘었다. " if over_top else " 안이다. ")
                                 + f"실질 종목 수는 {r['effective_count']}개로, {len(rows)} 종목을 들고 있지만 고르게 든 {r['effective_count']} 종목과 같은 분산이다. "
                                 + theme_text(f))
    if f["correlation"] is None:
        chapters["correlation"] = "최근 60거래일에 수익률의 공통 기록이 40개 이상이고 상관을 측정할 수 있는 보유 종목 쌍이 없다."
    elif high:
        pairs = ", ".join(f"{j(names[p['a']], '과', '와')} {names[p['b']]} {p['value']}" for p in high[:3])
        chapters["correlation"] = (f"60거래일 수익률의 상관이 {t['correlation']}을 넘는 쌍이 {len(high)}개다: {pairs}. 이 종목들의 비중 합은 {pct(r['correlated_pct'])}이고 기준은 {t['correlated_pct']}%다. "
                                   "함께 움직이는 경향이 있었다.")
    else:
        highest = max(f["correlation"]["pairs"], key=lambda p: p["value"], default=None)
        chapters["correlation"] = f"상관이 {t['correlation']}을 넘는 쌍이 없다." + (f" 가장 높은 쌍은 {j(names[highest['a']], '과', '와')} {names[highest['b']]}이고 상관은 {j(str(highest['value']), '이다', '다')}." if highest else "")
    limit = limits["daily_loss_limit_krw"]
    chapters["volatility"] = (f"지금의 보유는 평소에 하루 {won(r['swing_krw'])}쯤 오르내린다. 평가자산의 {pct(r['swing_pct'])}다. "
                              f"60거래일 가운데 나쁜 쪽 5%에 해당하는 하루 손실은 {won(r['var_krw'])}" + (f"이고 하루 손실 한도는 {won(limit)}이다. " if limit else "이다. ")
                              + (f"고점에서 가장 많이 빠진 폭은 {pct(-f['max_drawdown_pct'])}다." if f["max_drawdown_pct"] is not None else "자산 기록이 없어 고점 대비 하락은 계산하지 못했다."))
    if r["beta"] is None:
        chapters["market"] = f"코스피의 기록이 모자라 베타를 계산하지 못했다. {j(top['name'], '이', '가')} 하한가를 맞으면 {won(r['top_stock_drop_krw'])}을 잃는다."
    else:
        chapters["market"] = (f"베타는 {j(str(r['beta']), '이다', '다')}. 코스피가 1% 움직일 때 내 자산은 {r['beta']}% 움직였다. 코스피가 5% 내리면 {won(r['market_drop_krw'])}, "
                              f"{j(top['name'], '이', '가')} 하한가를 맞으면 {won(r['top_stock_drop_krw'])}을 잃는다. 과거의 움직임으로 계산한 추정이다. 실제 급락에서는 종목들이 함께 더 크게 빠질 수 있다.")
    if r.get("top_theme"):
        chapters["market"] += f" {r['top_theme']} 테마의 보유 종목이 함께 {THEME_DROP_PCT}% 내리면 {won(r['top_theme_drop_krw'])}을 잃는다."
    slow = [x for x in f["liquidity"] if x["days"] is not None and x["days"] > t["liquidation_days"]]
    unread = [x["name"] for x in f["liquidity"] if x["days"] is None]
    chapters["liquidity"] = (f"하루 거래량의 {SELL_SHARE * 100:.0f}%씩 판다고 볼 때 " + (f"{j(', '.join(x['name'] for x in slow), '은', '는')} 하루 안에 다 팔 수 없다." if slow else "거래량을 읽은 종목은 모두 하루 안에 팔 수 있다.")
                             + (f" {j(', '.join(unread), '은', '는')} 최근 거래량이 없어 계산하지 못했다." if unread else ""))
    filed = f["disclosures"]
    flagged = []
    for s in f["specific"]:
        states, risk = s.get("states", s["reasons"]), s.get("risk_disclosures", [])
        flagged.append((f"{j(s['name'], '은', '는')} {', '.join(states)} 상태다. " if states else "")
                       + (f"{s['name']}에 최근 {filed['risk_days']}일 안에 위험 공시가 {len(risk)}건 있다. 보고서 이름에 {j(', '.join(dict.fromkeys(w for d in risk for w in d['risk_words'])), '이', '가')} 들어 있다. " if risk and filed else "")
                       + f"비중은 {pct(s['weight_pct'])}다.")
    chapters["specific"] = " ".join(flagged) or ("거래정지, 관리종목, 거래소 경고가 붙은 보유 종목이 없다." if not filed else "거래정지, 관리종목, 거래소 경고, 위험 공시가 붙은 보유 종목이 없다.")
    if filed:
        chapters["specific"] += f" 보유 종목 {len(filed['checked'])}개가 최근 {filed['recent_days']}일 동안 낸 공시는 {filed['recent_count']}건이다." \
            + (f" {j(', '.join(x['name'] for x in filed['unchecked']), '은', '는')} DART에 회사 코드가 없거나 아직 읽지 않아 공시를 확인하지 못했다." if filed["unchecked"] else "")
    else:
        chapters["specific"] += " 공시는 읽지 못했다. 설정에서 DART 키를 등록하면 보유 종목의 공시를 읽는다."
    worst_used = limits["worst_used_pct"]
    limit_note = (f"한도를 정한 계좌 {limits['limited_accounts']}개에서, 최근 {len(limits['days'])}거래일 가운데 하루 손실이 가장 컸던 날은 한도의 {pct(worst_used)}였다. "
                           "한도는 자동매매의 손실에만 걸리고, 여기의 손실은 직접 산 주식까지 더한 계좌 전체의 것이다. " if worst_used is not None else
                  "하루 손실 한도는 설정되어 있지만 비교할 손실 기록이 부족하다. " if limits["limited_accounts"] else
                  "하루 손실 한도를 정한 계좌가 없다. ")
    chapters["limits"] = limit_note + f"켜진 배정의 예산은 {won(limits['assigned_budget_krw'])}이고 매수 가능액은 {won(limits['buying_power_krw'])}이다."

    if not reb["needed"]:
        chapters["rebalance"] = "기준을 넘은 위험이 없어 줄일 것을 제안하지 않는다."
        verdict = "리밸런싱이 필요하지 않습니다."
    elif not reb["trades"]:
        chapters["rebalance"] = f"{', '.join(c for c in cautions if c != '종목 고유')} 위험이 기준을 넘었지만 비중을 줄여서 풀리는 종류가 아니다. 매도를 제안하지 않는다."
        verdict = "기준을 넘은 위험이 있습니다. 비중 조정으로 풀리지 않아 매도는 제안하지 않습니다."
    else:
        sells = ", ".join(f"{x['name']} {x['sell_qty']}주({won(x['amount_krw'])})" for x in reb["trades"])
        chapters["rebalance"] = (f"기준을 넘은 만큼만 줄인다. {sells}을 줄이면 가장 큰 종목의 비중은 {pct(reb['after']['top_stock_pct'])}, 상관이 높은 쌍의 비중 합은 {pct(reb['after']['correlated_pct'])}가 된다. "
                                 + (f"가장 큰 테마의 비중은 {pct(reb['after']['top_theme_pct'])}가 된다. " if reb["after"].get("top_theme_pct") is not None else "") +
                                 f"줄인 {won(reb['freed_krw'])}은 현금으로 두어 현금의 비중이 {pct(reb['cash_pct_after'])}가 된다. 새 종목은 제안하지 않고 주문도 내지 않는다. 수수료와 세금은 계산에 넣지 않았다.")
        verdict = f"리밸런싱이 필요합니다. 매도 {len(reb['trades'])}주문, {won(reb['freed_krw'])}."
    checks = [f"{s['name']}: {', '.join(s['reasons'])}. 제안에 넣지 않았다. 직접 판단한다." for s in f["specific"]]
    checks += [f"{RISK_NAMES[k]} 위험은 제안대로 해도 기준 안으로 들어오지 않는다." for k in reb["unresolved"] if k != "specific" and reb["trades"]]
    checks += [f"{name}: 자동매매 계획이 든 {q}주는 제안에서 뺐다." for name, q in ((names.get(s, s), q) for s, q in reb["planned"].items())]
    if f["unpriced"]:
        checks.append(f"{', '.join(f['unpriced'])}: 최근 일봉이 부족해 전체 보유 종목의 변동폭과 손실을 추정하지 못했다.")
    if unknown:
        checks.append(f"{', '.join(unknown)} 위험은 자료가 모자라 판정하지 못했다.")

    if cautions:
        conclusion = f"여섯 위험 가운데 {len(cautions)}가지가 기준을 넘었다: {', '.join(cautions)}"
    else:
        conclusion = "여섯 위험이 모두 기준 안이다" if not unknown else f"기준을 넘은 위험은 없고 {len(unknown)}가지는 판정하지 못했다"
    summary = f"{j(top['name'], '이', '가')} 평가자산의 {pct(top['weight_pct'])}이고 현금은 {pct(totals['cash_pct'])}다. 평가손익은 {totals['pnl_krw']:+,.0f}원이다. " + verdict
    return {"priority": priority(f), "conclusion": conclusion, "summary": summary, "verdict": verdict, "risks": risk_rows(f), "chapters": chapters, "checks": checks}
