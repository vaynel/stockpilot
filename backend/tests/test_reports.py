"""Reports: the weekly report's numbers, its titles by rule, and the routes that list, request and delete."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.models import Account, AccountDaily, AuditEvent, CashFlow, JournalDay, RealizedMatch, Report, Stock, ThemeDay, TradePlan, User
from app.reports import service, weekly

from .test_accounts import KIS as KIS_BODY


def connect(client) -> int:
    return int(client.post("/api/accounts", json=KIS_BODY).json()["account_id"])


def seed_week(account: int, monday: date, goal: float | None = 3.0) -> None:
    """A week that ends 2.4% up on a base of 2,000,000 won, with five closed trades, three plans and a journal."""
    at = lambda day, hour: datetime.combine(day, time(hour), KST)  # noqa: E731
    with session_factory()() as db:
        user = db.scalar(select(User))
        db.merge(AccountDaily(account_id=account, trade_date=monday - timedelta(days=3), equity_krw=2_000_000, cash_krw=1, as_of=now()))
        for n, equity in enumerate((2_010_000, 2_040_000, 2_020_000, 2_035_000, 2_048_000)):
            db.merge(AccountDaily(account_id=account, trade_date=monday + timedelta(days=n), equity_krw=equity, cash_krw=1, as_of=now()))
        db.merge(Stock(symbol="005930", name="삼성전자", market="KOSPI"))
        db.merge(Stock(symbol="000660", name="SK하이닉스", market="KOSPI"))
        for n, (symbol, pnl, pct, method) in enumerate((("005930", 20_000, 4.1, "auto"), ("000660", 9_000, 1.2, "auto"), ("005930", -6_000, -2.8, "personal"),
                                                         ("000660", 5_000, 0.9, "personal"), ("005930", -4_000, -1.1, "auto"))):
            db.add(RealizedMatch(account_id=account, symbol=symbol, entry_source="auto", exit_source="auto", method=method, exit_at=at(monday + timedelta(days=n), 14),
                                 entry_price_krw=80_000, exit_price_krw=82_000, qty=1, gross_pnl_krw=pnl, net_pnl_krw=pnl, return_pct=pct))
        for symbol, bought, reason in (("005930", 80_000, "trail"), ("000660", 0, "expired"), ("035420", 0, "chase")):
            db.add(TradePlan(account_id=account, trade_date=monday, symbol=symbol, state="closed", close_reason=reason, budget_krw=300_000, stop_pct=2, trail_pct=3,
                             bought_krw=bought, sold_krw=bought))
        for n, name in enumerate(("반도체", "반도체", "2차전지", "조선", "반도체")):
            day = monday + timedelta(days=n)
            db.add(ThemeDay(trade_date=day, slot="0930", theme_code=f"T{n}", name=name, stock_count=10, rising_count=7, falling_count=3, change_pct=1, turnover_krw=90_000_000_000, source="kiwoom"))
        for code, name, change in (("A", "반도체_생산", 2.1), ("B", "2차전지", -1.5), ("C", "조선", 0.4)):
            for n in range(2):
                db.add(ThemeDay(trade_date=monday + timedelta(days=n), slot="close", theme_code=code, name=name, stock_count=10, rising_count=5, falling_count=5, change_pct=change, source="kiwoom"))
        db.add(JournalDay(user_id=user.user_id, trade_date=monday, content={"memo": "급하게 샀다", "next_action": "10시 전에는 직접 사지 않는다"}, status="saved"))
        db.commit()
    if goal is not None:
        from app.models import UserSetting
        with session_factory()() as db:
            db.merge(UserSetting(user_id=db.scalar(select(User.user_id)), weekly_goal_pct=Decimal(str(goal))))
            db.commit()


def last_monday() -> date:
    return weekly.monday_of(now().astimezone(KST).date()) - timedelta(days=7)


def test_weekly_facts_follow_the_stored_week(signed_in, fake):
    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    with session_factory()() as db:
        facts = weekly.facts(db, db.scalar(select(User)), monday, now().astimezone(KST).date())
    assert facts["week"]["label"] == weekly.label(monday) and facts["week"]["complete"] is True
    assert facts["goal"] | {"days": None} == {"return_pct": 2.4, "goal_pct": 3.0, "reached": False, "gap_pct": -0.6, "profit_krw": 48_000.0, "base_equity_krw": 2_000_000.0,
                                             "net_transfer_krw": 0.0, "days": None}
    assert [d["profit_krw"] for d in facts["goal"]["days"]] == [10_000.0, 30_000.0, -20_000.0, 15_000.0, 13_000.0]
    assert facts["weeks"]["rows"][-1] == {"start": monday, "label": weekly.label(monday), "return_pct": 2.4}
    assert facts["weeks"]["measured"] == 1 and facts["weeks"]["positive"] == 1 and facts["weeks"]["reached"] == 0
    trades = facts["trades"]
    assert (trades["count"], trades["wins"], trades["losses"], trades["win_rate_pct"]) == (5, 3, 2, 60.0)
    assert trades["results"] == [True, True, False, True, False]
    # Average win 11,333 over average loss 5,000.
    assert trades["payoff"] == 2.27 and trades["pnl_krw"] == 24_000.0 and trades["auto_pnl_krw"] == 25_000.0 and trades["personal_pnl_krw"] == -1_000.0
    assert trades["best"]["name"] == "삼성전자" and trades["best"]["return_pct"] == 4.1 and trades["worst"]["return_pct"] == -2.8
    assert facts["plans"] | {"exits": None} == {"total": 3, "bought": 1, "open": 0, "missed_line": 1, "chased": 1, "other": 0, "exits": None, "account_stops": 0, "watcher_stalls": 0}
    assert facts["plans"]["exits"] == {"trail": 1}
    assert [t["name"] for t in facts["market"]["themes"]] == ["반도체", "반도체", "2차전지", "조선", "반도체"]
    assert facts["market"]["indices"] is None and facts["market"]["tiles"] is None and facts["market"]["investors"] is None
    assert [(m["kind"], m["name"], m["change_pct"]) for m in facts["movers"]] == [("theme", "반도체 생산", 4.2), ("theme", "2차전지", -3.0), ("stock", "삼성전자", 4.1)]
    assert facts["journal"] == [{"date": monday, "next_action": "10시 전에는 직접 사지 않는다"}]
    assert weekly.titles(facts) | {"next": None} == {
        "goal": "목표에 0.6%p 모자란 한 주", "weeks": "1주 가운데 1주가 플러스", "market": "주도 테마는 3일 동안 반도체", "movers": "반도체 생산 오르고 2차전지 내렸다",
        "trades": "3승 2패, 번 돈의 104%는 자동매매", "next": None}


def test_a_transfer_is_not_profit_and_a_goal_can_be_missing(signed_in, fake):
    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday, goal=None)
    with session_factory()() as db:
        db.add(CashFlow(account_id=account, flow_date=monday + timedelta(days=1), direction="in", amount_krw=20_000, category="transfer", source="manual", remark="입금"))
        db.commit()
        facts = weekly.facts(db, db.scalar(select(User)), monday, now().astimezone(KST).date())
    # 48,000 of change holds 20,000 of the investor's own money: 28,000 over 2,020,000.
    assert facts["goal"]["profit_krw"] == 28_000.0 and facts["goal"]["return_pct"] == 1.39 and facts["goal"]["net_transfer_krw"] == 20_000.0
    assert facts["goal"]["reached"] is None and weekly.titles(facts)["goal"] == "이번 주 수익률 +1.39%"


def test_expiry_days_are_second_thursdays():
    assert weekly.expiry_days(date(2026, 12, 7), date(2026, 12, 11)) == [{"date": date(2026, 12, 10), "label": "선물옵션 동시 만기일"}]
    assert weekly.expiry_days(date(2026, 11, 9), date(2026, 11, 13)) == [{"date": date(2026, 11, 12), "label": "옵션 만기일"}]
    assert weekly.expiry_days(date(2026, 12, 14), date(2026, 12, 18)) == []
    assert weekly.label(date(2026, 11, 30)) == "12월 1주"


def test_requesting_a_weekly_report_writes_one_row_per_week(signed_in, fake, monkeypatch):
    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    monkeypatch.setattr(service, "start", service.execute)  # write in the request, not in a thread
    asked = signed_in.post("/api/reports", json={"kind": "weekly", "week": (monday + timedelta(days=2)).isoformat()})
    assert asked.status_code == 202 and asked.json()["status"] == "writing" and asked.json()["period_start"] == monday.isoformat()
    report_id = asked.json()["report_id"]
    done = signed_in.get(f"/api/reports/{report_id}").json()
    assert done["status"] == "done" and done["title"] == "목표에 0.6%p 모자란 한 주" and done["writer"] == "rule"
    assert done["facts"]["goal"]["return_pct"] == 2.4 and done["facts"]["week"]["start"] == monday.isoformat()
    assert set(done["body"]["titles"]) == {"goal", "weeks", "market", "movers", "trades", "next"}
    assert done["warnings"] == ["indices", "investors", "tiles", "news", "night_futures"]
    # The same week again rewrites the same report.
    assert signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"] == report_id
    listed = signed_in.get("/api/reports").json()["reports"]
    assert [(r["report_id"], r["kind"], r["status"]) for r in listed] == [(report_id, "weekly", "done")]
    assert signed_in.get("/api/reports", params={"kind": "stock"}).json() == {"reports": []}
    assert signed_in.post("/api/reports", json={"kind": "stock"}).json()["code"] == "report_kind_not_ready"
    assert signed_in.post("/api/reports", json={"kind": "weekly", "week": (now().astimezone(KST).date() + timedelta(days=14)).isoformat()}).json()["code"] == "week_not_started"
    assert signed_in.delete(f"/api/reports/{report_id}").status_code == 204
    assert signed_in.get(f"/api/reports/{report_id}").status_code == 404
    with session_factory()() as db:
        assert [e.action for e in db.scalars(select(AuditEvent).where(AuditEvent.action.like("report.%")).order_by(AuditEvent.audit_id))] == ["report.request", "report.request", "report.delete"]


def test_a_report_of_another_investor_is_not_found_and_a_stale_one_fails(signed_in, fake):
    with session_factory()() as db:
        other = User(login_name="other", password_hash="x")
        db.add(other)
        db.flush()
        theirs = Report(user_id=other.user_id, kind="weekly", period_start=date(2026, 11, 23), period_end=date(2026, 11, 27), status="done")
        stale = Report(user_id=db.scalar(select(User.user_id).where(User.login_name == "investor")), kind="weekly", period_start=date(2026, 11, 23), period_end=date(2026, 11, 27),
                       status="writing", created_at=now() - timedelta(minutes=11))
        db.add_all([theirs, stale])
        db.commit()
        theirs_id, stale_id = theirs.report_id, stale.report_id
    assert signed_in.get(f"/api/reports/{theirs_id}").status_code == 404 and signed_in.delete(f"/api/reports/{theirs_id}").status_code == 404
    assert signed_in.get(f"/api/reports/{stale_id}").json()["status"] == "failed"


def test_an_empty_week_still_makes_a_report(signed_in, fake, monkeypatch):
    monkeypatch.setattr(service, "start", service.execute)
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "weekly"}).json()["report_id"]).json()
    assert report["status"] == "done" and report["facts"]["goal"]["return_pct"] is None and report["facts"]["trades"]["count"] == 0
    assert report["title"] == "이번 주의 자산 기록이 아직 없습니다" and report["body"]["titles"]["trades"] == "이번 주에 청산한 매매가 없습니다"


def test_the_market_card_reads_indices_rates_and_the_night_futures_through_the_broker(signed_in, fake, monkeypatch):
    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    day = lambda n: (monday + timedelta(days=n)).strftime("%Y%m%d")  # noqa: E731
    fake.market = {
        "0001": [(day(-3), 5000), (day(0), 5010), (day(4), 5055)], "1001": [(day(-3), 800), (day(4), 793.6)],
        "COMP": [(day(-3), 20000), (day(4), 20360)], "SOX": [(day(-3), 9000), (day(4), 9306)], "SPX": [(day(-3), 7000), (day(4), 7070)],
        "FX@KRW": [(day(-3), 1400), (day(1), 1395), (day(4), 1387.4)], "Y0202": [(day(-3), 4.2), (day(4), 4.12)], "Y0101": [(day(-3), 2.69), (day(4), 2.71)],
    }
    fake.night = (day(4), 823.4, 0.6)
    fake.market_investors = {"0001": [(day(0), 300_000, -100_000), (day(4), 100_000, -50_000), (day(-30), 999, 999)], "1001": [(day(2), 20_000, -40_000)]}
    monkeypatch.setattr(service, "start", service.execute)
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"]).json()
    market = report["facts"]["market"]
    assert [(i["name"], i["change"]) for i in market["indices"]] == [("코스피", 1.1), ("코스닥", -0.8)]
    assert market["indices"][0]["spark"] == [5000.0, 5010.0, 5055.0]
    tiles = {t["key"]: t for t in market["tiles"]}
    assert list(tiles) == ["usdkrw", "us10y", "kr3y", "nasdaq", "sox", "night_futures"]
    assert (tiles["usdkrw"]["close"], tiles["usdkrw"]["change"], tiles["usdkrw"]["show"]) == (1387.4, -0.9, "close")
    # A yield moves in percentage points, not percent.
    assert (tiles["us10y"]["change"], tiles["us10y"]["unit"], tiles["kr3y"]["change"]) == (-0.08, "%p", 0.02)
    assert (tiles["nasdaq"]["change"], tiles["sox"]["change"], tiles["night_futures"]["change"]) == (1.8, 3.4, 0.6)
    # 400,000 and 20,000 million won bought by foreigners in the week: 4,200 hundred million.
    assert market["investors"] == {"foreign_100m": 4200, "institution_100m": -1900}
    assert report["facts"]["next"]["night_futures_pct"] == 0.6
    assert report["body"]["titles"]["market"] == "코스피 +1.1%, 코스닥 -0.8%, 주도 테마는 3일 동안 반도체"
    assert report["body"]["titles"]["next"].startswith("야간선물 +0.6%")
    assert report["warnings"] == ["news"]
