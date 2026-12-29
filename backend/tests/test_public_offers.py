"""The morning message about public offerings: what it names, when it goes out, and that it goes out once."""
from datetime import date, datetime, timedelta

import pytest

from app import notify
from app.brokers import BrokerError
from app.brokers.base import KST
from app.market import public_offers
from app.models import MarketDay
from tests.test_notify import DISCORD, hooks  # noqa: F401  hooks is a fixture
from tests.test_trading import MONDAY, desk  # noqa: F401  desk is a fixture

TODAY = MONDAY.date()  # 2026-11-30
EIGHT = datetime(2026, 11, 30, 8, 0, tzinfo=KST)


def offer(name: str, opens: date, days: int, listed: date | None, brokers: str, price: int = 8000) -> dict:
    """A row in the depository's own fields and padding."""
    return {"record_date": f"{opens:%Y%m%d}", "sht_cd": "0158J0", "isin_name": name, "fix_subscr_pri": f"{price:12d}", "subscr_dt": f"{opens:%Y/%m/%d} ~ {opens + timedelta(days=days):%Y/%m/%d}",
            "list_dt": f"{listed:%Y/%m/%d}" if listed else "", "lead_mgr": brokers}


@pytest.fixture
def offers(fake):
    fake.public_offers = [
        offer("상장하는회사", date(2026, 11, 19), 1, TODAY, "한국투자증권 / BNK투자증권", 6000),
        offer("마감하는회사", date(2026, 11, 27), 3, date(2026, 12, 8), "삼성증권"),
        offer("시작하는회사", TODAY, 1, None, "미래에셋증권", 11500),
        offer("내일여는회사", date(2026, 12, 1), 1, None, "NH투자증권", 0),
        offer("모레여는회사", date(2026, 12, 2), 1, None, "KB증권"),
        offer("끝난회사", date(2026, 11, 9), 1, date(2026, 11, 18), "대신증권"),
    ]
    return fake


def test_the_message_says_what_to_do_today_and_names_the_broker(desk, offers):
    db, _ = desk
    lines = public_offers.text_of(db, TODAY).split("\n")
    assert lines == [
        "공모주 11월 30일(월): 상장 1건, 청약 마감 1건, 청약 중 1건, 다음 거래일 청약 1건",
        "- 상장하는회사: 오늘 상장. 공모가 6,000원, 청약한 증권사 한국투자증권, BNK투자증권",
        "- 마감하는회사: 오늘 청약 마감. 삼성증권. 공모가 8,000원, 10주 청약하면 증거금 40,000원",
        "- 시작하는회사: 청약 중, 12월 1일(화) 마감. 미래에셋증권. 공모가 11,500원, 10주 청약하면 증거금 57,500원",
        "- 내일여는회사: 12월 1일(화) 청약 시작. NH투자증권. 공모가 미정",
        "할 일: 받은 주식을 시작 가격에 팔려면 9시 전에 매도 주문을 넣으세요",
        "할 일: 다음 거래일에 청약할 증권사의 계좌가 없으면 오늘 만드세요",
    ]


def test_a_closed_day_is_passed_over_when_looking_for_the_next_trading_day(desk, offers):
    db, _ = desk
    db.add(MarketDay(day=date(2026, 12, 1), is_open=False))
    db.commit()
    assert public_offers.next_open_day(db, TODAY) == date(2026, 12, 2)
    assert "모레여는회사: 12월 2일(수) 청약 시작. KB증권" in public_offers.text_of(db, TODAY)
    # A Friday looks at Monday.
    assert public_offers.next_open_day(db, date(2026, 11, 27)) == TODAY


def test_it_goes_out_once_in_the_morning_to_the_channels_that_asked(desk, offers, hooks, signed_in):  # noqa: F811
    db, _ = desk
    asked = lambda: offers.calls.count(("kis", "HHKDB669108C0"))  # noqa: E731
    assert public_offers.tell_due(db, EIGHT) is None and asked() == 0  # no channel wants it, so the broker is not asked
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["public_offer"]})
    assert public_offers.tell_due(db, EIGHT - timedelta(minutes=1)) is None and public_offers.tell_due(db, EIGHT + timedelta(hours=2)) is None
    assert public_offers.tell_due(db, EIGHT) == {"told": 1} and asked() == 1
    assert public_offers.tell_due(db, EIGHT + timedelta(minutes=5)) is None and asked() == 1
    notify.deliver(db)
    assert len(hooks["sent"]) == 1 and hooks["sent"][0][1].startswith("📅 **공모주 11월 30일(월): 상장 1건")


def test_a_day_without_offerings_is_silent(desk, fake, hooks, signed_in):  # noqa: F811
    db, _ = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["public_offer"]})
    assert public_offers.tell_due(db, EIGHT) is None and notify.deliver(db)["sent"] == 0


def test_an_unreadable_row_is_named_and_does_not_hold_the_others_back(desk, offers):
    db, _ = desk
    offers.public_offers[1]["subscr_dt"] = "미정"
    text = public_offers.text_of(db, TODAY)
    assert "상장하는회사" in text and text.endswith("일정을 읽지 못함: 마감하는회사. 증권사 앱에서 확인하세요")


def test_a_broker_that_does_not_answer_fails_the_round_and_the_next_one_tells(desk, offers, hooks, signed_in):  # noqa: F811
    db, _ = desk
    signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["public_offer"]})
    offers.down = True
    with pytest.raises(BrokerError):
        public_offers.tell_due(db, EIGHT)
    offers.down = False
    assert public_offers.tell_due(db, EIGHT + timedelta(minutes=5)) == {"told": 1}
