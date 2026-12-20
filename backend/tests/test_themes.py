"""Which stocks a theme holds: read with the theme's turnover, and used by the portfolio report to weigh the holdings by theme."""
import json
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import func, select

from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.market import open_money, themes
from app.models import OpenTurnover, ThemeDay, ThemeStock, ThemeStockDay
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


def test_each_reading_keeps_the_stocks_of_its_day_and_slot_after_the_newest_list_moves_on(signed_in, fake):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    fake.themes = {"100": ("반도체_장비", 2.5, [("005930", "삼성전자", 80_000, 100), ("000660", "SK하이닉스", 200_000, 10)]), "200": ("2차전지", -1.0, [("373220", "LG에너지솔루션", 400_000, 5)])}
    day = now().astimezone(KST).date()
    kept = lambda db: sorted((r.trade_date, r.slot, r.theme_code, r.symbol) for r in db.scalars(select(ThemeStockDay)))
    with session_factory()() as db:
        themes.store(db, day - timedelta(days=1), "close", themes.read(db))
        # The broker takes a stock out of a theme and the call for the other theme fails the next morning.
        fake.themes["100"] = ("반도체_장비", 1.0, [("005930", "삼성전자", 81_000, 100)])
        fake.broken_themes = {"200"}
        themes.store(db, day, "0930", themes.read(db))
        themes.store(db, day, "0930", themes.read(db))  # read again: nothing is kept twice
        yesterday = day - timedelta(days=1)
        assert kept(db) == [(yesterday, "close", "100", "000660"), (yesterday, "close", "100", "005930"), (yesterday, "close", "200", "373220"), (day, "0930", "100", "005930")]
        # The newest list has moved on, the day before still reads as it was.
        assert members(db) == {"100": ["005930"], "200": ["373220"]}


def test_reading_a_slot_again_replaces_its_list_and_a_failed_call_keeps_the_last_one(client):
    day = now().astimezone(KST).date()
    theme = lambda members: {"theme_code": "100", "name": "반도체_장비", "stock_count": 2, "rising_count": 1, "falling_count": 0, "change_pct": 1,
                             "members": [{"symbol": s, "name": s, "price_krw": 1_000, "volume": 1} for s in members] if members is not None else None}
    kept = lambda db, slot: [r.symbol for r in db.scalars(select(ThemeStockDay).where(ThemeStockDay.slot == slot).order_by(ThemeStockDay.symbol))]
    with session_factory()() as db:
        themes.store(db, day, "0930", [theme(["005930"])])
        themes.store(db, day, "close", [theme(["005930"])])
        themes.store(db, day, "close", [theme(["000660"])])  # a manual --close later the same day
        assert kept(db, "close") == ["000660"]
        themes.store(db, day, "close", [theme(None)])  # the call fails: the last good list stays
        themes.store(db, day, "close", [theme([])])  # an empty answer is not a list either
        assert kept(db, "close") == ["000660"] and kept(db, "0930") == ["005930"]


def test_a_large_reading_is_kept_whole(client):
    day = now().astimezone(KST).date()
    rows = [{"theme_code": f"T{t:03}", "name": f"테마{t}", "stock_count": 130, "rising_count": 0, "falling_count": 0, "change_pct": 0,
             "members": [{"symbol": f"{t:03}{s:03}", "name": "", "price_krw": 1, "volume": 1} for s in range(130)]} for t in range(130)]
    with session_factory()() as db:
        assert themes.store_member_days(db, day, "close", rows) == 16_900
        db.commit()
        assert db.scalar(select(func.count()).select_from(ThemeStockDay)) == 16_900


def test_the_readings_and_the_newest_list_stay_when_the_list_of_the_day_can_not_be_kept(client, monkeypatch):
    day = now().astimezone(KST).date()
    row = {"theme_code": "100", "name": "반도체_장비", "stock_count": 1, "rising_count": 1, "falling_count": 0, "change_pct": 1,
           "members": [{"symbol": "005930", "name": "삼성전자", "price_krw": 1_000, "volume": 1}]}

    def broken(db, day, slot, rows):
        db.execute(__import__("sqlalchemy").text("SELECT * FROM a_table_that_is_not_there"))

    monkeypatch.setattr(themes, "store_member_days", broken)
    with session_factory()() as db:
        assert themes.store(db, day, "close", [row]) == 1
    with session_factory()() as db:
        assert [t.theme_code for t in db.scalars(select(ThemeDay))] == ["100"] and members(db) == {"100": ["005930"]}
        assert db.scalar(select(func.count()).select_from(ThemeStockDay)) == 0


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


def test_the_themes_are_read_again_at_eleven_without_touching_the_morning_pick(signed_in, fake, monkeypatch):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    morning = datetime(2026, 12, 2, 9, 35, tzinfo=KST)
    eleven = morning.replace(hour=11, minute=5)
    clock = {"now": morning}
    monkeypatch.setattr(themes, "now", lambda: clock["now"])
    fake.themes = {"T": ("테마", 1.0, [("005930", "종목", 100, 10), ("000660", "둘째", 50, 4)])}
    half_hours = lambda db: sorted((r.symbol, int(r.turnover_krw), r.source, r.change_pct) for r in db.scalars(select(OpenTurnover)))
    with session_factory()() as db:
        assert themes.collect_due(db, morning) == 1
        before = half_hours(db)
        # Before 11:00 and after 11:15 nothing is due; at 11:05 the second reading comes once.
        assert themes.due_slot(db, morning.replace(hour=10, minute=59)) is None and themes.due_slot(db, morning.replace(hour=11, minute=15)) is None
        # At 11:00 the broker lists only one of the two stocks, with more traded.
        fake.themes = {"T": ("테마", 3.0, [("005930", "종목", 103, 40)])}
        clock["now"] = eleven
        assert themes.collect_due(db, eleven) == 1
        assert themes.due_slot(db, morning.replace(hour=11, minute=10)) is None
        rows = {r.slot: (float(r.change_pct), int(r.turnover_krw), r.read_at) for r in db.scalars(select(ThemeDay))}
        assert rows == {"0930": (1.0, 1_200, morning), "1100": (3.0, 4_120, eleven)}
        assert sorted((r.slot, r.symbol) for r in db.scalars(select(ThemeStockDay))) == [("0930", "000660"), ("0930", "005930"), ("1100", "005930")]
        # The half hours of 09:00 to 09:29 and the newest list of the theme, which the leading themes read, stay as 09:30 left them.
        assert half_hours(db) == before and members(db) == {"T": ["000660", "005930"]}


EOK = 100_000_000
# Theme, its stocks, each stock's usual half hour in 억 won, and today's half hour and change.
MARKET = {
    "BIG": ("반도체_생산", {"005930": (10_000, 10_000, 0.5), "000660": (5_000, 5_000, 0.5)}),  # the most money, as usual
    "SHIP": ("조선_해양플랜트", {"042660": (100, 380, 7.0), "010140": (100, 280, 6.0), "000001": (100, 100, 1.0)}),
    "ECO": ("조선_Eco선", {"042660": (100, 380, 7.0), "010140": (100, 280, 6.0)}),  # the same move as SHIP
    "AIR": ("운송_항공", {"003490": (50, 350, 4.0), "020560": (50, 160, 3.0)}),
    "ONE": ("로봇_지능형", {"000002": (50, 500, 15.0), "000003": (200, 210, 0.1)}),  # one stock alone
    "DOWN": ("화장품", {"000004": (100, 400, -2.0), "000005": (100, 300, -1.0)}),  # money in, prices down
    "LIST": ("코스닥_라이징스타", {"000006": (100, 900, 5.0), "000007": (100, 900, 5.0)}),  # not a theme
    "SMALL": ("증권", {"000008": (10, 120, 3.0), "000009": (10, 100, 2.0)}),  # far above usual, under 300억
}


def seed_half_hours(db, day, past=20):
    days = [day - timedelta(days=n) for n in range(past, 0, -1)]
    for code, (name, stocks) in MARKET.items():
        for symbol in stocks:
            db.merge(ThemeStock(theme_code=code, symbol=symbol, theme_name=name, name="종목" + symbol, seen_on=day))
    usual = {s: v for _, stocks in MARKET.values() for s, v in stocks.items()}
    for d in days:
        open_money.store(db, d, [{"symbol": s, "turnover_krw": v[0] * EOK, "price_krw": 1.0, "change_pct": 0} for s, v in usual.items()], "minutes")
    open_money.store(db, day, [{"symbol": s, "turnover_krw": v[1] * EOK, "price_krw": 1.0, "change_pct": v[2]} for s, v in usual.items()], "minutes")


def test_a_theme_leads_when_money_rushes_to_it_against_its_usual_half_hour(client):
    day = now().astimezone(KST).date()
    with session_factory()() as db:
        seed_half_hours(db, day)
        picks = open_money.surges(db, day)
        # 반도체 traded the most and as usual: it does not lead. SHIP and ECO are one move on the same stocks, so one stays.
        # One stock alone, money in on falling prices, a list of companies and a small theme do not lead.
        assert [(p["theme_code"], p["times"], p["turnover_krw"] / EOK, p["change_pct"]) for p in picks] == [("AIR", 5.1, 510, 3.5), ("ECO", 3.3, 660, 6.5)]
        assert [s["symbol"] for s in picks[0]["surged"]] == ["003490", "020560"] and picks[0]["main_stocks"] == "종목003490, 종목020560"
        # A stock read only today, without a usual half hour, adds nothing: counted, it would put AIR at ten times its usual.
        db.add(ThemeStock(theme_code="AIR", symbol="NEW001", theme_name="운송_항공", name="새 종목", seen_on=day))
        open_money.store(db, day, [{"symbol": "NEW001", "turnover_krw": 500 * EOK, "price_krw": 1.0, "change_pct": 9}], "kiwoom_0930")
        assert [(p["theme_code"], p["times"], p["turnover_krw"] / EOK, p["stock_count"]) for p in open_money.surges(db, day)][0] == ("AIR", 5.1, 510, 2)
        # Without enough days before it, the usual is not known and nothing leads.
        assert open_money.surges(db, day - timedelta(days=12)) == []
        rec = themes.recommendations(db, day)
        assert rec["ready"] and rec["date"] == day and [(s["theme_code"], s["symbol"], s["turnover_krw"] / EOK) for s in rec["stocks"]] == [("AIR", "003490", 350), ("ECO", "042660", 380)]
        assert {d: [t["theme_code"] for t in rows] for d, rows in themes.leading_by_day(db, day, day, top=1).items()} == {day: ["AIR"]}


def test_the_0930_reading_keeps_each_stocks_half_hour_and_the_minute_bars_replace_it(signed_in, fake, monkeypatch):
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    start = datetime(2026, 12, 2, 9, 31, tzinfo=KST)
    monkeypatch.setattr(themes, "now", lambda: start)
    fake.themes = {"T": ("테마", 1, [("005930", "종목", 2_000, 300)])}
    with session_factory()() as db:
        assert themes.collect_due(db, start) == 1
        row = db.get(OpenTurnover, (start.date(), "005930"))
        assert (row.source, int(row.turnover_krw), float(row.change_pct)) == ("kiwoom_0930", 600_000, -1.25)
        open_money.store(db, start.date(), [{"symbol": "005930", "turnover_krw": 500_000, "price_krw": 2_000.0}], "minutes")
        open_money.from_reading(db, start.date(), themes.read(db))
        db.expire_all()
        row = db.get(OpenTurnover, (start.date(), "005930"))
        assert (row.source, int(row.turnover_krw)) == ("minutes", 500_000)


def test_the_half_hours_are_one_search_of_the_minute_bars():
    seen = []

    def answer(request):
        seen.append(json.loads(request.content))
        bucket = lambda key, amount, price: {"key": key, "turnover": {"value": amount}, "last": {"hits": {"hits": [{"_source": {"close": price}}]}}}  # noqa: E731
        return httpx.Response(200, json={"aggregations": {"by": {"buckets": [bucket("005930", 1_234.6, 80_000), bucket("000660", 0, 1)]}}})

    with httpx.Client(base_url="http://es", transport=httpx.MockTransport(answer)) as client:
        assert open_money.read(date(2026, 12, 8), client) == [{"symbol": "005930", "turnover_krw": 1_235, "price_krw": 80_000.0}]
    assert seen[0]["query"]["bool"]["filter"] == [{"term": {"trade_date": "20261208"}}, {"range": {"bar_time.keyword": {"gte": "0900", "lte": "0929"}}}]
