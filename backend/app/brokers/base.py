from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

KST = timezone(timedelta(hours=9))
TIMEOUT = 10.0


class BrokerError(Exception):
    """A broker call that did not give a usable answer.

    code is what the API returns to the screen:
    - broker_auth_failed: the broker refused the key or the token.
    - account_mismatch: the key works, but not for the account the user named.
    - broker_unavailable: network failure, timeout or a broker-side error. Worth a retry.
    - broker_response_invalid: the answer did not have the fields the documents promise.
    """

    def __init__(self, code: str, detail: str = "", retryable: bool = False):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.retryable = retryable


@dataclass
class Position:
    symbol: str
    name: str
    position_qty: int
    sellable_qty: int
    avg_price_krw: Decimal
    price_krw: Decimal
    value_krw: Decimal
    valuation_pnl_krw: Decimal


@dataclass
class Balance:
    cash_krw: Decimal
    # None when the broker call does not report it.
    buying_power_krw: Decimal | None
    equity_krw: Decimal
    positions: list[Position] = field(default_factory=list)


@dataclass
class Token:
    value: str
    expires_at: datetime


def number(raw: object, what: str) -> Decimal:
    """Broker numbers are strings such as "000000000017534", "-00000000196888" or "46.25"."""
    try:
        return Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        raise BrokerError("broker_response_invalid", f"{what} is not a number") from None


def digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())
