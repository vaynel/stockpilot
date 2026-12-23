from datetime import datetime, timedelta
from unittest.mock import Mock

import httpx
from sqlalchemy import select

from app import collect, jobwatch, notify
from app.auth import now
from app.brokers.base import KST
from app.db import session_factory
from app.models import DailyBar, MarketDay, Notification, ThemeDay
from tests.test_notify import DISCORD, hooks  # noqa: F401


def test_service_failure_is_suppressed_for_a_rolling_hour(signed_in, hooks, monkeypatch):
    assert "job_failed" in signed_in.get("/api/notifications").json()["kinds"]
    assert signed_in.post("/api/notifications/channels", json={"url": DISCORD, "events": ["job_failed"]}).status_code == 201
    with session_factory()() as db:
        moment = now()
        monkeypatch.setattr(jobwatch, "now", lambda: moment)
        jobwatch.record(db, "collect", "수집 실패")
        first = db.scalars(select(Notification)).one().created_at
        moment = first + timedelta(minutes=59)
        jobwatch.record(db, "collect", "수집 실패")
        assert notify.deliver(db, kind="job_failed")["sent"] == 1
        moment = first + timedelta(hours=1, seconds=1)
        jobwatch.record(db, "collect", "수집 실패")
        assert notify.deliver(db, kind="job_failed")["sent"] == 1
    assert len(hooks["sent"]) == 2


def test_daily_checks_skip_holidays_and_check_all_four_sources(signed_in, tmp_path, monkeypatch):
    moment = datetime(2026, 12, 2, 21, 15, tzinfo=KST)
    day = moment.date()
    sick = httpx.Response(503, request=httpx.Request("GET", "http://test"))
    monkeypatch.setattr(jobwatch.httpx, "get", lambda *a, **kw: sick)
    with session_factory()() as db:
        calendar = MarketDay(day=day, is_open=False)
        db.add(calendar)
        db.commit()
        jobwatch.daily(db, moment, tmp_path)
        assert not db.scalars(select(Notification)).first()
        calendar.is_open = True
        db.commit()
        jobwatch.daily(db, moment, tmp_path)
        assert len(db.scalars(select(Notification)).all()) == 4
        db.query(Notification).delete()
        for when in (day, day - timedelta(days=1)):
            db.add(DailyBar(symbol="TEST", trade_date=when, open_krw=1, high_krw=1, low_krw=1, close_krw=1, volume=1, turnover_krw=1))
        db.add(ThemeDay(theme_code="T", trade_date=day, slot="0930", name="테마", stock_count=1,
                        rising_count=1, falling_count=0, change_pct=1, source="test"))
        db.commit()
        import os
        path = tmp_path / "stockpilot-20261202.pgdump"
        path.write_bytes(b"test")
        os.utime(path, (moment.timestamp(), moment.timestamp()))
        monkeypatch.setattr(jobwatch.httpx, "get", lambda *a, **kw: httpx.Response(
            200, json={"status": "green"}, request=httpx.Request("GET", "http://test")))
        jobwatch.daily(db, moment, tmp_path)
        assert not db.scalars(select(Notification)).first()


def test_collector_finishes_remaining_jobs_after_failure(monkeypatch):
    db = Mock()
    monkeypatch.setattr(collect, "collect", lambda db: {"failed": 1})
    monkeypatch.setattr(collect, "check_watcher", lambda *args: False)
    monkeypatch.setattr(notify, "deliver", lambda *args: {})
    # Every job of run_jobs except the one under test. A job added to run_jobs must be added here too.
    for module in (collect.daily, collect.open_money, collect.cashflow, collect.series, collect.disclosures, collect.investors,
                   collect.intraday_supply, collect.themes):
        monkeypatch.setattr(module, "collect_due", lambda *args: 0)
    monkeypatch.setattr(collect.checks, "judge_due", lambda *args: 0)
    monkeypatch.setattr(collect.planner, "prune_skips", lambda *args: 0)
    assert not collect.run_jobs(db)
    monkeypatch.setattr(collect.themes, "collect_due", Mock(side_effect=ValueError("private detail")))
    last = Mock(return_value=0)
    monkeypatch.setattr(collect.investors, "collect_due", last)
    assert collect.run_jobs(db)
    last.assert_called_once()
    db.rollback.assert_called_once()


def test_every_unit_that_reports_its_failure_is_accepted():
    from pathlib import Path

    units = [p.stem.removeprefix("stockpilot-") for p in (Path(__file__).parents[2] / "deploy").glob("*.service") if "OnFailure=stockpilot-notify" in p.read_text()]
    assert units and set(units) <= set(jobwatch.SERVICES)
