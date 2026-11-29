from .base import Balance, BrokerError, Position, Token
from .kis import Kis
from .kiwoom import Kiwoom

BROKERS = {"kiwoom": Kiwoom, "kis": Kis}
# Tests replace this to answer broker calls without the network.
transport = None


def client(broker: str, environment: str):
    return BROKERS[broker](environment, transport=transport)


__all__ = ["BROKERS", "Balance", "BrokerError", "Kis", "Kiwoom", "Position", "Token", "client"]
