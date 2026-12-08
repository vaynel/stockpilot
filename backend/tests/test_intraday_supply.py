"""Intraday investors: the brokers give today only, so the day is read after the close and when a screen asks, and a day missed says so."""
from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.brokers.base import KST
from app.db import session_factory
from app.market import intraday_supply
from app.models import InvestorDaily, MarketDay, Stock, SupplySnapshot, User, WatchGroup, WatchItem

from .test_accounts import KIS, KIWOOM

DAY = date(2026, 12, 8)


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"{DAY.isoformat()}T{clock}:00").replace(tzinfo=KST)


@pytest.fixture
def desk(signed_in, fake, monkeypatch):
    """Both brokers connected, a watched stock and a clock set to the evening of a trading Tuesday."""
    clock = {"now": at("16:00")}
    monkeypatch.setattr(intraday_supply, "now", lambda: clock["now"])
    from app.routers import intraday_investors
    monkeypatch.setattr(intraday_investors, "now", lambda: clock["now"])
    assert signed_in.post("/api/accounts", json=KIS).status_code == 201
    assert signed_in.post("/api/accounts", json=KIWOOM).status_code == 201
    # The estimate of 8 December for Samsung Electronics, and Kiwoom's chart with its foreigners the other way.
    fake.estimates = {"005930": [("1", -413000, 0), ("2", -585000, 114000), ("3", -803000, 166000), ("4", -1184000, 346000), ("5", -1291000, 330000)], "000660": [("2", -17000, 5000)]}
    fake.intraday_investors = {"005930": [("110100", -49155, 30511), ("141400", 38750, 61479)]}
    with session_factory()() as db:
        db.add_all([Stock(symbol=s, name=n, market="KOSPI") for s, n in (("005930", "삼성전자"), ("000660", "SK하이닉스"), ("035420", "NAVER"))])
        db.add(MarketDay(day=DAY, is_open=True))
        group = WatchGroup(user_id=db.scalar(select(User.user_id)), name="반도체")
        db.add(group)
        db.flush()
        db.add(WatchItem(group_id=group.group_id, symbol="005930", name="삼성전자", sort_order=0))
        db.commit()
        yield db, clock


def test_the_estimate_comes_from_korea_investment_and_the_parts_from_kiwoom(desk, fake):
    db, _ = desk
    assert intraday_supply.read_one(db, "005930", DAY) == 5
    rows = intraday_supply.estimates(db, "005930", DAY)
    assert [(r.at, r.foreign_qty, r.institution_qty) for r in rows][-2:] == [("1320", -1184000, 346000), ("1430", -1291000, 330000)]
    assert [(p.at, p.institution_mkrw, p.trust_mkrw, p.pension_mkrw) for p in intraday_supply.parts(db, "005930", DAY)] == [("1101", 30511, 1, 2), ("1414", 61479, 1, 2)]


def test_after_the_close_the_followed_stocks_are_secured_once(desk, fake):
    db, clock = desk
    db.add(SupplySnapshot(trade_date=DAY, slot="1435", symbol="000660", name="SK하이닉스", price_krw=1, foreign_qty=1, institution_qty=1, foreign_mkrw=1, institution_mkrw=1))
    db.commit()
    assert intraday_supply.collect_due(db, at("15:30")) is None                     # before the last estimate is final
    wanted = set(intraday_supply.targets(db, DAY))
    assert {"005930", "000660"} <= wanted
    assert intraday_supply.collect_due(db, at("16:00")) == {"read": len(wanted), "failed": 0, "left": 0}
    assert intraday_supply.secured(db, DAY) >= {"005930", "000660"}
    # A stock that had something is not asked again. One that had nothing is asked at every run until 20:10.
    empty = wanted - intraday_supply.secured(db, DAY)
    calls = fake.calls.count(("kis", "HHPTJ04160200"))
    clock["now"] = at("16:05")
    intraday_supply.collect_due(db, at("16:05"))
    assert fake.calls.count(("kis", "HHPTJ04160200")) - calls == len(empty)
    assert intraday_supply.collect_due(db, datetime(2026, 12, 12, 16, 0, tzinfo=KST)) is None   # a Saturday


def test_a_screen_reads_today_at_once_and_says_when_a_past_day_was_missed(desk, fake, signed_in):
    db, clock = desk
    got = signed_in.get("/api/stocks/005930/intraday-investors").json()
    assert (got["source"], got["complete"], [p["at"] for p in got["points"]], got["points"][-1]) == ("kis_estimate", True, ["0930", "1000", "1120", "1320", "1430"],
                                                                                                    {"at": "1430", "foreign_qty": -1291000, "institution_qty": 330000})
    assert [p["trust_mkrw"] for p in got["institution_parts"]] == [1, 1] and "foreign_mkrw" not in got["institution_parts"][0]
    # The next day, the day before is what was stored. The brokers are not asked again for it.
    clock["now"] = datetime(2026, 12, 9, 10, 0, tzinfo=KST)
    calls = fake.calls.count(("kis", "HHPTJ04160200"))
    again = signed_in.get("/api/stocks/005930/intraday-investors", params={"day": "2026-12-08"}).json()
    assert again["source"] == "kis_estimate" and fake.calls.count(("kis", "HHPTJ04160200")) == calls
    # A stock never read that day falls back to the ranking, or says that the day is gone.
    db.add_all([SupplySnapshot(trade_date=DAY, slot="1005", symbol="000660", name="SK하이닉스", price_krw=1, foreign_qty=-17000, institution_qty=5000, foreign_mkrw=-50, institution_mkrw=20),
                InvestorDaily(trade_date=DAY, symbol="035420", close_krw=1, foreign_qty=-3, institution_qty=4, foreign_mkrw=-7, institution_mkrw=9)])
    db.commit()
    ranked = signed_in.get("/api/stocks/000660/intraday-investors", params={"day": "2026-12-08"}).json()
    assert (ranked["source"], ranked["points"]) == ("kis_ranking", [{"at": "1005", "foreign_qty": -17000, "institution_qty": 5000}])
    gone = signed_in.get("/api/stocks/035420/intraday-investors", params={"day": "2026-12-08"}).json()
    assert (gone["source"], gone["points"], gone["day_total"]) == ("none", [], {"foreign_qty": -3, "institution_qty": 4, "foreign_mkrw": -7, "institution_mkrw": 9})
    assert "다시 받을 수 없습니다" in gone["note"]
    assert signed_in.get("/api/stocks/999999/intraday-investors").json()["code"] == "unknown_symbol"
    assert signed_in.get("/api/stocks/005930/intraday-investors", params={"day": "2026-12-10"}).json()["code"] == "invalid_input"
