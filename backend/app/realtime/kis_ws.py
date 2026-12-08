"""Korea Investment & Securities (KIS) real-time WebSocket tick client (H0STCNT0).

Issues an approval_key via /oauth2/Approval, connects to the KIS WebSocket endpoint,
subscribes up to 40 symbols to H0STCNT0 (KRX domestic real-time executions), echoes
application-level PINGPONG frames, and yields normalized Tick objects.
"""
from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import websockets

from ..brokers.kis import HOSTS

log = logging.getLogger(__name__)

WS_HOSTS = {
    "real": "ws://ops.koreainvestment.com:21000",
    "paper": "ws://ops.koreainvestment.com:31000",
}
TR_TRADE = "H0STCNT0"
TRADE_FIELDS = 46
MAX_SYMBOLS = 40


@dataclass(frozen=True)
class Tick:
    symbol: str
    hhmmss: str
    price: float
    open: float
    high: float
    low: float
    ask1: float | None
    bid1: float | None
    exec_volume: float
    acc_volume: float
    halted: bool
    recv_monotonic: float
    acc_amount: float = 0.0


class KisWebSocketClient:
    """Async KIS H0STCNT0 tick stream for one connected KIS account."""

    def __init__(self, app_key: str, app_secret: str, environment: str = "real"):
        self._app_key = app_key
        self._app_secret = app_secret
        self._env = environment if environment in WS_HOSTS else "real"
        self._ws = None
        self._approval_key: str | None = None

    async def issue_approval_key(self) -> str:
        host = HOSTS.get(self._env, HOSTS["real"])
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{host}/oauth2/Approval",
                json={
                    "grant_type": "client_credentials",
                    "appkey": self._app_key,
                    "secretkey": self._app_secret,
                },
            )
            resp.raise_for_status()
            key = resp.json().get("approval_key")
        if not key:
            raise RuntimeError("KIS approval_key was not returned")
        return str(key)

    async def connect(self) -> None:
        self._approval_key = await self.issue_approval_key()
        url = WS_HOSTS[self._env]
        # KIS uses application-level PINGPONG frames instead of standard WebSocket ping frames.
        self._ws = await websockets.connect(url, ping_interval=None, max_size=None, open_timeout=10)
        log.info("KIS WebSocket connected (%s)", self._env)

    async def _send_reg(self, symbol: str, tr_type: str) -> None:
        if self._ws is None or not self._approval_key:
            raise RuntimeError("WebSocket is not connected")
        payload = {
            "header": {
                "approval_key": self._approval_key,
                "custtype": "P",
                "tr_type": tr_type,
                "content-type": "utf-8",
            },
            "body": {"input": {"tr_id": TR_TRADE, "tr_key": symbol}},
        }
        await self._ws.send(json.dumps(payload))

    async def subscribe(self, symbols: list[str]) -> list[str]:
        capped = symbols[:MAX_SYMBOLS]
        for sym in capped:
            await self._send_reg(sym, "1")
        return capped

    async def unsubscribe(self, symbols: list[str]) -> None:
        for sym in symbols:
            await self._send_reg(sym, "2")

    async def ticks(self) -> AsyncIterator[Tick]:
        if self._ws is None:
            raise RuntimeError("WebSocket is not connected")
        async for raw in self._ws:
            recv_ts = time.monotonic()
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "ignore")
            if not raw:
                continue
            if raw[0] == "{":
                try:
                    ctrl = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if ctrl.get("header", {}).get("tr_id") == "PINGPONG":
                    await self._ws.send(raw)
                continue
            for tick in parse_h0stcnt0(raw, recv_ts):
                yield tick

    async def close(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001
                pass
            self._ws = None


def parse_h0stcnt0(raw: str, recv_ts: float | None = None) -> list[Tick]:
    """Parses one KIS H0STCNT0 pipe-and-caret frame into Tick records."""
    parts = raw.split("|")
    if len(parts) < 4 or parts[1] != TR_TRADE:
        return []
    cols = parts[3].split("^")
    ts = time.monotonic() if recv_ts is None else recv_ts
    out: list[Tick] = []
    for base in range(0, len(cols) - TRADE_FIELDS + 1, TRADE_FIELDS):
        row = cols[base : base + TRADE_FIELDS]
        try:
            price = float(row[2])
            if price <= 0:
                continue
            ask1 = float(row[10]) if row[10] else None
            bid1 = float(row[11]) if row[11] else None
            out.append(
                Tick(
                    symbol=row[0],
                    hhmmss=row[1],
                    price=price,
                    open=float(row[7]) if row[7] else price,
                    high=float(row[8]) if row[8] else price,
                    low=float(row[9]) if row[9] else price,
                    ask1=ask1 if (ask1 and ask1 > 0) else None,
                    bid1=bid1 if (bid1 and bid1 > 0) else None,
                    exec_volume=float(row[12]) if row[12] else 0.0,
                    acc_volume=float(row[13]) if row[13] else 0.0,
                    halted=(row[35].upper() == "Y"),
                    recv_monotonic=ts,
                    acc_amount=float(row[14]) if row[14] else 0.0,
                )
            )
        except (ValueError, IndexError):
            continue
    return out
