"""The weekly goal and the pass criteria the investor saves."""
from sqlalchemy import select

from app.backtest import service
from app.db import session_factory
from app.models import AuditEvent


def test_weekly_goal_is_saved_cleared_and_shown_on_the_dashboard(signed_in, fake):
    assert signed_in.get("/api/settings/goal").json() == {"weekly_goal_pct": None}
    assert signed_in.get("/api/dashboard").json()["week"]["goal_pct"] is None
    assert signed_in.put("/api/settings/goal", json={"weekly_goal_pct": 3.5}).json() == {"weekly_goal_pct": 3.5}
    assert signed_in.get("/api/dashboard").json()["week"]["goal_pct"] == 3.5
    for wrong in (0, -1, 100.5, "많이"):
        refused = signed_in.put("/api/settings/goal", json={"weekly_goal_pct": wrong})
        assert refused.status_code == 422 and refused.json()["field"] == "weekly_goal_pct"
    assert signed_in.put("/api/settings/goal", json={"weekly_goal_pct": None}).json() == {"weekly_goal_pct": None}
    with session_factory()() as db:
        changes = [e.changes for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "user.goal").order_by(AuditEvent.audit_id))]
    assert changes == [{"weekly_goal_pct": [None, 3.5]}, {"weekly_goal_pct": [3.5, None]}]


def test_saved_criteria_start_every_later_backtest_and_can_be_reset(signed_in, fake):
    first = signed_in.get("/api/settings/criteria").json()
    assert first == {"criteria": service.CRITERIA, "defaults": service.CRITERIA, "custom": False}
    mine = {"min_trades": 50, "min_return_pct": 1.0, "min_profit_factor": 1.3, "max_drawdown_pct": 8.0}
    saved = signed_in.put("/api/settings/criteria", json=mine).json()
    assert saved["criteria"] == mine and saved["custom"] is True and saved["defaults"] == service.CRITERIA
    # The backtest form starts from the saved numbers.
    assert signed_in.get("/api/strategies").json()["criteria"] == mine
    assert signed_in.put("/api/settings/criteria", json={**mine, "max_drawdown_pct": 0}).json()["field"] == "max_drawdown_pct"
    assert signed_in.put("/api/settings/criteria", json={"min_trades": 50}).status_code == 422
    assert signed_in.delete("/api/settings/criteria").json() == first
    with session_factory()() as db:
        changes = [e.changes for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "user.criteria").order_by(AuditEvent.audit_id))]
    assert changes[0] == {"min_trades": [30, 50], "min_return_pct": [0.0, 1.0], "min_profit_factor": [1.1, 1.3], "max_drawdown_pct": [10.0, 8.0]}
    assert changes[1]["min_trades"] == [50, 30]
