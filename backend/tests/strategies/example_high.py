"""An example for the tests: buy the first close above the high of the last days. It knows its line before the open and can look at the market."""
from dataclasses import asdict, dataclass

import numpy as np

from ..market.bars import DayBars, slot_of

KEY = "example_high"
NAME = "예시 고가 돌파"
DESCRIPTION = "테스트용 예시다. 최근 고가를 넘으면 산다."
FACTORS = ["cond.trend_up", "high.near20", "vola.atr14"]
SCREEN = {"entry": "최근 고가를 넘을 때", "fields": [{"key": "high_days", "label": "고가의 기간 (일)"}, {"key": "chase_pct", "label": "추격 상한 (%)"}]}
MARKET_SYMBOL = "069500"


@dataclass(frozen=True)
class Params:
    high_days: int = 1
    # Days of the market average a new entry needs the market to be above. 0: the market is not looked at.
    market_ma_days: int = 0
    entry_from: str = "09:01"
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
        if not 1 <= self.high_days <= 250 or not 0 <= self.hold_days <= 20 or min(self.chase_pct, self.risk_pct) <= 0:
            raise ValueError("a number is out of range")
        if not 0 <= slot_of(self.entry_from) < slot_of(self.entry_until) <= 390:
            raise ValueError("the entry window is empty")


def history_days(p: Params) -> int:
    return max(p.high_days, p.atr_days + 1)


def market_days(p: Params) -> int:
    return p.market_ma_days


def market_ok(before: list[DayBars], p: Params) -> bool:
    if not p.market_ma_days:
        return True
    close = np.array([d.close[d.traded()][-1] for d in before[-p.market_ma_days:]])
    return len(close) == p.market_ma_days and bool(close[-1] > close.mean())


def waiting_line(before: list[DayBars], p: Params) -> float | None:
    return float(max(np.nanmax(d.high) for d in before[-p.high_days:])) if len(before) >= p.high_days else None


def find_entry(day: DayBars, before: list[DayBars], p: Params, earliest: int = 0) -> tuple[int, float] | None:
    line = waiting_line(before, p)
    if line is None:
        return None
    first = max(slot_of(p.entry_from), earliest)
    hits = np.flatnonzero(day.close[first: slot_of(p.entry_until) + 1] > line)
    return (int(hits[0]) + first, line) if len(hits) else None
