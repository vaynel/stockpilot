"""The audit log over the API: an investor finds when a switch was turned and what a limit was changed from."""
from app.db import session_factory
from app.models import AuditEvent
from tests.test_accounts import KIS


def test_audit_lists_own_records_newest_first_with_before_and_after(signed_in, fake):
    account = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    signed_in.put(f"/api/accounts/{account}/trading", json={"auto_enabled": False, "max_order_krw": 300000})
    signed_in.put(f"/api/accounts/{account}/trading", json={"auto_enabled": True, "max_order_krw": 500000, "daily_loss_limit_krw": 50000})
    signed_in.put("/api/trading/control", json={"halted": False})
    listed = signed_in.get("/api/audit").json()
    assert [e["action"] for e in listed["events"]] == ["trading.resume", "trading.account_on", "trading.account_off", "account.connect", "user.sign_up"]
    assert listed["next_before"] is None
    on = listed["events"][1]
    assert (on["account_alias"], on["outcome"]) == ("한투 계좌", "succeeded")
    assert all(e["actor"] == "investor" for e in listed["events"])
    assert on["changes"] == {"auto_enabled": [False, True], "max_order_krw": ["300000", "500000"], "daily_loss_limit_krw": [None, "50000"]}
    assert signed_in.get(f"/api/audit/{on['audit_id']}").json() == on
    connected = signed_in.get("/api/audit?group=account").json()["events"]
    assert [e["action"] for e in connected] == ["account.connect"] and connected[0]["changes"]["broker"] == [None, "kis"]
    assert signed_in.get("/api/audit?group=nonsense").status_code == 422
    # Nothing of the key the account was connected with is in the log.
    assert KIS["app_key"] not in signed_in.get("/api/audit").text and KIS["app_secret"] not in signed_in.get("/api/audit").text


def test_audit_pages_and_hides_other_owners(signed_in):
    with session_factory()() as db:
        for i in range(60):
            db.add(AuditEvent(event_key=f"k{i}", request_id=f"k{i}", owner_user_id=1, actor_type="user", actor_id="1", action="session.log_in", target_type="session", outcome="succeeded"))
        db.add(AuditEvent(event_key="other", request_id="other", owner_user_id=None, actor_type="anonymous", action="session.log_in", target_type="session", outcome="failed"))
        db.commit()
        other = db.query(AuditEvent).filter_by(event_key="other").one().audit_id
    first = signed_in.get("/api/audit").json()
    assert len(first["events"]) == 50 and first["next_before"] == first["events"][-1]["audit_id"]
    second = signed_in.get("/api/audit?before=" + first["next_before"]).json()
    assert len(second["events"]) == 11 and second["next_before"] is None
    assert not {e["audit_id"] for e in first["events"]} & {e["audit_id"] for e in second["events"]}
    assert signed_in.get(f"/api/audit/{other}").status_code == 404


def test_audit_requires_an_explicit_admin_grant(signed_in, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings(), "audit_admin_user_ids", set())
    assert signed_in.get("/api/sessions/current").json()["can_read_audit"] is False
    for url in ("/api/audit", "/api/audit/1"):
        assert signed_in.get(url).status_code == 403
    signed_in.delete("/api/sessions/current")
    for url in ("/api/audit", "/api/audit/1"):
        assert signed_in.get(url).status_code == 401
