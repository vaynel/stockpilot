"""Which stocks a theme holds: read with the theme's turnover, and used by the portfolio report to weigh the holdings by theme."""
from datetime import datetime

from sqlalchemy import select

from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.market import themes
from app.models import ThemeDay, ThemeStock
from app.reports import portfolio, service

from .test_accounts import KIWOOM
from .test_reports import connect, seed_portfolio


def members(db) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for row in db.scalars(select(ThemeStock).order_by(ThemeStock.theme_code, ThemeStock.symbol)):
        found.setdefault(row.theme_code, []).append(row.symbol)
    return found


def test_a_theme_reading_stores_its_stocks_and_a_stock_taken_out_goes(signed_in, fake):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    fake.themes = {"100": ("반도체_장비", 2.5, [("A005930", "삼성전자", 80_000, 100), ("000660", "SK하이닉스", 200_000, 10)]), "200": ("2차전지", -1.0, [("373220", "LG에너지솔루션", 400_000, 5)])}
    today = now().astimezone(KST).date()
    with session_factory()() as db:
        assert themes.store(db, today, "close", themes.read(db)) == 2
        # The turnover is still the price times the volume of the theme's stocks, from the same call that lists them.
        assert {t.theme_code: int(t.turnover_krw) for t in db.scalars(select(ThemeDay))} == {"100": 10_000_000, "200": 2_000_000}
        assert members(db) == {"100": ["000660", "005930"], "200": ["373220"]}
        assert themes.themes_of(db, ["005930", "373220", "999999"]) == {"100": {"name": "반도체_장비", "symbols": ["005930"]}, "200": {"name": "2차전지", "symbols": ["373220"]}}
        # The broker takes a stock out of one theme, and the call for the other theme fails: its stocks stay as they were.
        fake.themes["100"] = ("반도체_장비", 1.0, [("005930", "삼성전자", 81_000, 100)])
        fake.broken_themes = {"200"}
        themes.store(db, today, "0930", themes.read(db))
        assert members(db) == {"100": ["005930"], "200": ["373220"]} and themes.members_as_of(db) == today


def test_a_theme_over_its_line_is_trimmed_from_its_largest_stock():
    row = lambda symbol, qty, price: {"symbol": symbol, "name": symbol, "qty": qty, "price_krw": price, "value_krw": qty * price, "pnl_krw": 0.0, "weight_pct": qty * price / 10_000}  # noqa: E731
    rows = [row("X", 25, 10_000), row("Y", 20, 10_000), row("Z", 10, 10_000), row("W", 20, 10_000)]
    theme = {"T": {"name": "로봇", "symbols": ["X", "Y", "Z"]}, "U": {"name": "혼자", "symbols": ["W"]}}
    qty, value = {r["symbol"]: r["qty"] for r in rows}, {r["symbol"]: r["value_krw"] for r in rows}
    empty = {"close": __import__("pandas").DataFrame()}
    now_risk = portfolio.risk(qty, value, 1_000_000, empty, None, theme)
    assert (now_risk["top_stock_pct"], now_risk["top_theme_pct"], now_risk["top_theme"], now_risk["top_theme_drop_krw"]) == (25.0, 55.0, "로봇", 55_000.0)
    # No stock is over 30% and nothing moves together. The theme is 15% over its 40%: fifteen shares of its largest stock go.
    trades = portfolio.proposal_of(rows, 1_000_000, None, set(), {}, theme)
    assert [(t["symbol"], t["sell_qty"], t["after_weight_pct"]) for t in trades] == [("X", 15, 10.0)]
    # With ten of X held by a trade plan and Y flagged, X gives its free shares and Z the rest. Y is left alone.
    trades = portfolio.proposal_of(rows, 1_000_000, None, {"Y"}, {"X": 20}, theme)
    assert [(t["symbol"], t["sell_qty"]) for t in trades] == [("X", 5), ("Z", 10)]
    # Without any theme read, the theme numbers are unknown and nothing is trimmed for them.
    assert portfolio.risk(qty, value, 1_000_000, empty, None, None)["top_theme_pct"] is None and portfolio.proposal_of(rows, 1_000_000, None, set(), {}, None) == []
    # Themes are known but hold none of the stocks: the weight is zero, not unknown.
    assert portfolio.risk(qty, value, 1_000_000, empty, None, {"V": {"name": "남", "symbols": ["Q"]}})["top_theme_pct"] == 0.0


def test_the_portfolio_report_weighs_holdings_by_theme(signed_in, fake, monkeypatch):
    account = connect(signed_in)
    days = seed_portfolio(account)
    with session_factory()() as db:
        for code, name, symbols in (("100", "반도체_장비", ("AAA", "BBB")), ("200", "전자부품", ("AAA",)), ("300", "조선", ("ZZZ",))):
            for symbol in symbols:
                db.add(ThemeStock(theme_code=code, symbol=symbol, theme_name=name, name=symbol, seen_on=days[-1]))
        db.commit()
    monkeypatch.setattr(service, "start", service.execute)
    report = signed_in.get("/api/reports/" + signed_in.post("/api/reports", json={"kind": "portfolio"}).json()["report_id"]).json()
    found = report["facts"]["themes"]
    assert (found["as_of"], found["count"], found["unmapped"]) == (days[-1].isoformat(), 2, ["마바제약"])
    assert [(t["name"], t["weight_pct"], t["value_krw"], [s["name"] for s in t["stocks"]]) for t in found["rows"]] == [("반도체 장비", 60.0, 600_000.0, ["가나전자", "다라반도체"]), ("전자부품", 40.0, 400_000.0, ["가나전자"])]
    assert found["top"]["theme_code"] == "100"
    risk = report["facts"]["risk"]
    assert (risk["top_theme_pct"], risk["top_theme"], risk["top_theme_drop_krw"]) == (60.0, "반도체 장비", 60_000.0)
    assert "themes" not in report["warnings"]
    chapter = report["body"]["chapters"]["concentration"]
    assert "가장 큰 테마는 반도체 장비고 이 테마에 든 보유 종목 가나전자, 다라반도체의 비중 합은 60.0%다. 기준 40%를 넘었다." in chapter and "마바제약은 어느 테마에도 들어 있지 않다." in chapter
    assert report["body"]["risks"][0]["now"] == "가장 큰 종목 40.0%, 가장 큰 테마 60.0%"
    # The stock line and the pair line already bring the theme under 40%: three shares of A, as without themes.
    reb = report["facts"]["rebalance"]
    assert [(t["symbol"], t["sell_qty"]) for t in reb["trades"]] == [("AAA", 3)] and reb["after"]["top_theme_pct"] == 36.0
    assert "가장 큰 테마의 비중은 36.0%가 된다." in report["body"]["chapters"]["rebalance"] and "반도체 장비 테마의 보유 종목이 함께 10% 내리면 60,000원을 잃는다." in report["body"]["chapters"]["market"]


def test_the_readings_of_the_day_are_stored_even_when_the_stocks_of_the_themes_can_not_be(signed_in, fake, monkeypatch):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    fake.themes = {"100": ("반도체_장비", 2.5, [("005930", "삼성전자", 80_000, 100)])}

    def broken(db, day, rows):
        db.execute(__import__("sqlalchemy").text("SELECT * FROM a_table_that_is_not_there"))

    monkeypatch.setattr(themes, "store_members", broken)
    with session_factory()() as db:
        assert themes.store(db, now().astimezone(KST).date(), "close", themes.read(db)) == 1
        assert [t.theme_code for t in db.scalars(select(ThemeDay))] == ["100"] and members(db) == {}


def test_store_repeated_theme_code(client):
    day = now().astimezone(KST).date()
    row = {"theme_code": "T", "name": "첫 응답", "stock_count": 1, "rising_count": 1,
           "falling_count": 0, "change_pct": 1}
    with session_factory()() as db:
        assert themes.store(db, day, "0930", [row, {**row, "name": "마지막 응답"}]) == 1
        assert db.scalars(select(ThemeDay)).one().name == "마지막 응답"


def test_collect_records_completion_time_and_counts_each_member_once(signed_in, fake, monkeypatch):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    start = datetime(2026, 12, 2, 9, 35, tzinfo=KST)
    end = start.replace(minute=36)
    monkeypatch.setattr(themes, "now", lambda: end)
    fake.themes = {"T": ("테마", 1, [("005930", "종목", 2, 3), ("005930", "종목", 3, 4)])}
    with session_factory()() as db:
        assert themes.collect_due(db, start) == 1
        row = db.scalars(select(ThemeDay)).one()
        assert (row.slot, row.read_at, row.turnover_krw) == ("0930", end, 12)
        assert members(db) == {"T": ["005930"]}


def test_dashboard_recommends_the_top_member_of_each_ranked_morning_theme(signed_in, fake):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    fake.themes = {
        "B": ("두번째", 4, [("002222", "둘", 100_000, 500_000)]),
        "A": ("첫번째", 8, [("001111", "대표 표기", 100_000, 100_000), ("002222", "실제 1위", 100_000, 600_000)]),
        "C": ("미달", 9, [("003333", "셋", 1, 2)]),
    }
    day = now().astimezone(KST).date()
    at = datetime.combine(day, datetime.min.time(), KST).replace(hour=9, minute=34)
    with session_factory()() as db:
        rows = themes.read(db)
        themes.store(db, day, "0930", rows, read_at=at)
        themes.store(db, day, "close", rows[:1])
    rec = signed_in.get("/api/dashboard?month=2025-01").json()["recommendations"]
    assert rec["ready"] and rec["date"] == day.isoformat() and datetime.fromisoformat(rec["read_at"]) == at
    assert [(s["theme_code"], s["symbol"], int(s["turnover_krw"]), float(s["change_pct"])) for s in rec["stocks"]] == [
        ("A", "002222", 60_000_000_000, -1.25), ("B", "002222", 50_000_000_000, -1.25)]


def test_recommendations_distinguish_a_legacy_reading_and_a_quiet_session(client):
    day = now().astimezone(KST).date()
    row = {"theme_code": "A", "name": "테마", "stock_count": 1, "rising_count": 1, "falling_count": 0, "change_pct": 1, "main_stocks": "이름만 있음"}
    with session_factory()() as db:
        for amount, ready in [(80_000_000_000, False), (1, True)]:
            themes.store(db, day, "0930", [{**row, "turnover_krw": amount}])
            rec = themes.recommendations(db, day)
            assert rec["stocks"] == [] and rec["ready"] is ready
