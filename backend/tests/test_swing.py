"""Swing trades: a version with hold_days keeps its position over nights, in the backtest and in live trading."""
from datetime import date, timedelta

from sqlalchemy import select

from app.backtest import engine
from app.market import bars
from app.models import MarketDay, OrderIntent, TradePlan
from app.strategy import example_high
from app.trading import watcher
from tests.test_backtest import breakout_day, flat_day, history
from tests.test_trading import MONDAY, desk  # noqa: F401  desk is a fixture
from tests.test_watcher import Bars, at

D = date(2026, 11, 2)
SWING = example_high.Params(hold_days=2)


def run(monkeypatch, later, params=SWING, end=D + timedelta(days=2)):
    """One stock that breaks out on 2 November, followed by the given days."""
    days = history() + [breakout_day(D)] + later
    monkeypatch.setattr(bars, "load", lambda symbol, start, last, client=None: [d for d in days if start <= d.day <= last])
    return engine.run(["AAA111"], D, end, params, strategy=example_high)


def test_swing_is_kept_to_the_closing_time_of_its_last_day(monkeypatch):
    calm = [flat_day(D + timedelta(days=1), price=10_600), flat_day(D + timedelta(days=2), price=10_600), flat_day(D + timedelta(days=3), price=10_600)]
    trade, = run(monkeypatch, calm).trades
    assert (trade.day, trade.entry_at, trade.exit_day, trade.exit_at, trade.exit_reason) == (D, "09:22", D + timedelta(days=2), "15:20", "time")
    # The same rules with hold_days 0 sell on the day of the entry.
    day_trade, = run(monkeypatch, calm, example_high.Params()).trades
    assert (day_trade.exit_day, day_trade.exit_at) == (D, "15:20")
    # One day of holding ends a day sooner.
    shorter, = run(monkeypatch, calm, example_high.Params(hold_days=1)).trades
    assert shorter.exit_day == D + timedelta(days=1)


def test_a_gap_down_over_the_night_sells_at_the_open(monkeypatch):
    gap = [flat_day(D + timedelta(days=1), price=9_000), flat_day(D + timedelta(days=2), price=9_000)]
    trade, = run(monkeypatch, gap).trades
    assert (trade.exit_day, trade.exit_at, trade.exit_reason) == (D + timedelta(days=1), "09:00", "stop")
    assert trade.exit_price < 9_000 and trade.net_pnl_krw < 0  # the open, less the slippage: far under the stop price


def test_a_stock_still_held_is_not_bought_again_and_the_profit_counts_on_the_day_of_the_sale(monkeypatch):
    # The next day passes the high of the day before, which is a new signal, while the first position is still open.
    again = flat_day(D + timedelta(days=1), price=10_600)
    for slot in range(30, len(again.close)):
        again.open[slot] = again.high[slot] = again.low[slot] = again.close[slot] = min(10_600 + (slot - 29) * 20, 11_000)
    result = run(monkeypatch, [again, flat_day(D + timedelta(days=2), price=11_000), flat_day(D + timedelta(days=3), price=11_000)])
    assert len(result.trades) == 1 and result.skipped.get("held") == 1
    assert result.metrics(engine.Account())["trading_days"] == 1


def test_live_swing_plan_holds_over_the_closing_time_until_its_last_day(desk, fake, signed_in):
    db, account = desk
    today = MONDAY.date()
    held = TradePlan(account_id=account.account_id, trade_date=today - timedelta(days=3), symbol="005930", name="삼성전자", budget_krw=1_000_000, stop_pct=4, trail_pct=9, state="holding",
                     held_qty=10, avg_entry_krw=10_000, highest_krw=10_000, bought_krw=100_000, hold_days=2)
    db.add(held)
    # Friday was the entry day. The weekend is not counted, so Monday is the first day after it.
    db.commit()
    feed = Bars(flat_day(today, price=10_000))
    watcher.advance(db, held, feed, at("15:20"))
    assert held.state == "holding" and fake.placed == []
    # The stop works on every day. The clock of this test goes back to the morning, so the plan forgets what it watched.
    held.watched_at = None
    feed.day.low[130] = 9_590
    db.clock["now"] = at("11:11")
    watcher.advance(db, held, feed, at("11:11"))
    assert db.scalar(select(OrderIntent.reason)) == "stop"
    # The plan of an earlier day is still on the screen of today while it is open.
    shown = signed_in.get("/api/trading").json()["plans"]
    assert [(p["symbol"], p["hold_days"], p["trade_date"]) for p in shown] == [("005930", 2, (today - timedelta(days=3)).isoformat())]


def test_last_day_counts_trading_days_and_skips_a_holiday(desk, fake):
    db, account = desk
    today = MONDAY.date()
    plan = TradePlan(account_id=account.account_id, trade_date=today - timedelta(days=4), symbol="005930", budget_krw=1_000_000, stop_pct=4, trail_pct=9, state="holding",
                     held_qty=10, avg_entry_krw=10_000, highest_krw=10_000, bought_krw=100_000, hold_days=2)
    db.add(plan)
    db.commit()
    feed = Bars(flat_day(today, price=10_000))
    # Bought on Thursday: Friday and Monday are two trading days, so today is the last day.
    watcher.advance(db, plan, feed, at("15:20"))
    assert db.scalar(select(OrderIntent.reason)) == "time"
    # Had Friday been a holiday, Monday would be only the first day.
    other = TradePlan(account_id=account.account_id, trade_date=today - timedelta(days=4), symbol="000660", budget_krw=1_000_000, stop_pct=4, trail_pct=9, state="holding",
                      held_qty=10, avg_entry_krw=10_000, highest_krw=10_000, bought_krw=100_000, hold_days=2)
    db.add_all([other, MarketDay(day=today - timedelta(days=3), is_open=False)])
    db.commit()
    watcher.advance(db, other, feed, at("15:20"))
    assert db.scalar(select(OrderIntent).where(OrderIntent.symbol == "000660")) is None


def test_a_split_in_the_days_read_or_held_is_no_signal(monkeypatch):
    """A price five times lower overnight is a split, not a fall: nothing is traded on it or across it."""
    calm = [flat_day(D + timedelta(days=1), price=10_600), flat_day(D + timedelta(days=2), price=10_600)]
    assert len(run(monkeypatch, calm).trades) == 1
    # The position would be kept over a night in which the price basis changes.
    jump = [flat_day(D + timedelta(days=1), price=53_000), flat_day(D + timedelta(days=2), price=53_000)]
    result = run(monkeypatch, jump)
    # Two signals are refused: the entry that would be kept over the break, and the "breakout" of the break day itself.
    assert result.trades == [] and result.skipped == {"price_break": 2}
    # The same break inside the days the rules read.
    days = history()
    for d in days[:-3]:
        for series in (d.open, d.high, d.low, d.close):
            series *= 5
    monkeypatch.setattr(bars, "load", lambda symbol, start, last, client=None: [x for x in days + [breakout_day(D)] + calm if start <= x.day <= last])
    result = engine.run(["AAA111"], D, D + timedelta(days=2), SWING, strategy=example_high)
    assert result.trades == [] and set(result.skipped) == {"price_break"}
