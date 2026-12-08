"""Intraday investors: Kiwoom gives today only, so the day is read after the close and when a screen asks, and a day missed says so."""
from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.db import session_factory
from app.market import intraday_supply
from app.models import IntradayInvestor, InvestorDaily, MarketDay, Stock, SupplySnapshot, WatchGroup, WatchItem

from app.brokers.base import KST
from app.models import User

from .test_accounts import KIWOOM

DAY = date(2026, 12, 8)


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"{DAY.isoformat()}T{clock}:00").replace(tzinfo=KST)


@pytest.fixture
def desk(signed_in, fake, monkeypatch):
    """A connected Kiwoom account, a watched stock and a clock set to the evening of a trading Tuesday."""
    clock = {"now": at("16:00")}
    monkeypatch.setattr(intraday_supply, "now", lambda: clock["now"])
    from app.routers import intraday_investors
    monkeypatch.setattr(intraday_investors, "now", lambda: clock["now"])
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    fake.intraday_investors = {"005930": [("091900", -18047, 0), ("110100", -49155, 30511), ("141400", 38750, 61479)], "000660": [("101500", 120, -40)]}
    with session_factory()() as db:
        user_id = db.scalar(select(User.user_id))
        db.add_all([Stock(symbol=s, name=n, market="KOSPI") for s, n in (("005930", "삼성전자"), ("000660", "SK하이닉스"), ("035420", "NAVER"))])
        db.add(MarketDay(day=DAY, is_open=True))
        group = WatchGroup(user_id=user_id, name="반도체")
        db.add(group)
        db.flush()
        db.add(WatchItem(group_id=group.group_id, symbol="005930", name="삼성전자", sort_order=0))
        db.commit()
        yield db, clock


def test_kiwoom_gives_cumulative_amounts_without_the_empty_open(desk, fake):
    db, _ = desk
    assert intraday_supply.read_one(db, "005930", DAY) == 3
    rows = intraday_supply.series(db, "005930", DAY)
    assert [(r.at, r.foreign_mkrw, r.institution_mkrw, r.trust_mkrw, r.corporate_mkrw) for r in rows] == [("0919", -18047, 0, 1, -3), ("1101", -49155, 30511, 1, -3), ("1414", 38750, 61479, 1, -3)]


def test_after_the_close_the_followed_stocks_are_secured_once(desk, fake):
    db, clock = desk
    db.add(SupplySnapshot(trade_date=DAY, slot="1435", symbol="000660", name="SK하이닉스", price_krw=1, foreign_qty=1, institution_qty=1, foreign_mkrw=1, institution_mkrw=1))
    db.commit()
    assert intraday_supply.collect_due(db, at("15:30")) is None                     # before the last estimate is final
    # Watched 005930, ranked 000660, and what the connected account holds.
    wanted = set(intraday_supply.targets(db, DAY))
    assert {"005930", "000660"} <= wanted
    assert intraday_supply.collect_due(db, at("16:00")) == {"read": len(wanted), "failed": 0, "left": 0}
    assert intraday_supply.secured(db, DAY) >= {"005930", "000660"}
    # A stock that had something is not asked again. One that had nothing is asked at every run until 20:10.
    empty = wanted - intraday_supply.secured(db, DAY)
    calls = fake.calls.count(("kiwoom", "ka10064"))
    clock["now"] = at("16:05")
    intraday_supply.collect_due(db, at("16:05"))
    assert fake.calls.count(("kiwoom", "ka10064")) - calls == len(empty)
    assert intraday_supply.collect_due(db, datetime(2026, 12, 12, 16, 0, tzinfo=KST)) is None   # a Saturday


def test_a_screen_reads_today_at_once_and_says_when_a_past_day_was_missed(desk, fake, signed_in):
    db, clock = desk
    got = signed_in.get("/api/stocks/005930/intraday-investors").json()
    assert (got["source"], got["complete"], [p["at"] for p in got["points"]], got["points"][-1]["foreign_mkrw"]) == ("kiwoom", True, ["0919", "1101", "1414"], 38750)
    # The next day, the day before is what was stored. Kiwoom is not asked again for it.
    clock["now"] = datetime(2026, 12, 9, 10, 0, tzinfo=KST)
    calls = fake.calls.count(("kiwoom", "ka10064"))
    again = signed_in.get("/api/stocks/005930/intraday-investors", params={"day": "2026-12-08"}).json()
    assert again["source"] == "kiwoom" and fake.calls.count(("kiwoom", "ka10064")) == calls
    # A stock never read that day falls back to the ranking, or says that the day is gone.
    db.add_all([SupplySnapshot(trade_date=DAY, slot="1005", symbol="000660", name="SK하이닉스", price_krw=1, foreign_qty=1, institution_qty=1, foreign_mkrw=-50, institution_mkrw=20),
                InvestorDaily(trade_date=DAY, symbol="035420", close_krw=1, foreign_qty=1, institution_qty=1, foreign_mkrw=-7, institution_mkrw=9)])
    db.commit()
    ranked = signed_in.get("/api/stocks/000660/intraday-investors", params={"day": "2026-12-08"}).json()
    assert (ranked["source"], ranked["points"][0]["foreign_mkrw"], ranked["points"][0]["trust_mkrw"]) == ("kis_ranking", -50, None)
    gone = signed_in.get("/api/stocks/035420/intraday-investors", params={"day": "2026-12-08"}).json()
    assert (gone["source"], gone["points"], gone["day_total"]) == ("none", [], {"foreign_mkrw": -7, "institution_mkrw": 9}) and "다시 받을 수 없습니다" in gone["note"]
    assert signed_in.get("/api/stocks/999999/intraday-investors").json()["code"] == "unknown_symbol"
    assert signed_in.get("/api/stocks/005930/intraday-investors", params={"day": "2026-12-10"}).json()["code"] == "invalid_input"
