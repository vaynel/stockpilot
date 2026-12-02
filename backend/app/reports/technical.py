"""The technical part of the stock report: the order of the averages, the Ichimoku cloud, RSI, MACD and the prices near the close.

Everything comes from the stored daily bars. An indicator the bars are too few for is None. RSI and MACD are TA-Lib's,
the same the factors use. The cloud is drawn 26 days ahead of the bars it is made from: the part to the right of the
last bar is already known and is not a forecast.
"""
import numpy as np
import talib

from ..models import DailyBar

CHART_DAYS = 60
AHEAD = 26
RSI_DAYS, RSI_HIGH, RSI_LOW = 14, 70, 30
AVERAGES = (5, 20, 60, 120)


def _f(value, digits: int = 2) -> float | None:
    return None if value is None or np.isnan(value) else round(float(value), digits)


def _middle(high: np.ndarray, low: np.ndarray, days: int) -> np.ndarray:
    """The middle of the range of the last `days` days, day by day."""
    if len(high) < days:
        return np.full(len(high), np.nan)
    return (talib.MAX(high, days) + talib.MIN(low, days)) / 2


def rsi_of(dates: list, close: np.ndarray) -> dict | None:
    values = talib.RSI(close, RSI_DAYS)
    if np.isnan(values[-1]):
        return None
    last = float(values[-1])
    return {"days": RSI_DAYS, "value": _f(last, 1), "before5": _f(values[-6], 1) if len(values) > 5 else None, "high": RSI_HIGH, "low": RSI_LOW,
            "zone": "high" if last >= RSI_HIGH else "low" if last <= RSI_LOW else "middle",
            "series": [{"date": d, "value": _f(v, 1)} for d, v in zip(dates, values)][-CHART_DAYS:]}


def macd_of(dates: list, close: np.ndarray) -> dict | None:
    """MACD 12, 26, 9 in won, and how many trading days ago it last crossed its signal line."""
    line, signal, hist = talib.MACD(close, 12, 26, 9)
    if np.isnan(hist[-1]):
        return None
    above = bool(hist[-1] > 0)
    cross = None
    for back in range(1, len(hist)):
        if np.isnan(hist[-1 - back]):
            break
        if bool(hist[-1 - back] > 0) != above:
            # The side changed on the day after the last day of the other side.
            cross = {"kind": "golden" if above else "dead", "days_ago": back - 1}
            break
    return {"value_krw": _f(line[-1], 0), "signal_krw": _f(signal[-1], 0), "hist_krw": _f(hist[-1], 0), "above": above, "cross": cross,
            "widening": None if np.isnan(hist[-2]) else bool(abs(hist[-1]) > abs(hist[-2])),
            "series": [{"date": d, "macd": _f(m, 1), "signal": _f(s, 1), "hist": _f(h, 1)} for d, m, s, h in zip(dates, line, signal, hist)][-CHART_DAYS:]}


def cloud_of(dates: list, high: np.ndarray, low: np.ndarray, close: np.ndarray) -> dict | None:
    """The Ichimoku cloud between leading span 1 and leading span 2. None until 52 bars and the 26 they are moved by are there."""
    lead1, lead2 = (_middle(high, low, 9) + _middle(high, low, 26)) / 2, _middle(high, low, 52)
    if len(close) <= AHEAD or np.isnan(lead2[-1 - AHEAD]):
        return None
    # The spans of a day are the ones computed 26 bars before it.
    blank = np.full(AHEAD, np.nan)
    one, two = np.concatenate([blank, lead1]), np.concatenate([blank, lead2])
    here, last = len(close) - 1, close[-1]
    top, bottom = max(one[here], two[here]), min(one[here], two[here])
    position = "above" if last > top else "below" if last < bottom else "inside"
    edge = top if position == "above" else bottom
    days = [*dates, *([None] * AHEAD)]
    return {"top_krw": _f(top, 0), "bottom_krw": _f(bottom, 0), "position": position, "gap_pct": None if position == "inside" else _f((last / edge - 1) * 100),
            "ahead_days": AHEAD, "ahead": "rising" if one[-1] >= two[-1] else "falling",
            "series": [{"date": d, "lead1_krw": _f(a, 0), "lead2_krw": _f(b, 0)} for d, a, b in zip(days, one, two)][-(CHART_DAYS + AHEAD):]}


def order_of(averages: dict) -> str | None:
    """rising when the 5, 20, 60 and 120-day averages stand in that order from the top, falling the other way round. None without all four."""
    values = [averages[f"ma{n}"]["value_krw"] for n in AVERAGES if averages[f"ma{n}"]]
    if len(values) < len(AVERAGES):
        return None
    if all(a > b for a, b in zip(values, values[1:])):
        return "rising"
    return "falling" if all(a < b for a, b in zip(values, values[1:])) else "mixed"


def levels_of(price: dict, cloud: dict | None) -> dict:
    """The nearest named price above the close and the nearest one below it."""
    last, year = price["close_krw"], price["range_52w"]
    span = "52주" if year["complete"] else f"저장된 {year['bars']}일"
    named = [(f"{n}일선", price["averages"][f"ma{n}"]["value_krw"]) for n in AVERAGES[1:] if price["averages"][f"ma{n}"]]
    named += [(f"{span} 고가", year["high_krw"]), (f"{span} 저가", year["low_krw"])]
    named += [("구름대 상단", cloud["top_krw"]), ("구름대 하단", cloud["bottom_krw"])] if cloud else []
    one = lambda found: None if found is None else {"name": found[0], "price_krw": found[1], "gap_pct": _f((found[1] / last - 1) * 100)}  # noqa: E731
    return {"above": one(min((x for x in named if x[1] > last), key=lambda x: x[1], default=None)), "below": one(max((x for x in named if x[1] < last), key=lambda x: x[1], default=None))}


def of(bars: list[DailyBar], price: dict | None) -> dict | None:
    """Every technical fact of the stock. None when there is no price to speak of."""
    if not price:
        return None
    dates = [b.trade_date for b in bars]
    close, high, low = (np.array([float(getattr(b, name)) for b in bars]) for name in ("close_krw", "high_krw", "low_krw"))
    cloud = cloud_of(dates, high, low, close)
    return {"order": order_of(price["averages"]), "cloud": cloud, "rsi": rsi_of(dates, close), "macd": macd_of(dates, close), "levels": levels_of(price, cloud)}
