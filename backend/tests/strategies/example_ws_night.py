"""An example for the tests: the entries of example_range bought by the real-time engine and kept overnight.

It has the shape of a private strategy that reuses another one's rules under a new key: EXECUTION_MODE ws_daytrade,
WS_ENGINE names the real-time engine, and only hold_days = 1 and exit_time = "09:00" differ. Not a strategy anyone trades.
"""
from dataclasses import asdict, dataclass

from . import example_range as base

KEY = "example_ws_night"
NAME = "예시 실시간 오버나잇"
DESCRIPTION = "테스트용 예시다. 실시간으로 사고 다음 거래일 시가 동시호가에 판다."
FACTORS = base.FACTORS
SCREEN = base.SCREEN
EXECUTION_MODE = "ws_daytrade"
WS_ENGINE = "vwap_mom"


@dataclass(frozen=True)
class Params(base.Params):
    stop_min: float = 1.5
    stop_max: float = 1.5
    trail_atr_mult: float = 0.0
    trail_min: float = 0.0
    trail_max: float = 0.0
    hold_days: int = 1
    exit_time: str = "09:00"

    def to_json(self) -> dict:
        return asdict(self)

    def check(self) -> None:
        # Exactly the integer 1 (not True, 1.0 or 1.9) and exactly "09:00".
        if type(self.hold_days) is not int or self.hold_days != 1 or self.exit_time != "09:00":
            raise ValueError("kept one night and sold at the opening: hold_days 1, exit_time 09:00")
        _day(self).check()


def _day(p: Params) -> base.Params:
    fields = {k: v for k, v in asdict(p).items() if k in base.Params.__dataclass_fields__}
    return base.Params(**{**fields, "hold_days": 0, "exit_time": "15:20"})


def history_days(p: Params) -> int:
    return base.history_days(_day(p))


def find_entry(day, before, p: Params, earliest: int = 0):
    return base.find_entry(day, before, _day(p), earliest)
