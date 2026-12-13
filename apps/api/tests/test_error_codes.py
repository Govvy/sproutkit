"""Every error body carries a stable `code` (#1962, docs/API_ERRORS.md)."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import StatementError

from src.api.errors import ApiError, CodedError, api_error
from tests.conftest import auth_headers, create_workspace, login, register_user, ws_headers


@pytest.fixture
async def raw_client(app):
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_api_error_body_has_detail_and_code(app, raw_client):
    @app.get("/__test__/api-error")
    async def _raise() -> None:
        raise ApiError(409, "slug taken", code="workspace_slug_taken", headers={"X-A": "1"})

    resp = await raw_client.get("/__test__/api-error")
    assert resp.status_code == 409
    assert resp.json() == {"detail": "slug taken", "code": "workspace_slug_taken"}
    assert resp.headers["X-A"] == "1"


async def test_plain_http_exception_gets_status_code(app, raw_client):
    """Adopter code written as HTTPException(status, detail) keeps working."""

    @app.get("/__test__/plain")
    async def _raise() -> None:
        raise HTTPException(404, "gizmo not found")

    resp = await raw_client.get("/__test__/plain")
    assert resp.json() == {"detail": "gizmo not found", "code": "not_found"}


async def test_coded_service_error_maps_through_api_error(app, raw_client):
    class GizmoError(CodedError):
        code = "gizmo_error"

    @app.get("/__test__/coded")
    async def _raise() -> None:
        try:
            raise GizmoError("gizmo is broken", code="gizmo_broken")
        except GizmoError as exc:
            raise api_error(400, exc) from None

    resp = await raw_client.get("/__test__/coded")
    assert resp.json() == {"detail": "gizmo is broken", "code": "gizmo_broken"}
    assert GizmoError("x").code == "gizmo_error"


async def test_validation_error_keeps_detail_list(app_client):
    resp = await app_client.post("/api/v1/auth/register", json={"email": "not-an-email"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "validation_error"
    assert isinstance(body["detail"], list) and body["detail"][0]["type"]


async def test_unknown_route_and_method_have_codes(app_client):
    missing = await app_client.get("/api/v1/no-such-route")
    assert missing.json() == {"detail": "Not Found", "code": "not_found"}
    wrong_method = await app_client.delete("/api/v1/auth/register")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["code"] == "method_not_allowed"


async def test_malformed_id_404_has_code(app_client):
    tokens = await register_user(app_client, "codes1@example.com")
    ws = await create_workspace(app_client, tokens)
    resp = await app_client.get(
        "/api/v1/conversations/not-a-uuid", headers=ws_headers(tokens, ws["id"])
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "not found", "code": "not_found"}


async def test_status_without_body_stays_empty(app, raw_client):
    @app.get("/__test__/not-modified")
    async def _raise() -> None:
        raise HTTPException(304)

    resp = await raw_client.get("/__test__/not-modified")
    assert resp.status_code == 304
    assert resp.content == b""


async def test_unhandled_error_is_json_500_with_code(app, raw_client):
    @app.get("/__test__/db-error-code")
    async def _boom() -> None:
        raise StatementError("x", "SELECT 1", {}, sqlite3.OperationalError("no such table"))

    resp = await raw_client.get("/__test__/db-error-code")
    assert resp.status_code == 500
    assert resp.json() == {"detail": "internal server error", "code": "internal_error"}


async def test_two_factor_challenge_keeps_its_code(app_client):
    """`2fa_required` predates this change; its value and detail object are kept."""
    from tests.test_auth_2fa_sessions import _enrol

    await register_user(app_client, "codes-2fa@example.com")
    tokens = await login(app_client, "codes-2fa@example.com")
    await _enrol(app_client, auth_headers(tokens))
    resp = await app_client.post(
        "/api/v1/auth/login", json={"email": "codes-2fa@example.com", "password": "Password123!"}
    )
    assert resp.status_code == 401
    body = resp.json()
    assert body["code"] == "2fa_required"
    assert body["detail"]["code"] == "2fa_required"
    assert set(body["detail"]) == {"code", "challenge_token"}


async def test_membership_and_credential_codes(app_client):
    owner = await register_user(app_client, "codes2@example.com")
    ws = await create_workspace(app_client, owner)
    stranger = await register_user(app_client, "codes3@example.com")
    resp = await app_client.get(
        f"/api/v1/workspaces/{ws['id']}", headers=ws_headers(stranger, ws["id"])
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "not_a_member"
    unauth = await app_client.get("/api/v1/auth/me")
    assert unauth.status_code == 401
    assert unauth.json()["code"] == "credentials_missing"


def _template_sources():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "src"
    for path in sorted(root.rglob("*.py")):
        # The project package belongs to the adopter (TEMPLATE_PATHS).
        if "project" in path.relative_to(root).parts:
            continue
        yield root, path


def test_template_raises_no_uncoded_http_exception():
    """AC-2: a template error raised without a code fails here.

    Template code raises ApiError (or a CodedError mapped by api_error); a bare
    HTTPException would fall back to the status-derived code, which is the
    compatibility path for adopter code, not for the template.
    """
    import ast

    offenders = []
    for root, path in _template_sources():
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", None))
                if name == "HTTPException":
                    offenders.append(f"{path.relative_to(root.parent)}:{node.lineno}")
    assert offenders == [], "raise ApiError(status, detail, code=...) instead:\n" + "\n".join(
        offenders
    )


def test_every_code_is_documented():
    """AC-4: every code literal in template code is listed in docs/API_ERRORS.md."""
    import ast
    import pathlib
    import re

    from src.api.errors import STATUS_CODES

    doc = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "API_ERRORS.md").read_text()
    documented = set(re.findall(r"^\| `([a-z0-9_]+)` \|", doc, re.M))
    used = set(STATUS_CODES.values()) | {"2fa_required"}
    for _, path in _template_sources():
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.keyword) and node.arg == "code":
                for const in ast.walk(node.value):
                    if isinstance(const, ast.Constant) and isinstance(const.value, str):
                        used.add(const.value)
            if isinstance(node, ast.ClassDef):
                for stmt in node.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and [getattr(t, "id", None) for t in stmt.targets] == ["code"]
                        and isinstance(stmt.value, ast.Constant)
                    ):
                        used.add(stmt.value.value)
    used.discard("error")
    assert sorted(used - documented) == [], "add these codes to docs/API_ERRORS.md"
