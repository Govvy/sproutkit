"""Issue #21: request IDs, metrics endpoint, retention cleanup."""

from __future__ import annotations

from src.core import metrics
from src.core.request_id import get_request_id
from tests.conftest import create_workspace, register_user, run_job_via_scheduler, ws_headers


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


async def test_metrics_endpoint_counts_requests(app_client):
    metrics.reset()
    await app_client.get("/api/v1/healthz")
    await app_client.get("/api/v1/healthz")
    resp = await app_client.get("/api/v1/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    assert "X-Request-ID" in resp.headers
    body = resp.text
    assert "# TYPE http_requests_total counter" in body
    assert 'http_requests_total{method="GET",path="/api/v1/healthz",status="200"} 2' in body


async def test_metrics_path_label_uses_route_template(app_client):
    """Issue #73: parametrized paths must not leak raw ids into labels."""
    metrics.reset()
    tokens = await register_user(app_client, "metrics-tpl@example.com")
    ws = await create_workspace(app_client, tokens)
    wid = ws["id"]
    resp = await app_client.get(f"/api/v1/workspaces/{wid}", headers=ws_headers(tokens, wid))
    assert resp.status_code == 200, resp.text
    resp = await app_client.get("/api/v1/metrics")
    body = resp.text
    assert (
        'http_requests_total{method="GET",path="/api/v1/workspaces/{workspace_id}",status="200"} 1'
        in body
    )
    assert wid not in body


async def test_metrics_unmatched_route_keeps_raw_path(app_client):
    """Issue #73: unmatched (404) paths have no template — raw path is kept."""
    metrics.reset()
    resp = await app_client.get("/api/v1/no-such-route-xyz")
    assert resp.status_code == 404
    body = (await app_client.get("/api/v1/metrics")).text
    assert 'path="/api/v1/no-such-route-xyz"' in body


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
