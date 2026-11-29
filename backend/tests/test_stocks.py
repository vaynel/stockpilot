from datetime import timedelta

from app import sync
from app.auth import now
from app.db import session_factory
from app.models import Stock
from tests.test_history import KIWOOM


def states(client):
    return {p["symbol"]: (p["trading_status"], p["is_managed"], p["caution"]) for p in client.get("/api/portfolio").json()["positions"]}


def test_trading_state_comes_with_the_balance(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    signed_in.post(f"/api/accounts/{account}/sync-runs")
    assert states(signed_in) == {"005930": ("normal", False, None), "000660": ("normal", False, "투자주의"), "005380": ("normal", False, None)}
    with session_factory()() as db:
        halted, cleared = db.get(Stock, "023440"), db.get(Stock, "036630")
        assert (halted.trading_status, halted.is_trading, halted.is_managed, halted.market) == ("halted", False, True, "KOSDAQ")
        assert (cleared.trading_status, cleared.caution) == ("normal", "정리매매")


def test_list_is_read_again_only_after_six_hours(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    signed_in.post(f"/api/accounts/{account}/sync-runs")
    signed_in.post(f"/api/accounts/{account}/sync-runs")
    assert fake.calls.count(("kiwoom", "ka10099")) == 2  # one call per market, once


def test_stock_missing_from_a_later_list_is_delisted(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    signed_in.post(f"/api/accounts/{account}/sync-runs")
    with session_factory()() as db:
        db.query(Stock).update({Stock.status_checked_at: now() - timedelta(hours=7)})
        # A stock that never came in a list keeps its state: it may belong to a market the list does not cover.
        db.add(Stock(symbol="900000", name="목록 밖 종목", market="KOSPI"))
        db.commit()
    fake.stocks["0"] = [row for row in fake.stocks["0"] if row["code"] != "005380"]
    signed_in.post(f"/api/accounts/{account}/sync-runs")
    assert states(signed_in)["005380"] == ("delisted", False, None)
    with session_factory()() as db:
        assert db.get(Stock, "900000").trading_status == "normal" and db.get(Stock, "005930").trading_status == "normal"


def test_short_list_changes_nothing(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"]
    signed_in.post(f"/api/accounts/{account}/sync-runs")
    with session_factory()() as db:
        db.query(Stock).update({Stock.status_checked_at: now() - timedelta(hours=7)})
        db.commit()
    sync.STOCK_LIST_MIN = 1000
    assert signed_in.post(f"/api/accounts/{account}/sync-runs").status_code < 300
    assert states(signed_in)["005380"][0] == "normal"
