"""Keys of outside services: a key is tried at its service before it is stored, and never comes back."""
import json

import httpx
import pytest
from sqlalchemy import select

from app import external
from app.db import session_factory
from app.models import AuditEvent, ServiceKey

GOOD = "a1b2c3d4e5" * 4


def others(request: httpx.Request, host: str) -> httpx.Response:
    """The other services know the key GOOD and refuse the rest the way each of them does."""
    sent = request.headers.get("authorization", "").removeprefix("Bearer ") or request.headers.get("x-api-key") or request.headers.get("x-goog-api-key") or request.url.params.get("token")
    if host == "api.anthropic.com":
        if sent != GOOD:
            return httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
        return httpx.Response(200, json={"data": [{"type": "model", "id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "created_at": "2026-08-01T00:00:00Z"},
                                                   {"type": "model", "id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5", "created_at": "2026-08-01T00:00:00Z"}], "has_more": False, "first_id": "claude-opus-5-5", "last_id": "claude-haiku-5-5"})
    if host == "api.openai.com":
        return httpx.Response(200, json={"data": [{"id": "gpt-5", "created": 2}, {"id": "text-embedding-3-small", "created": 3}, {"id": "gpt-4o", "created": 1}]}) if sent == GOOD else \
            httpx.Response(401, json={"error": {"message": f"Incorrect API key provided: {sent}."}})
    if host == "generativelanguage.googleapis.com":
        return httpx.Response(200, json={"models": [{"name": "models/gemini-2.5-pro", "displayName": "Gemini 2.5 Pro", "supportedGenerationMethods": ["generateContent"]},
                                                     {"name": "models/embedding-001", "displayName": "Embedding", "supportedGenerationMethods": ["embedContent"]}]}) if sent == GOOD else httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT"}})
    return httpx.Response(200, json={}) if sent == GOOD else httpx.Response(401, json={"error": "Invalid API key."})


@pytest.fixture
def dart():
    """A DART that knows one key. `state["status"]` forces an answer; `state["calls"]` counts."""
    state = {"status": None, "calls": 0, "down": False}

    def answer(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        host = request.url.host
        if host != "opendart.fss.or.kr":
            return others(request, host)
        assert request.url.path == "/api/list.json"
        if state["down"]:
            raise httpx.ConnectTimeout("no answer")
        status = state["status"] or ("013" if request.url.params["crtfc_key"] == GOOD else "010")
        return httpx.Response(200, json={"status": status, "message": "등록되지 않은 키입니다." if status == "010" else "정상"})

    import httpx2

    def for_anthropic(request):
        given = others(request, request.url.host)
        return httpx2.Response(given.status_code, json=json.loads(given.content))

    external.transport = httpx.MockTransport(answer)
    external.anthropic_transport = httpx2.MockTransport(for_anthropic)
    yield state
    external.transport = external.anthropic_transport = None


def test_a_key_is_stored_only_after_dart_accepts_it(signed_in, fake, dart):
    first = signed_in.get("/api/settings/service-keys").json()["services"]
    assert [(s["provider"], s["category"], s["configured"], s["key_hint"]) for s in first] == [("dart", "data", False, None), ("tavily", "data", False, None), ("finnhub", "data", False, None),
                                                                                              ("anthropic", "ai", False, None), ("openai", "ai", False, None), ("google", "ai", False, None)]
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


def test_every_service_checks_its_key_and_an_ai_is_chosen_from_the_models_of_a_stored_key(signed_in, fake, dart):
    for provider in ("tavily", "finnhub", "anthropic", "openai", "google"):
        path = f"/api/settings/service-keys/{provider}"
        refused = signed_in.put(path, json={"api_key": "wrong-key-123"})
        # What the service wrote is not passed on: OpenAI repeats the key in its refusal.
        assert (refused.status_code, refused.json()["code"]) == (422, "key_refused") and "wrong-key-123" not in refused.text, provider
        assert signed_in.put(path, json={"api_key": GOOD}).json()["configured"] is True, provider
    assert signed_in.get("/api/settings/service-keys/anthropic/models").json()["models"] == [{"id": "claude-opus-5-5", "name": "Claude Opus 5.5"}, {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5"}]
    # Only models that write text, newest first.
    assert [m["id"] for m in signed_in.get("/api/settings/service-keys/openai/models").json()["models"]] == ["gpt-5", "gpt-4o"]
    assert signed_in.get("/api/settings/service-keys/google/models").json()["models"] == [{"id": "gemini-2.5-pro", "name": "Gemini 2.5 Pro"}]
    assert signed_in.get("/api/settings/service-keys/tavily/models").json()["code"] == "not_a_language_model"
    assert signed_in.get("/api/settings/service-keys").json()["ai"] == {"provider": None, "model": None}
    assert signed_in.put("/api/settings/ai", json={"provider": "tavily", "model": "x"}).json()["code"] == "not_a_language_model"
    assert signed_in.put("/api/settings/ai", json={"provider": "anthropic"}).json()["code"] == "invalid_input"
    chosen = signed_in.put("/api/settings/ai", json={"provider": "anthropic", "model": "claude-opus-5-5"})
    assert chosen.json() == {"provider": "anthropic", "model": "claude-opus-5-5"} and signed_in.get("/api/settings/service-keys").json()["ai"] == chosen.json()
    # Without its key the choice is gone, and a service without a key can not be chosen.
    signed_in.delete("/api/settings/service-keys/anthropic")
    assert signed_in.get("/api/settings/service-keys").json()["ai"] == {"provider": None, "model": None}
    assert signed_in.put("/api/settings/ai", json={"provider": "anthropic", "model": "claude-opus-5-5"}).json()["code"] == "service_key_not_found"
    assert signed_in.put("/api/settings/ai", json={}).json() == {"provider": None, "model": None}
