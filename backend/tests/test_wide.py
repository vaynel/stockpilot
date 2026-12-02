"""Wide assignments: every stock with bars, of which only those near their line get a plan."""
from datetime import date, timedelta

from sqlalchemy import select

from app import brokers
from app.backtest import service
from app.db import session_factory
from app.market import feed
from app.models import DailyBar, MarketDay, Stock, Strategy, TradeCandidate, TradePlan
from app.strategy import common as sb
from app.strategy import example_high
from app.trading import planner, screen
from tests.test_accounts import KIS
from tests.test_backtest import breakout_day, history
from tests.test_trading import MONDAY, desk  # noqa: F401  desk is a fixture
from tests.test_watcher import at

FRIDAY = MONDAY.date() - timedelta(days=3)


def wide(client, account_id, key="example_high"):
    with session_factory()() as db:
        service.ensure_strategies(db)
        version = db.scalar(select(Strategy).where(Strategy.key == key)).versions[0]
        version.status = "passed"
        db.commit()
        body = {"account_id": str(account_id), "version_id": str(version.version_id), "universe": "bars_all", "budget_krw": 500000, "max_positions": 2}
    return client.post("/api/assignments", json=body), body


def daily_bars(db, symbols, last=FRIDAY, days=30):
    """Thirty quiet days around 10,000 with a high of 10,200, the last of them on `last`."""
    for symbol in symbols:
        db.merge(Stock(symbol=symbol, name="이름" + symbol, market="KOSPI"))
        for n in range(days):
            db.merge(DailyBar(symbol=symbol, trade_date=last - timedelta(days=n), open_krw=10_000, high_krw=10_200, low_krw=9_800, close_krw=10_000, volume=1000, turnover_krw=10_000_000))
    db.commit()


def test_a_wide_assignment_needs_a_strategy_that_knows_its_line(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    refused, _ = wide(signed_in, account, key="example_range")
    assert refused.status_code == 422 and refused.json()["code"] == "wide_not_supported"
    made, body = wide(signed_in, account)
    assert made.status_code == 201, made.text
    row = made.json()
    assert (row["universe"], row["watch_group_id"], row["candidates_today"], row["candidates_ready"]) == ("bars_all", None, 0, False)
    assert signed_in.post("/api/assignments", json=body).json()["code"] == "assignment_exists"
    listed = signed_in.get("/api/assignments").json()
    assert "example_high" in listed["wide_strategy_keys"] and "example_range" not in listed["wide_strategy_keys"]
    # Switching it off and on keeps it wide.
    path = f"/api/assignments/{row['assignment_id']}"
    assert signed_in.put(path, json={**body, "enabled": False}).json()["universe"] == "bars_all"
    assert signed_in.put(path, json={**body, "enabled": True}).json()["universe"] == "bars_all"


def test_only_a_stock_near_its_line_gets_a_plan(desk, fake, signed_in):
    db, account = desk
    made, _ = wide(signed_in, account.account_id)
    assert made.status_code == 201
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    daily_bars(db, ["111111", "222222", "333333"])
    past = lambda symbol: history(end=MONDAY.date())  # noqa: E731
    asked = []
    quotes = {"111111": {"price": 10_100, "high": 10_150, "name": "가"}, "222222": {"price": 9_500, "high": 9_600, "name": "나"}}

    def prices(symbols):
        asked.append(sorted(symbols))
        return {s: quotes[s] for s in symbols if s in quotes}

    chosen = {}
    # Yesterday's high of 10,200 is the line of all three. Only the first is within 3% of it. The third has no price.
    assert planner.plan_wide(db, at("09:00"), past, prices, chosen) == {"made": 1, "candidates": 3, "not_ready": 0}
    plan = db.scalar(select(TradePlan))
    assert (plan.symbol, plan.name, plan.state, float(plan.stop_pct)) == ("111111", "이름111111", "waiting", 4.0)
    assert db.scalars(select(TradeCandidate.symbol).order_by(TradeCandidate.symbol)).all() == ["111111", "222222", "333333"]
    assert float(db.scalar(select(TradeCandidate.line_krw).limit(1))) == 10_200
    # The planned stock is not asked again, and nothing is made twice.
    assert planner.plan_wide(db, at("09:01"), past, prices, chosen) == {"made": 0, "candidates": 3, "not_ready": 0}
    assert asked == [["111111", "222222", "333333"], ["222222", "333333"]]
    # A stock that climbs to its line later gets its plan then.
    quotes["222222"] = {"price": 10_000, "high": 10_000, "name": "나"}
    assert planner.plan_wide(db, at("10:00"), past, prices, chosen)["made"] == 1
    row = signed_in.get("/api/assignments").json()["assignments"][0]
    assert (row["candidates_today"], row["candidates_ready"], row["plans_today"]) == (3, True, 2)
    # The watch group planner leaves a wide assignment alone.
    assert planner.plan_day(db, at("10:00"), past) == {"made": 0, "assignments": 0}


def test_nothing_is_chosen_from_daily_bars_that_miss_the_last_trading_day(desk, fake, signed_in):
    db, account = desk
    wide(signed_in, account.account_id)
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    daily_bars(db, ["111111"], last=FRIDAY - timedelta(days=1))
    past = lambda symbol: history(end=MONDAY.date())  # noqa: E731
    assert planner.plan_wide(db, at("09:00"), past, lambda symbols: {}, {}) == {"made": 0, "candidates": 0, "not_ready": 1}
    assert db.scalar(select(TradeCandidate)) is None
    # A holiday on Friday makes Thursday the last trading day, and the same bars are enough.
    db.add(MarketDay(day=FRIDAY, is_open=False))
    db.commit()
    assert planner.last_session(db, MONDAY.date()) == FRIDAY - timedelta(days=1)
    assert planner.plan_wide(db, at("09:00"), past, lambda symbols: {}, {})["candidates"] == 1


def test_a_wide_assignment_stops_at_its_plan_limit(desk, fake, signed_in, monkeypatch):
    db, account = desk
    wide(signed_in, account.account_id)
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    daily_bars(db, ["111111", "222222", "333333"])
    monkeypatch.setattr(screen, "PLAN_LIMIT", 2)
    highs = {"111111": 10_000, "222222": 10_300, "333333": 10_100}
    prices = lambda symbols: {s: {"price": highs[s], "high": highs[s], "name": s} for s in symbols}  # noqa: E731
    assert planner.plan_wide(db, at("09:00"), lambda symbol: history(end=MONDAY.date()), prices, {})["made"] == 2
    # The two closest to the line were taken.
    assert db.scalars(select(TradePlan.symbol).order_by(TradePlan.symbol)).all() == ["222222", "333333"]


def test_daily_bars_give_the_rules_the_same_numbers_as_minute_bars():
    minute = history(end=MONDAY.date())
    daily = [screen.as_day(d.day, 10_000, 10_200, 9_800, 10_000, 100) for d in minute]
    assert round(sb.atr_pct(daily, 14), 6) == round(sb.atr_pct(minute, 14), 6)
    p = example_high.Params(high_days=5)
    assert example_high.waiting_line(daily, p) == 10_200
    daily[-1] = screen.as_day(daily[-1].day, 10_000, 10_500, 9_900, 10_400, 100)
    assert example_high.waiting_line(daily, p) == 10_500
    # The line of the morning is the line the entry breaks.
    day = breakout_day(MONDAY.date())
    day.close[30] = day.high[30] = 10_600
    assert example_high.find_entry(day, daily, p)[1] == 10_500


def test_kis_reads_many_prices_thirty_a_call(signed_in, fake):
    signed_in.post("/api/accounts", json=KIS)
    symbols = [f"{n:06d}" for n in range(1, 36)]
    fake.prices = {s: (1000 + n, 1100 + n) for n, s in enumerate(symbols)}
    del fake.prices["000002"]                                       # not traded today: the broker leaves it out
    with session_factory()() as db:
        api, token = feed.quote_api(db)
    fake.calls.clear()
    found = api.prices(token, symbols)
    assert len(found) == 34 and found["000001"] == {"price": 1000.0, "high": 1100.0, "name": "종목000001"} and "000002" not in found
    assert [c for c in fake.calls if c == ("kis", "FHKST11300006")] == [("kis", "FHKST11300006")] * 2
    assert brokers.Kis.PRICES_AT_ONCE == 30


def test_filling_new_bars_forgets_the_cached_month(tmp_path, monkeypatch):
    class Settings:
        bar_cache_dir = str(tmp_path)
    monkeypatch.setattr(feed, "settings", lambda: Settings)
    old = tmp_path / "202611" / "111111.npy"
    other = tmp_path / "202611" / "222222.npy"
    old.parent.mkdir()
    old.write_bytes(b"x")
    other.write_bytes(b"x")
    feed.forget_cached("111111", [date(2026, 11, 27), date(2026, 11, 30)])
    assert not old.exists() and other.exists()
