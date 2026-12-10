"""The OpenAPI document that Swagger shows: every route is described, and the page needs the login."""
from app import apidoc
from app.main import app


def operations():
    return [(f"{method.upper()} {path[4:]}", op) for path, by in app.openapi()["paths"].items() for method, op in by.items()]


def test_every_route_has_its_text_group_and_answers():
    found = operations()
    assert sorted(key for key, _ in found) == sorted(apidoc.R), "a route was added or removed without its text in app/apidoc.py"
    groups = {title for title, _ in apidoc.GROUPS}
    for key, op in found:
        assert op["summary"] and op["description"] and set(op["tags"]) <= groups, key
        success = next(v for code, v in op["responses"].items() if code.startswith("2"))
        assert success["description"] == apidoc.R[key][1], key
        assert ("security" in op) == (key not in apidoc.OPEN), key
        for code, answer in op["responses"].items():
            if code[0] in "45":
                assert answer["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/Error"}, key


def test_errors_of_helpers_are_listed():
    op = dict(operations())["POST /assignments"]
    assert "`version_not_passed`" in op["responses"]["422"]["description"] and "`wide_not_supported`" in op["responses"]["422"]["description"]
    assert op["responses"]["409"]["description"] == "`assignment_exists`, `strategy_archived`" and "`account_not_found`" in op["responses"]["404"]["description"]
    # A read can not be refused as a write, and a route without input can not have a wrong input.
    listed = dict(operations())["GET /assignments"]["responses"]
    assert "403" not in listed and "422" not in listed and "401" in listed


def test_a_new_route_declares_its_answer_as_a_schema():
    """Routes that answer with a plain dict are the ones listed in apidoc.UNTYPED. The list may only get shorter."""
    untyped = {key for key, op in operations() if "204" not in op["responses"]
               and not any(body.get("schema") for code, answer in op["responses"].items() if code.startswith("2") for body in answer.get("content", {}).values())}
    assert untyped <= apidoc.UNTYPED, f"declare a response model for {sorted(untyped - apidoc.UNTYPED)}"
    assert apidoc.UNTYPED <= untyped, f"these have a response model now, take them off the list: {sorted(apidoc.UNTYPED - untyped)}"


def test_the_document_and_its_page_need_the_login(client, signed_in):
    assert client.get("/api/docs/static/swagger-ui-bundle.js").status_code == 200
    page = signed_in.get("/api/docs")
    assert page.status_code == 200 and "/api/docs/static/init.js" in page.text and "<script>" not in page.text
    spec = signed_in.get("/api/openapi.json").json()
    assert spec["openapi"].startswith("3.") and spec["components"]["securitySchemes"]["session"]["in"] == "cookie"
    for path in ("/api/audit", "/api/audit/{audit_id}"):
        assert spec["paths"][path]["get"]["responses"]["403"]["description"] == "`audit_admin_required`"
    assert "/api/docs" not in spec["paths"] and "/api/openapi.json" not in spec["paths"]
    signed_in.delete("/api/sessions/current")
    assert client.get("/api/docs").status_code == 401 and client.get("/api/openapi.json").status_code == 401


def test_health_checks_the_database_and_returns_a_public_error(client, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from app import main

    assert client.get("/api/health").json() == {"status": "ok"}

    def unavailable():
        raise OperationalError("private query", {}, RuntimeError("private cause"))

    monkeypatch.setattr(main, "health_engine", unavailable)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"code": "service_unavailable", "field": None, "retryable": True}
    assert "503" in dict(operations())["GET /health"]["responses"]
