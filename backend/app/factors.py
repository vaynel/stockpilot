"""Factors: one number per stock and day, made from the daily bars, and how well each told stocks apart.

    ./run.sh python -m app.factors     # measures every factor again on the research stocks

A factor value of a day is known after that day's close. It may be used from the next day's open, and that is how it is
measured: the return after a value runs from the next open to the close HORIZON trading days after the value.

The measurement reads the research stocks only. The stocks kept for formal verification
(/srv/stockpilot-infra/holdout-symbols.json) are never read here: a factor chosen by a number that had seen them would
make their verdict worthless.
"""
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
import talib
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .db import session_factory
from .market.bars import STEP_LIMIT
from .models import DailyBar, FactorStat
from .strategy import private_conditions

HORIZON = 5
START = date(2025, 9, 1)
# Days of bars a value may need before the first measured day.
WARMUP = date(2025, 7, 1)
MARKET_SYMBOL = "069500"
HOLDOUT_FILE = Path("/srv/stockpilot-infra/holdout-symbols.json")
# A day's cross-section needs this many stocks with a value and a return to count.
MIN_STOCKS = 30


@dataclass(frozen=True)
class Bars:
    """The daily bars of one stock as arrays of the same length, oldest first. `market` is the market's close on the same days."""
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    turnover: np.ndarray
    market: np.ndarray


@dataclass(frozen=True)
class Factor:
    key: str
    name: str
    group: str  # 가격 | 거래량 | 모멘텀 | 변동성 | 추세
    source: str
    formula: str
    unit: str
    compute: Callable[[Bars], np.ndarray]
    # value: a number that ranks the stocks of a day. condition: 1 on the days a condition holds, 0 on the others.
    kind: str = "value"
    period: str = "일봉"
    available: str = "그날 장 마감 뒤. 다음 거래일의 시가부터 쓴다."


def _ratio(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b > 0, a / b, np.nan)


def _roc(n: int) -> Callable[[Bars], np.ndarray]:
    return lambda b: talib.ROC(b.close, timeperiod=n)


def _bands(b: Bars) -> np.ndarray:
    upper, middle, lower = talib.BBANDS(b.close, timeperiod=20, nbdevup=2, nbdevdn=2)
    return _ratio(upper - lower, middle) * 100


def _day_returns(b: Bars) -> np.ndarray:
    return np.concatenate([[np.nan], _ratio(b.close[1:], b.close[:-1]) - 1]) * 100


def _flag(test: np.ndarray, known: np.ndarray) -> np.ndarray:
    """1.0 where the test holds, 0.0 where it does not, blank where the numbers behind it are not there yet."""
    return np.where(known, test.astype(float), np.nan)


def trend_up(b: Bars) -> np.ndarray:
    """The 5-day average above the 20-day one, and the close above the 20-day one."""
    short, long_ = talib.SMA(b.close, 5), talib.SMA(b.close, 20)
    return _flag((short > long_) & (b.close > long_), ~np.isnan(long_))


def fell_hard(b: Bars) -> np.ndarray:
    """The close 10% or more under the close five days before."""
    fall = -talib.ROC(b.close, 5)
    return _flag(fall >= 10.0, ~np.isnan(fall))


def rsi_low(b: Bars) -> np.ndarray:
    rsi = talib.RSI(b.close, 14)
    return _flag(rsi <= 35.0, ~np.isnan(rsi))


def reclaimed_ma5(b: Bars) -> np.ndarray:
    """Back above the 5-day average: yesterday's close at or under yesterday's average, today's above today's."""
    average = talib.SMA(b.close, 5)
    before, before_average = np.concatenate([[np.nan], b.close[:-1]]), np.concatenate([[np.nan], average[:-1]])
    return _flag((before <= before_average) & (b.close > average), ~np.isnan(before_average))


def macd_positive(b: Bars) -> np.ndarray:
    hist = talib.MACD(b.close, 12, 26, 9)[2]
    return _flag(hist > 0, ~np.isnan(hist))


def new_high20(b: Bars) -> np.ndarray:
    """A day whose high went above the highest price of the twenty days before it: the day a breakout happened."""
    line = np.concatenate([[np.nan], talib.MAX(b.high, 20)[:-1]])
    return _flag(b.high > line, ~np.isnan(line))


# The catalog. A key never changes its meaning: a changed formula is a new key.
FACTORS: list[Factor] = [
    Factor("ta.rsi14", "상대강도지수 14일", "모멘텀", "TA-Lib RSI", "최근 14일의 평균 상승분을 평균 상승분과 평균 하락분의 합으로 나눠 100을 곱한다", "", lambda b: talib.RSI(b.close, 14)),
    Factor("ta.rsi2", "상대강도지수 2일", "모멘텀", "TA-Lib RSI", "최근 2일로 계산한 상대강도지수. 아주 짧은 과열과 침체를 본다", "", lambda b: talib.RSI(b.close, 2)),
    Factor("ta.macd_hist", "MACD 히스토그램", "추세", "TA-Lib MACD", "12일과 26일 지수평균의 차에서 그 차의 9일 지수평균을 뺀 값을 종가로 나눈다", "%",
           lambda b: _ratio(talib.MACD(b.close, 12, 26, 9)[2], b.close) * 100),
    Factor("ta.adx14", "추세 강도 14일", "추세", "TA-Lib ADX", "14일 방향성 지수의 평균. 오르든 내리든 한쪽으로 움직이는 힘이 크면 높다", "", lambda b: talib.ADX(b.high, b.low, b.close, 14)),
    Factor("ma.gap20", "20일 평균과의 거리", "추세", "TA-Lib SMA", "종가를 20일 단순평균으로 나눈 값에서 1을 뺀다", "%", lambda b: (_ratio(b.close, talib.SMA(b.close, 20)) - 1) * 100),
    Factor("mom.roc5", "5일 수익률", "모멘텀", "TA-Lib ROC", "종가를 5일 전 종가로 나눈 값에서 1을 뺀다", "%", _roc(5)),
    Factor("mom.roc20", "20일 수익률", "모멘텀", "TA-Lib ROC", "종가를 20일 전 종가로 나눈 값에서 1을 뺀다", "%", _roc(20)),
    Factor("mom.roc60", "60일 수익률", "모멘텀", "TA-Lib ROC", "종가를 60일 전 종가로 나눈 값에서 1을 뺀다", "%", _roc(60)),
    Factor("rs.market20", "시장 대비 20일 수익률", "모멘텀", "StockPilot", "종목의 20일 수익률에서 KODEX 200의 20일 수익률을 뺀다", "%p", lambda b: talib.ROC(b.close, 20) - talib.ROC(b.market, 20)),
    Factor("high.near120", "120일 고가와의 거리", "가격", "TA-Lib MAX", "종가를 최근 120일의 최고가로 나눈다. 1에 가까우면 고가 근처다", "배", lambda b: _ratio(b.close, talib.MAX(b.high, 120))),
    Factor("high.near20", "20일 고가와의 거리", "가격", "TA-Lib MAX", "종가를 최근 20일의 최고가로 나눈다.", "배", lambda b: _ratio(b.close, talib.MAX(b.high, 20))),
    Factor("vol.ratio20", "평균 대비 거래량", "거래량", "TA-Lib SMA", "그날 거래량을 그 전 20일 평균 거래량으로 나눈다", "배",
           lambda b: _ratio(b.volume, np.concatenate([[np.nan], talib.SMA(b.volume, 20)[:-1]]))),
    Factor("value.turnover20", "20일 평균 거래대금", "거래량", "TA-Lib SMA", "최근 20일 거래대금의 평균", "억 원", lambda b: talib.SMA(b.turnover, 20) / 1e8),
    Factor("vola.atr14", "평균 진폭 14일", "변동성", "TA-Lib ATR", "14일 평균 진폭을 종가로 나눈다", "%", lambda b: _ratio(talib.ATR(b.high, b.low, b.close, 14), b.close) * 100),
    Factor("vola.std20", "20일 수익률 표준편차", "변동성", "TA-Lib STDDEV", "하루 수익률의 최근 20일 표준편차", "%", lambda b: talib.STDDEV(_day_returns(b), 20)),
    Factor("vola.band20", "볼린저 밴드 폭", "변동성", "TA-Lib BBANDS", "20일 평균의 위아래 2 표준편차 사이의 폭을 20일 평균으로 나눈다", "%", _bands),
    # Conditions, one each, so each can be held against what came after it.
    Factor("cond.trend_up", "상승 추세", "추세", "StockPilot", "5일 평균이 20일 평균 위에 있고 종가가 20일 평균 위에 있다", "", trend_up, kind="condition"),
    Factor("cond.new_high20", "20일 고가 돌파", "가격", "StockPilot", "그날의 고가가 그 전 20일의 최고가를 넘었다", "", new_high20, kind="condition"),
    Factor("cond.fell_hard", "5일 동안 10% 이상 하락", "모멘텀", "StockPilot", "종가가 5일 전 종가보다 10% 이상 낮다", "", fell_hard, kind="condition"),
    Factor("cond.rsi_low", "상대강도지수 35 이하", "모멘텀", "StockPilot", "14일 상대강도지수가 35 이하다", "", rsi_low, kind="condition"),
    Factor("cond.reclaimed_ma5", "5일 평균 회복", "추세", "StockPilot", "전날 종가는 전날의 5일 평균 이하였고 오늘 종가는 오늘의 5일 평균 위다", "", reclaimed_ma5, kind="condition"),
    Factor("cond.macd_positive", "MACD 히스토그램 양수", "추세", "StockPilot", "MACD 히스토그램이 0보다 크다", "", macd_positive, kind="condition"),
]
# The conditions that only the investor's own strategies use come from the private folder of the server.
FACTORS += private_conditions()
BY_KEY = {f.key: f for f in FACTORS}


@dataclass(frozen=True)
class Template:
    """A formula an investor may register with a period of their own: the 7-day return, the distance from the 60-day average."""
    name: str  # "{n}" stands for the period
    group: str
    unit: str
    formula: str
    make: Callable[[int], Callable[[Bars], np.ndarray]]


# The formulas a registered factor may use. Each reads only the stock's own daily bars, so it can stand in a rule of a
# built strategy. The longest period leaves a value inside the history a strategy is handed (composed.LOOKBACK).
PERIOD_MIN, PERIOD_MAX = 2, 120
TEMPLATES: dict[str, Template] = {
    "roc": Template("{n}일 수익률", "모멘텀", "%", "종가를 {n}일 전 종가로 나눈 값에서 1을 뺀다", _roc),
    "rsi": Template("상대강도지수 {n}일", "모멘텀", "", "최근 {n}일의 평균 상승분을 평균 상승분과 평균 하락분의 합으로 나눠 100을 곱한다", lambda n: lambda b: talib.RSI(b.close, n)),
    "ma_gap": Template("{n}일 평균과의 거리", "추세", "%", "종가를 {n}일 단순평균으로 나눈 값에서 1을 뺀다", lambda n: lambda b: (_ratio(b.close, talib.SMA(b.close, n)) - 1) * 100),
    "high_near": Template("{n}일 고가와의 거리", "가격", "배", "종가를 최근 {n}일의 최고가로 나눈다", lambda n: lambda b: _ratio(b.close, talib.MAX(b.high, n))),
    "vol_ratio": Template("{n}일 평균 대비 거래량", "거래량", "배", "그날 거래량을 그 전 {n}일 평균 거래량으로 나눈다",
                          lambda n: lambda b: _ratio(b.volume, np.concatenate([[np.nan], talib.SMA(b.volume, n)[:-1]]))),
    "atr": Template("평균 진폭 {n}일", "변동성", "%", "{n}일 평균 진폭을 종가로 나눈다", lambda n: lambda b: _ratio(talib.ATR(b.high, b.low, b.close, n), b.close) * 100),
}


def custom_key(formula: str, period: int) -> str:
    """The key of a registered factor. It says what is computed, so the key means the same for everyone and for ever."""
    return f"u.{formula}.{period}"


def custom(key: str, name: str | None = None) -> Factor | None:
    """The factor a registered key stands for, or nothing when the key is not one. `name` is the name its investor gave it."""
    parts = key.split(".")
    if len(parts) != 3 or parts[0] != "u" or parts[1] not in TEMPLATES or not parts[2].isdigit() or not PERIOD_MIN <= int(parts[2]) <= PERIOD_MAX or str(int(parts[2])) != parts[2]:
        return None
    template, n = TEMPLATES[parts[1]], int(parts[2])
    return Factor(key, name or template.name.format(n=n), template.group, "직접 등록", template.formula.format(n=n), template.unit, template.make(n))


def holdout() -> set[str]:
    """The stocks kept for formal verification. Without the file nothing is kept, and the caller is told by an empty set."""
    try:
        return set(json.loads(HOLDOUT_FILE.read_text())["holdout"])
    except (OSError, ValueError, KeyError):
        return set()


def tables(db: Session, start: date = WARMUP) -> dict[str, pd.DataFrame]:
    """The daily bars as one table a field, days down and stocks across."""
    rows = db.execute(select(DailyBar.symbol, DailyBar.trade_date, DailyBar.open_krw, DailyBar.high_krw, DailyBar.low_krw, DailyBar.close_krw, DailyBar.volume, DailyBar.turnover_krw)
                      .where(DailyBar.trade_date >= start)).all()
    frame = pd.DataFrame(rows, columns=["symbol", "day", "open", "high", "low", "close", "volume", "turnover"]).astype({c: float for c in ("open", "high", "low", "close", "volume", "turnover")})
    return {field: frame.pivot(index="day", columns="symbol", values=field).sort_index() for field in ("open", "high", "low", "close", "volume", "turnover")}


def values(factor: Factor, t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The factor of every stock on every day. A stock is computed over the days it traded, so a gap in its bars does not shift its averages."""
    market = t["close"][MARKET_SYMBOL] if MARKET_SYMBOL in t["close"] else pd.Series(np.nan, index=t["close"].index)
    out = pd.DataFrame(np.nan, index=t["close"].index, columns=t["close"].columns)
    for symbol in out.columns:
        traded = t["close"][symbol].notna() & market.notna()
        if traded.sum() < 2:
            continue
        b = Bars(*(t[field][symbol][traded].to_numpy(dtype=float) for field in ("open", "high", "low", "close", "volume", "turnover")), market[traded].to_numpy(dtype=float))
        out.loc[traded, symbol] = factor.compute(b)
    return out


def forward_returns(t: dict[str, pd.DataFrame], horizon: int = HORIZON) -> pd.DataFrame:
    """Percent made from the next day's open to the close `horizon` days after the value. Blank where the days in between hold a split."""
    open_, close = t["open"], t["close"]
    made = (close.shift(-horizon) / open_.shift(-1) - 1) * 100
    # A step from one close to the next open beyond what a day can move is a split or a change of price basis.
    broken = ((open_ / close.shift(1) - 1).abs() > STEP_LIMIT).astype(float)
    inside = sum(broken.shift(-n) for n in range(1, horizon + 1))
    return made.where(inside == 0)


def measure_condition(value: pd.DataFrame, made: pd.DataFrame, start: date) -> dict:
    """A condition is held against the days it did not hold: the mean return after a day it held, minus the mean after the others.

    Each day is compared within itself first, so a day on which the whole market rose does not count for the condition.
    """
    gaps: dict[date, float] = {}
    met_days, met, seen, on_sum, off_sum = 0, 0, 0, 0.0, 0.0
    for day in (d for d in value.index if d >= start):
        both = pd.concat([value.loc[day], made.loc[day]], axis=1, keys=["v", "r"]).dropna()
        if len(both) < MIN_STOCKS:
            continue
        on, off = both["r"][both["v"] == 1], both["r"][both["v"] == 0]
        seen += len(both)
        met += len(on)
        if len(on) and len(off):
            gaps[day] = float(on.mean() - off.mean())
            on_sum, off_sum, met_days = on_sum + float(on.mean()), off_sum + float(off.mean()), met_days + 1
    if not gaps:
        return {"day_count": 0, "ic": None, "ic_ir": None, "fifths": None, "monthly": None, "turnover_pct": None, "condition": None}
    series = pd.Series(gaps)
    months = series.groupby([d.strftime("%Y-%m") for d in series.index]).mean()
    spread = float(series.std())
    return {"day_count": len(series), "ic": None, "ic_ir": None, "fifths": None, "turnover_pct": None,
            "monthly": [{"month": month, "ic": round(float(gap), 3)} for month, gap in months.items()],
            # met: stock-days the condition held. share_pct: their share of all stock-days. on and off: mean return after, in percent.
            "condition": {"met": met, "share_pct": round(met / seen * 100, 2), "on_pct": round(on_sum / met_days, 3), "off_pct": round(off_sum / met_days, 3),
                          "gap_pct": round(float(series.mean()), 3), "steady": round(float(series.mean()) / spread, 3) if spread > 0 else None}}


def measure(factor: Factor, t: dict[str, pd.DataFrame], start: date = START, horizon: int = HORIZON) -> dict:
    """The statistics of one factor over the stocks of `t`, from `start` on."""
    value, made = values(factor, t), forward_returns(t, horizon)
    if factor.kind == "condition":
        return measure_condition(value, made, start)
    days = [d for d in value.index if d >= start]
    daily_ic: dict[date, float] = {}
    groups: list[np.ndarray] = []
    tops: list[set[str]] = []
    for day in days:
        both = pd.concat([value.loc[day], made.loc[day]], axis=1, keys=["v", "r"]).dropna()
        if len(both) < MIN_STOCKS or both["v"].nunique() < 2:
            continue
        daily_ic[day] = float(both["v"].rank().corr(both["r"].rank()))
        # Five groups by the rank of the value. A value many stocks share (0 or 1) puts them in the same group.
        fifth = np.minimum((both["v"].rank(method="average", pct=True) * 5).astype(int), 4)
        groups.append(np.array([both["r"][fifth == n].mean() if (fifth == n).any() else np.nan for n in range(5)]))
        tops.append(set(both.index[fifth == 4]))
    if not daily_ic:
        return {"day_count": 0, "ic": None, "ic_ir": None, "fifths": None, "monthly": None, "turnover_pct": None, "condition": None}
    ics = pd.Series(daily_ic)
    months = ics.groupby([d.strftime("%Y-%m") for d in ics.index]).mean()
    changed = [len(now_ - before) / len(now_) for before, now_ in zip(tops, tops[1:]) if now_]
    spread = float(ics.std())
    return {"day_count": len(ics), "ic": round(float(ics.mean()), 4), "ic_ir": round(float(ics.mean()) / spread, 3) if spread > 0 else None,
            "fifths": [None if np.isnan(x) else round(float(x), 3) for x in np.nanmean(np.vstack(groups), axis=0)],
            "monthly": [{"month": month, "ic": round(float(ic), 4)} for month, ic in months.items()],
            "turnover_pct": round(float(np.mean(changed)) * 100, 1) if changed else None, "condition": None}


def measure_all(db: Session) -> int:
    """Measures every factor on the research stocks and stores the newest numbers. Returns how many factors were stored."""
    kept = holdout()
    if not kept:
        raise SystemExit("the list of stocks kept for formal verification is missing: nothing is measured, so they are not read by mistake")
    t = tables(db)
    research = [s for s in t["close"].columns if s not in kept]
    # The market's own close stays in, for the factors that read it. It is a research stock.
    t = {field: frame[research] for field, frame in t.items()}
    end = max(d for d in t["close"].index)
    for factor in FACTORS:
        stat = {"factor_key": factor.key, "start_date": START, "end_date": end, "symbol_count": len(research), "horizon_days": HORIZON, **measure(factor, t)}
        statement = insert(FactorStat).values(stat)
        db.execute(statement.on_conflict_do_update(index_elements=["factor_key"], set_={**{c: statement.excluded[c] for c in stat if c != "factor_key"}, "computed_at": statement.excluded.computed_at}))
        db.commit()
        print(factor.key, stat["day_count"], stat["ic"], stat["ic_ir"], stat["fifths"], stat["condition"], flush=True)
    return len(FACTORS)


if __name__ == "__main__":
    with session_factory()() as db:
        measure_all(db)
