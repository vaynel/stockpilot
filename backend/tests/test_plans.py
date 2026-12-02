"""The record of plans, and a plan's day played again from the stored bars."""
from datetime import timedelta

from sqlalchemy import select

from app.market import bars
from app.models import OrderIntent, TradePlan
from app.trading import executor, watcher
from tests.test_backtest import breakout_day, history
from tests.test_trading import MONDAY, desk, fill  # noqa: F401  desk is a fixture
from tests.test_watcher import Bars, at, waiting_plan


def traded_plan(db, account, fake):
    """The plan of the watcher test: in at the signal of 09:21 with 9 shares, out by the trailing stop at 10:10."""
    day = breakout_day(MONDAY.date())
    plan = waiting_plan(db, account, budget=500_000)
    feed = Bars(day)
    watcher.advance(db, plan, feed, at("09:22"))
    fill(fake, "0000000001", 9, 10_220)
    executor.settle(db, account)
    db.refresh(plan)
    watcher.advance(db, plan, feed, at("10:01"))
    day.low[70], day.close[70] = 10_250, 10_300
    watcher.advance(db, plan, feed, at("10:11"))
    fill(fake, "0000000002", 9, 10_290)
    executor.settle(db, account)
    db.refresh(plan)
    return plan, day


def stored(monkeypatch, day):
    days = history(end=MONDAY.date()) + [day]
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [d for d in days if start <= d.day <= end])


def test_the_record_lists_plans_and_shows_what_one_decided(desk, fake, signed_in, monkeypatch):
    db, account = desk
    monkeypatch.setattr(executor, "today", lambda: MONDAY.date())
    plan, _ = traded_plan(db, account, fake)
    listed = signed_in.get("/api/trading/plans").json()
    assert (listed["start"], listed["end"]) == (str(MONDAY.date() - timedelta(days=6)), str(MONDAY.date()))
    row = listed["plans"][0]
    assert (row["symbol"], row["strategy_name"], row["version_no"], row["state"], row["close_reason"], row["signal_at"], row["entry_qty"], row["pnl_krw"]) == \
           ("005930", "예시 고가 돌파", 1, "closed", "trail", "09:21", 9, 630)
    assert signed_in.get("/api/trading/plans", params={"start": "2026-12-02", "end": "2026-12-01"}).json()["code"] == "invalid_period"
    assert signed_in.get("/api/trading/plans", params={"account_id": "999"}).json()["code"] == "account_not_found"
    assert signed_in.get("/api/trading/plans", params={"start": "2026-11-01", "end": "2026-11-27"}).json()["plans"] == []
    one = signed_in.get(f"/api/trading/plans/{plan.plan_id}").json()
    assert (one["line_price_krw"], one["chase_limit_krw"], one["signal_price_krw"], one["avg_entry_krw"], one["avg_exit_krw"], one["skip_reason"]) == (10_200, 10_400, 10_210, 10_220, 10_290, None)
    assert [e["kind"] for e in one["events"]][:2] == ["signal", "intent_created"] or "signal" in [e["kind"] for e in one["events"]]
    assert [(o["purpose"], o["filled_qty"], o["reason"]) for o in one["orders"]] == [("entry", 9, None), ("exit", 9, "trail")]
    assert signed_in.get("/api/trading/plans/999999").json()["code"] == "plan_not_found"


def test_a_replay_gives_the_same_trade_as_the_plan_and_names_the_first_difference(desk, fake, signed_in, monkeypatch):
    db, account = desk
    plan, day = traded_plan(db, account, fake)
    stored(monkeypatch, day)
    played = signed_in.post(f"/api/trading/plans/{plan.plan_id}/replays").json()
    assert played["ready"] is True and played["traded"] is True and played["missing"] is None
    rows = {r["label"]: (r["actual"], r["replayed"], r["verdict"]) for r in played["rows"]}
    assert rows["진입 신호"] == ("09:21", "09:21", "same")
    assert rows["수량"] == ("9주", "9주", "same")
    assert rows["진입가"][2] == "same" and rows["청산 사유"] == ("trail", "trail", "same")
    assert rows["손익"][2] == "info" and played["first_difference"] is None
    # The same day with a different real quantity: the replay still says 9.
    db.scalar(select(OrderIntent).where(OrderIntent.purpose == "entry")).applied_qty = 5
    db.commit()
    again = signed_in.post(f"/api/trading/plans/{plan.plan_id}/replays").json()
    assert again["first_difference"] == "수량" and {r["label"]: r["verdict"] for r in again["rows"]}["수량"] == "different"


def test_a_replay_says_what_it_lacks(desk, fake, signed_in, monkeypatch):
    db, account = desk
    # A plan made by hand has no version to play.
    hand = TradePlan(account_id=account.account_id, trade_date=MONDAY.date(), symbol="005930", budget_krw=1, stop_pct=4, trail_pct=3)
    db.add(hand)
    db.commit()
    assert signed_in.post(f"/api/trading/plans/{hand.plan_id}/replays").json()["missing"] == "no_version"
    # A plan whose day has no stored bars.
    plan = waiting_plan(db, account)
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [])
    lacking = signed_in.post(f"/api/trading/plans/{plan.plan_id}/replays").json()
    assert (lacking["ready"], lacking["missing"], lacking["rows"]) == (False, "no_bars", [])
    # A waiting plan on a quiet day: no signal on either side.
    quiet = history(end=MONDAY.date() + timedelta(days=1))
    monkeypatch.setattr(bars, "load", lambda symbol, start, end, client=None: [d for d in quiet if start <= d.day <= end])
    same = signed_in.post(f"/api/trading/plans/{plan.plan_id}/replays").json()
    assert same["ready"] is True and same["traded"] is False and [(r["label"], r["actual"], r["replayed"], r["verdict"]) for r in same["rows"]] == [("진입 신호", "없음", "없음", "same")]


def test_fills_are_laid_beside_the_price_the_decision_saw_by_strategy_version(desk, fake, signed_in, monkeypatch):
    db, account = desk
    monkeypatch.setattr(executor, "today", lambda: MONDAY.date())
    plan, _ = traded_plan(db, account, fake)
    entry, out = db.scalars(select(OrderIntent).where(OrderIntent.plan_id == plan.plan_id).order_by(OrderIntent.intent_id)).all()
    # The watcher stores the close of the minute that called for each order: the signal at 10,210 and the trail at 10,300.
    assert (entry.expected_price_krw, out.expected_price_krw) == (10_210, 10_300)
    # The migration that added the column filled older orders from the event written in the same transaction: same time.
    at_of = {e.kind: e.at for e in plan.events}
    assert (at_of["signal"], at_of["exit_signal"]) == (entry.created_at, out.created_at)
    # An order made by hand has no such price. Its fill is listed and left out of the sums.
    by_hand = TradePlan(account_id=account.account_id, trade_date=MONDAY.date(), symbol="000660", name="SK하이닉스", budget_krw=100_000, stop_pct=4, trail_pct=3)
    db.add(by_hand)
    db.flush()
    manual = executor.new_intent(db, by_hand, "entry", 1, 50_000)
    db.commit()
    assert executor.send(db, manual.intent_id) == "accepted"
    fill(fake, manual.broker_order_no, 1, 49_900)
    executor.settle(db, account)

    answer = signed_in.get("/api/trading/execution-prices")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["start"], body["end"]) == (str(MONDAY.date() - timedelta(days=29)), str(MONDAY.date()))
    rows = {(r["symbol"], r["purpose"]): r for r in body["comparisons"]}
    bought, sold, hand = rows[("005930", "entry")], rows[("005930", "exit")], rows[("000660", "entry")]
    # Bought 10 won above the price seen, sold 10 won under it: both cost the investor.
    assert (bought["expected_price_krw"], bought["fill_price_krw"], bought["fill_qty"], bought["diff_krw"], bought["cost_krw"], bought["diff_pct"], bought["missing"]) == (10_210, 10_220, 9, 10, 90, 0.098, None)
    assert (sold["expected_price_krw"], sold["fill_price_krw"], sold["diff_krw"], sold["cost_krw"], sold["reason"], sold["strategy_name"], sold["version_no"]) == (10_300, 10_290, 10, 90, "trail", "예시 고가 돌파", 1)
    assert (hand["expected_price_krw"], hand["diff_krw"], hand["cost_krw"], hand["missing"], hand["strategy_name"]) == (None, None, None, "no_expected_price", None)
    assert body["total"] == {"fills": 3, "compared": 2, "qty": 18, "cost_krw": 180, "diff_pct": 0.098}
    assert [(v["strategy_name"], v["version_no"], v["fills"], v["compared"], v["cost_krw"]) for v in body["versions"]] == [("예시 고가 돌파", 1, 2, 2, 180), (None, None, 1, 0, None)]

    one = signed_in.get("/api/trading/execution-prices", params={"version_id": str(plan.version_id), "symbol": "005930", "limit": 1}).json()
    assert one["total"]["fills"] == 2 and len(one["comparisons"]) == 1
    assert signed_in.get("/api/trading/execution-prices", params={"symbol": "035720"}).json()["total"] == {"fills": 0, "compared": 0, "qty": 0, "cost_krw": None, "diff_pct": None}
    assert signed_in.get("/api/trading/execution-prices", params={"start": "2026-11-01", "end": "2026-11-27"}).json()["comparisons"] == []
    assert signed_in.get("/api/trading/execution-prices", params={"start": "2026-12-02", "end": "2026-12-01"}).json()["code"] == "invalid_period"
    assert signed_in.get("/api/trading/execution-prices", params={"account_id": "999"}).json()["code"] == "account_not_found"
    assert signed_in.get("/api/trading/execution-prices", params={"version_id": "abc"}).status_code == 422
