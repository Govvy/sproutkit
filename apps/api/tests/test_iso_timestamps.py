"""Every datetime the API serializes for a client carries a UTC offset (#489).

A naive ISO string makes `new Date(...)` parse as local time in the browser, so a
row renders at a different wall clock than the instant the server stored.
"""

from __future__ import annotations

import ast
import asyncio
import csv
import io
import logging
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from src.core.dates import iso_or_none
from src.db.session import SessionFactory
from src.events.subjects import Subjects
from src.jobs.registry import JobSpec, job_registry
from src.models.api_key import ApiKey
from src.models.core import Notification
from src.models.webhook import WebhookDelivery
from tests.conftest import (
    auth_headers,
    create_workspace,
    register_user,
    wait_for_audit_action,
    ws_headers,
)

SRC = Path(__file__).resolve().parents[1] / "src"

ISO_PREFIX = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
ISO_OFFSET = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$")

# A receiver is fine when it already carries an offset. `p.date_of_birth` is a
# `Date` column with none to give.
OK_CALL = re.compile(r"^(?:ensure_utc\(|now_utc\(|datetime\.now\(UTC\))")
# Pinned to (path, receiver) so an exemption applies to the site that
# justified it and to nothing else — a line insert above it stays green,
# while a rename or deletion matches zero sites and still fails the guard.
OK_SITE = {
    ("services/serializers.py", "p.date_of_birth"),
}


def assert_offset_aware(payload, where="$") -> None:
    """Fail on any ISO timestamp string in `payload` that carries no offset."""
    if isinstance(payload, dict):
        for key, value in payload.items():
            assert_offset_aware(value, f"{where}.{key}")
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            assert_offset_aware(value, f"{where}[{index}]")
    elif isinstance(payload, str) and ISO_PREFIX.match(payload):
        assert ISO_OFFSET.match(payload), f"{where} has no UTC offset: {payload}"


def timestamp_fields(payload, path="") -> set[str]:
    """Dotted path of every field holding an ISO timestamp; list indexes are dropped."""
    if isinstance(payload, dict):
        children = [(f"{path}.{key}" if path else key, value) for key, value in payload.items()]
    elif isinstance(payload, list):
        children = [(path, value) for value in payload]
    else:
        return {path} if isinstance(payload, str) and ISO_PREFIX.match(payload) else set()
    return set().union(*(timestamp_fields(value, child) for child, value in children))


def assert_all_offset_aware(payload, where: str, expected: set[str]) -> None:
    """`expected` fields must hold a timestamp: a null or an empty list checks nothing."""
    assert_offset_aware(payload, where)
    missing = expected - timestamp_fields(payload)
    assert not missing, f"{where} never returned a timestamp in {sorted(missing)}"


# --------------------------------------------------------------------- the helper


def test_iso_or_none_attaches_utc_to_a_naive_value():
    assert iso_or_none(datetime(2027, 1, 1)) == "2027-01-01T00:00:00+00:00"


def test_iso_or_none_normalizes_an_aware_value_to_utc():
    assert iso_or_none(datetime(2027, 1, 1, 9, tzinfo=timezone(timedelta(hours=9)))) == (
        "2027-01-01T00:00:00+00:00"
    )


def test_iso_or_none_passes_none_through():
    assert iso_or_none(None) is None


# --------------------------------------------------------------------- the guard


def test_no_bare_isoformat_on_a_datetime_remains():
    """A `grep` count drifts as other PRs land; this fails the moment one is added.

    Covers the `.isoformat()` shape only. A Pydantic `response_model` serializes
    a naive datetime with no call to inspect, so the HTTP tests below are what
    catch that class.
    """
    offenders = []
    exempted = set()
    matches = 0
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                not isinstance(node, ast.Call)
                or not isinstance(node.func, ast.Attribute)
                or node.func.attr != "isoformat"
            ):
                continue
            receiver = ast.unparse(node.func.value)
            if OK_CALL.match(receiver):
                continue
            site = (rel, receiver)
            if site in OK_SITE:
                exempted.add(site)
                matches += 1
                continue
            offenders.append(f"{rel}:{node.lineno} {receiver}")
    assert offenders == []
    assert exempted == OK_SITE, f"exemptions that match no site: {OK_SITE - exempted}"
    assert matches == 1, f"exemption must match exactly one site, matched {matches}"


# --------------------------------------------------------------------- HTTP level


@job_registry.register(
    JobSpec(
        key="iso.probe",
        name="Offset probe (test)",
        description="Does nothing, so a run and its logs exist to serialize.",
        scope="workspace",
        schedule="0 5 * * *",
        params_schema={},
        default_enabled=False,
        missed_policy="single",
        timeout_seconds=30,
    )
)
async def _probe(ctx) -> None:
    logging.getLogger(__name__).info("one line, so the run has a log entry to serialize")


async def _owner_workspace(client, email: str):
    """Owner tokens, their workspace, and workspace-scoped headers."""
    owner = await register_user(client, email)
    ws = await create_workspace(client, owner, name=f"WS {email.split('@')[0]}")
    return owner, ws, ws_headers(owner, ws["id"])


async def _joined_member(client, owner, ws, email: str) -> dict:
    """Invite `email`, register it, accept: the user id a conversation needs."""
    headers = ws_headers(owner, ws["id"])
    roles = (await client.get("/api/v1/roles", headers=headers)).json()
    viewer = next(r for r in roles if r["name"] == "viewer")
    invite = await client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": viewer["id"]},
        headers=headers,
    )
    assert invite.status_code == 201, invite.text
    tokens = await register_user(client, email)
    accepted = await client.post(
        "/api/v1/invitations/accept",
        params={"token": invite.json()["token"]},
        headers=auth_headers(tokens),
    )
    assert accepted.status_code == 200, accepted.text
    me = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    return me.json()


async def _provisioned_job(client, headers) -> dict:
    """The probe's definition, provisioned by the workspaces.created workflow."""
    for _ in range(50):
        jobs = (await client.get("/api/v1/jobs", headers=headers)).json()
        for job in jobs:
            if job["key"] == "iso.probe":
                return job
        await asyncio.sleep(0.1)
    raise AssertionError("iso.probe was never provisioned into the workspace")


async def _seed_acknowledged_notification_and_revoked_key(user_id: str, workspace_id: str) -> None:
    """One row of each, with every nullable timestamp set."""
    now = datetime.now(UTC)
    async with SessionFactory() as session:
        session.add_all(
            [
                Notification(
                    user_id=user_id,
                    workspace_id=workspace_id,
                    type="workspace_invitation",
                    title="Probe",
                    payload={},
                    acknowledged_at=now,
                ),
                ApiKey(
                    workspace_id=workspace_id,
                    created_by_user_id=user_id,
                    name="probe",
                    key_prefix="probe",
                    key_hash="probe",
                    permissions=[],
                    usage_window_start=now,
                    last_used_at=now,
                    expires_at=now,
                    revoked_at=now,
                ),
            ]
        )
        await session.commit()


async def _assert_endpoint(client, method, url, headers, expected, body=None) -> None:
    resp = await client.request(method, url, json=body, headers=headers)
    assert resp.status_code == 200, (url, resp.text)
    assert_all_offset_aware(resp.json(), url, expected)


async def test_workspace_families_carry_an_offset(app_client):
    """Workspaces, members, roles, invitations, notifications, keys, profile, admin, audit."""
    client = app_client
    owner, ws, headers = await _owner_workspace(client, "root@example.com")  # SUPERADMIN_EMAIL
    await _joined_member(client, owner, ws, "new@example.com")  # an accepted invitation
    me = (await client.get("/api/v1/auth/me", headers=auth_headers(owner))).json()
    await _seed_acknowledged_notification_and_revoked_key(me["id"], ws["id"])
    # Written by the bus, so it can land after the request that caused it returns.
    await wait_for_audit_action(ws["id"], "workspace.created")

    for url, expected in {
        "/api/v1/workspaces": {"created_at", "joined_at"},
        f"/api/v1/workspaces/{ws['id']}": {"created_at"},
        "/api/v1/members": {"joined_at"},
        "/api/v1/roles": {"created_at"},
        "/api/v1/invitations": {"expires_at", "accepted_at", "created_at"},
        "/api/v1/notifications": {"acknowledged_at", "created_at"},
        "/api/v1/api-keys": {
            "usage_window_start",
            "last_used_at",
            "expires_at",
            "revoked_at",
            "created_at",
        },
        "/api/v1/me/profile": {"created_at", "updated_at"},
        "/api/v1/audit": {"created_at"},
        "/api/v1/admin/users": {"created_at"},
        "/api/v1/admin/workspaces": {"created_at"},
        "/api/v1/admin/audit": {"created_at"},
    }.items():
        await _assert_endpoint(client, "get", url, headers, expected)

    # Session-scoped, so these take a session token rather than workspace headers.
    # `revoked_at` is always null here: the route filters revoked sessions out.
    await _assert_endpoint(
        client, "get", "/api/v1/auth/sessions", auth_headers(owner), {"created_at", "expires_at"}
    )
    await _assert_endpoint(
        client,
        "get",
        "/api/v1/me/export",
        auth_headers(owner),
        {"exported_at", "profile.created_at", "profile.updated_at", "workspaces.joined_at"},
    )


async def test_conversation_families_carry_an_offset(app_client):
    client = app_client
    owner, ws, headers = await _owner_workspace(client, "iso-conv@example.com")
    other = await _joined_member(client, owner, ws, "iso-peer@example.com")
    conv = await client.post(
        "/api/v1/conversations",
        json={
            "title": "Kickoff",
            "participant_user_ids": [other["id"]],
            "initial_message": "hello",
        },
        headers=headers,
    )
    assert conv.status_code == 201, conv.text
    conv_id = conv.json()["id"]

    listed = {"created_at", "updated_at", "last_message_at"}
    one = f"/api/v1/conversations/{conv_id}"
    for method, url, expected, body in (
        ("get", "/api/v1/conversations", listed, None),
        ("get", one, listed, None),
        ("get", f"{one}/messages", {"created_at", "updated_at"}, None),
        ("patch", f"{one}/read", {"last_read_at"}, {}),
        # Marking unread clears the only timestamp it returns.
        ("patch", f"{one}/unread", set(), {}),
        ("patch", f"{one}/archive", {"archived_at"}, {"archived": True}),
    ):
        await _assert_endpoint(client, method, url, headers, expected, body)


async def test_job_and_webhook_families_carry_an_offset(app_client):
    client = app_client
    _, ws, headers = await _owner_workspace(client, "root@example.com")  # SUPERADMIN_EMAIL

    job = await _provisioned_job(client, headers)

    started = await client.post(f"/api/v1/jobs/{job['id']}/execute", json={}, headers=headers)
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]
    for _ in range(100):
        run = (await client.get(f"/api/v1/jobs/runs/{run_id}", headers=headers)).json()
        if run["status"] in ("success", "failed", "timed_out"):
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError(f"run {run_id} never settled: {run.get('status')}")

    subscription = await client.post(
        "/api/v1/webhooks/subscriptions",
        json={"url": "https://example.com/hook", "events": ["member.joined"]},
        headers=headers,
    )
    assert subscription.status_code == 201, subscription.text
    async with SessionFactory() as session:
        session.add(
            WebhookDelivery(
                subscription_id=subscription.json()["id"],
                workspace_id=ws["id"],
                event_type="member.joined",
                subject=Subjects.WORKSPACE_MEMBER_JOINED,
                payload={"event": "member.joined"},
                next_retry_at=datetime.now(UTC),
                last_attempt_at=datetime.now(UTC),
            )
        )
        await session.commit()

    definition = {"next_run_at", "last_run_at", "created_at", "updated_at"}
    run = {"scheduled_at", "started_at", "finished_at", "created_at"}
    for url, expected in {
        "/api/v1/jobs": definition,
        # Disabled, so it has no next run.
        f"/api/v1/jobs/{job['id']}": definition - {"next_run_at"},
        f"/api/v1/jobs/{job['id']}/runs": run,
        # No global job has run in this test.
        "/api/v1/jobs/global": definition - {"last_run_at"},
        f"/api/v1/jobs/runs/{run_id}": run,
        f"/api/v1/jobs/runs/{run_id}/logs": {"ts"},
        "/api/v1/webhooks/subscriptions": {"created_at", "updated_at"},
        "/api/v1/webhooks/deliveries": {
            "next_retry_at",
            "last_attempt_at",
            "created_at",
            "updated_at",
        },
    }.items():
        await _assert_endpoint(client, "get", url, headers, expected)


async def test_export_json_and_csv_carry_an_offset(app_client):
    """CSV has no offset column, so the cell itself has to name the offset."""
    client = app_client
    owner, ws, headers = await _owner_workspace(client, "iso-export@example.com")
    other = await _joined_member(client, owner, ws, "csv@example.com")
    me = (await client.get("/api/v1/auth/me", headers=auth_headers(owner))).json()
    await _seed_acknowledged_notification_and_revoked_key(me["id"], ws["id"])
    conv = await client.post(
        "/api/v1/conversations",
        json={
            "title": "Kickoff",
            "participant_user_ids": [other["id"]],
            "initial_message": "hello",
        },
        headers=headers,
    )
    assert conv.status_code == 201, conv.text
    # Both are written by the bus after the request that caused them returns.
    await wait_for_audit_action(ws["id"], "workspace.created")
    await _provisioned_job(client, headers)

    per_resource = {
        "members": {"joined_at"},
        "invitations": {"expires_at", "created_at"},
        "api_keys": {"revoked_at", "created_at"},
        "jobs": {"next_run_at"},
        "conversations": {"last_message_at", "created_at"},
        "notifications": {"acknowledged_at", "created_at"},
        "audit": {"created_at"},
    }
    await _assert_endpoint(
        client,
        "get",
        "/api/v1/workspaces/export",
        headers,
        {f"{section}.{field}" for section, fields in per_resource.items() for field in fields}
        | {"exported_at", "workspace.created_at", "messages.created_at"},
    )

    resources = (await client.get("/api/v1/workspaces/export/resources", headers=headers)).json()[
        "resources"
    ]
    assert set(resources) == set(per_resource), "name the timestamps of the new export resource"
    for resource in resources:
        resp = await client.get(
            "/api/v1/workspaces/export",
            params={"format": "csv", "resource": resource},
            headers=headers,
        )
        assert resp.status_code == 200, (resource, resp.text)
        rows = list(csv.DictReader(io.StringIO(resp.text)))
        assert_all_offset_aware(rows, f"export.csv:{resource}", per_resource[resource])
