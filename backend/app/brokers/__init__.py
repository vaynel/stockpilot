import atexit
import os
from threading import Lock

import httpx

from ..config import settings
from .base import Balance, BrokerError, Position, Token
from .kis import Kis
from .kiwoom import Kiwoom

BROKERS = {"kiwoom": Kiwoom, "kis": Kis}
# Tests replace this to answer broker calls without the network.
transport = None


# Pool only sockets. Each API instance still owns its headers, cookies and credentials.
_pools: dict[tuple, httpx.HTTPTransport] = {}
_pool_lock = Lock()


@atexit.register
def close_pools() -> None:
    with _pool_lock:
        for pool in _pools.values():
            pool.close()
        _pools.clear()


def client(broker: str, environment: str, *, account_id: int | None = None):
    pool = transport
    if pool is None and account_id is not None:
        key = os.getpid(), broker, environment, account_id
        with _pool_lock:
            if key not in _pools:
                _pools[key] = httpx.HTTPTransport(limits=httpx.Limits(max_connections=8, max_keepalive_connections=2, keepalive_expiry=60))
            pool = _pools[key]
    return BROKERS[broker](environment, transport=pool)


def orders_blocked(broker: str) -> str | None:
    """Why no order may go to this broker now, or None when orders may go."""
    if not hasattr(BROKERS[broker], "place_order"):
        return "broker_orders_unsupported"
    if broker == "kiwoom" and not settings().kiwoom_orders_enabled:
        return "kiwoom_orders_disabled"
    return None


__all__ = ["BROKERS", "Balance", "BrokerError", "Kis", "Kiwoom", "Position", "Token", "client"]
