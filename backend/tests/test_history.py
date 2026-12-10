from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.db import session_factory
from app.models import AccountDaily, Fill, JournalDay, Order, OrderIntent, RealizedMatch, TradePlan

KST = timezone(timedelta(hours=9))
KIWOOM = {"broker": "kiwoom", "account_alias": "키움 주계좌", "app_key": "good-key", "app_secret": "good-secret"}


def seed(account_id: int, user_id: int = 1):
    """Two fills on 3 November and one late on 4 November (Korean time), a matched sale, and a week of closing balances."""
    at = lambda text: datetime.fromisoformat(text).replace(tzinfo=KST)  # noqa: E731
    with session_factory()() as db:
        buy = Order(account_id=account_id, symbol="005930", name="삼성전자", side="buy", source="personal", origin="myfin", status="filled", ordered_at=at("2026-11-03T09:10:00"), order_price_krw=80000, order_qty=10, filled_qty=10, avg_fill_price_krw=80000, broker_order_no="1", broker_order_date=at("2026-11-03T00:00").date())
        sell = Order(account_id=account_id, symbol="005930", name="삼성전자", side="sell", source="auto", origin="myfin", status="filled", ordered_at=at("2026-11-03T14:00:00"), order_price_krw=82000, order_qty=4, filled_qty=4, avg_fill_price_krw=82000, broker_order_no="2", broker_order_date=at("2026-11-03T00:00").date())
        late = Order(account_id=account_id, symbol="000660", name="SK하이닉스", side="buy", source="personal", origin="myfin", status="filled", ordered_at=at("2026-11-04T00:30:00"), order_price_krw=240000, order_qty=1, filled_qty=1, avg_fill_price_krw=240000, broker_order_no="3", broker_order_date=at("2026-11-04T00:00").date())
        db.add_all([buy, sell, late])
        db.flush()
        for order, key in ((buy, "a"), (sell, "b"), (late, "c")):
            db.add(Fill(account_id=account_id, order_id=order.order_id, fill_key=key, executed_at=order.ordered_at, symbol=order.symbol, name=order.name, side=order.side, qty=order.filled_qty,
                        price_krw=order.avg_fill_price_krw, amount_krw=order.avg_fill_price_krw * order.filled_qty, source=order.source, granularity="order_total"))
        db.add(RealizedMatch(account_id=account_id, symbol="005930", entry_order_id=buy.order_id, exit_order_id=sell.order_id, entry_source="personal", exit_source="auto", method="mixed",
                             entry_at=buy.ordered_at, exit_at=sell.ordered_at, entry_price_krw=80000, exit_price_krw=82000, qty=4, gross_pnl_krw=8000, net_pnl_krw=7200, fee_krw=100, tax_krw=700))
        db.add(JournalDay(user_id=user_id, trade_date=at("2026-11-03T00:00").date(), content={"memo": "복기"}, status="saved"))
        db.commit()
        return buy.order_id, sell.order_id


def test_fills_of_a_period_with_filters(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    _, sell = seed(account)
    day = signed_in.get("/api/fills", params={"start": "2026-11-03", "end": "2026-11-03"}).json()
    # 00:30 on 4 November in Korea is not part of 3 November, though it is still 3 November in UTC.
    assert day["total"] == 2 and [f["side"] for f in day["fills"]] == ["sell", "buy"]
    assert Decimal(day["buy_amount_krw"]) == 800000 and Decimal(day["sell_amount_krw"]) == 328000
    first = day["fills"][0]
    assert first["account_alias"] == "키움 주계좌" and first["order_id"] == str(sell) and Decimal(first["realized_pnl_krw"]) == 7200 and day["fills"][1]["realized_pnl_krw"] is None
    both = {"start": "2026-11-03", "end": "2026-11-04"}
    assert signed_in.get("/api/fills", params=both).json()["total"] == 3
    assert [f["source"] for f in signed_in.get("/api/fills", params={**both, "source": "auto"}).json()["fills"]] == ["auto"]
    assert [f["symbol"] for f in signed_in.get("/api/fills", params={**both, "q": "하이닉"}).json()["fills"]] == ["000660"]
    assert [f["symbol"] for f in signed_in.get("/api/fills", params={**both, "q": "0059"}).json()["fills"]] == ["005930", "005930"]
    assert signed_in.get("/api/fills", params={"start": "2026-11-04", "end": "2026-11-03"}).json()["code"] == "invalid_period"
    assert signed_in.get("/api/fills", params={**both, "account_ids": ["999"]}).status_code == 404


def test_order_detail_shows_fills_and_matched_profit(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    buy, sell = seed(account)
    detail = signed_in.get(f"/api/orders/{sell}").json()
    assert (detail["name"], detail["side"], detail["status"], detail["source"], detail["open_qty"]) == ("삼성전자", "sell", "filled", "auto", 0)
    assert len(detail["fills"]) == 1 and Decimal(detail["fills"][0]["amount_krw"]) == 328000
    assert Decimal(detail["realized_pnl_krw"]) == 7200 and detail["realized"][0]["method"] == "mixed"
    assert signed_in.get(f"/api/orders/{buy}").json()["realized_pnl_krw"] is None
    assert signed_in.get("/api/orders/999999").json()["code"] == "order_not_found"


def test_an_automatic_sale_shows_why_it_was_made(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    buy, sell = seed(account)
    with session_factory()() as db:
        plan = TradePlan(account_id=account, trade_date=datetime(2026, 11, 3).date(), symbol="005930", name="삼성전자", budget_krw=800000, stop_pct=3, trail_pct=0)
        db.add(plan)
        db.flush()
        db.add(OrderIntent(plan_id=plan.plan_id, account_id=account, purpose="exit", sequence=1, side="sell", symbol="005930", qty=4, limit_price_krw=82000,
                           status="done", order_id=sell, reason="trail", why="추적 청산, 고점 84,000원 뒤 보호선 82,000원 아래로 내려옴 (돌파 v2)"))
        db.commit()
        plan_id = plan.plan_id
    fills = signed_in.get("/api/fills", params={"start": "2026-11-03", "end": "2026-11-03"}).json()["fills"]
    assert [f["reason"] for f in fills] == ["추적 청산, 고점 84,000원 뒤 보호선 82,000원 아래로 내려옴 (돌파 v2)", None]
    detail = signed_in.get(f"/api/orders/{sell}").json()
    assert detail["reason"].startswith("추적 청산") and detail["plan_id"] == str(plan_id)
    assert signed_in.get(f"/api/orders/{buy}").json()["reason"] is None


def test_dashboard_month_and_week(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    seed(account)
    today = datetime.now(KST).date()
    monday = today - timedelta(days=today.weekday())
    with session_factory()() as db:
        db.merge(AccountDaily(account_id=account, trade_date=monday - timedelta(days=3), equity_krw=7_000_000, cash_krw=1, as_of=datetime.now(KST)))
        db.merge(AccountDaily(account_id=account, trade_date=today, equity_krw=7_478_000, cash_krw=1, as_of=datetime.now(KST)))
        db.commit()
    board = signed_in.get("/api/dashboard", params={"month": "2026-11"}).json()
    assert board["has_connected"] and Decimal(board["equity_krw"]) == 7_478_000 and Decimal(board["cash_krw"]) == 2_400_000 and len(board["positions"]) == 3
    days = {d["date"]: d for d in board["days"]}
    assert set(days) == {"2026-11-03", "2026-11-04"}
    assert Decimal(days["2026-11-03"]["realized_pnl_krw"]) == 7200 and days["2026-11-03"]["fill_count"] == 2 and days["2026-11-03"]["journal"] == "saved"
    # A day with trades and no sale has no profit figure, which is not the same as a profit of zero.
    assert days["2026-11-04"]["realized_pnl_krw"] is None and days["2026-11-04"]["fill_count"] == 1
    assert board["first_month"] == "2026-11" and [f["symbol"] for f in board["recent_fills"]] == ["000660", "005930", "005930"]
    assert Decimal(board["week"]["base_equity_krw"]) == 7_000_000 and board["week"]["days"][-1]["date"] == today.isoformat() and board["week"]["days"][-1]["return_pct"] == 6.83
    assert Decimal(board["today_realized_pnl_krw"]) == 0 and board["today_sell_count"] == 0


def test_dashboard_without_accounts(signed_in):
    board = signed_in.get("/api/dashboard").json()
    assert board["has_accounts"] is False and board["equity_krw"] is None and board["days"] == [] and board["recent_fills"] == [] and board["week"]["days"] == []


def test_sale_without_its_own_match_shows_the_brokers_day_figure(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    _, sell = seed(account)
    at = datetime.fromisoformat("2026-11-03T15:30:00").replace(tzinfo=KST)
    with session_factory()() as db:
        db.query(RealizedMatch).delete()
        db.add(RealizedMatch(account_id=account, symbol="005930", entry_source="unknown", exit_source="unknown", method="unknown", exit_at=at, entry_price_krw=80000, exit_price_krw=82000,
                             qty=4, gross_pnl_krw=8000, net_pnl_krw=7200, fee_krw=100, tax_krw=700, import_key="kiwoom:realized:1:2026-11-03:1"))
        db.commit()
    detail = signed_in.get(f"/api/orders/{sell}").json()
    assert detail["realized_by_day"] is True and Decimal(detail["realized_pnl_krw"]) == 7200


def test_a_sale_alone_on_its_day_shows_the_profit_the_broker_reported_for_that_day(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    at = lambda text: datetime.fromisoformat(text).replace(tzinfo=KST)  # noqa: E731
    with session_factory()() as db:
        def sale(symbol, name, when, key):
            order = Order(account_id=account, symbol=symbol, name=name, side="sell", source="auto", origin="broker", status="filled", ordered_at=at(when), order_price_krw=1000, order_qty=1, filled_qty=1,
                          avg_fill_price_krw=1000, broker_order_no=key, broker_order_date=at(when).date())
            db.add(order)
            db.flush()
            db.add(Fill(account_id=account, order_id=order.order_id, fill_key=key, executed_at=order.ordered_at, symbol=symbol, name=name, side="sell", qty=1, price_krw=1000, amount_krw=1000, source="auto", granularity="order_total"))
        # The broker reports one figure per stock and day, stamped at the close, with no order of its own.
        def day_profit(symbol, pnl):
            db.add(RealizedMatch(account_id=account, symbol=symbol, exit_order_id=None, entry_source="unknown", exit_source="unknown", method="unknown", entry_at=at("2026-12-10T15:30:00"),
                                 exit_at=at("2026-12-10T15:30:00"), entry_price_krw=0, exit_price_krw=0, qty=0, gross_pnl_krw=pnl, net_pnl_krw=pnl, fee_krw=0, tax_krw=0))
        sale("035720", "카카오", "2026-12-10T10:46:08", "k1")
        day_profit("035720", 694)
        # Two sales of one stock on one day share the figure: neither row takes it.
        sale("009150", "삼성전기", "2026-12-10T09:01:11", "s1")
        sale("009150", "삼성전기", "2026-12-10T13:00:00", "s2")
        day_profit("009150", -135794)
        db.commit()
    fills = signed_in.get("/api/fills", params={"start": "2026-12-10", "end": "2026-12-10"}).json()["fills"]
    shown = {(f["name"], f["executed_at"][11:16]): f["realized_pnl_krw"] for f in fills}
    assert Decimal(shown[("카카오", "01:46")]) == 694
    assert shown[("삼성전기", "00:01")] is None and shown[("삼성전기", "04:00")] is None
