"""A live order holds a seat, what was not sent dies with its plan, and one failure does not stop the watch over the rest."""
import threading
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import brokers, sync
from app.brokers import BrokerError
from app.db import session_factory
from app.backtest import service
from app.market import daily
from app.models import Account, DailyBar, Notification, Order, OrderIntent, StrategyAssignment, StrategyVersion, TradePlan
from app.trading import executor, planner, watcher
from tests.test_backtest import flat_day
from tests.test_trading import KST, MONDAY, desk, events, fill, plan_of  # noqa: F401  desk is a fixture
from tests.test_watcher import Bars, at, waiting_plan


def holding(db, account, symbol="005930", qty=10, entry=10_000, **values):
    plan = plan_of(db, account, symbol=symbol, state="holding", held_qty=qty, avg_entry_krw=entry, highest_krw=entry, bought_krw=qty * entry, **values)
    db.commit()
    return plan


def test_two_processes_that_ask_at_once_get_one_seat_and_one_order(desk, fake):
    db, account = desk
    plans = [plan_of(db, account).plan_id, plan_of(db, account).plan_id]     # two plans of one stock, as two assignments make them
    db.commit()
    start, sent = threading.Barrier(2), []

    def ask(plan_id):
        with session_factory()() as own:
            plan = own.get(TradePlan, plan_id)
            start.wait()
            intent = executor.new_intent(own, plan, "entry", 1, 84_500)
            own.commit()
            sent.append(executor.send(own, intent.intent_id) if intent else None)

    threads = [threading.Thread(target=ask, args=(p,)) for p in plans]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(fake.placed) <= 1 and db.query(OrderIntent).filter(OrderIntent.status.in_(executor.LIVE)).count() <= 1
    assert None in sent


def test_the_database_refuses_a_second_live_order_whoever_writes_it(desk, fake):
    db, account = desk
    plan = plan_of(db, account)
    executor.new_intent(db, plan, "entry", 1, 84_500)
    db.commit()
    db.add(OrderIntent(plan_id=plan.plan_id, account_id=account.account_id, purpose="entry", sequence=9, side="buy", symbol="005930", qty=1, limit_price_krw=84_500))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_a_seat_is_free_again_when_its_order_is_over(desk, fake):
    db, account = desk
    plan = holding(db, account)
    first = executor.new_intent(db, plan, "exit", 10, 9_500, reason="stop")
    assert executor.new_intent(db, plan, "exit", 10, 9_500, reason="stop") is None
    first.status = "done"
    db.flush()
    assert executor.new_intent(db, plan, "exit", 10, 9_500, reason="stop") is not None


def test_money_promised_to_a_buy_is_not_promised_twice(desk, fake):
    db, account = desk
    sync.sync_account(db, account)                                             # 1,020,000 can be bought
    for symbol in ("000660", "035420", "051910", "066570"):
        intent = executor.new_intent(db, plan_of(db, account, symbol=symbol), "entry", 1, 290_000)
        db.commit()
        executor.send(db, intent.intent_id)
    assert [i.status for i in db.scalars(select(OrderIntent).order_by(OrderIntent.intent_id))] == ["accepted", "accepted", "accepted", "held"]
    assert db.scalar(select(OrderIntent.hold_reason).where(OrderIntent.symbol == "066570")) == "no_buying_power"


def test_a_sell_left_unsent_by_a_restart_goes_out_at_the_next_round(desk, fake):
    db, account = desk
    plan = holding(db, account)
    executor.new_intent(db, plan, "exit", 10, 9_500, reason="stop")
    db.commit()                                                                 # the process ends here, before `send`
    executor.settle(db, account)
    assert len(fake.placed) == 1 and fake.placed[0]["sll_buy_dvsn_cd"] == "01"


def test_a_buy_that_was_held_does_not_outlive_its_minute_its_day_or_its_plan(desk, fake):
    db, account = desk
    executor.control(db).halted = True
    late = waiting_plan(db, account)
    first = executor.new_intent(db, late, "entry", 1, 84_500)
    first.created_at = MONDAY - timedelta(minutes=3)
    other = plan_of(db, account, symbol="000660")                               # made by hand: it waits for the halt to end
    by_hand = executor.new_intent(db, other, "entry", 1, 84_500)
    db.commit()
    executor.settle(db, account)
    assert (first.status, by_hand.status) == ("cancelled", "held")
    executor.close(db, other, "manual")
    db.commit()
    assert db.get(OrderIntent, by_hand.intent_id).status == "cancelled"
    # A buy of yesterday is not sent today.
    old = plan_of(db, account, symbol="035420")
    old.trade_date -= timedelta(days=1)
    stale = executor.new_intent(db, old, "entry", 1, 84_500)
    executor.control(db).halted = False
    db.commit()
    executor.settle(db, account)
    db.refresh(old)
    assert (stale.status, old.state, fake.placed) == ("cancelled", "closed", [])


def test_a_switched_off_assignment_sends_no_buy(desk, fake):
    db, account = desk
    plan = waiting_plan(db, account)
    assignment = StrategyAssignment(account_id=account.account_id, version_id=plan.version_id, budget_krw=300_000, max_positions=2, enabled=False)
    db.add(assignment)
    db.flush()
    plan.assignment_id = assignment.assignment_id
    intent = executor.new_intent(db, plan, "entry", 1, 84_500)
    intent.created_at = MONDAY
    db.commit()
    assert executor.send(db, intent.intent_id) == "cancelled" and fake.placed == []


def test_shares_that_come_after_the_plan_was_closed_are_watched_again(desk, fake):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()
    executor.send(db, intent.intent_id)
    db.refresh(plan)
    executor.close(db, plan, "expired")
    db.commit()
    fill(fake, "0000000001", 3, 84_400)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.held_qty, plan.close_reason) == ("holding", 3, None) and "reopened" in events(db, plan)


def test_a_failed_profit_reading_does_not_take_the_fill_back(desk, fake, monkeypatch):
    db, account = desk
    plan = plan_of(db, account)
    intent = executor.new_intent(db, plan, "entry", 3, 84_500)
    db.commit()
    executor.send(db, intent.intent_id)
    fill(fake, "0000000001", 3, 84_400)

    def broken(*_):
        raise BrokerError("broker_unavailable", "down")

    monkeypatch.setattr(type(brokers.client("kis", "real")), "realized", broken)
    executor.settle(db, account)
    db.refresh(plan)
    assert (plan.state, plan.held_qty) == ("holding", 3) and db.scalar(select(Order.filled_qty)) == 3


def test_a_sell_in_doubt_goes_again_only_after_two_readings_without_it(desk, fake):
    db, account = desk
    plan = holding(db, account)
    intent = executor.new_intent(db, plan, "exit", 10, 9_500, reason="stop")
    db.commit()
    fake.order_mode = "timeout"
    assert executor.send(db, intent.intent_id) == "unknown"
    db.clock["now"] = MONDAY + timedelta(minutes=2)
    executor.reconcile(db, account)
    assert db.get(OrderIntent, intent.intent_id).status == "unknown"
    executor.reconcile(db, account)
    assert db.get(OrderIntent, intent.intent_id).status == "held"


class Several:
    """A feed of one flat day for every stock, where reading one of them breaks."""

    def __init__(self, day, broken):
        self.day, self.today, self.past, self.chosen, self.background_at = None, {}, {}, {}, MONDAY + timedelta(days=9)
        self.bars, self.broken = day, broken

    def refresh(self, symbols, moment, full=frozenset()):
        pass

    def prices(self, symbols):
        return {}

    def history(self, symbol):
        return []

    def bars_of(self, symbol):
        if symbol == self.broken:
            raise ValueError("a broken answer")
        return self.bars


def test_one_broken_plan_does_not_stop_the_stop_of_another(desk, fake, monkeypatch):
    db, account = desk
    monkeypatch.setattr(planner, "market_open", lambda *_: True)
    monkeypatch.setattr(planner, "plan_day", lambda *_: 1 / 0)                  # making plans breaks as well
    monkeypatch.setattr(watcher.supply, "collect_due", lambda *_: 0)
    broken = holding(db, account, symbol="035420", qty=5)
    good = holding(db, account)
    day = flat_day(MONDAY.date(), price=10_000)
    day.low[59] = 9_500
    db.clock["now"] = at("10:00")
    done = watcher.round_(db, Several(day, "035420"), at("10:00"))
    db.refresh(good)
    db.refresh(broken)
    assert (done["failed"], good.state, broken.state) == (1, "exiting", "holding") and executor.control(db).watcher_seen_at == at("10:00")
    assert "오류가 났습니다" in db.scalar(select(Notification.text).where(Notification.kind == "watcher_stalled"))


def test_the_minutes_after_the_close_are_no_error_and_send_nothing(desk, fake):
    db, account = desk
    plan = holding(db, account)
    feed = Bars(flat_day(MONDAY.date(), price=9_000))                           # far under the stop
    for clock in ("15:30", "15:32", "15:39"):
        watcher.advance(db, plan, feed, at(clock))
    assert plan.state == "holding" and fake.placed == []
    assert "다 팔지 못했습니다" in db.scalar(select(Notification.text))


def test_a_sale_of_the_closing_auction_is_left_alone_until_the_match(desk, fake):
    """29 December: the closing sale was taken back and sent again every two minutes, the last time nine seconds after 15:30. Four of five were not sold."""
    db, account = desk
    plan = holding(db, account)
    db.clock["now"] = at("15:20")
    intent = executor.new_intent(db, plan, "exit", int(plan.held_qty), 9_800, reason="time_1520")
    db.commit()
    assert executor.send(db, intent.intent_id) == "accepted"
    db.refresh(plan)
    feed = Bars(flat_day(MONDAY.date(), price=10_000))
    for clock in ("15:21", "15:24", "15:28", "15:30", "15:31"):
        watcher.advance(db, plan, feed, at(clock))
    db.refresh(intent)
    assert plan.state == "exiting" and intent.cancel_requested_at is None and len(fake.placed) == 1
    assert "다 팔지" not in "".join(db.scalars(select(Notification.text)))
    # Still not sold when the match is over: now it is taken back, and the owner is told.
    watcher.advance(db, plan, feed, at("15:33"))
    db.refresh(intent)
    assert intent.cancel_requested_at is not None and "다 팔지 못했습니다" in "".join(db.scalars(select(Notification.text)))


def test_a_stop_in_a_missed_minute_is_still_seen(desk, fake):
    db, account = desk
    plan = holding(db, account)
    day = flat_day(MONDAY.date(), price=10_000)
    watcher.advance(db, plan, Bars(day), at("10:00"))
    day.low[61] = 9_500                                                         # 10:01, and the rounds of 10:02 to 10:04 are missed
    watcher.advance(db, plan, Bars(day), at("10:05"))
    assert db.scalar(select(OrderIntent.reason)) == "stop"


def test_without_bars_the_balance_decides_and_without_both_the_owner_is_told(desk, fake):
    db, account = desk
    plan = holding(db, account, qty=10, entry=90_000)                           # the balance says 84,500: 6% under
    watcher.advance(db, plan, Bars(None), at("10:10"))
    assert plan.state == "holding" and "판단하지 못합니다" in db.scalar(select(Notification.text))
    db.clock["now"] = at("10:10")
    sync.sync_account(db, account)
    watcher.advance(db, plan, Bars(None), at("10:10"))
    assert (plan.state, db.scalar(select(OrderIntent.reason)), fake.placed[0]["ord_unpr"]) == ("exiting", "stop", "82800")


def test_only_one_watcher_works():
    with watcher.Alone() as first, watcher.Alone() as second:
        assert first.hold() and first.hold() and not second.hold()
        first._drop()
        assert second.hold()


def test_a_day_read_too_early_is_read_again(desk, monkeypatch):
    db, _ = desk
    row = lambda symbol, day: DailyBar(symbol=symbol, trade_date=day, open_krw=1, high_krw=1, low_krw=1, close_krw=1, volume=1, turnover_krw=1)  # noqa: E731
    today, calls = MONDAY.date(), []
    db.add_all([row(f"{n:06d}", today - timedelta(days=3)) for n in range(100)] + [row(f"{n:06d}", today) for n in range(90)])
    db.commit()
    monkeypatch.setattr(daily, "build", lambda *_: calls.append(1) or {"rows": 100})
    assert daily.collect_due(db, datetime(2026, 11, 30, 16, 5, tzinfo=KST)) == 10 and calls == [1]
    db.add_all([row(f"{n:06d}", today) for n in range(90, 99)])
    db.commit()
    assert daily.collect_due(db, datetime(2026, 11, 30, 16, 10, tzinfo=KST)) == 0 and calls == [1]


def test_the_screen_is_told_when_a_plan_buys_sells_and_ends(desk, fake, signed_in):
    from datetime import date
    from app.models import MarketDay
    from app.routers import trading as routes
    db, account = desk
    # Bought on a Thursday and kept three trading days: Friday, Monday (Saturday and Sunday are not counted), and Tuesday.
    db.add(MarketDay(day=date(2026, 12, 7), is_open=True))
    db.commit()
    assert routes.last_day(db, date(2026, 12, 3), 3) == date(2026, 12, 8)
    assert routes.last_day(db, date(2026, 12, 3), 0) == date(2026, 12, 3)
    plan = holding(db, account, entry=10_000, hold_days=3)
    plan.trade_date = date(2026, 12, 3)
    db.commit()
    shown = next(p for p in signed_in.get("/api/trading", params={"day": "2026-12-03"}).json()["plans"] if p["plan_id"] == str(plan.plan_id))["schedule"]
    assert (shown["stop_price_krw"], shown["trail_price_krw"], shown["exit_day"], shown["exit_time"]) == (9600, 9700, "2026-12-08", "15:20")


def test_a_waiting_plan_shows_the_prices_it_would_have_if_it_bought_at_its_line(desk, fake, signed_in):
    from datetime import date
    from app.models import TradeCandidate
    db, account = desk
    plan = waiting_plan(db, account)
    plan.trade_date, plan.stop_pct = date(2026, 12, 3), 5
    db.commit()
    shown = next(p for p in signed_in.get("/api/trading", params={"day": "2026-12-03"}).json()["plans"] if p["plan_id"] == str(plan.plan_id))["schedule"]
    assert (shown["entry_price_krw"], shown["stop_price_krw"]) == (None, None)        # no line known: nothing is guessed
    plan.line_price_krw = 20_000
    db.commit()
    shown = next(p for p in signed_in.get("/api/trading", params={"day": "2026-12-03"}).json()["plans"] if p["plan_id"] == str(plan.plan_id))["schedule"]
    assert (shown["entry_price_krw"], shown["stop_price_krw"], shown["estimated"]) == (20_000, 19_000, True)


def test_rate_products_get_no_plan_and_no_backtest_trade(desk, fake, signed_in):
    from datetime import date
    from app.market import instruments
    from app.models import Stock
    from app.trading import planner
    db, account = desk
    for name in ("KODEX 머니마켓액티브", "TIGER CD금리투자KIS(합성)", "TIGER KOFR금리액티브(합성)", "SOL 초단기채권액티브", "한투 KIS CD금리투자 ETN"):
        assert instruments.is_rate_product(name), name
    for name in ("갤럭시아머니트리", "삼성전자", "KODEX 200", "KODEX 삼성전자채권혼합", "TIGER 국고채10년"):
        assert not instruments.is_rate_product(name), name
    db.add_all([Stock(symbol="488770", name="KODEX 머니마켓액티브", market="KOSPI"), Stock(symbol="005930", name="삼성전자", market="KOSPI")])
    db.commit()
    assert instruments.rate_products(db, ["488770", "005930", "999999"]) == {"488770"}
    plan = waiting_plan(db, account)
    version = db.get(StrategyVersion, plan.version_id)
    module = service.STRATEGIES["example_high"]
    assignment = StrategyAssignment(account_id=account.account_id, version_id=version.version_id, budget_krw=300_000, max_positions=2)
    db.add(assignment)
    db.flush()
    assert planner.make(db, assignment, version, module, module.Params(), "488770", "KODEX 머니마켓액티브", lambda symbol: [], date(2026, 12, 3)) == "rate_product"
