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

    ratio_path = path + "/ratio"
    for value in (0, 101, 12.5, True, "20"):
        assert signed_in.put(ratio_path, json={"account_id": str(a), "sell_pct": value}).status_code == 422
    assert signed_in.put(ratio_path, json={"account_id": "999999", "sell_pct": 20}).status_code == 404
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
    payload = {"account_id": str(a), "sell_pct": 30}
    for _ in range(2):
        assert signed_in.put(ratio_path, json=payload).json() == payload
    account = signed_in.get(path).json()["accounts"][0]
    assert account["sell_pct"] == 30 and account["events"] == [filled]
    assert signed_in.get("/api/positions/000660/paper-stop").json()["accounts"] == []


def test_partial_exit_uses_opening_ratio_and_waits_for_recovery():
    days = [date(2026, 11, 9) + timedelta(days=i) for i in range(5)]
    def at(day, hour):
        return datetime.combine(day, time(hour), KST)
    account = SimpleNamespace(account_id=1, account_alias="예시")
    def position(q, price):
        return SimpleNamespace(position_qty=q, value_krw=Decimal(q * price), avg_price_krw=Decimal(100))
    closes = {day: position(q, mark) for day, q, mark in zip(days, [11, 9, 9, 9, 9], [85, 84, 84, 95, 86])}
    sales = {days[1]: [(at(days[1], 9), 2, "sell")]}
    ratios = [SimpleNamespace(effective_at=at(days[1], 8), sell_pct=50),
              SimpleNamespace(effective_at=at(days[1], 10), sell_pct=25)]
    def run(sessions, changes):
        return paper_stop.replay(account, sessions, closes, sales, lambda d: (at(d, 9), Decimal(84), False),
                                 Decimal(10), changes)
    pending, = run(days[:1], ratios[:1]).events
    assert (pending.base_qty, pending.sell_pct, pending.remaining) == (11, 50, 5)
    result = run(days, ratios)
    new, filled = result.events
    assert (filled.sell_pct, filled.signal_qty, filled.qty) == (50, 5, 3)
    assert (new.signal_date, new.base_qty, new.sell_pct, new.remaining) == (days[-1], 6, 25, 1)
    tiny = [SimpleNamespace(effective_at=at(days[0], 8), sell_pct=1)]
    skipped, = run(days[:3], tiny).events
    assert (skipped.status, skipped.qty, skipped.signal_qty) == ("skipped", 0, 0)
    covered = [SimpleNamespace(effective_at=at(days[0], 8), sell_pct=20)]
    sold, = run(days[:3], covered).events
    assert (sold.status, sold.qty, sold.signal_qty) == ("sold", 0, 2)


def test_ratio_before_first_close_only_affects_selected_holding(signed_in, monkeypatch):
    from sqlalchemy import select
    from app.models import Account, AccountSnapshot, PaperStopRatio, PositionSnapshot

    day = date(2026, 11, 9)
    moment = datetime.combine(day, time(10), KST)
    monkeypatch.setattr("app.routers.records.now", lambda: moment)
    monkeypatch.setattr(paper_stop.settings(), "paper_stop_start", day)
    monkeypatch.setattr(paper_stop.settings(), "paper_stop_loss_pct", Decimal(10))
    ids = []
    with session_factory()() as db:
        for idx in range(2):
            account = Account(user_id=1, broker="kiwoom", environment="real", account_alias="예시",
                              broker_account_key=str(idx), account_number_masked="예시", connection_status="connected")
            db.add(account)
            db.flush()
            ids.append(str(account.account_id))
            snapshot = AccountSnapshot(account_id=account.account_id, as_of=moment, equity_krw=10000, cash_krw=0)
            for symbol in ("005930", "000660"):
                snapshot.positions.append(PositionSnapshot(symbol=symbol, name="예시", position_qty=5, sellable_qty=5,
                    avg_price_krw=1000, price_krw=1000, value_krw=5000, valuation_pnl_krw=0))
            db.add(snapshot)
        db.commit()
    endpoint = "/api/positions/005930/paper-stop"
    payload = {"account_id": ids[0], "sell_pct": 60}
    for _ in range(2):
        assert signed_in.put(endpoint + "/ratio", json=payload).json() == payload
    accounts = signed_in.get(endpoint).json()["accounts"]
    assert all(a["as_of"] is None and a["events"] == [] for a in accounts)
    assert {a["account_id"]: a["sell_pct"] for a in accounts} == {ids[0]: 60, ids[1]: 100}
    assert [a["sell_pct"] for a in signed_in.get(endpoint.replace("005930", "000660")).json()["accounts"]] == [100, 100]
    with session_factory()() as db:
        assert len(db.scalars(select(PaperStopRatio)).all()) == 1
