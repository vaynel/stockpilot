"""Period returns for the dashboard, using synthetic closing balances."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.db import session_factory
from app.models import Account, AccountDaily, CashFlow
from app.routers import history
from tests.test_accounts import KIS, KIWOOM
from tests.test_research_facts import account_for

PATH = "/api/performance"
TUESDAY = date(2025, 1, 7)


def closing(db, account_id, offset, equity):
    day = TUESDAY + timedelta(days=offset)
    db.add(AccountDaily(account_id=account_id, trade_date=day, equity_krw=equity,
                        as_of=datetime.combine(day, datetime.min.time(), history.KST)))


def test_midweek_returns_use_complete_days_and_cumulative_transfers(signed_in):
    first, second = [int(signed_in.post("/api/accounts", json=data).json()["account_id"]) for data in (KIS, KIWOOM)]
    with session_factory()() as db:
        for offset, equity in [(-4, 400), (-1, 999), (0, 620), (1, 700), (2, 560), (3, 900)]:
            closing(db, first, offset, equity)
        for offset in (-4, 0, 2, 3):
            closing(db, second, offset, 600)
        db.add(CashFlow(account_id=first, flow_date=TUESDAY, direction="in", category="transfer", amount_krw=200, source="manual"))
        db.add(CashFlow(account_id=second, flow_date=TUESDAY + timedelta(days=1), direction="out", category="transfer", amount_krw=100, source="manual"))
        db.commit()

    response = signed_in.get(PATH, params={"start": TUESDAY, "end": "2025-01-09"})
    assert response.status_code == 200
    assert response.json() == {
        "start": "2025-01-07", "end": "2025-01-09", "base_date": "2025-01-03", "base_equity_krw": "1000",
        "days": [
            {"date": "2025-01-07", "equity_krw": "1220", "net_transfer_krw": "200", "profit_krw": "20", "return_pct": 1.67},
            {"date": "2025-01-09", "equity_krw": "1160", "net_transfer_krw": "100", "profit_krw": "60", "return_pct": 5.45},
        ],
    }
    empty = signed_in.get(PATH, params={"start": "2025-01-08", "end": "2025-01-08"})
    assert empty.json() == {
        "start": "2025-01-08", "end": "2025-01-08", "base_date": "2025-01-07", "base_equity_krw": "1220", "days": [],
    }


def test_only_connected_accounts_of_the_current_user_count(signed_in):
    own, other = [int(signed_in.post("/api/accounts", json=data).json()["account_id"]) for data in (KIS, KIWOOM)]
    with session_factory()() as db:
        db.get(Account, other).user_id = account_for(db).user_id
        disconnected = account_for(db, db.get(Account, own).user_id)
        for account_id in (other, disconnected.account_id):
            closing(db, account_id, -1, 500)
            closing(db, account_id, 0, 800)
        closing(db, own, 0, 100)
        db.commit()

    response = signed_in.get(PATH, params={"start": TUESDAY, "end": TUESDAY})
    assert response.json() == {
        "start": "2025-01-07", "end": "2025-01-07", "base_date": None, "base_equity_krw": None,
        "days": [{"date": "2025-01-07", "equity_krw": "100", "net_transfer_krw": "0", "profit_krw": None, "return_pct": None}],
    }


def test_empty_period_defaults_to_korean_today_and_includes_both_endpoints(signed_in, monkeypatch):
    monkeypatch.setattr(history, "now", lambda: datetime(2025, 1, 6, 15, tzinfo=timezone.utc))
    start = TUESDAY - timedelta(days=399)
    response = signed_in.get(PATH, params={"start": start})
    assert response.status_code == 200
    assert response.json() == {"start": start.isoformat(), "end": "2025-01-07", "base_date": None, "base_equity_krw": None, "days": []}

    for params, code in [
        ({"start": start - timedelta(days=1), "end": TUESDAY}, "period_too_long"),
        ({"start": TUESDAY, "end": "2025-01-06"}, "invalid_period"),
        ({"start": TUESDAY, "end": "2025-01-08"}, "invalid_period"),
    ]:
        response = signed_in.get(PATH, params=params)
        assert response.status_code == 400
        assert response.json()["code"] == code


@pytest.mark.parametrize(("params", "field"), [
    ({}, "start"),
    ({"start": "2025-02-29"}, "start"),
    ({"start": "20250107"}, "start"),
    ({"start": "0"}, "start"),
    ({"start": TUESDAY, "end": "2025-01-08T00:00:00"}, "end"),
])
def test_dates_must_be_calendar_dates(signed_in, params, field):
    response = signed_in.get(PATH, params=params)
    assert response.status_code == 422
    assert response.json() == {"code": "invalid_input", "field": field, "retryable": False}


def test_performance_requires_a_session(client):
    assert client.get(PATH, params={"start": TUESDAY, "end": TUESDAY}).status_code == 401


def test_one_account_is_held_against_its_own_days(signed_in):
    first, second = [int(signed_in.post("/api/accounts", json=data).json()["account_id"]) for data in (KIS, KIWOOM)]
    with session_factory()() as db:
        for offset, equity in [(-1, 1000), (0, 1300), (1, 1250)]:
            closing(db, first, offset, equity)
        closing(db, second, 1, 600)
        db.add(CashFlow(account_id=first, flow_date=TUESDAY, direction="in", category="transfer", amount_krw=200, source="manual"))
        foreign = account_for(db).account_id
        db.commit()
    asked = {"start": TUESDAY, "end": "2025-01-08"}
    # Together there is no base day: the second account has one record. By itself the first has all of its days.
    assert signed_in.get(PATH, params=asked).json()["base_date"] is None
    assert signed_in.get(PATH, params={**asked, "account_id": first}).json() == {
        "start": "2025-01-07", "end": "2025-01-08", "base_date": "2025-01-06", "base_equity_krw": "1000",
        "days": [
            {"date": "2025-01-07", "equity_krw": "1300", "net_transfer_krw": "200", "profit_krw": "100", "return_pct": 8.33},
            {"date": "2025-01-08", "equity_krw": "1250", "net_transfer_krw": "200", "profit_krw": "50", "return_pct": 4.17},
        ],
    }
    for other in (foreign, "999999", "abc"):
        refused = signed_in.get(PATH, params={**asked, "account_id": other})
        assert refused.status_code == 404 and refused.json()["code"] == "account_not_found"
