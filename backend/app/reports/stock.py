"""The stock report: one stock read from what is stored, the sentences a rule writes from it, and the conditions to judge later.

`facts` is every number the report shows. A part the server can not read is None and is named in the warnings: it is
never a guess. `text` writes the report by rule, so it reads without a language model. `conditions` are made by rule
too, in a shape the server can judge from daily bars (app/reports/checks.py).

A chosen language model may rewrite the conclusion and the summary and add one sentence to each condition (`write`).
It gets prices, returns and names. It does not get what the investor holds in money, and it gets no account. A sentence
of its own with a number it was not given, or with advice or a forecast, is thrown away.
"""
import json
import re
import statistics
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import ai, external
from ..brokers.base import KST
from ..market import disclosures, series, themes
from ..models import Account, AccountSnapshot, DailyBar, DartCorp, InvestorDaily, RealizedMatch, Stock, ThemeDay, User
from . import news, portfolio, weekly, writer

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
MAX_SENTENCE, MAX_SUMMARY = 120, 4
# Words of advice and forecast. The report says what happened and what to check, never what to do.
ADVICE = re.compile(r"(?<!순)매수하|(?<!순)매도하|사라|팔아라|추천|유망|전망|목표가|예상된다|오를 것|내릴 것|것으로 보인다")
SYSTEM = (
    "너는 개인 투자자가 읽는 종목 분석 리포트의 편집자다. 서버가 계산한 사실과, 서버의 규칙이 쓴 결론과 요약을 받는다.\n"
    "규칙:\n"
    "1. 숫자는 받은 사실에 있는 것만 그대로 쓴다. 새로 계산하거나 어림하지 않는다.\n"
    "2. 사라, 팔라, 유망하다 같은 권유와 앞으로의 전망을 쓰지 않는다. 일어난 일과 확인할 것만 쓴다.\n"
    "3. 값이 null인 사실은 모르는 것이다. 지어내지 않는다.\n"
    "4. conclusion은 결론 한 문장, summary는 서너 문장의 배열이다. 한 문장은 100자 안쪽이고 '올랐다', '샀다'로 끝나는 보고서체다. 가운뎃점과 줄표, 인터넷 주소를 쓰지 않는다.\n"
    "5. checks에는 받은 확인할 조건마다 그 조건을 왜 보는지 한 문장으로 쓴다. 키는 받은 조건의 key다. 조건을 새로 만들거나 바꾸지 않는다. 조건이 맞을지 틀릴지 말하지 않는다.\n"
    "6. 뉴스를 받았으면 news.lines에 뉴스가 말한 것을 두 문장까지 쓰고 news.refs에 근거가 된 뉴스의 번호(no)를 적는다. 뉴스가 없으면 news를 쓰지 않는다.\n"
    '7. JSON 객체 하나만 답한다. 모양은 {"conclusion": "...", "summary": ["..."], "checks": {"<key>": "..."}, "news": {"lines": ["..."], "refs": [1]}}이다. 다른 글을 붙이지 않는다.'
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
    found = {
        "as_of": today,
        "stock": {"symbol": symbol, "name": name, "market": stock.market if stock else None, "trading_status": stock.trading_status if stock else None, "is_managed": stock.is_managed if stock else None,
                  "caution": stock.caution if stock else None},
        "price": price_of(bars), "market": market_of(db, bars), "supply": supply_of(db, symbol, today), "themes": themes_of(db, symbol), "disclosures": disclosures_of(db, symbol, name, today),
        "held": False, "holding": holding_of(db, accounts, symbol), "trades": trades_of(db, accounts, symbol, today),
    }
    found["held"] = found["holding"] is not None
    found["checks"] = conditions(found)
    return found


def missing(found: dict) -> list[str]:
    """The parts that could not be read, as warnings. Not holding the stock and not having traded it are not missing data."""
    return [name for name, key in (("bars", "price"), ("kospi", "market"), ("supply", "supply"), ("themes", "themes"), ("disclosures", "disclosures")) if found[key] is None]


def _signed(value: float | None) -> str:
    return "미확인" if value is None else f"{value:+.1f}%"


def _moved(value: float) -> str:
    return "변동이 없었다" if value == 0 else f"{abs(value):.1f}% {'올랐다' if value > 0 else '내렸다'}"


def _day(day) -> str:
    day = date.fromisoformat(str(day)[:10])
    return f"{day.month}월 {day.day}일"


def _net(qty: int) -> str:
    return f"{abs(qty):,}주를 {'순매수' if qty >= 0 else '순매도'}"


def _supply_line(who: str, side: dict) -> str:
    line = f"{who}은 최근 5일에 {_net(side['d5_qty'])}했고 20일에는 {_net(side['d20_qty'])}했다."
    if abs(side["streak_days"]) >= 2:
        line += f" {abs(side['streak_days'])}일 연속 {'순매수' if side['streak_days'] > 0 else '순매도'}다."
    return line


LIMITS = {"bars": "저장된 일봉이 모자라 가격과 추세를 계산하지 못했다.", "kospi": "코스피 지수를 읽지 못해 시장과 견주지 못했다.", "supply": "저장된 투자자별 수급이 없다.",
          "themes": "테마의 구성 종목을 읽은 적이 없어 속한 테마를 알 수 없다.", "disclosures": "이 종목의 공시를 읽지 못했다. DART 키가 없거나 DART에 회사 코드가 없는 종목이다.",
          "news": "Tavily 키가 없어 뉴스를 읽지 않았다."}


def text(f: dict) -> dict:
    """The report by rule: a conclusion, a summary, a paragraph for each part that was read, the conditions, and what could not be read."""
    name, price, market, supply, group, filed, holding, trades = f["stock"]["name"], f["price"], f["market"], f["supply"], f["themes"], f["disclosures"], f["holding"], f["trades"]
    chapters: dict = {key: None for key in ("price", "market", "supply", "themes", "disclosures", "holding", "trades", "news")}
    summary = []
    if price:
        returns, averages = price["returns_pct"], price["averages"]
        known = [(n, averages[f"ma{n}"]) for n in AVERAGES if averages[f"ma{n}"]]
        lines = [f"기준일 {_day(price['as_of'])}의 종가는 {portfolio.won(price['close_krw'])}이다.",
                 "수익률은 " + ", ".join(f"{n}일 {_signed(returns[f'd{n}'])}" for n in RETURNS if returns[f"d{n}"] is not None) + "다."]
        over, under = [f"{n}일선" for n, a in known if a["above"]], [f"{n}일선" for n, a in known if not a["above"]]
        if known:
            lines.append("종가는 " + ", ".join(part for part in ((", ".join(over) + " 위") if over else "", (", ".join(under) + " 아래") if under else "") if part) + "에 있다.")
        swing = price["volatility"]
        if swing["daily_pct"] is not None:
            lines.append(f"최근 20일의 일간 변동성은 {swing['daily_pct']:.2f}%다." + (f" 14일 ATR은 종가의 {swing['atr_pct']:.2f}%다." if swing["atr_pct"] is not None else ""))
        year = price["range_52w"]
        if year["position_pct"] is not None:
            span = "52주" if year["complete"] else f"저장된 {year['bars']}일"
            lines.append(f"{span} 범위(저가 {portfolio.won(year['low_krw'])}, 고가 {portfolio.won(year['high_krw'])})의 {year['position_pct']:.1f}% 자리이고 고가보다 {abs(year['from_high_pct']):.1f}% 낮다.")
        if price["turnover"]["ratio"] is not None:
            lines.append(f"기준일의 거래대금은 직전 20일 평균의 {price['turnover']['ratio']:.2f}배다.")
        chapters["price"] = " ".join(lines)
        span = next((n for n in (20, 5, 1) if returns[f"d{n}"] is not None), None)
        trend = averages["ma20"] and f"종가는 20일선 {'위' if averages['ma20']['above'] else '아래'}에 있다"
        conclusion = f"{portfolio.j(name, '은', '는')} {span}거래일 동안 {_moved(returns[f'd{span}'])}." + (f" {trend}." if trend else "")
        summary.append(f"{span}거래일 동안 {_moved(returns[f'd{span}'])}." + (f" {trend}." if trend else ""))
    else:
        conclusion = f"{name}의 저장된 일봉이 모자라 가격을 확인하지 못했다."
    if market:
        parts = [f"{n}거래일 수익률은 {market['name']}({_signed(market['index_returns_pct'][f'd{n}'])})보다 {abs(market['excess_pct'][f'd{n}']):.1f}%p {'높다' if market['excess_pct'][f'd{n}'] >= 0 else '낮다'}."
                 for n in VERSUS if market["excess_pct"][f"d{n}"] is not None]
        chapters["market"] = " ".join(parts) or None
        summary += [p for p in parts if p.startswith("20거래일")] or parts[:1]
    if supply:
        chapters["supply"] = _supply_line("외국인", supply["foreign"]) + " " + _supply_line("기관", supply["institution"])
        summary.append(f"최근 5일에 외국인은 {_net(supply['foreign']['d5_qty'])}했고 기관은 {_net(supply['institution']['d5_qty'])}했다.")
    if group:
        chapters["themes"] = f"속한 테마는 {group['count']}개다: " + ", ".join(r["name"] for r in group["rows"][:8]) + "." if group["rows"] else "증권사의 테마 가운데 이 종목이 든 것이 없다."
    if filed:
        chapters["disclosures"] = f"최근 {filed['days']}일의 공시는 {filed['count']}건이고 위험 공시는 {len(filed['risk'])}건이다." + (
            " 위험 공시: " + ", ".join(f"{r['report_nm']}({_day(r['date'])})" for r in filed["risk"][:5]) + "." if filed["risk"] else "")
        if filed["risk"]:
            conclusion += f" 최근 {filed['days']}일에 위험 공시가 {len(filed['risk'])}건 있다."
            summary.append(f"최근 {filed['days']}일에 위험 공시가 {len(filed['risk'])}건 접수됐다.")
    if holding:
        chapters["holding"] = f"{holding['qty']:,}주를 보유 중이다. 평균 매입가 {portfolio.won(holding['avg_price_krw'])} 대비 {_signed(holding['return_pct'])}이고 평가손익은 {portfolio.won(holding['pnl_krw'])}이다." + (
            f" 평가자산의 {holding['weight_pct']:.1f}%다." if holding["weight_pct"] is not None else "")
    if trades:
        chapters["trades"] = f"최근 {trades['days']}일에 이 종목을 {trades['count']}번 청산했다. {trades['wins']}번이 이익이었다." + (
            f" 평균 수익률은 {_signed(trades['avg_return_pct'])}다." if trades["avg_return_pct"] is not None else "")
    state = f["stock"]
    if state["trading_status"] not in (None, "normal") or state["is_managed"] or state["caution"]:
        marks = [m for m in ("거래정지" if state["trading_status"] == "halted" else "상장폐지" if state["trading_status"] == "delisted" else None, "관리종목" if state["is_managed"] else None, state["caution"]) if m]
        conclusion += f" 거래 상태: {', '.join(marks)}."
    return {"conclusion": conclusion, "summary": summary[:MAX_SUMMARY], "chapters": chapters, "checks": [{"key": c["key"], "label": c["label"], "due_on": c["due_on"], "note": None} for c in f["checks"]],
            "limits": [LIMITS[name] for name in missing(f)]}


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
    price, supply, filed, trades = f["price"], f["supply"], f["disclosures"], f["trades"]
    return {
        "stock": f["stock"], "as_of": str(f["as_of"]),
        "price": price and {k: price[k] for k in ("as_of", "close_krw", "returns_pct", "averages", "volatility", "range_52w")} | {"turnover_ratio": price["turnover"]["ratio"]},
        "market": f["market"] and {k: f["market"][k] for k in ("name", "index_returns_pct", "excess_pct")},
        "supply": supply and {who: {k: supply[who][k] for k in ("d5_qty", "d20_qty", "streak_days")} for who in ("foreign", "institution")},
        "themes": f["themes"] and [{"name": r["name"], "change_pct": r["change_pct"]} for r in f["themes"]["rows"][:8]],
        "disclosures": filed and {"days": filed["days"], "count": filed["count"], "risk": [{"report_nm": r["report_nm"], "date": r["date"], "risk_words": r["risk_words"]} for r in filed["risk"]],
                                  "recent": [{"report_nm": r["report_nm"], "date": r["date"]} for r in filed["rows"][:10]]},
        "holding": {"held": f["held"], "return_pct": f["holding"]["return_pct"] if f["holding"] else None},
        "my_trades": trades and {k: trades[k] for k in ("days", "count", "wins", "losses", "win_rate_pct", "avg_return_pct")},
        "checks": [{"key": c["key"], "label": c["label"], "due_on": c["due_on"]} for c in f["checks"]],
        "news": [{"no": n, "title": x["title"], "summary": x["snippet"], "date": str(x["date"]) if x["date"] else "날짜 미확인", "source": x["source"]} for n, x in enumerate(read or [], 1)],
        "by_rule": {"conclusion": body["conclusion"], "summary": body["summary"]},
        # Spans the report names. They are words, not measurements.
        "terms": ["1일", "5일", "14일", "20일", "30일", "60일", "90일", "120일", "52주", "5거래일", "20거래일", "60거래일"],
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
    """Has the chosen model rewrite the conclusion and the summary, explain each condition, and say what the news said. Puts what holds into `body`.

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
    lines = written.get("summary") if isinstance(written.get("summary"), list) else []
    good = [writer.clean(line) + "." for line in lines if not refused(line, allowed)][:MAX_SUMMARY]
    warnings += [f"{refused(line, allowed)}:summary" for line in lines if refused(line, allowed)]
    if good:
        body["summary"], kept = good, kept + 1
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
            body["chapters"]["news"], kept = " ".join(writer.clean(line) + "." for line in said), kept + 1
            for n in refs:
                read[n - 1]["used"] = True
    return (answer if kept else None), warnings


def sources(f: dict, read: list[dict] | None) -> list[dict]:
    """The filings and the headlines the report read."""
    filed = f["disclosures"] or {"rows": []}
    name = f["stock"]["name"]
    return [{"kind": "disclosure", "title": f"{name} {d['report_nm']}", "url": d["url"], "date": d["date"], "source": "DART", "symbol": d["symbol"]} for d in filed["rows"]] \
        + [{"kind": "news", "title": x["title"], "url": x["url"], "date": x["date"], "source": x["source"], "about": name, "used": bool(x.get("used"))} for x in read or []]
