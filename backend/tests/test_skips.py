"""Candidates that did not become a plan: the planner records why, and the record is read by day."""
from datetime import timedelta

from sqlalchemy import select

from app.db import session_factory
from app.models import MarketDay, Stock, TradePlan, TradePlanSkip, WatchGroup, WatchItem
from app.trading import executor, planner, screen
from tests.test_backtest import history
from tests.test_planner import assign
from tests.test_trading import MONDAY, desk  # noqa: F401  desk is a fixture
from tests.test_watcher import at
from tests.test_wide import daily_bars, wide

PATH = "/api/trading/skipped-candidates"
DAY = MONDAY.date().isoformat()


def reasons(db) -> dict[str, str]:
    db.expire_all()
    return dict(db.execute(select(TradePlanSkip.symbol, TradePlanSkip.reason)).all())


def test_a_watch_group_records_why_a_stock_got_no_plan_and_forgets_it_when_the_plan_comes(desk, fake, signed_in):
    db, account = desk
    made, _ = assign(signed_in, account.account_id, symbols=("005930", "000660", "023440", "035420"))
    assert made.status_code == 201
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    db.get(Stock, "023440").trading_status = "halted"
    # An open swing plan of an earlier day holds the second stock: the account gets no second plan for it.
    db.add(TradePlan(account_id=account.account_id, trade_date=MONDAY.date() - timedelta(days=3), symbol="000660", state="holding", budget_krw=1, stop_pct=4, trail_pct=3, hold_days=5))
    db.commit()
    short = {"035420"}
    past = lambda symbol: [] if symbol in short else history(end=MONDAY.date())  # noqa: E731
    # The record changes nothing about which stocks get a plan: one of the four does, as before.
    assert planner.plan_day(db, at("09:00"), past) == {"made": 1, "assignments": 1}
    assert db.scalars(select(TradePlan.symbol).where(TradePlan.trade_date == MONDAY.date())).all() == ["005930"]
    assert reasons(db) == {"000660": "held", "023440": "restricted", "035420": "no_history"}
    # The same round again writes nothing new.
    stamps = db.scalars(select(TradePlanSkip.updated_at).order_by(TradePlanSkip.symbol)).all()
    assert planner.plan_day(db, at("09:01"), past) == {"made": 0, "assignments": 1}
    db.expire_all()
    assert db.scalars(select(TradePlanSkip.updated_at).order_by(TradePlanSkip.symbol)).all() == stamps
    # A stock whose history arrives gets its plan, and its row goes. A reason that changes is written over.
    short.clear()
    db.get(Stock, "023440").trading_status = "normal"
    db.get(Stock, "023440").is_managed = False
    db.commit()
    past_split = lambda symbol: [] if symbol == "023440" else history(end=MONDAY.date())  # noqa: E731
    assert planner.plan_day(db, at("09:02"), past_split) == {"made": 1, "assignments": 1}
    assert reasons(db) == {"000660": "held", "023440": "no_history"}

    listed = signed_in.get(PATH, params={"start": DAY, "end": DAY}).json()
    assert (listed["start"], listed["end"], listed["total"], listed["counts"]) == (DAY, DAY, 2, {"no_history": 1, "held": 1})
    first, second = listed["skips"]
    assert (first["symbol"], first["reason"], first["strategy_name"], first["version_no"], first["account_alias"], first["line_krw"]) == ("023440", "no_history", "예시 고가 돌파", 1, account.account_alias, None)
    assert (second["symbol"], second["name"], second["reason"]) == ("000660", "000660", "held")
    # One reason, one account, a wrong reason, a wrong period and another investor's account.
    narrowed = signed_in.get(PATH, params={"start": DAY, "end": DAY, "reason": "held"}).json()
    assert (narrowed["total"], [s["symbol"] for s in narrowed["skips"]], narrowed["counts"]) == (1, ["000660"], {"no_history": 1, "held": 1})
    assert signed_in.get(PATH, params={"start": DAY, "end": DAY, "limit": 1}).json()["total"] == 2
    assert len(signed_in.get(PATH, params={"start": DAY, "end": DAY, "limit": 1}).json()["skips"]) == 1
    assert signed_in.get(PATH, params={"account_id": str(account.account_id), "start": DAY, "end": DAY}).json()["total"] == 2
    wrong = signed_in.get(PATH, params={"reason": "because"})
    assert (wrong.status_code, wrong.json()["code"], wrong.json()["field"]) == (422, "invalid_input", "reason")
    assert signed_in.get(PATH, params={"start": "2026-01-01", "end": DAY}).json()["code"] == "invalid_period"
    assert signed_in.get(PATH, params={"account_id": "999999"}).json()["code"] == "account_not_found"
    # The record outlives its assignment, as a plan does.
    for plan in db.scalars(select(TradePlan)).all():
        db.delete(plan)
    db.commit()
    assignment = signed_in.get("/api/assignments").json()["assignments"][0]["assignment_id"]
    assert signed_in.delete(f"/api/assignments/{assignment}").status_code == 204
    kept = signed_in.get(PATH, params={"start": DAY, "end": DAY}).json()
    assert kept["total"] == 2 and {s["assignment_id"] for s in kept["skips"]} == {None}


def test_a_watch_group_beyond_its_limit_says_so(desk, fake, signed_in, monkeypatch):
    db, account = desk
    made, _ = assign(signed_in, account.account_id, symbols=("005930", "000660", "035420"))
    assert made.status_code == 201
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    db.commit()
    monkeypatch.setattr(planner, "GROUP_LIMIT", 2)
    group = db.scalar(select(WatchGroup))
    order = [i.symbol for i in sorted(db.scalars(select(WatchItem).where(WatchItem.group_id == group.group_id)).all(), key=lambda i: (i.sort_order, i.symbol))]
    assert planner.plan_day(db, at("09:00"), lambda symbol: history(end=MONDAY.date())) == {"made": 2, "assignments": 1}
    row = db.scalar(select(TradePlanSkip))
    assert (row.symbol, row.reason, row.detail) == (order[2], "over_limit", {"limit": 2})
    assert signed_in.get(PATH, params={"start": DAY, "end": DAY}).json()["skips"][0]["limit"] == 2


def test_a_wide_assignment_records_candidates_far_from_their_line_without_a_price_and_over_the_limit(desk, fake, signed_in, monkeypatch):
    db, account = desk
    made, _ = wide(signed_in, account.account_id)
    assert made.status_code == 201
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    daily_bars(db, ["111111", "222222", "333333", "444444", "555555"])
    monkeypatch.setattr(screen, "PLAN_LIMIT", 2)
    past = lambda symbol: history(end=MONDAY.date())  # noqa: E731
    highs = {"111111": 10_150, "222222": 9_600, "444444": 10_300, "555555": 10_100}
    prices = lambda symbols: {s: {"price": highs[s], "high": highs[s], "name": "시세" + s} for s in symbols if s in highs}  # noqa: E731
    chosen = {}
    # The line of all five is 10,200. Three are near it and two plans fit: the two closest. The record does not change that.
    assert planner.plan_wide(db, at("09:00"), past, prices, chosen) == {"made": 2, "candidates": 5, "not_ready": 0}
    assert sorted(db.scalars(select(TradePlan.symbol)).all()) == ["111111", "444444"]
    assert reasons(db) == {"222222": "not_near", "333333": "no_quote", "555555": "over_limit"}
    far = db.scalar(select(TradePlanSkip).where(TradePlanSkip.symbol == "222222"))
    assert (far.name, far.detail) == ("이름222222", {"line_krw": 10_200.0, "near_pct": 3.0})
    # With no room nothing is read, and the candidates keep the reason they had.
    highs["222222"] = 10_150
    assert planner.plan_wide(db, at("09:01"), past, prices, chosen)["made"] == 0
    assert reasons(db)["222222"] == "not_near"
    # A plan ends, the stock that came near takes its place, and its row goes. The plan that ended is not a skip.
    executor.close(db, db.scalar(select(TradePlan).where(TradePlan.symbol == "444444")), "expired")
    db.commit()
    assert planner.plan_wide(db, at("09:02"), past, prices, chosen)["made"] == 1
    assert reasons(db) == {"333333": "no_quote", "555555": "over_limit"}
    listed = signed_in.get(PATH, params={"start": DAY, "end": DAY}).json()
    assert listed["counts"] == {"over_limit": 1, "no_quote": 1}
    assert [(s["symbol"], s["reason"], s["line_krw"], s["limit"]) for s in listed["skips"]] == [("555555", "over_limit", 10_200.0, 2), ("333333", "no_quote", 10_200.0, None)]


def test_a_record_that_can_not_be_written_does_not_stop_the_plans(desk, fake, signed_in, monkeypatch):
    db, account = desk
    assign(signed_in, account.account_id, symbols=("005930", "023440"))
    db.add(MarketDay(day=MONDAY.date(), is_open=True))
    db.get(Stock, "023440").trading_status = "halted"
    db.commit()

    def broken(*args, **kwargs):
        raise RuntimeError("no table")

    monkeypatch.setattr(planner, "insert", broken)
    assert planner.plan_day(db, at("09:00"), lambda symbol: history(end=MONDAY.date())) == {"made": 1, "assignments": 1}
    with session_factory()() as other:
        assert other.scalars(select(TradePlan.symbol)).all() == ["005930"] and other.scalar(select(TradePlanSkip)) is None


def test_rows_older_than_the_keeping_time_are_removed_and_nothing_else(desk, fake, signed_in):
    db, account = desk
    _, body = assign(signed_in, account.account_id)
    today = MONDAY.date()
    for symbol, age in (("005930", planner.SKIP_KEEP_DAYS + 1), ("000660", planner.SKIP_KEEP_DAYS), ("035420", 0)):
        db.add(TradePlanSkip(account_id=account.account_id, version_id=int(body["version_id"]), trade_date=today - timedelta(days=age), symbol=symbol, reason="held"))
    db.add(TradePlan(account_id=account.account_id, trade_date=today - timedelta(days=400), symbol="005930", state="closed", budget_krw=1, stop_pct=4, trail_pct=3))
    db.commit()
    assert planner.prune_skips(db, today) == 1
    assert sorted(reasons(db)) == ["000660", "035420"]
    # A second run finds nothing, and the plans of old days stay.
    assert planner.prune_skips(db, today) == 0 and db.scalar(select(TradePlan.symbol)) == "005930"
