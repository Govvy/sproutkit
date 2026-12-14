"""Route contract checks (CONV-API-02/03/04/06)."""

import inspect
import re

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


def test_delete_routes_declare_204(app):
    failures = []
    for path, route in _iter_routes(app.routes):
        for method in route.methods or []:
            if method != "DELETE":
                continue
            if route.status_code != 204:
                failures.append(f"{method} {path} declares {route.status_code}")
    assert not failures, "DELETE must declare 204:\n" + "\n".join(sorted(failures))


def test_delete_check_names_method_and_path():
    # Synthetic negative: predicate must name method and path.
    method, path, status_code = "DELETE", "/api/v1/demo", 200
    assert status_code != 204
    msg = f"{method} {path} declares {status_code}"
    assert "/api/v1/demo" in msg and "DELETE" in msg


def test_post_creates_declare_201(app):
    failures = []
    for path, route in _iter_routes(app.routes):
        for method in route.methods or []:
            if method != "POST":
                continue
            if route.status_code == 201:
                continue
            if (method.lower(), path) in ACTION_ALLOWLIST:
                continue
            failures.append(f"{method} {path} declares {route.status_code}")
    assert not failures, "POST must declare 201 or be allowlisted:\n" + "\n".join(sorted(failures))


def test_post_check_names_method_and_path():
    method, path, status_code = "POST", "/api/v1/widgets", 200
    assert status_code != 201 and (method.lower(), path) not in ACTION_ALLOWLIST
    msg = f"{method} {path} declares {status_code}"
    assert "POST" in msg and "/api/v1/widgets" in msg


def _uses_apply_query(endpoint) -> bool:
    src = _source_of(endpoint)
    if "apply_query" in src:
        return True
    # One-level transitive: helper in same file that calls apply_query.
    try:
        module = inspect.getmodule(endpoint)
        if module is None:
            return False
        for helper_name in re.findall(r"_apply_\w+|_build_\w+", src):
            helper = getattr(module, helper_name, None)
            if helper and "apply_query" in _source_of(helper):
                return True
    except Exception:
        return False
    return False


def test_list_routes_use_shared_helper(app):
    failures = []
    for path, route in _iter_routes(app.routes):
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
    assert not failures, "X-Total-Count requires apply_query:\n" + "\n".join(sorted(failures))


def test_xtc_check_names_method_and_path():
    method, path = "GET", "/api/v1/demo"
    msg = f"{method} {path} sets X-Total-Count without apply_query"
    assert "GET" in msg and "/api/v1/demo" in msg


def test_no_jsonresponse_for_errors(app):
    failures = []
    for path, route in _iter_routes(app.routes):
        src = _source_of(route.endpoint)
        if "JSONResponse" in src:
            methods = ",".join(sorted(route.methods or []))
            failures.append(f"{methods} {path}")
    assert not failures, "no JSONResponse for errors:\n" + "\n".join(sorted(failures))


def test_no_isoformat_in_routes():
    import pathlib

    failures = []
    for f in pathlib.Path("src/api/routes").glob("*.py"):
        if "isoformat" in f.read_text():
            failures.append(f.name)
    # Also check endpoint sources via app introspection would duplicate;
    # file scan is the convention check.
    assert not failures, f"isoformat in routes: {failures}"
