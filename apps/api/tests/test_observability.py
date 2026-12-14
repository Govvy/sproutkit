"""Issue #21: request IDs, metrics endpoint, retention cleanup."""

from __future__ import annotations

from httpx import Headers

from src import settings as settings_module
from src.core import metrics
from src.core.request_id import get_request_id
from tests.conftest import (
    auth_headers,
    create_workspace,
    register_user,
    run_job_via_scheduler,
    ws_headers,
)

METRICS_TOKEN = "test-metrics-token-1970"


def _set_metrics(
    monkeypatch, token: str | None = METRICS_TOKEN, environment: str | None = None
) -> None:
    monkeypatch.setattr(settings_module.settings, "metrics_token", token)
    if environment is not None:
        monkeypatch.setattr(settings_module.settings, "environment", environment)


def _metrics_headers(token: str = METRICS_TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_request_id_echoed_and_minted(app_client):
    resp = await app_client.get("/api/v1/healthz")
    assert resp.status_code == 200
    assert len(resp.headers["X-Request-ID"]) == 16

    resp = await app_client.get("/api/v1/healthz", headers={"X-Request-ID": "abc123"})
    assert resp.headers["X-Request-ID"] == "abc123"


async def test_request_id_default_outside_request():
    assert get_request_id() == "-"


async def test_request_id_rejects_unsafe_incoming(app_client):
    resp = await app_client.get("/api/v1/healthz", headers={"X-Request-ID": 'a"b\\c\ndef'})
    minted = resp.headers["X-Request-ID"]
    assert len(minted) == 16
    assert all(c in "0123456789abcdef" for c in minted)

    resp = await app_client.get("/api/v1/healthz", headers={"X-Request-ID": "x" * 65})
    assert len(resp.headers["X-Request-ID"]) == 16


async def test_metrics_endpoint_counts_requests(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    metrics.reset()
    await app_client.get("/api/v1/healthz")
    await app_client.get("/api/v1/healthz")
    resp = await app_client.get("/api/v1/metrics", headers=_metrics_headers())
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    assert "X-Request-ID" in resp.headers
    body = resp.text
    assert "# TYPE http_requests_total counter" in body
    assert 'http_requests_total{method="GET",path="/api/v1/healthz",status="200"} 2' in body


async def test_metrics_path_label_uses_route_template(app_client, monkeypatch):
    """Issue #73: parametrized paths must not leak raw ids into labels."""
    _set_metrics(monkeypatch)
    metrics.reset()
    tokens = await register_user(app_client, "metrics-tpl@example.com")
    ws = await create_workspace(app_client, tokens)
    wid = ws["id"]
    resp = await app_client.get(f"/api/v1/workspaces/{wid}", headers=ws_headers(tokens, wid))
    assert resp.status_code == 200, resp.text
    resp = await app_client.get("/api/v1/metrics", headers=_metrics_headers())
    body = resp.text
    assert (
        'http_requests_total{method="GET",path="/api/v1/workspaces/{workspace_id}",status="200"} 1'
        in body
    )
    assert wid not in body


async def test_metrics_unmatched_route_keeps_raw_path(app_client, monkeypatch):
    """Issue #73: unmatched (404) paths have no template — raw path is kept."""
    _set_metrics(monkeypatch)
    metrics.reset()
    resp = await app_client.get("/api/v1/no-such-route-xyz")
    assert resp.status_code == 404
    scrape = await app_client.get("/api/v1/metrics", headers=_metrics_headers())
    assert scrape.status_code == 200
    body = scrape.text
    assert 'path="/api/v1/no-such-route-xyz"' in body


async def test_metrics_requires_token_when_no_authorization(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    resp = await app_client.get("/api/v1/metrics")
    assert resp.status_code == 401
    assert resp.json()["code"] == "unauthorized"
    assert "http_requests_total" not in resp.text


async def test_metrics_rejects_wrong_token_and_wrong_case_token(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    for presented in ("wrong-token", METRICS_TOKEN.upper()):
        resp = await app_client.get("/api/v1/metrics", headers=_metrics_headers(presented))
        assert resp.status_code == 401, presented
        assert resp.json()["code"] == "unauthorized"
        assert "http_requests_total" not in resp.text


async def test_metrics_accepts_lowercase_bearer_scheme(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    resp = await app_client.get(
        "/api/v1/metrics", headers={"Authorization": f"bearer {METRICS_TOKEN}"}
    )
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]


async def test_metrics_rejects_malformed_authorization(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    malformed = [
        f"Token {METRICS_TOKEN}",
        "Basic dXNlcjpwYXNz",
        "Bearer",
        "Bearer ",
        "",
    ]
    for value in malformed:
        resp = await app_client.get("/api/v1/metrics", headers={"Authorization": value})
        assert resp.status_code == 401, value
        assert resp.json()["code"] == "unauthorized"
        assert "http_requests_total" not in resp.text


async def test_metrics_rejects_user_credential_instead_of_token(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    tokens = await register_user(app_client, "metrics-user-cred@example.com")
    resp = await app_client.get("/api/v1/metrics", headers=auth_headers(tokens))
    assert resp.status_code == 401
    assert resp.json()["code"] == "unauthorized"
    assert "http_requests_total" not in resp.text


async def test_metrics_token_required_in_development_when_configured(app_client, monkeypatch):
    _set_metrics(monkeypatch, environment="development")
    for headers in (None, _metrics_headers("wrong-token")):
        resp = await app_client.get("/api/v1/metrics", headers=headers)
        assert resp.status_code == 401
        assert resp.json()["code"] == "unauthorized"
        assert "http_requests_total" not in resp.text


async def test_metrics_open_in_development_when_token_unset(app_client, monkeypatch):
    _set_metrics(monkeypatch, token="", environment="development")
    resp = await app_client.get("/api/v1/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]


async def test_metrics_404_when_token_unset_outside_development(app_client, monkeypatch):
    _set_metrics(monkeypatch, token="", environment="production")
    for headers in (None, _metrics_headers("any-presented-token")):
        resp = await app_client.get("/api/v1/metrics", headers=headers)
        assert resp.status_code == 404
        assert resp.json()["code"] == "not_found"
        assert "http_requests_total" not in resp.text


async def test_metrics_whitespace_only_token_is_unset(app_client, monkeypatch):
    # AC-10 as amended by plan-check F2: whitespace-only counts as unset.
    for token in (" ", "  \t "):
        _set_metrics(monkeypatch, token=token, environment="development")
        resp = await app_client.get("/api/v1/metrics")
        assert resp.status_code == 200, repr(token)
        _set_metrics(monkeypatch, token=token, environment="production")
        resp = await app_client.get("/api/v1/metrics")
        assert resp.status_code == 404, repr(token)
        assert resp.json()["code"] == "not_found"


async def test_metrics_padded_token_is_used_as_is_not_stripped(app_client, monkeypatch):
    # F2 rule: only all-whitespace is unset; any other value is compared
    # exactly as configured, so a presented bare token does not match a
    # space-padded configured value (401, not the unset 404/200 path).
    _set_metrics(monkeypatch, token=f" {METRICS_TOKEN} ", environment="production")
    resp = await app_client.get("/api/v1/metrics", headers=_metrics_headers())
    assert resp.status_code == 401
    assert resp.json()["code"] == "unauthorized"


async def test_metrics_health_and_readyz_unaffected_by_token_guard(app_client, monkeypatch):
    _set_metrics(monkeypatch, environment="production")
    health = await app_client.get("/api/v1/healthz")
    assert health.status_code == 200
    ready = await app_client.get("/api/v1/readyz")
    assert ready.status_code in (200, 503)
    assert ready.status_code not in (401, 404)


async def test_metrics_rejects_overlong_and_non_ascii_authorization(app_client, monkeypatch):
    _set_metrics(monkeypatch)
    # Non-ASCII values go as raw bytes: httpx refuses str headers it cannot
    # ascii-encode before the request ever reaches the app.
    values = [
        "Bearer " + "x" * 10_000,
        b"Bearer caf\xe9-\xff",
        f"Bearer {METRICS_TOKEN}".encode() + b"\xe9",
    ]
    for value in values:
        resp = await app_client.get("/api/v1/metrics", headers={"Authorization": value})
        assert resp.status_code == 401, value[:40]
        assert "http_requests_total" not in resp.text


async def test_metrics_rejects_extra_token_after_credential(app_client, monkeypatch):
    # F1 pinned parser: exactly one credential token after the scheme.
    _set_metrics(monkeypatch)
    resp = await app_client.get(
        "/api/v1/metrics", headers={"Authorization": f"Bearer {METRICS_TOKEN} extra"}
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "unauthorized"
    assert "http_requests_total" not in resp.text


async def test_metrics_rejects_duplicate_authorization_headers(app_client, monkeypatch):
    # F1 pinned parser: more than one Authorization header is refused in
    # either order. Starlette's Headers.get returns only the first value,
    # so the guard counts the raw header list instead of trusting .get.
    _set_metrics(monkeypatch)
    for pair in (
        [("Authorization", "Bearer wrong-token"), ("Authorization", f"Bearer {METRICS_TOKEN}")],
        [("Authorization", f"Bearer {METRICS_TOKEN}"), ("Authorization", "Bearer wrong-token")],
    ):
        resp = await app_client.get("/api/v1/metrics", headers=Headers(pair))
        assert resp.status_code == 401, pair
        assert resp.json()["code"] == "unauthorized"
        assert "http_requests_total" not in resp.text


async def test_metrics_accepts_tab_and_multiple_space_separators(app_client, monkeypatch):
    # F1 pinned separator rule: any run of whitespace between scheme and
    # the single credential token (split() semantics).
    _set_metrics(monkeypatch)
    for value in (f"Bearer\t{METRICS_TOKEN}", f"Bearer   {METRICS_TOKEN}"):
        resp = await app_client.get("/api/v1/metrics", headers={"Authorization": value})
        assert resp.status_code == 200, repr(value)


async def test_metrics_render_empty_and_reset():
    metrics.reset()
    assert metrics.render_prometheus() == ""
    metrics.inc("job_runs_total", key="k", status="success")
    assert 'job_runs_total{key="k",status="success"} 1' in metrics.render_prometheus()
    metrics.reset()
    assert metrics.render_prometheus() == ""


def test_metrics_label_escaping():
    metrics.reset()
    metrics.inc("job_runs_total", key='a"b\\c', status="ok\nx")
    body = metrics.render_prometheus()
    assert 'key="a\\"b\\\\c"' in body
    assert 'status="ok\\nx"' in body
    metrics.reset()


def test_retention_settings_reject_negatives():
    import pydantic

    from src.settings import Settings

    try:
        Settings(jobs_log_retention_days=-1)
    except pydantic.ValidationError:
        pass
    else:
        raise AssertionError("negative jobs_log_retention_days accepted")
    try:
        Settings(audit_log_retention_days=-1)
    except pydantic.ValidationError:
        pass
    else:
        raise AssertionError("negative audit_log_retention_days accepted")


async def test_retention_cleanup_job_registered_and_runs(app_client, monkeypatch):
    import uuid
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from src import settings as settings_module
    from src.db.session import SessionFactory
    from src.jobs.registry import job_registry
    from src.models.core import Notification

    spec = job_registry.get("system.retention_cleanup")
    assert spec is not None and spec.scope == "global"

    # Old acknowledged notification is removed; unacknowledged is kept.
    monkeypatch.setattr(settings_module.settings, "notifications_retention_days", 90)

    old = datetime.now(UTC) - timedelta(days=400)
    uid, wid = str(uuid.uuid4()), str(uuid.uuid4())
    async with SessionFactory() as session:
        session.add(
            Notification(
                user_id=uid,
                workspace_id=wid,
                type="t",
                title="old-acked",
                created_at=old,
                acknowledged_at=old,
            )
        )
        session.add(
            Notification(
                user_id=uid,
                workspace_id=wid,
                type="t",
                title="old-unacked",
                created_at=old,
            )
        )
        await session.commit()

    run, messages = await run_job_via_scheduler("system.retention_cleanup")

    assert run.trigger == "scheduled"
    assert run.status == "success", run.error
    assert any("1 notification(s)" in m for m in messages), messages
    async with SessionFactory() as session:
        remaining = (await session.execute(select(Notification.title))).scalars().all()
    assert remaining == ["old-unacked"]


async def test_responses_carry_noindex_header(app_client):
    resp = await app_client.get("/api/v1/healthz")
    assert resp.headers["X-Robots-Tag"] == "noindex, nofollow"
