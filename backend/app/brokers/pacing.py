"""Share request start times between the API, trader, collector and daytrader on one Linux host."""
import fcntl
import hashlib
import math
import os
import time
from pathlib import Path

from .base import BrokerError


def _delay(scope: str, interval: float) -> float:
    # Only a monotonic timestamp is stored. A separate inode per scope also serializes threads.
    root = Path("/dev/shm") / f"stockpilot-{os.getuid()}"
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise OSError("unsafe pacing directory")
    key = hashlib.sha256(scope.encode()).hexdigest()
    fd = os.open(root / key, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b", buffering=0) as file:
        fcntl.flock(fd, fcntl.LOCK_EX)
        last = file.read(32)
        now = time.monotonic()
        if last:
            previous = float(last)
            if len(last) != 32 or not math.isfinite(previous) or previous > now:
                raise ValueError("invalid pacing timestamp")
            remaining = previous + interval - now
            if remaining > 0:
                return remaining
        file.seek(0)
        if file.write(f"{now:032.9f}".encode()) != 32:
            raise OSError("cannot persist pacing timestamp")
        return 0.0


def wait_turn(scope: str, interval: float, recheck=None) -> float:
    """Recheck after waiting, outside the file lock. A competing caller can win the next slot."""
    start = time.monotonic()
    slept = 0.0
    while interval > 0:
        try:
            remaining = _delay(scope, interval)
        except (OSError, ValueError) as exc:
            raise BrokerError("broker_unavailable", "request pacing unavailable", retryable=True) from exc
        if not remaining:
            break
        if time.monotonic() + remaining - start > 5:
            raise BrokerError("broker_unavailable", "request pacing timeout", retryable=True)
        time.sleep(remaining)
        slept += remaining
        if recheck:
            recheck()
    return slept
