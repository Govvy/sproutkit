"""Route contract checks (CONV-API-02/03/04/06)."""

import ast
import inspect
import re
import textwrap
from pathlib import Path

from fastapi import APIRouter, Response

# POST without 201 that are actions, not resource creates. Keyed by
# (method, path) with one reason each.
ACTION_ALLOWLIST: dict[tuple[str, str], str] = {
    ("post", "/api/v1/auth/2fa/backup-codes"): "returns codes, not a resource",
    ("post", "/api/v1/auth/2fa/disable"): "disables 2fa, returns 204",
    ("post", "/api/v1/auth/2fa/enable"): "enables 2fa, returns secret",
    ("post", "/api/v1/auth/2fa/login"): "second-factor login, returns tokens",
    ("post", "/api/v1/auth/2fa/setup"): "starts 2fa setup, returns secret",
    ("post", "/api/v1/auth/change-password"): "updates password, returns 204",
    ("post", "/api/v1/auth/forgot-password"): "sends mail, returns 202",
    ("post", "/api/v1/auth/login"): "session login, returns tokens",
    ("post", "/api/v1/auth/logout"): "ends session, returns 204",
    ("post", "/api/v1/auth/oauth/token"): "oauth exchange, returns tokens",
    ("post", "/api/v1/auth/refresh"): "rotates tokens, returns tokens",
    ("post", "/api/v1/auth/resend-verification"): "resends mail, returns 202",
    ("post", "/api/v1/auth/reset-password"): "sets password, returns message",
    ("post", "/api/v1/auth/verify-email"): "verifies mail, returns message",
    ("post", "/api/v1/invitations/accept"): "accepts invite, returns membership",
    ("post", "/api/v1/invitations/{invitation_id}/decline"): "declines invite, returns 200",
    ("post", "/api/v1/invitations/{invitation_id}/resend"): "resends invite, returns 200",
    ("post", "/api/v1/members/{membership_id}/reactivate"): "reactivates member, returns member",
    ("post", "/api/v1/members/{membership_id}/suspend"): "suspends member, returns member",
    ("post", "/api/v1/users/{user_id}/password"): "sets password, returns 204",
    ("post", "/api/v1/webhooks/deliveries/{delivery_id}/redeliver"): "queues redelivery",
    ("post", "/api/v1/workspaces/{workspace_id}/transfer"): "transfers ownership",
    ("post", "/api/v1/auth/set-password"): "sets password, returns 204",
    ("post", "/api/v1/members/{membership_id}/designate-support"): "marks support, returns member",
    ("post", "/api/v1/members/{membership_id}/undesignate-support"): "unmarks support",
    ("post", "/api/v1/storage/files/{file_id}/download-url"): "mints download url",
}

# Temporary allowlist for X-Total-Count without apply_query.
# TODO(#1826): migrate conversations list endpoints to apply_query.
XTC_ALLOWLIST: dict[tuple[str, str], str] = {
    ("get", "/api/v1/auth/oauth/identities"): "small list, no pagination",
    ("get", "/api/v1/members/support-users"): "small list, manual sort",
    ("get", "/api/v1/notifications/types"): "static types, no pagination",
    ("get", "/api/v1/demo/widgets"): "demo uses manual pagination",
    ("get", "/api/v1/conversations"): "TODO(#1826): migrate to apply_query",
    ("get", "/api/v1/conversations/{conversation_id}/messages"): "TODO(#1826): use apply_query",
}


def _iter_routes(routes, prefix=""):
    for entry in routes:
        inner = getattr(entry, "original_router", None)
        context = getattr(entry, "include_context", None)
        if inner is not None and context is not None:
            yield from _iter_routes(inner.routes, prefix + (context.prefix or ""))
        elif getattr(entry, "dependant", None) is not None and getattr(entry, "methods", None):
            yield prefix + entry.path, entry


def _source_of(endpoint) -> str:
    try:
        return inspect.getsource(endpoint)
    except (OSError, TypeError):
        return ""


API_DIR = Path(__file__).resolve().parents[1] / "src" / "api"


def _delete_failures(routes) -> list[str]:
    failures = []
    for path, route in _iter_routes(routes):
        for method in route.methods or []:
            if method != "DELETE":
                continue
            if route.status_code != 204:
                failures.append(f"{method} {path} declares {route.status_code}")
    return sorted(failures)


def test_delete_routes_declare_204(app):
    failures = _delete_failures(app.routes)
    assert not failures, "DELETE must declare 204:\n" + "\n".join(failures)


def test_delete_check_names_method_and_path():
    router = APIRouter()

    @router.delete("/demo")
    async def delete_demo():
        return None

    assert _delete_failures(router.routes) == ["DELETE /demo declares None"]


def _post_failures(routes) -> list[str]:
    failures = []
    for path, route in _iter_routes(routes):
        for method in route.methods or []:
            if method != "POST":
                continue
            if route.status_code == 201:
                continue
            if (method.lower(), path) in ACTION_ALLOWLIST:
                continue
            failures.append(f"{method} {path} declares {route.status_code}")
    return sorted(failures)


def test_post_creates_declare_201(app):
    failures = _post_failures(app.routes)
    assert not failures, "POST must declare 201 or be allowlisted:\n" + "\n".join(failures)


def test_post_check_names_method_and_path():
    router = APIRouter()

    @router.post("/widgets")
    async def create_widget():
        return None

    assert _post_failures(router.routes) == ["POST /widgets declares None"]


def _called_names(function) -> set[str]:
    """Names called in the function body; comments and strings do not count."""
    tree = ast.parse(textwrap.dedent(_source_of(function)))
    funcs = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    return {getattr(f, "id", None) or getattr(f, "attr", "") for f in funcs}


def _uses_apply_query(endpoint) -> bool:
    called = _called_names(endpoint)
    if "apply_query" in called:
        return True
    # One level of helpers defined in the route's own module.
    module = inspect.getmodule(endpoint)
    for name in called:
        helper = getattr(module, name, None)
        if inspect.isfunction(helper) and helper.__module__ == module.__name__:
            if "apply_query" in _called_names(helper):
                return True
    return False


def _list_failures(routes) -> list[str]:
    failures = []
    for path, route in _iter_routes(routes):
        src = _source_of(route.endpoint)
        if "X-Total-Count" not in src:
            continue
        if _uses_apply_query(route.endpoint):
            continue
        key = None
        for method in route.methods or []:
            candidate = (method.lower(), path)
            if candidate in XTC_ALLOWLIST:
                key = candidate
                break
        if key is not None:
            continue
        methods = ",".join(sorted(route.methods or []))
        failures.append(f"{methods} {path} sets X-Total-Count without apply_query")
    return sorted(failures)


def test_list_routes_use_shared_helper(app):
    failures = _list_failures(app.routes)
    assert not failures, "X-Total-Count requires apply_query:\n" + "\n".join(failures)


def test_list_check_names_method_and_path():
    router = APIRouter()

    @router.get("/demo")
    async def list_demo(response: Response):
        # apply_query named in a comment is not a call.
        response.headers["X-Total-Count"] = "0"
        return []

    assert _list_failures(router.routes) == ["GET /demo sets X-Total-Count without apply_query"]


def test_no_jsonresponse_for_errors():
    # Whole files, so a response built in a helper is caught too.
    failures = [
        f.name for f in (API_DIR / "routes").glob("*.py") if "JSONResponse" in f.read_text()
    ]
    assert not failures, f"no JSONResponse for errors: {failures}"


def test_no_isoformat_in_api():
    failures = [
        str(f.relative_to(API_DIR))
        for f in API_DIR.rglob("*.py")
        if re.search(r"\.isoformat\(", f.read_text())
    ]
    assert not failures, f"isoformat() in api: {failures}"
