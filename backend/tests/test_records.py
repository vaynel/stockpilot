from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.db import session_factory
from app.models import JournalDay, JournalReview, PositionDaily, Stock, WatchGroup, WatchItem
from tests.test_history import KIWOOM, seed

KST = timezone(timedelta(hours=9))


def test_journal_of_a_day_with_its_trades(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    seed(account)
    with session_factory()() as db:
        # The journal seed() made is replaced by one in the imported shape: HTML memo and notes per trade.
        journal = db.query(JournalDay).one()
        journal.content = {"memo": "<p>룰 보강이 필요하다 </p><p>살 때는 사고,<br>떨어지면 &lt;이상 신호&gt;야</p>", "per_stock": {"005930#a#b": {"sell_point": "너무 일찍 팖"}}}
        db.commit()
    day = signed_in.get("/api/journal/days/2026-11-03").json()
    assert day["status"] == "saved" and day["memo"] == "룰 보강이 필요하다 \n살 때는 사고,\n떨어지면 <이상 신호>야"
    assert day["legacy_notes"] == [{"symbol": "005930", "name": "005930", "text": "매도 시점: 너무 일찍 팖"}]
    assert [f["side"] for f in day["fills"]] == ["sell", "buy"] and Decimal(day["realized_pnl_krw"]) == 7200 and day["sell_count"] == 1
    empty = signed_in.get("/api/journal/days/2026-11-05").json()
    assert (empty["status"], empty["memo"], empty["fills"], empty["realized_pnl_krw"]) == ("none", "", [], None)


def test_journal_draft_then_saved_keeps_imported_notes(signed_in):
    path = "/api/journal/days/2026-11-03"
    assert signed_in.put(path, json={"status": "saved"}).json() == {"code": "journal_empty", "field": "memo", "retryable": False}
    draft = signed_in.put(path, json={"memo": " 첫 줄\n둘째 줄 ", "status": "draft"}).json()
    assert draft["status"] == "draft" and draft["memo"] == "첫 줄\n둘째 줄"
    with session_factory()() as db:
        journal = db.query(JournalDay).one()
        journal.content = {**journal.content, "per_stock": {"005930#a#b": {"sell_point": "x"}}}
        db.commit()
    saved = signed_in.put(path, json={"memo": "총평", "next_action": "손절 먼저", "stock_notes": {"005930": "추격 매수였다", "000660": "  "}, "status": "saved"}).json()
    assert (saved["status"], saved["memo"], saved["next_action"], saved["stock_notes"]) == ("saved", "총평", "손절 먼저", {"005930": "추격 매수였다"})
    assert saved["legacy_notes"] == [{"symbol": "005930", "name": "005930", "text": "매도 시점: x"}] and saved["updated_at"]
    board = signed_in.get("/api/dashboard", params={"month": "2026-11"}).json()
    assert [(d["date"], d["journal"]) for d in board["days"]] == [("2026-11-03", "saved")]
    tomorrow = (datetime.now(KST) + timedelta(days=1)).date().isoformat()
    assert signed_in.put(f"/api/journal/days/{tomorrow}", json={"memo": "x", "status": "draft"}).json()["code"] == "future_date"
    assert signed_in.delete(path).status_code == 204 and signed_in.get(path).json()["status"] == "none"


def test_a_later_review_is_kept_beside_the_journal_and_the_journal_stays_as_written(signed_in):
    path = "/api/journal/days/2026-11-03"
    assert signed_in.post(path + "/reviews", json={"text": "나중에 본 것"}).json()["code"] == "journal_not_found"
    signed_in.put(path, json={"memo": "돌파를 보고 샀다", "status": "draft"})
    assert signed_in.post(path + "/reviews", json={"text": "나중에 본 것"}).json() == {"code": "journal_not_saved", "field": "day", "retryable": False}
    written = signed_in.put(path, json={"memo": "돌파를 보고 샀다", "next_action": "손절 먼저", "status": "saved"}).json()
    assert written["reviews"] == []
    assert signed_in.post(path + "/reviews", json={"text": "   "}).json()["code"] == "review_empty"
    assert signed_in.post(path + "/reviews", json={"text": "x" * 5001}).status_code == 422

    first = signed_in.post(path + "/reviews", json={"text": " 다음 날 갭 하락. 거래량이 줄던 것을 놓쳤다 "})
    assert first.status_code == 201 and first.json()["text"] == "다음 날 갭 하락. 거래량이 줄던 것을 놓쳤다" and first.json()["created_at"]
    second = signed_in.post(path + "/reviews", json={"text": "한 주 뒤에 보니 손절은 맞았다"}).json()
    day = signed_in.get(path).json()
    # The journal is as it was written, with its own time. The reviews follow in the order they were written.
    assert (day["memo"], day["next_action"], day["status"], day["updated_at"]) == ("돌파를 보고 샀다", "손절 먼저", "saved", written["updated_at"])
    assert [r["text"] for r in day["reviews"]] == ["다음 날 갭 하락. 거래량이 줄던 것을 놓쳤다", "한 주 뒤에 보니 손절은 맞았다"]
    assert day["reviews"][0]["created_at"] >= day["updated_at"] and day["reviews"][1]["review_id"] == second["review_id"]
    # A journal that has a review can not be rewritten.
    assert signed_in.put(path, json={"memo": "사실은 알고 있었다", "status": "saved"}).json() == {"code": "journal_reviewed", "field": "memo", "retryable": False}
    assert signed_in.get(path).json()["memo"] == "돌파를 보고 샀다"

    assert signed_in.delete(path + "/reviews/999999").json()["code"] == "review_not_found"
    assert signed_in.delete(f"{path}/reviews/{first.json()['review_id']}").status_code == 204
    assert [r["text"] for r in signed_in.get(path).json()["reviews"]] == ["한 주 뒤에 보니 손절은 맞았다"]
    # A day takes twenty reviews.
    with session_factory()() as db:
        journal = db.query(JournalDay).one()
        for n in range(19):
            db.add(JournalReview(journal_id=journal.journal_id, text=f"복기 {n}"))
        db.commit()
    assert signed_in.post(path + "/reviews", json={"text": "스물한 번째"}).json()["code"] == "too_many_reviews"
    # Deleting the journal takes its reviews with it. With the reviews gone a journal can be rewritten.
    assert signed_in.delete(path).status_code == 204
    with session_factory()() as db:
        assert db.query(JournalReview).count() == 0
    signed_in.put(path, json={"memo": "새 글", "status": "saved"})
    kept = signed_in.post(path + "/reviews", json={"text": "복기"}).json()
    assert signed_in.delete(f"{path}/reviews/{kept['review_id']}").status_code == 204
    assert signed_in.put(path, json={"memo": "고친 글", "status": "saved"}).json()["memo"] == "고친 글"


def test_watch_groups(signed_in, fake):
    with session_factory()() as db:
        db.add_all([Stock(symbol="005930", name="삼성전자", market="KOSPI"), Stock(symbol="000660", name="SK하이닉스", market="KOSPI"), Stock(symbol="035420", name="NAVER", market="KOSPI")])
        db.commit()
    signed_in.post("/api/accounts", json=KIWOOM)
    assert signed_in.get("/api/watch-groups").json() == {"groups": [], "limit": 100}
    group = signed_in.post("/api/watch-groups", json={"name": "반도체"}).json()
    assert signed_in.post("/api/watch-groups", json={"name": "반도체"}).json()["code"] == "group_name_taken"
    assert signed_in.post("/api/watch-groups", json={"name": " "}).json() == {"code": "invalid_input", "field": "name", "retryable": False}
    items = f"/api/watch-groups/{group['group_id']}/items"
    assert signed_in.post(items, json={"symbols": ["999999"]}).json()["code"] == "unknown_symbol"
    added = signed_in.post(items, json={"symbols": ["005930", "035420", "005930"]}).json()
    by = {i["symbol"]: i for i in added["items"]}
    # A held stock shows the price of the balance and keeps it as the price on the day it was added.
    assert list(by) == ["005930", "035420"] and by["005930"]["held"] and Decimal(by["005930"]["price_krw"]) == 84500 and Decimal(by["005930"]["registered_price_krw"]) == 84500
    assert by["035420"]["held"] is False and by["035420"]["price_krw"] is None and by["005930"]["price_at"] is None
    # A stock that is not held shows the close of its newest collected minute bar, and a stock added then keeps it.
    fake.closes = {"035420": (164200.0, "2026-11-30T15:30:00+09:00"), "000660": (1238000.0, "2026-11-30T15:29:00+09:00"), "005930": (1.0, "2026-11-30T15:30:00+09:00")}
    seen = {i["symbol"]: i for i in signed_in.get("/api/watch-groups").json()["groups"][0]["items"]}
    assert (seen["035420"]["price_krw"], seen["035420"]["price_at"]) == (164200.0, "2026-11-30T15:30:00+09:00") and Decimal(seen["005930"]["price_krw"]) == 84500
    assert [i["symbol"] for i in signed_in.post(items, json={"symbols": ["005930", "000660"]}).json()["items"]] == ["005930", "035420", "000660"]
    assert [i["symbol"] for i in signed_in.delete(items + "/035420").json()["items"]] == ["005930", "000660"]
    assert [s["symbol"] for s in signed_in.get("/api/stocks", params={"q": "하이"}).json()["stocks"]] == ["000660"]
    assert [s["symbol"] for s in signed_in.get("/api/stocks", params={"q": "0059"}).json()["stocks"]] == ["005930"]
    with session_factory()() as db:
        other = WatchGroup(user_id=1, name="x")
        db.add(other)
        db.commit()
    assert signed_in.delete(f"/api/watch-groups/{group['group_id']}").status_code == 204
    assert signed_in.delete("/api/watch-groups/99999").json()["code"] == "group_not_found"
    assert [g["name"] for g in signed_in.get("/api/watch-groups").json()["groups"]] == ["x"]
    # An item stored without a name shows the name of the stock list, not its code.
    with session_factory()() as db:
        db.add(Stock(symbol="091160", name="KODEX 반도체", market="KOSPI"))
        db.add(WatchItem(group_id=other.group_id, symbol="091160", name=None, sort_order=1))
        db.commit()
    assert [i["name"] for i in signed_in.get("/api/watch-groups").json()["groups"][0]["items"]] == ["KODEX 반도체"]


def test_history_of_one_holding(signed_in):
    account = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    with session_factory()() as db:
        db.query(PositionDaily).delete()
        for day, qty, price in (("2026-11-02", 10, 80000), ("2026-11-03", 6, 82000), ("2026-11-04", 6, 81000)):
            db.add(PositionDaily(account_id=account, trade_date=datetime.fromisoformat(day).date(), symbol="005930", name="삼성전자", position_qty=qty, avg_price_krw=80000,
                                 close_price_krw=price, value_krw=qty * price, valuation_pnl_krw=qty * (price - 80000)))
        db.commit()
    whole = signed_in.get("/api/positions/005930/history").json()
    assert (whole["name"], whole["first_date"], whole["last_date"]) == ("삼성전자", "2026-11-02", "2026-11-04")
    assert [(d["date"], d["position_qty"], Decimal(d["valuation_pnl_krw"])) for d in whole["days"]] == [("2026-11-02", 10, 0), ("2026-11-03", 6, 12000), ("2026-11-04", 6, 6000)]
    part = signed_in.get("/api/positions/005930/history", params={"start": "2026-11-03", "end": "2026-11-03", "account_ids": [str(account)]}).json()
    assert [d["date"] for d in part["days"]] == ["2026-11-03"] and part["first_date"] == "2026-11-02"
    assert signed_in.get("/api/positions/000000/history").json()["days"] == []
    assert signed_in.get("/api/positions/005930/history", params={"account_ids": ["999"]}).status_code == 404


def test_holding_chart_prices_fills_and_current_exit(signed_in):
    from app.models import Account, DailyBar, Fill, Order
    from tests.test_accounts import KIS
    from tests.test_watcher import waiting_plan

    first = int(signed_in.post("/api/accounts", json=KIWOOM).json()["account_id"])
    other = int(signed_in.post("/api/accounts", json=KIS).json()["account_id"])
    buy, _ = seed(first)
    with session_factory()() as db:
        order = db.get(Order, buy)
        when = order.ordered_at
        for account in (first, other):
            db.add(Fill(account_id=account, order_id=buy if account == first else None, fill_key="chart-test",
                        executed_at=when, symbol="005930", side="buy", qty=2, price_krw=80000, amount_krw=160000,
                        source="personal", granularity="single"))
        db.add(DailyBar(symbol="005930", trade_date=when.date(), open_krw=81000, high_krw=82000, low_krw=80000,
                        close_krw=81500, volume=100, turnover_krw=8150000))
        plan = waiting_plan(db, db.get(Account, first))
        plan.state, plan.avg_entry_krw, plan.highest_krw, plan.held_qty = "holding", 80000, 84000, 2
        db.commit()
    path = "/api/positions/005930/history"
    result = signed_in.get(path, params={"account_ids": [str(first)]}).json()
    buys = [f for f in result["buys"] if f["date"] == when.date().isoformat()]
    assert len(buys) == 1 and Decimal(buys[0]["amount"]) == 160000
    assert result["sells"] and all(set(f) == set(buys[0]) for f in result["sells"])
    assert any(p["source"] == "daily" and Decimal(p["close"]) == 81500 for p in result["prices"])
    assert len(result["sell_lines"]) == 1 and result["sell_lines"][0]["price"] == 81480
    assert not signed_in.get(path, params={"account_ids": [str(other)]}).json()["sell_lines"]
    assert not signed_in.get(path, params={"end": "2020-01-01"}).json()["sell_lines"]


def test_watch_price_trend_respects_dates_and_missing_sessions(signed_in, fake, monkeypatch):
    from datetime import date
    from app.models import DailyBar, MarketDay
    from app.routers import records

    today = date(2026, 12, 7)  # Monday; the previous Monday was closed in this fixture.
    monkeypatch.setattr(records, "now", lambda: datetime(2026, 12, 7, 10, tzinfo=KST))
    with session_factory()() as db:
        db.add_all([Stock(symbol=s, name=s) for s in ("AAA111", "BBB222")])
        db.add(MarketDay(day=date(2026, 11, 30), is_open=False))
        for s, day, price in [("AAA111", date(2026, 11, 27), 80), ("AAA111", date(2026, 12, 4), 100),
                               ("BBB222", date(2026, 12, 3), 95)]:
            db.add(DailyBar(symbol=s, trade_date=day, open_krw=price, high_krw=price, low_krw=price,
                            close_krw=price, volume=100, turnover_krw=100 * price))
        db.commit()
    fake.closes = {"AAA111": (110, "2026-12-07T00:30:00Z")}
    group = signed_in.post("/api/watch-groups", json={"name": "추이"}).json()
    url = f"/api/watch-groups/{group['group_id']}/items"
    items = signed_in.post(url, json={"symbols": ["AAA111", "BBB222"]}).json()["items"]
    assert items[0]["trend"] == {
        "points": [{"date": "2026-11-27", "price": 80}, {"date": "2026-12-04", "price": 100}, {"date": today.isoformat(), "price": 110}],
        "today_pct": 10, "week_pct": 37.5, "week_base": "2026-11-27",
    }
    assert items[1]["trend"]["today_pct"] is None and items[1]["trend"]["week_pct"] is None
    assert signed_in.get("/api/watch-groups").json()["groups"][0]["items"] == items
    assert signed_in.delete(url + "/BBB222").json()["items"] == items[:1]
