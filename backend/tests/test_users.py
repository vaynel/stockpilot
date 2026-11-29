from sqlalchemy import select

from app.db import session_factory
from app.models import AuditEvent, LoginSession, User


def test_first_user_signs_up_and_is_signed_in(client):
    assert client.get("/api/setup").json() == {"signup_open": True}
    assert client.get("/api/sessions/current").status_code == 401
    made = client.post("/api/users", json={"username": "Investor", "password": "long-enough-password"})
    assert made.status_code == 201 and made.json()["username"] == "investor"
    cookie = made.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert client.get("/api/sessions/current").json()["username"] == "investor"
    with session_factory()() as db:
        stored = db.scalar(select(User))
        assert stored.password_hash.startswith("$argon2") and "long-enough-password" not in stored.password_hash
        # The cookie value itself is not in the database, only its hash.
        token = client.cookies["stockpilot_session"]
        assert all(token.encode() != s.session_key_hash for s in db.scalars(select(LoginSession)))


def test_sign_up_closes_after_the_first_user(signed_in):
    assert signed_in.get("/api/setup").json() == {"signup_open": False}
    again = signed_in.post("/api/users", json={"username": "second", "password": "long-enough-password"})
    assert again.status_code == 403 and again.json() == {"code": "signup_closed", "field": None, "retryable": False}


def test_sign_up_rejects_weak_input(client):
    assert client.post("/api/users", json={"username": "ab", "password": "long-enough-password"}).json()["field"] == "username"
    short = client.post("/api/users", json={"username": "investor", "password": "short"})
    assert short.status_code == 422 and short.json()["code"] == "password_too_short"
    assert client.post("/api/users", json={"username": "investor"}).json() == {"code": "invalid_input", "field": "password", "retryable": False}


def test_log_in_log_out(signed_in):
    assert signed_in.delete("/api/sessions/current").status_code == 204
    assert signed_in.get("/api/sessions/current").status_code == 401
    wrong = signed_in.post("/api/sessions", json={"username": "investor", "password": "wrong-password"})
    unknown = signed_in.post("/api/sessions", json={"username": "nobody", "password": "wrong-password"})
    # A wrong password and an unknown name are the same answer.
    assert wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json() == {"code": "authentication_failed", "field": None, "retryable": False}
    assert signed_in.post("/api/sessions", json={"username": "investor", "password": "long-enough-password"}).status_code == 201
    old = signed_in.cookies["stockpilot_session"]
    signed_in.delete("/api/sessions/current")
    # A logged-out token stays dead even if the browser sends it again.
    signed_in.cookies.set("stockpilot_session", old)
    assert signed_in.get("/api/sessions/current").status_code == 401
    with session_factory()() as db:
        actions = [(e.action, e.outcome) for e in db.scalars(select(AuditEvent).order_by(AuditEvent.audit_id))]
    assert ("session.log_in", "failed") in actions and ("session.log_out", "succeeded") in actions


def test_repeated_failures_lock_the_name(signed_in):
    signed_in.delete("/api/sessions/current")
    for _ in range(5):
        assert signed_in.post("/api/sessions", json={"username": "investor", "password": "wrong-password"}).status_code == 401
    locked = signed_in.post("/api/sessions", json={"username": "investor", "password": "long-enough-password"})
    assert locked.status_code == 429 and locked.json()["code"] == "too_many_attempts"


def test_write_from_another_site_is_refused(signed_in):
    refused = signed_in.delete("/api/sessions/current", headers={"origin": "http://evil.example"})
    assert refused.status_code == 403 and refused.json()["code"] == "cross_site_request"
    assert signed_in.get("/api/sessions/current").status_code == 200
    assert signed_in.delete("/api/sessions/current", headers={"origin": "http://testserver"}).status_code == 204
