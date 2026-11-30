from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text

from app import collect
from app.db import engine, session_factory
from app.models import Account, Order
from tests.test_accounts import KIS, KIWOOM

KST = timezone(timedelta(hours=9))


def kis_order(number, name, side, quantity, price, filled, cancelled="N", clock="090013"):
    return {"odno": number, "pdno": "005930", "prdt_name": name, "sll_buy_dvsn_cd": {"sell": "01", "buy": "02"}[side], "ord_dvsn_name": "지정가", "ord_qty": str(quantity),
            "ord_unpr": str(price), "ord_tmd": clock, "tot_ccld_qty": str(filled), "avg_prvs": str(price if filled else 0), "rmn_qty": str(quantity - filled), "cncl_yn": cancelled}


def last_weekday():
    today = datetime.now(KST).date()
    return today - timedelta(days=max(0, today.weekday() - 4))


def test_kis_orders_and_realized_profit_are_read_with_the_balance(signed_in, fake):
    day = last_weekday()
    key = day.strftime("%Y%m%d")
    account = signed_in.post("/api/accounts", json=KIS).json()
    with session_factory()() as db:
        # An order moved from MyFin with the broker's number. The broker's row updates it and does not add another.
        db.add(Order(account_id=int(account["account_id"]), symbol="005930", name="삼성전자", side="buy", source="auto", origin="myfin", status="accepted", ordered_at=datetime.now(KST),
                     order_price_krw=80000, order_qty=10, filled_qty=0, broker_order_no="0002028800", broker_order_date=day))
        db.commit()
    fake.kis_orders[key] = [kis_order("0002028800", "삼성전자", "buy", 10, 80000, 10), kis_order("0002262400", "삼성전자", "sell", 4, 82000, 4),
                            kis_order("0002262500", "삼성전자", "sell", 5, 90000, 0, "Y")]
    fake.kis_realized = [{"trad_dt": key, "pdno": "005930", "prdt_name": "삼성전자", "sll_qty": "4", "pchs_unpr": "80000", "sll_pric": "82000", "rlzt_pfls": "7200", "pfls_rt": "2.25", "fee": "100", "tl_tax": "700"},
                         # A day with a purchase only is in the broker's list too. It is not a sale.
                         {"trad_dt": key, "pdno": "035420", "prdt_name": "NAVER", "sll_qty": "0", "pchs_unpr": "0", "sll_pric": "0", "rlzt_pfls": "0", "pfls_rt": "0", "fee": "0", "tl_tax": "0"}]
    path = f"/api/accounts/{account['account_id']}/sync-runs"
    assert signed_in.post(path).status_code == 200 and signed_in.post(path).status_code == 200
    with engine().connect() as raw:
        orders = raw.execute(text("select broker_order_no, side, status, source, origin, filled_qty, channel from orders order by 1")).all()
        assert orders == [("0002028800", "buy", "filled", "auto", "myfin", 10, "지정가"), ("0002262400", "sell", "filled", "personal", "broker", 4, "지정가"),
                          ("0002262500", "sell", "cancelled", "personal", "broker", 0, "지정가")]
        assert raw.execute(text("select count(*), sum(amount_krw) from fills")).one() == (2, Decimal(10 * 80000 + 4 * 82000))
        assert raw.execute(text("select count(*), sum(net_pnl_krw), sum(gross_pnl_krw) from realized_matches")).one() == (1, Decimal(7200), Decimal(8000))


def test_balance_stays_when_buying_power_is_not_answered(signed_in, fake):
    fake.kis_no_buying_power = True
    body = signed_in.post("/api/accounts", json=KIS).json()
    assert body["buying_power_krw"] is None and Decimal(body["equity_krw"]) == 3_388_000


def test_collector_reads_connected_accounts_and_leaves_fresh_and_refused_ones(signed_in, fake):
    signed_in.post("/api/accounts", json=KIWOOM)
    signed_in.post("/api/accounts", json=KIS)
    with session_factory()() as db:
        # Both were read a moment ago when they were connected.
        assert collect.collect(db) == {"read": 0, "failed": 0, "skipped": 2}
        db.query(Account).update({Account.last_sync_attempt_at: datetime.now(KST) - timedelta(minutes=5)})
        db.commit()
        before = len(fake.calls)
        assert collect.collect(db) == {"read": 2, "failed": 0, "skipped": 0}
        assert ("kiwoom", "kt00018") in fake.calls[before:] and ("kis", "TTTC8434R") in fake.calls[before:]
        # The broker refuses the key. The account is marked, and later runs do not try that key again.
        db.query(Account).update({Account.last_sync_attempt_at: datetime.now(KST) - timedelta(minutes=5)})
        db.commit()
        fake.good_keys.clear()
        fake.revoked.update({f"token-{n}" for n in range(1, fake.issued + 1)})
        assert collect.collect(db) == {"read": 0, "failed": 2, "skipped": 0}
        assert {a.connection_status for a in db.query(Account)} == {"check_failed"}
        before = len(fake.calls)
        assert collect.collect(db) == {"read": 0, "failed": 0, "skipped": 0} and len(fake.calls) == before


def test_collector_hours():
    at = lambda text: datetime.fromisoformat(text).replace(tzinfo=KST)  # noqa: E731
    assert [collect.open_at(at(t)) for t in ("2026-11-30T07:49", "2026-11-30T07:50", "2026-11-30T12:00", "2026-11-30T20:10", "2026-11-30T20:11", "2026-11-28T12:00")] == [False, True, True, True, False, False]


def test_kis_too_many_calls_is_tried_again(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    path = f"/api/accounts/{account}/sync-runs"
    # Two refusals in a row are waited out. The balance arrives on the third try.
    fake.kis_busy = 2
    assert signed_in.post(path).status_code == 200
    # The broker keeps refusing: the sync gives up and says the broker is unavailable, which can be retried.
    fake.kis_busy = 99
    refused = signed_in.post(path)
    assert refused.status_code == 503 and refused.json()["code"] == "broker_unavailable" and refused.json()["retryable"] is True
