"""Supply readings: taken once per slot, as the broker gave them."""
from datetime import datetime

from sqlalchemy import select

from app.market import supply
from app.models import SupplySnapshot
from tests.test_trading import KST, desk  # noqa: F401  desk is a fixture


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-11-30T{clock}:00").replace(tzinfo=KST)


def row(symbol, name, foreign, institution):
    return {"mksc_shrn_iscd": symbol, "hts_kor_isnm": name, "stck_prpr": "84500", "frgn_ntby_qty": str(foreign), "orgn_ntby_qty": str(institution),
            "frgn_ntby_tr_pbmn": str(foreign * 2), "orgn_ntby_tr_pbmn": str(institution * 2)}


def test_each_slot_is_read_once_and_only_near_its_time(desk, fake):
    db, _ = desk
    fake.supply = {("0001", "1"): [row("005930", "삼성전자", 3000, -96)], ("0001", "2"): [row("009150", "삼성전기", 242, 26), row("005930", "삼성전자", 3000, -96)], ("1001", "0"): [row("036630", "세종텔레콤", 5, 7)]}
    assert supply.collect_due(db, at("09:30")) == 0  # before the first slot
    assert supply.collect_due(db, at("09:36")) == 3
    assert supply.collect_due(db, at("09:37")) == 0  # read already
    assert supply.collect_due(db, at("10:40")) == 0  # too late for 10:05: nothing is stored under a time it was not read at
    fake.supply[("0001", "1")] = [row("005930", "삼성전자", 3500, 10)]
    fake.supply[("0001", "2")] = [row("009150", "삼성전기", 242, 26), row("005930", "삼성전자", 3500, 10)]
    assert supply.collect_due(db, at("11:25")) == 3
    assert supply.collect_due(db, at("11:25").replace(day=29)) == 0  # a Sunday
    stored = {(s.slot, s.symbol): (s.foreign_qty, s.institution_qty, s.foreign_mkrw, int(s.price_krw)) for s in db.scalars(select(SupplySnapshot))}
    assert stored[("0935", "005930")] == (3000, -96, 6000, 84500) and stored[("1125", "005930")] == (3500, 10, 7000, 84500)
    assert sorted(stored) == [("0935", "005930"), ("0935", "009150"), ("0935", "036630"), ("1125", "005930"), ("1125", "009150"), ("1125", "036630")]


def test_a_broker_that_does_not_answer_leaves_the_slot_for_the_next_round(desk, fake):
    db, _ = desk
    fake.supply = {("0001", "0"): [row("005930", "삼성전자", 1, 1)]}
    fake.down = True
    assert supply.collect_due(db, at("13:26")) == 0
    fake.down = False
    assert supply.collect_due(db, at("13:27")) == 1
