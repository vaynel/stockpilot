from ..config import settings
from .base import Balance, BrokerError, Position, Token
from .kis import Kis
from .kiwoom import Kiwoom

BROKERS = {"kiwoom": Kiwoom, "kis": Kis}
# Tests replace this to answer broker calls without the network.
transport = None


def client(broker: str, environment: str):
    return BROKERS[broker](environment, transport=transport)


def orders_blocked(broker: str) -> str | None:
    """Why no order may go to this broker now, or None when orders may go."""
    if not hasattr(BROKERS[broker], "place_order"):
        return "broker_orders_unsupported"
    if broker == "kiwoom" and not settings().kiwoom_orders_enabled:
        return "kiwoom_orders_disabled"
    return None


__all__ = ["BROKERS", "Balance", "BrokerError", "Kis", "Kiwoom", "Position", "Token", "client"]
