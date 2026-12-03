"""A viewer sees its owner's data and can change nothing, whatever it sends."""
import os
import stat

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import viewers
from app.db import session_factory
from app.main import app
from app.models import User
from tests.test_accounts import KIS


def viewer_client(tmp_path, name="claude"):
    """Makes a viewer of `investor` and returns a second browser signed in as it, with the path of its password file."""
    path = str(tmp_path / "viewer.password")
    with session_factory()() as db:
        viewers.add(db, name, "investor", path)
    client = TestClient(app, base_url="http://testserver")
    made = client.post("/api/sessions", json={"username": name, "password": open(path).read().strip()})
    assert made.status_code == 201, made.text
    return client, made.json(), path


def test_viewer_reads_the_owners_screens_and_every_write_is_refused(signed_in, fake, tmp_path):
    account = signed_in.post("/api/accounts", json=KIS).json()["account_id"]
    group = signed_in.post("/api/watch-groups", json={"name": "후보"}).json()["group_id"]
    viewer, who, path = viewer_client(tmp_path)
    assert who == {"user_id": who["user_id"], "username": "claude", "role": "viewer", "can_read_audit": False, "viewing": "investor"}
    assert viewer.get("/api/sessions/current").json() == who
    assert signed_in.get("/api/sessions/current").json()["role"] == "owner"
    assert signed_in.get("/api/sessions/current").json()["can_read_audit"] is True
    for path_to_log in ("/api/audit", "/api/audit/1", "/api/audit/999"):
        denied = viewer.get(path_to_log)
        assert (denied.status_code, denied.json()["code"]) == (403, "audit_admin_required")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600

    # The same data the owner sees.
    for address in ("/api/accounts", "/api/portfolio", "/api/trading", "/api/assignments", "/api/strategies", "/api/backtests", "/api/watch-groups", "/api/notifications"):
        seen, own = viewer.get(address), signed_in.get(address)
        assert seen.status_code == 200 and seen.json() == own.json(), address
    assert [a["account_id"] for a in viewer.get("/api/accounts").json()["accounts"]] == [account]

    # Every write of the application, whatever its body. None reaches its handler or the broker.
    calls = len(fake.calls)
    writes = [(address, method.upper()) for address, methods in app.openapi()["paths"].items() for method in methods if method not in ("get", "head", "options")]
    assert len(writes) > 20
    for address, method in writes:
        if (method, address) in (("POST", "/api/sessions"), ("DELETE", "/api/sessions/current")):
            continue
        address = address.replace("{account_id}", account).replace("{group_id}", group).replace("{", "").replace("}", "")
        refused = viewer.request(method, address, json={})
        assert (refused.status_code, refused.json()["code"]) == (403, "read_only"), (method, address)
    assert len(fake.calls) == calls
    assert signed_in.get("/api/trading").json()["halted"] is True and len(signed_in.get("/api/watch-groups").json()["groups"]) == 1

    # Its logins stand in the owner's audit log under its name, and it can log out.
    logins = [e for e in signed_in.get("/api/audit?group=session").json()["events"] if e["viewer"]]
    assert [(e["action"], e["actor"], e["viewer"]) for e in logins] == [("session.log_in", "claude", "claude")]
    assert viewer.delete("/api/sessions/current").status_code == 204 and viewer.get("/api/accounts").status_code == 401


def test_removed_viewer_is_out_at_once_and_a_viewer_does_not_reopen_signup(signed_in, tmp_path):
    viewer, _, _ = viewer_client(tmp_path)
    assert viewer.get("/api/accounts").status_code == 200
    # A viewer logging in as the owner in the same browser is still let through to the login.
    assert viewer.post("/api/sessions", json={"username": "investor", "password": "wrong-password-here"}).status_code == 401
    with session_factory()() as db:
        viewers.remove(db, "claude")
        assert db.scalar(select(User).where(User.login_name == "claude")) is None
    assert viewer.get("/api/accounts").status_code == 401
    assert signed_in.get("/api/setup").json() == {"signup_open": False}
    events = signed_in.get("/api/audit").json()["events"]
    assert [(e["action"], e["actor"]) for e in events[:4]] == [
        ("viewer.remove", "서버 관리 명령"), ("session.log_in", "미인증 (입력 계정 investor)"),
        ("session.log_in", "claude"), ("viewer.add", "서버 관리 명령"),
    ]
