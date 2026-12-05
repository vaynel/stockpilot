from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import numpy as np

from app import paper_stop
from app.brokers.base import KST
from app.db import session_factory
from app.models import AccountDaily, MarketDay, PositionDaily
from tests.test_history import KIWOOM


def test_paper_exit_accounts_for_live_sales_and_additions():
    first = date(2026, 11, 6)
    second = date(2026, 11, 9)
    third = second + timedelta(days=1)
    opening = datetime.combine(second, time(9), KST)
    account = SimpleNamespace(account_id=7, account_alias="예시")
    def close(q, mark):
        return SimpleNamespace(position_qty=q, avg_price_krw=Decimal(1000), value_krw=Decimal(q * mark))
    snapshots = {first: close(10, 900), second: close(7, 850), third: close(9, 840)}
    trades = {second: [(opening + timedelta(seconds=5), 2, "sell"), (opening + timedelta(minutes=5), 1, "sell")],
              third: [(opening + timedelta(days=1), 2, "buy")]}
    result = paper_stop.replay(account, [first, second, third], snapshots, trades,
                               lambda day: (opening, Decimal(880), False), Decimal(10))
    new, filled = result.events
    assert (filled.signal_qty, filled.qty, filled.price, filled.status) == (10, 8, 880, "filled")
    assert (new.signal_date, new.remaining, new.status) == (third, 2, "pending")

    for sells, state in [([], "missing"), ([(opening, 10, "sell")], "sold")]:
        result = paper_stop.replay(account, [first, second], {first: snapshots[first]}, {second: sells},
                                   lambda day: (None, None, not sells), Decimal(10))
        assert result.events[0].status == state


def test_scoped_paper_report_uses_settled_exchange_dates(signed_in, monkeypatch):
    a = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    d = date(2026, 11, 6)
    monkeypatch.setattr(paper_stop.settings(), "paper_stop_start", d)
    monkeypatch.setattr(paper_stop.settings(), "paper_stop_loss_pct", Decimal(10))
    monkeypatch.setattr("app.routers.records.now", lambda: datetime(2026, 11, 8, 14, tzinfo=KST))
    with session_factory()() as db:
        for day in (d, d + timedelta(days=1)):
            db.add(AccountDaily(account_id=a, trade_date=day, equity_krw=10000, as_of=datetime.combine(day, time(18), KST)))
            db.add(PositionDaily(account_id=a, trade_date=day, symbol="005930", position_qty=1, avg_price_krw=1000,
                                 close_price_krw=880, value_krw=880, valuation_pnl_krw=-120))
        db.merge(MarketDay(day=d, is_open=True))
        db.commit()
    path = "/api/positions/005930/paper-stop"
    answer = signed_in.get(path, params={"account_ids": str(a)})
    assert answer.status_code == 200, answer.text
    event, = answer.json()["accounts"][0]["events"]
    assert event["signal_date"] == str(d) and event["status"] == "pending"
    assert signed_in.get(path, params={"account_ids": "999999"}).status_code == 404
    assert "/api/docs/static/init.js" in signed_in.get("/api/docs").text
    spec = signed_in.get("/api/openapi.json").json()
    assert "PaperStops" in spec["paths"]["/api/positions/{symbol}/paper-stop"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]

    monday = d + timedelta(days=3)
    slots = np.full(391, np.nan)
    slots[1] = 870
    volume = np.zeros(391)
    volume[1] = 2
    minute = paper_stop.bars.DayBars(monday, slots, slots, slots, slots, volume)
    monkeypatch.setattr(paper_stop.bars, "load", lambda *args: [minute])
    monkeypatch.setattr("app.routers.records.now", lambda: datetime.combine(monday, time(10), KST))
    filled = signed_in.get(path).json()["accounts"][0]["events"][0]
    assert (filled["status"], filled["qty"], Decimal(filled["price"])) == ("filled", 1, 870)
    assert filled["filled_at"].endswith("09:01:00+09:00")
    assert signed_in.get(path).json()["accounts"][0]["events"] == [filled]
