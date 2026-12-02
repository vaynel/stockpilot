"""An example for the tests: buy the first close above the high of the opening minutes. Not a strategy anyone trades."""
from dataclasses import asdict, dataclass

import numpy as np

from ..market.bars import DayBars, slot_of

KEY = "example_range"
NAME = "예시 시초 돌파"
DESCRIPTION = "테스트용 예시다. 시초 구간의 고가를 넘으면 산다."
FACTORS = ["vola.atr14"]
SCREEN = {"entry": "시초 구간의 고가를 넘을 때", "fields": [{"key": "or_minutes", "label": "시초 구간 (분)"}, {"key": "chase_pct", "label": "추격 상한 (%)"}]}


@dataclass(frozen=True)
class Params:
    or_minutes: int = 5
    chase_pct: float = 3.5
    entry_until: str = "14:30"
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
        if not 1 <= self.or_minutes <= 60 or not 0 <= self.hold_days <= 20 or min(self.chase_pct, self.risk_pct) <= 0:
            raise ValueError("a number is out of range")
        for clock in (self.entry_until, self.exit_time):
            if not 0 <= slot_of(clock) <= 390:
                raise ValueError("a time is outside 09:00 to 15:30")


def history_days(p: Params) -> int:
    return p.atr_days + 1


def find_entry(day: DayBars, before: list[DayBars], p: Params, earliest: int = 0) -> tuple[int, float] | None:
    opening = day.high[: p.or_minutes]
    if np.all(np.isnan(opening)):
        return None
    line, first = float(np.nanmax(opening)), max(p.or_minutes, earliest)
    hits = np.flatnonzero(day.close[first: slot_of(p.entry_until) + 1] > line)
    return (int(hits[0]) + first, line) if len(hits) else None
