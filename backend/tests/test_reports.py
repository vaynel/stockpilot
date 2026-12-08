"""Reports: the weekly report's numbers, its titles by rule, and the routes that list, request and delete."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.market import open_money
from app.models import Account, AccountDaily, AuditEvent, CashFlow, JournalDay, RealizedMatch, Report, Stock, ThemeDay, ThemeStock, TradePlan, User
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
        # Each day one theme's two stocks draw three times their usual first half hour: that theme leads the day.
        leaders = ("반도체", "반도체", "2차전지", "조선", "반도체")
        for n, name in enumerate(leaders):
            for symbol in (f"T{n}A", f"T{n}B"):
                db.add(ThemeStock(theme_code=f"T{n}", symbol=symbol, theme_name=name, name=symbol, seen_on=monday))
        db.flush()
        stocks = [f"T{n}{x}" for n in range(len(leaders)) for x in "AB"]
        for back in range(1, 31):
            open_money.store(db, monday - timedelta(days=back), [{"symbol": s, "turnover_krw": 100 * 10**8, "price_krw": 1.0, "change_pct": 0} for s in stocks], "minutes")
        for n in range(len(leaders)):
            open_money.store(db, monday + timedelta(days=n), [{"symbol": f"T{n}{x}", "turnover_krw": 300 * 10**8, "price_krw": 1.0, "change_pct": 1} for x in "AB"], "minutes")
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
                                             "net_transfer_krw": 0.0, "days": None, "base_date": monday - timedelta(days=3),
                                             "as_of": monday + timedelta(days=4), "kospi_pct": None, "excess_pct": None}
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
    # What the cards list under their headline numbers: every closed trade, and the themes ranked by the week's summed change.
    assert [(r["name"], r["pnl_krw"]) for r in trades["rows"]] == [("삼성전자", 20_000.0), ("SK하이닉스", 9_000.0), ("삼성전자", -6_000.0), ("SK하이닉스", 5_000.0), ("삼성전자", -4_000.0)]
    assert facts["market"]["theme_ranks"] == {"up": [{"name": "반도체 생산", "change_pct": 4.2, "stocks": ""}, {"name": "조선", "change_pct": 0.8, "stocks": ""}],
                                              "down": [{"name": "2차전지", "change_pct": -3.0, "stocks": ""}]}
    assert facts["holdings"] == [] and facts["market"]["investor_days"] is None
    assert facts["next"]["carry"] == {"date": monday + timedelta(days=4), "equity_krw": 2_048_000.0, "cash_pct": 0.0}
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
    assert done["status"] == "done" and done["body"]["titles"]["goal"] == "목표에 0.6%p 모자란 한 주" and done["writer"] == "rule"
    assert done["facts"]["goal"]["return_pct"] == 2.4 and done["facts"]["week"]["start"] == monday.isoformat()
    assert asked.json()["title"] == done["title"] == service.display_title(Report(kind="weekly", period_start=monday, period_end=monday + timedelta(days=4)))
    assert set(done["body"]["titles"]) == {"goal", "weeks", "market", "movers", "trades", "next"}
    assert done["warnings"] == ["indices", "investors", "tiles", "news", "night_futures"]
    # The same week again rewrites the same report.
    assert signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"] == report_id
    listed = signed_in.get("/api/reports").json()["reports"]
    assert [(r["report_id"], r["kind"], r["status"]) for r in listed] == [(report_id, "weekly", "done")]
    assert signed_in.get("/api/reports", params={"kind": "stock"}).json() == {"reports": []}
    assert signed_in.post("/api/reports", json={"kind": "stock"}).json()["code"] == "symbol_required"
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
    assert report["body"]["titles"]["goal"] == "이번 주의 자산 기록이 아직 없습니다" and report["body"]["titles"]["trades"] == "이번 주에 청산한 매매가 없습니다"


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
    assert report["facts"]["goal"]["kospi_pct"] == 1.1 and report["facts"]["goal"]["excess_pct"] == 1.3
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


def seed_portfolio(account: int) -> list[date]:
    """A million won: 40% in A, 20% in B that moves exactly with A, 10% in C under management, the rest cash. Seventy days of bars."""
    from app.models import AccountSnapshot, AccountTradingSetting, DailyBar, PositionSnapshot

    today = now().astimezone(KST).date()
    days = [d for d in (today - timedelta(days=n) for n in range(110)) if d.weekday() < 5][:70][::-1]
    with session_factory()() as db:
        snapshot = AccountSnapshot(account_id=account, as_of=now() + timedelta(seconds=5), cash_krw=300_000, buying_power_krw=300_000, equity_krw=1_000_000)
        for symbol, name, qty, price in (("AAA", "가나전자", 5, 80_000), ("BBB", "다라반도체", 20, 10_000), ("CCC", "마바제약", 10, 10_000)):
            snapshot.positions.append(PositionSnapshot(symbol=symbol, name=name, position_qty=qty, sellable_qty=qty, avg_price_krw=price, price_krw=price, value_krw=qty * price,
                                                       valuation_pnl_krw={"AAA": 30_000, "BBB": -8_000, "CCC": 0}[symbol]))
            db.merge(Stock(symbol=symbol, name=name, market="KOSPI", is_managed=symbol == "CCC"))
        db.add(snapshot)
        db.merge(AccountTradingSetting(account_id=account, auto_enabled=False, max_order_krw=100_000, daily_loss_limit_krw=10_000))
        a = b = c = 1.0
        for n, day in enumerate(days):
            together = 0.02 if n % 2 else -0.015
            a, b, c = a * (1 + together), b * (1 + together), c * (1 + (0.01 if n % 3 == 0 else -0.004))
            for symbol, base, level in (("AAA", 80_000, a), ("BBB", 10_000, b), ("CCC", 10_000, c)):
                close = round(base * level)
                db.add(DailyBar(symbol=symbol, trade_date=day, open_krw=close, high_krw=close * 1.01, low_krw=close * 0.99, close_krw=close, volume=1000, turnover_krw=close * 1000))
        for n, day in enumerate(days[-21:]):
            db.merge(AccountDaily(account_id=account, trade_date=day, equity_krw=1_000_000 - (8_000 if n == 10 else 0), cash_krw=300_000, as_of=now()))
        db.commit()
    return days


def test_the_portfolio_report_measures_risk_and_trims_only_what_is_over_the_line(signed_in, fake, monkeypatch):
    from app.reports import portfolio

    account = connect(signed_in)
    days = seed_portfolio(account)
    level, market = 5000.0, []
    for n, day in enumerate(days):
        level *= 1 + (0.01 if n % 2 else -0.0075)
        market.append((day.strftime("%Y%m%d"), round(level, 2)))
    fake.market = {"0001": market}
    monkeypatch.setattr(service, "start", service.execute)
    asked = signed_in.post("/api/reports", json={"kind": "portfolio"})
    assert asked.status_code == 202 and asked.json()["kind"] == "portfolio"
    report = signed_in.get(f"/api/reports/{asked.json()['report_id']}").json()
    assert report["status"] == "done" and report["writer"] == "rule" and report["error"] is None
    f, body = report["facts"], report["body"]
    assert f["totals"] | {"pnl_krw": None} == {"equity_krw": 1_000_000.0, "stock_krw": 700_000.0, "cash_krw": 300_000.0, "pnl_krw": None, "stock_pct": 70.0, "cash_pct": 30.0}
    assert [(h["name"], h["weight_pct"]) for h in f["holdings"]] == [("가나전자", 40.0), ("다라반도체", 20.0), ("마바제약", 10.0)]
    risk = f["risk"]
    assert (risk["top_stock_pct"], risk["top3_pct"], risk["correlated_pct"]) == (40.0, 70.0, 60.0)
    # Weights of 4, 2 and 1 sevenths of the stocks: 49 over 21.
    assert risk["effective_count"] == 2.3 and risk["top_stock_drop_krw"] == 120_000.0
    assert [(p["a"], p["b"]) for p in f["correlation"]["high"]] == [("AAA", "BBB")] and f["correlation"]["high"][0]["value"] == 1.0
    # A and B moved twice as far as the index and are 60% of the assets. C hardly moves with it.
    assert risk["beta"] == 1.21 and 60_000 < risk["market_drop_krw"] < 61_000 and risk["var_krw"] > 0 and risk["swing_pct"] > 2
    assert {r["key"]: r["status"] for r in f["risks"]} == {"concentration": "caution", "correlation": "caution", "volatility": "caution", "market": "caution", "liquidity": "ok", "specific": "caution"}
    assert [(s["name"], s["reasons"]) for s in f["specific"]] == [("마바제약", ["관리종목"])]
    # One day lost 8,000 against a limit of 10,000.
    assert f["limits"]["worst_used_pct"] == 80.0 and f["limits"]["daily_loss_limit_krw"] == 10_000.0 and f["max_drawdown_pct"] == -0.8
    # 40% to 30% takes two shares of 80,000. The pair is then 44% against 40%, which takes one more.
    reb = f["rebalance"]
    assert reb["needed"] is True and [(t["name"], t["sell_qty"], t["amount_krw"], t["after_weight_pct"]) for t in reb["trades"]] == [("가나전자", 3, 240_000.0, 16.0)]
    assert reb["cash_pct_after"] == 54.0 and reb["after"]["top_stock_pct"] == 20.0 and reb["after"]["correlated_pct"] == 36.0
    assert report["title"] == f"{date.fromisoformat(report['period_end']):%y.%m.%d} 포트폴리오 종합 리포트"
    assert report["body"]["conclusion"] == "여섯 위험 가운데 5가지가 기준을 넘었다: 집중, 동조, 변동, 시장, 종목 고유"
    assert body["priority"] == "마바제약은 관리종목 상태입니다."
    assert body["verdict"] == "리밸런싱이 필요합니다. 매도 1주문, 240,000원."
    assert "가나전자 3주(240,000원)을 줄이면 가장 큰 종목의 비중은 20.0%" in body["chapters"]["rebalance"]
    assert body["chapters"]["concentration"].startswith("가나전자 한 종목이 평가자산의 40.0%다. 기준 30%를 넘었다.")
    assert "마바제약: 관리종목. 제안에 넣지 않았다. 직접 판단한다." in body["checks"]
    assert [r["name"] for r in body["risks"]] == ["집중", "동조", "변동", "시장", "유동성", "종목 고유"]
    assert report["warnings"] == ["themes", "disclosures"]
    # Shares a trade plan holds are not offered for sale: one free share of A goes, and B makes up the 12% the pair is still over.
    with session_factory()() as db:
        db.add(TradePlan(account_id=account, trade_date=days[-1], symbol="AAA", state="holding", budget_krw=400_000, stop_pct=2, trail_pct=3, held_qty=4, bought_krw=320_000))
        db.commit()
        again = portfolio.facts(db, db.scalar(select(User)), days[-1] if days[-1] >= now().astimezone(KST).date() else now().astimezone(KST).date())
    assert [(t["symbol"], t["sell_qty"]) for t in again["rebalance"]["trades"]] == [("AAA", 1), ("BBB", 12)] and again["rebalance"]["planned"] == {"AAA": 4}
    # The same day again rewrites the same report.
    assert signed_in.post("/api/reports", json={"kind": "portfolio"}).json()["report_id"] == report["report_id"]


def test_a_portfolio_without_holdings_still_makes_a_report(signed_in, fake, monkeypatch):
    monkeypatch.setattr(service, "start", service.execute)
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "portfolio"}).json()["report_id"]).json()
    assert report["status"] == "done" and report["facts"]["holdings"] == [] and report["facts"]["rebalance"]["needed"] is False
    assert report["body"]["conclusion"] == "잔고 기록이 없습니다" and report["body"]["chapters"] == {}


def test_the_weekly_report_lists_what_is_held_and_how_each_stock_moved(signed_in, fake):
    from app.models import PositionDaily

    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    with session_factory()() as db:
        for day, symbol, name, close, pnl in ((monday - timedelta(days=3), "005930", "삼성전자", 80_000, 0), (monday + timedelta(days=4), "005930", "삼성전자", 82_000, 20_000),
                                             (monday + timedelta(days=4), "035420", "NAVER", 210_000, 10_000)):
            db.add(PositionDaily(account_id=account, trade_date=day, symbol=symbol, name=name, position_qty=10 if symbol == "005930" else 1, avg_price_krw=200_000 if symbol == "035420" else 80_000,
                                 close_price_krw=close, value_krw=close * (10 if symbol == "005930" else 1), valuation_pnl_krw=pnl))
        db.commit()
        held = weekly.facts(db, db.scalar(select(User)), monday, now().astimezone(KST).date())["holdings"]
    # A stock held before the week moves from its last close. One bought in the week moves from what was paid.
    assert [(h["name"], h["change_pct"], h["pnl_krw"], h["new"]) for h in held] == [("삼성전자", 2.5, 20_000.0, False), ("NAVER", 5.0, 10_000.0, True)]


def test_a_chosen_ai_writes_the_titles_and_a_title_with_a_number_of_its_own_is_thrown_away(signed_in, fake, monkeypatch):
    import json
    import subprocess

    from app import agents
    from app.reports import writer

    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    sent = []

    def run(args, prompt, cwd):
        sent.append(prompt)
        if "ok 라고만" in prompt:
            text = "ok"
        else:  # a fence around the JSON, one invented number, one title missing, one middle dot
            text = "```json\n" + json.dumps({"goal": "목표 3%에 0.6%p 못 미친 한 주", "weeks": "9주 연속 플러스", "market": "반도체가 사흘을 이끌었다", "movers": "반도체 생산 강세\u00b72차전지 약세",
                                             "trades": "3승 2패, 삼성전자가 최고"}, ensure_ascii=False) + "\n```"
        return subprocess.CompletedProcess(args, 0, json.dumps({"is_error": False, "result": text, "usage": {"input_tokens": 900, "output_tokens": 80}, "modelUsage": {"claude-sonnet-5-5": {}}}), "")

    monkeypatch.setattr(agents, "run", run)
    monkeypatch.setattr(agents, "path_of", lambda key: "/usr/bin/claude")
    monkeypatch.setattr(service, "start", service.execute)
    signed_in.post("/api/settings/service-keys/claude_code/checks")
    signed_in.put("/api/settings/ai", json={"provider": "claude_code", "model": "sonnet"})
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"]).json()
    titles = report["body"]["titles"]
    assert (report["writer"], report["ai_model"], report["body"]["titles"]["goal"]) == ("claude_code", "claude-sonnet-5-5", "목표 3%에 0.6%p 못 미친 한 주")
    assert titles["market"] == "반도체가 사흘을 이끌었다" and titles["trades"] == "3승 2패, 삼성전자가 최고"
    # The middle dot the model wrote is not kept.
    assert titles["movers"] == "반도체 생산 강세, 2차전지 약세"
    # Nine weeks is nowhere in the facts: the rule's title stays. So does the one the model did not write.
    assert titles["weeks"] == "1주 가운데 1주가 플러스" and titles["next"]
    assert [w for w in report["warnings"] if w.startswith("ai")] == ["ai_number:weeks", "ai_title_missing:next"]
    # The model was given returns, counts and names, and no amount of money.
    asked = sent[-1]
    assert '"return_pct": 2.4' in asked and "삼성전자" in asked and "48000" not in asked and "2048000" not in asked and "profit_krw" not in asked
    assert set(writer.brief(report["facts"])) == {"week", "goal", "weeks", "market", "movers", "trades", "next"}
    # An agent that fails leaves the rule's titles and says so.
    monkeypatch.setattr(agents, "run", lambda args, prompt, cwd: subprocess.CompletedProcess(args, 1, "not json", "boom"))
    again = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"]).json()
    assert again["writer"] == "rule" and again["body"]["titles"]["goal"] == "목표에 0.6%p 모자란 한 주" and "ai:agent_failed" in again["warnings"]


def test_incomplete_price_history_is_not_a_zero_portfolio_loss():
    import pandas as pd
    from app.reports import portfolio

    close = pd.DataFrame({"A": [100 + i % 5 for i in range(61)], "B": [None] * 50 + list(range(100, 111))})
    frames = {"close": close, "high": close + 1, "low": close - 1}
    found = portfolio.risk({"A": 1, "B": 1}, {"A": 100, "B": 100}, 250, frames, close["A"])
    assert all(found[key] is None for key in ("swing_krw", "var_krw", "beta", "correlated_pct"))
    assert found["top_stock_drop_krw"] == 30
    assert portfolio.correlation_of(frames, ["A", "B"]) is None
    statuses = portfolio.judge({**found, "count": 2}, [], [], None, {"daily_loss_limit_krw": None})
    assert next(entry["status"] for entry in statuses if entry["key"] == "correlation") == "unknown"


def test_portfolio_index_starts_and_finishes_on_the_account_observation_dates(monkeypatch):
    from app.reports import portfolio

    monday = date(2026, 1, 26)
    prior_friday = monday - timedelta(days=3)
    thursday = monday + timedelta(days=3)
    friday = monday + timedelta(days=4)
    # Five older market weeks and Friday's close are outside the account's measured interval.
    quotes = [(monday - timedelta(weeks=5), 50), (prior_friday, 100), (thursday, 103), (friday, 106)]
    monkeypatch.setattr(portfolio.series, "closes", lambda *args: quotes)
    monkeypatch.setattr(portfolio.performance, "week", lambda db, ids, start, end:
                        {"base_date": prior_friday, "days": [{"date": thursday, "return_pct": 4.0}] if start == monday else []})
    result = portfolio.versus_of(None, [1], monday, friday)
    assert (result["base_date"], result["as_of"]) == (prior_friday, thursday)
    assert (result["mine_pct"], result["kospi_pct"], result["excess_pct"]) == (4.0, 3.0, 1.0)
    quotes.remove((thursday, 103))
    assert portfolio.versus_of(None, [1], monday, friday)["kospi_pct"] is None

def test_weekly_report_includes_strategy_breakdown_journal_notes_and_chapter_prose(signed_in, fake, monkeypatch):
    from app.models import BacktestRun, Strategy, StrategyVersion

    account, monday = connect(signed_in), last_monday()
    seed_week(account, monday)
    with session_factory()() as db:
        user = db.scalar(select(User))
        strategy = Strategy(key="test:breakout", name="시초 거래량 돌파", description="test", owner_user_id=user.user_id)
        db.add(strategy)
        db.flush()
        version = StrategyVersion(strategy_id=strategy.strategy_id, version_no=2, params={}, status="passed")
        db.add(version)
        db.flush()
        db.add(BacktestRun(
            user_id=user.user_id, version_id=version.version_id, purpose="formal", status="succeeded",
            start_date=monday - timedelta(days=60), end_date=monday - timedelta(days=3),
            universe={}, account={}, criteria={}, metrics={"return_pct": 4.8, "win_rate_pct": 61.5}, verdict="passed",
        ))
        db.add(TradePlan(
            account_id=account, trade_date=monday + timedelta(days=1), symbol="005930",
            version_id=version.version_id, state="closed", close_reason="trail",
            budget_krw=300_000, stop_pct=2, trail_pct=3, bought_krw=100_000, sold_krw=105_000,
        ))
        db.commit()

    monkeypatch.setattr(service, "start", service.execute)
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "weekly", "week": monday.isoformat()}).json()["report_id"]).json()
    strategies = report["facts"]["strategies"]
    assert len(strategies) == 1
    assert strategies[0]["strategy_name"] == "시초 거래량 돌파" and strategies[0]["version_no"] == 2
    assert (strategies[0]["plans"], strategies[0]["bought"], strategies[0]["closed"], strategies[0]["wins"], strategies[0]["losses"]) == (1, 1, 1, 1, 0)
    assert (strategies[0]["pnl_krw"], strategies[0]["return_pct"], strategies[0]["backtest_return_pct"]) == (5000.0, 5.0, 4.8)
    assert report["facts"]["journal_notes"] == [{"date": monday.isoformat(), "memo": "급하게 샀다", "next_action": "10시 전에는 직접 사지 않는다", "reviews": []}]
    assert "목표" in report["body"]["summary"] and "48,000원" in report["body"]["summary"]
    assert set(report["body"]["chapters"]) == {"performance", "trades", "market", "next"}
    assert "시초 거래량 돌파" not in report["body"]["summary"]  # summary stays a concise 1-line headline
