"""Keys of outside services: a key is tried at its service before it is stored, and never comes back."""
import json

import httpx
import pytest
from sqlalchemy import select

from app import external
from app.db import session_factory
from app.models import AuditEvent, ServiceKey

GOOD = "a1b2c3d4e5" * 4


@pytest.fixture
def dart():
    """A DART that knows one key. `state["status"]` forces an answer; `state["calls"]` counts."""
    state = {"status": None, "calls": 0, "down": False}

    def answer(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        assert request.url.path == "/api/list.json"
        if state["down"]:
            raise httpx.ConnectTimeout("no answer")
        status = state["status"] or ("013" if request.url.params["crtfc_key"] == GOOD else "010")
        return httpx.Response(200, json={"status": status, "message": "등록되지 않은 키입니다." if status == "010" else "정상"})

    external.transport = httpx.MockTransport(answer)
    yield state
    external.transport = None


def test_a_key_is_stored_only_after_dart_accepts_it(signed_in, fake, dart):
    first = signed_in.get("/api/settings/service-keys").json()["services"]
    assert [(s["provider"], s["name"], s["configured"], s["key_hint"]) for s in first] == [("dart", "DART 전자공시", False, None)]
    path = "/api/settings/service-keys/dart"
    # A key of the wrong shape is not sent to DART at all.
    wrong = signed_in.put(path, json={"api_key": "short"})
    assert (wrong.status_code, wrong.json()["code"], wrong.json()["field"]) == (422, "key_format", "api_key") and dart["calls"] == 0
    refused = signed_in.put(path, json={"api_key": "f" * 40})
    assert (refused.status_code, refused.json()["code"]) == (422, "key_refused") and refused.json()["detail"].startswith("DART 010")
    assert signed_in.get("/api/settings/service-keys").json()["services"][0]["configured"] is False
    saved = signed_in.put(path, json={"api_key": f"  {GOOD}  "})
    assert saved.status_code == 200 and saved.json()["key_hint"] == "••••" + GOOD[-4:] and saved.json()["verified_at"]
    assert GOOD not in saved.text and GOOD not in signed_in.get("/api/settings/service-keys").text
    with session_factory()() as db:
        row = db.scalar(select(ServiceKey))
        assert GOOD.encode() not in bytes(row.secret_ciphertext) and external.key_of(db, row.user_id, "dart") == GOOD
        events = db.scalars(select(AuditEvent).where(AuditEvent.action.like("service_key.%")).order_by(AuditEvent.audit_id)).all()
        assert [(e.action, e.reason_code) for e in events] == [("service_key.save", "added")] and GOOD not in json.dumps([e.changes for e in events])


def test_a_service_that_does_not_answer_leaves_the_stored_key(signed_in, fake, dart):
    path = "/api/settings/service-keys/dart"
    assert signed_in.post(path + "/checks").json()["code"] == "service_key_not_found"
    signed_in.put(path, json={"api_key": GOOD})
    dart["down"] = True
    down = signed_in.put(path, json={"api_key": "b" * 40})
    assert (down.status_code, down.json()["code"], down.json()["retryable"]) == (503, "service_unavailable", True)
    dart["down"], dart["status"] = False, "020"
    assert signed_in.post(path + "/checks").json()["code"] == "service_busy"
    dart["status"] = None
    assert signed_in.post(path + "/checks").json()["key_hint"] == "••••" + GOOD[-4:]
    assert signed_in.put("/api/settings/service-keys/naver", json={"api_key": GOOD}).json()["code"] == "service_not_found"
    assert signed_in.delete(path).status_code == 204 and signed_in.delete(path).status_code == 204
    assert signed_in.get("/api/settings/service-keys").json()["services"][0]["configured"] is False
