"""What the open plans say they hold next to the balance read from the broker. The check reads and changes nothing."""
from sqlalchemy import func, select

from app import sync
from app.models import AccountSnapshot, OrderIntent, PositionSnapshot, TradePlan
from tests.test_trading import MONDAY, desk  # noqa: F401  desk is a fixture

PATH = "/api/trading/reconciliation"


def hold(db, account, symbol, qty, state="holding"):
    db.add(TradePlan(account_id=account.account_id, trade_date=MONDAY.date(), symbol=symbol, name="계획 " + symbol, state=state, held_qty=qty, budget_krw=1_000_000, stop_pct=4, trail_pct=3))


def test_plans_are_compared_with_the_broker_balance_and_nothing_is_changed(desk, fake, signed_in):
    db, account = desk
    snapshot = sync.latest_snapshot(db, account.account_id)
    for position in list(snapshot.positions):
        db.delete(position)
    db.flush()
    for symbol, qty in (("005930", 10), ("000660", 3), ("035420", 9), ("005380", 4)):
        db.add(PositionSnapshot(snapshot_id=snapshot.snapshot_id, symbol=symbol, name="잔고 " + symbol, position_qty=qty, sellable_qty=qty, avg_price_krw=1, price_krw=1, value_krw=qty, valuation_pnl_krw=0))
    hold(db, account, "005930", 10)             # the same
    hold(db, account, "000660", 5)              # the broker has fewer
    hold(db, account, "035420", 4)              # the broker has more: the investor bought some by hand
    hold(db, account, "036630", 2)              # the broker has none
    hold(db, account, "023440", 7, "closed")    # a closed plan holds nothing any more
    db.commit()
    before = (db.scalar(select(func.count()).select_from(TradePlan)), db.scalar(select(func.count()).select_from(AccountSnapshot)), db.scalar(select(func.count()).select_from(OrderIntent)), len(fake.calls))
    answer = signed_in.get(PATH)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    checked = body["accounts"][0]
    assert (body["mismatched"], checked["mismatched"], checked["outside"], checked["account_alias"], checked["sync_error"]) == (3, 3, 1, account.account_alias, None)
    assert [(h["symbol"], h["status"], h["plan_qty"], h["broker_qty"], h["diff_qty"]) for h in checked["holdings"]] == [
        ("000660", "broker_less", 5, 3, -2), ("036630", "broker_less", 2, 0, -2), ("035420", "broker_more", 4, 9, 5), ("005930", "match", 10, 10, 0), ("005380", "outside", 0, 4, 4)]
    assert checked["holdings"][1]["name"] == "계획 036630" and len(checked["holdings"][0]["plan_ids"]) == 1
    # It asked the broker nothing and wrote nothing.
    db.expire_all()
    assert before == (db.scalar(select(func.count()).select_from(TradePlan)), db.scalar(select(func.count()).select_from(AccountSnapshot)), db.scalar(select(func.count()).select_from(OrderIntent)), len(fake.calls))
    assert db.scalar(select(TradePlan.held_qty).where(TradePlan.symbol == "000660")) == 5
    # A reading that failed keeps the last balance and its differences, and says so.
    account.sync_status, account.sync_error = "failed", "broker_unavailable"
    db.commit()
    later = signed_in.get(PATH, params={"account_id": str(account.account_id)}).json()["accounts"][0]
    assert (later["sync_error"], later["mismatched"], later["as_of"]) == ("broker_unavailable", 3, checked["as_of"])
    assert signed_in.get(PATH, params={"account_id": "999999"}).json()["code"] == "account_not_found"
