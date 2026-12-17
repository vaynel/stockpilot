"""Monotonic order timings. Never record HTTP payloads, credentials or account identifiers."""
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class Trace:
    origin: float
    stages: dict[str, float] = field(default_factory=dict)
    attempts: int = 0
    broker: str = ""
    side: str = ""

    def mark(self, name: str) -> None:
        self.stages[name] = round((time.monotonic() - self.origin) * 1000, 3)

    def request(self, waited: float) -> None:
        self.attempts += 1
        self.stages["pace_wait"] = round(self.stages.get("pace_wait", 0) + waited * 1000, 3)
        self.mark(f"http_start_{self.attempts}")


_current: ContextVar[Trace | None] = ContextVar("order_trace", default=None)


@contextmanager
def timing(trace: Trace | None = None):
    active = trace or _current.get() or Trace(time.monotonic())
    token = _current.set(active)
    try:
        yield active
    finally:
        _current.reset(token)


def request(waited: float) -> None:
    if trace := _current.get():
        trace.request(waited)


def response() -> None:
    if trace := _current.get():
        trace.mark(f"http_reply_{trace.attempts}")
