"""A strategy put together from factors: a stock that meets every chosen rule on its last day is bought when it
breaks its recent high.

The rules are factors of app/factors.py. A condition factor is met or not. A value factor is held against a number.
All of them are read from the daily bars before today, so the line to break is known before the open and the strategy
can run on the wide universe. What comes after the entry is the same as in the other strategies: a stop and a trail
sized by the ATR, and a closing time.
"""
import re
from dataclasses import asdict, dataclass

import numpy as np

from .. import factors
from ..market.bars import DayBars, slot_of

KEY = "composed"
NAME = "조립 전략"
DESCRIPTION = "고른 팩터 조건을 전날까지 모두 만족한 종목이 최근 고가를 넘으면 산다."
# Days of history handed to the factors: the longest any of them reads, and one more for a change from the day before.
LOOKBACK = 131
MAX_RULES = 5
OPS = {">=": lambda value, bound: value >= bound, "<=": lambda value, bound: value <= bound}
RULE = re.compile(r"^([a-z0-9_.]+)(?:(>=|<=)(-?\d+(?:\.\d+)?))?$")


@dataclass(frozen=True)
class Params:
    # The rules, joined by ";": "cond.trend_up;high.near120>=0.95". A condition factor stands alone, a value factor has a bound.
    rules: str = ""
    # The line to break: the highest price of this many days before today. 1: yesterday's high.
    high_days: int = 20
    entry_from: str = "09:05"
    entry_until: str = "14:30"
    chase_pct: float = 2.0
    atr_days: int = 14
    stop_atr_mult: float = 1.0
    stop_min: float = 2.0
    stop_max: float = 6.0
    trail_atr_mult: float = 0.75
    trail_min: float = 1.5
    trail_max: float = 6.0
    hold_days: int = 0
    exit_time: str = "15:20"
    risk_pct: float = 0.75

    def to_json(self) -> dict:
        return asdict(self)

    def check(self) -> None:
        """Raises ValueError for rules or numbers the strategy can not work with."""
        found = parse(self.rules)
        if not 1 <= len(found) <= MAX_RULES:
            raise ValueError(f"between 1 and {MAX_RULES} rules")
        if len({key for key, _, _ in found}) != len(found):
            raise ValueError("a factor is used twice")
        if not (1 <= self.high_days <= 120 and 2 <= self.atr_days <= 60 and 0 <= self.hold_days <= 20):
            raise ValueError("a period is out of range")
        if min(self.chase_pct, self.stop_atr_mult, self.trail_atr_mult, self.risk_pct) <= 0 or self.stop_min > self.stop_max or self.trail_min > self.trail_max:
            raise ValueError("a ratio is out of range")
        for clock in (self.entry_from, self.entry_until, self.exit_time):
            if not 0 <= slot_of(clock) <= 390:
                raise ValueError("a time is outside 09:00 to 15:30")
        if slot_of(self.entry_from) > slot_of(self.entry_until):
            raise ValueError("entry_from is after entry_until")


def usable() -> dict[str, factors.Factor]:
    """The factors a rule may use: those that need nothing but the stock's own daily bars."""
    rng = np.random.default_rng(1)
    close = 10_000 * np.cumprod(1 + rng.normal(0, 0.02, 200))
    vol = 1000.0 * rng.uniform(0.5, 2.0, 200)
    probe = factors.Bars(close, close * 1.01, close * 0.99, close, vol, close * vol, np.full(200, np.nan))
    return {f.key: f for f in factors.FACTORS if np.isfinite(f.compute(probe)).any()}


def factor_of(key: str) -> factors.Factor | None:
    """The factor a rule names: one of the catalog, or one an investor registered (its key says what it computes)."""
    return usable().get(key) or factors.custom(key)


def parse(rules: str) -> list[tuple[str, str | None, float | None]]:
    """(factor, comparison, bound) for each rule. Raises ValueError for a rule that can not be read or names no usable factor."""
    found = []
    for text in filter(None, (part.strip() for part in rules.split(";"))):
        match = RULE.match(text)
        factor = factor_of(match[1]) if match else None
        if not factor:
            raise ValueError("unknown rule: " + text)
        condition = factor.kind == "condition"
        if condition == bool(match[2]):
            raise ValueError("a condition stands alone and a value needs a bound: " + text)
        found.append((match[1], match[2], float(match[3]) if match[3] else None))
    return found


def rule_text(factor: str, op: str | None = None, value: float | None = None) -> str:
    return factor if op is None else f"{factor}{op}{value:g}"


def daily(before: list[DayBars]) -> factors.Bars:
    """The days as the arrays the factors read, oldest first. The market is not known here."""
    first = lambda d: d.open[d.traded()][0]  # noqa: E731
    last = lambda d: d.close[d.traded()][-1]  # noqa: E731
    column = lambda pick: np.array([pick(d) for d in before], dtype=float)  # noqa: E731
    return factors.Bars(column(first), column(lambda d: np.nanmax(d.high)), column(lambda d: np.nanmin(d.low)), column(last), column(lambda d: np.nansum(d.volume)),
                        column(lambda d: np.nansum(d.close * d.volume)), np.full(len(before), np.nan))


def holds(before: list[DayBars], p: Params) -> bool:
    """Whether every rule is met on the last day before today. A rule whose number is not there yet is not met."""
    bars = daily(before[-LOOKBACK:])
    for key, op, bound in parse(p.rules):
        value = factor_of(key).compute(bars)[-1]
        if np.isnan(value) or not (value == 1.0 if op is None else OPS[op](value, bound)):
            return False
    return True


def history_days(p: Params) -> int:
    return max(LOOKBACK, p.high_days, p.atr_days) + 1


def waiting_line(before: list[DayBars], p: Params) -> float | None:
    """The price to break today, known before the open. None when a rule is not met or the history is too short."""
    if len(before) < max(p.high_days, 30) or not holds(before, p):
        return None
    return float(max(np.nanmax(d.high) for d in before[-p.high_days:]))


def find_entry(day: DayBars, before: list[DayBars], p: Params, earliest: int = 0) -> tuple[int, float] | None:
    """The first minute in the entry window that closes above the line, in a stock that met every rule."""
    line = waiting_line(before, p)
    if line is None:
        return None
    first, last = max(slot_of(p.entry_from), earliest), slot_of(p.entry_until)
    hits = np.flatnonzero(day.close[first: last + 1] > line)
    return (int(hits[0]) + first, line) if len(hits) else None
