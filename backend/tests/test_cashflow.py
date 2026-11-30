"""Deposits and withdrawals: read from the broker once, entered by hand where the broker has no list, and left out of the return."""
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from app import cashflow
from app.brokers.base import KST
from app.db import session_factory
from app.models import Account, AccountDaily, CashFlow
from tests.test_accounts import KIS, KIWOOM


def broker_row(day, number, kind, remark, amount):
    return {"trde_dt": day.strftime("%Y%m%d"), "trde_no": f"{number:09d}", "io_tp_nm": kind, "rmrk_nm": remark, "exct_amt": f"{amount:015d}", "trde_amt": f"{amount:015d}"}


def test_broker_rows_are_stored_once_and_income_is_told_from_a_transfer(signed_in, fake):
    account_id = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    today = datetime.now(KST).date()
    fake.cash_flows = [broker_row(today - timedelta(days=3), 1, "입금", "이체입금", 500_000), broker_row(today - timedelta(days=2), 2, "입금", "배당금입금", 12_000),
                       broker_row(today - timedelta(days=1), 3, "출금", "이체출금", 200_000), broker_row(today - timedelta(days=1), 4, "매수", "장내매수", 999)]
    with session_factory()() as db:
        account = db.get(Account, account_id)
        assert cashflow.collect(db, account, today - timedelta(days=30), today) == 3
        assert cashflow.collect(db, account, today - timedelta(days=30), today) == 0   # read again: nothing is doubled
        assert db.scalar(select(func.count()).select_from(CashFlow)) == 3
        # The dividend is profit. Only what the investor moved counts as a transfer: 500,000 in, 200,000 out.
        assert cashflow.net_transfers(db, [account_id], today - timedelta(days=30), today) == {today - timedelta(days=3): Decimal(500_000), today - timedelta(days=1): Decimal(-200_000)}
    listed = signed_in.get(f"/api/accounts/{account_id}/cash-flows").json()
    assert listed["collected"] and [(f["category"], f["direction"], f["remark"]) for f in listed["cash_flows"]] == [("transfer", "out", "이체출금"), ("income", "in", "배당금입금"), ("transfer", "in", "이체입금")]
    # A row from the broker can not be removed: it would come back.
    assert signed_in.delete(f"/api/accounts/{account_id}/cash-flows/{listed['cash_flows'][0]['flow_id']}").json()["code"] == "cash_flow_from_broker"


def test_a_transfer_entered_by_hand_is_taken_out_of_the_week(signed_in, fake):
    account_id = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    today = datetime.now(KST).date()
    monday = today - timedelta(days=today.weekday())
    with session_factory()() as db:
        db.merge(AccountDaily(account_id=account_id, trade_date=monday - timedelta(days=3), equity_krw=10_000_000, cash_krw=1, as_of=datetime.now(KST)))
        db.merge(AccountDaily(account_id=account_id, trade_date=today, equity_krw=12_100_000, cash_krw=1, as_of=datetime.now(KST)))
        db.commit()
    week = lambda: signed_in.get("/api/dashboard").json()["week"]["days"][-1]  # noqa: E731
    assert week()["return_pct"] == 21.0 and Decimal(week()["net_transfer_krw"]) == 0
    # Korea Investment has no list of transfers, so the investor enters the 2,000,000 deposited today.
    assert not signed_in.get(f"/api/accounts/{account_id}/cash-flows").json()["collected"]
    made = signed_in.post(f"/api/accounts/{account_id}/cash-flows", json={"flow_date": today.isoformat(), "direction": "in", "amount_krw": 2_000_000, "remark": "월급"})
    assert made.status_code == 201 and made.json()["source"] == "manual" and made.json()["category"] == "transfer"
    # 12,100,000 - 10,000,000 - 2,000,000 = 100,000 made on 12,000,000 put in.
    assert week()["return_pct"] == 0.83 and Decimal(week()["profit_krw"]) == 100_000 and Decimal(week()["net_transfer_krw"]) == 2_000_000
    assert signed_in.post(f"/api/accounts/{account_id}/cash-flows", json={"flow_date": (today + timedelta(days=1)).isoformat(), "direction": "in", "amount_krw": 1}).json()["code"] == "invalid_date"
    assert signed_in.post(f"/api/accounts/{account_id}/cash-flows", json={"flow_date": today.isoformat(), "direction": "sideways", "amount_krw": 1}).json()["code"] == "invalid_direction"
    assert signed_in.delete(f"/api/accounts/{account_id}/cash-flows/{made.json()['flow_id']}").status_code == 204
    assert week()["return_pct"] == 21.0
    actions = [e["action"] for e in signed_in.get("/api/audit").json()["events"]]
    assert "cash_flow.add" in actions and "cash_flow.remove" in actions
