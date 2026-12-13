"""Support-user designation (#2005): designate/remove, designated-only listing,
conversation initiation restriction, audit, API keys (judged by the key's own
list), and the `principal_has_permission` probe semantics (plan-check F3)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from src.api.deps import AuthPrincipal, principal_has_permission
from src.core.permissions import MEMBER_READ, MEMBER_UPDATE, MESSAGE_CREATE
from src.db.session import SessionFactory
from src.models.api_key import ApiKey
from src.models.audit import AuditLogEntry
from src.models.conversation import Conversation
from src.models.workspace import User, WorkspaceMember
from src.services.workspaces import WorkspaceConflict, WorkspaceError, WorkspaceService
from tests.bus_doubles import RecordingBus
from tests.conftest import (
    auth_headers,
    create_workspace,
    register_user,
    wait_for_audit_action,
    ws_headers,
)


async def _me_id(client, tokens) -> str:
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


async def _members(client, headers) -> list[dict]:
    resp = await client.get("/api/v1/members", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _member_by_id(client, headers, membership_id: str) -> dict:
    return next(m for m in await _members(client, headers) if m["membership_id"] == membership_id)


async def _roles(client, headers) -> dict[str, dict]:
    resp = await client.get("/api/v1/roles", headers=headers)
    assert resp.status_code == 200, resp.text
    return {r["name"]: r for r in resp.json()}


async def _make_role(client, headers, name: str, permissions: list[str]) -> dict:
    resp = await client.post(
        "/api/v1/roles", json={"name": name, "permissions": permissions}, headers=headers
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


async def _invite(client, owner_tokens, ws_id: str, email: str, role_id: str) -> str:
    resp = await client.post(
        "/api/v1/invitations",
        json={"email": email, "role_id": role_id},
        headers=ws_headers(owner_tokens, ws_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["token"]


async def _accept(client, token: str, tokens) -> None:
    resp = await client.post(
        "/api/v1/invitations/accept", params={"token": token}, headers=auth_headers(tokens)
    )
    assert resp.status_code == 200, resp.text


async def _add_member(client, owner_tokens, ws_id: str, email: str, role_id: str, **names) -> dict:
    token = await _invite(client, owner_tokens, ws_id, email, role_id)
    tokens = await register_user(client, email, **names)
    await _accept(client, token, tokens)
    owner_headers = ws_headers(owner_tokens, ws_id)
    member = next(m for m in await _members(client, owner_headers) if m["email"] == email)
    return {"tokens": tokens, "id": await _me_id(client, tokens), "member": member}


async def _add_existing(client, owner_tokens, ws_id: str, email: str, role_id: str, tokens) -> dict:
    token = await _invite(client, owner_tokens, ws_id, email, role_id)
    await _accept(client, token, tokens)
    owner_headers = ws_headers(owner_tokens, ws_id)
    member = next(m for m in await _members(client, owner_headers) if m["email"] == email)
    return {"tokens": tokens, "id": await _me_id(client, tokens), "member": member}


async def _setup(client):
    """Owner + workspace; returns (owner_tokens, owner_id, ws, roles_by_name)."""
    owner = await register_user(client, "owner@example.com")
    ws = await create_workspace(client, owner)
    owner_id = await _me_id(client, owner)
    roles = await _roles(client, ws_headers(owner, ws["id"]))
    return owner, owner_id, ws, roles


async def _designate(client, headers, membership_id: str, designated: bool = True):
    action = "designate-support" if designated else "undesignate-support"
    return await client.post(f"/api/v1/members/{membership_id}/{action}", headers=headers)


async def _support_list(client, headers):
    return await client.get("/api/v1/members/support-users", headers=headers)


async def _create_conversation(client, headers, participant_ids: list[str], message="hello"):
    return await client.post(
        "/api/v1/conversations",
        json={
            "participant_user_ids": participant_ids,
            "initial_message": message,
        },
        headers=headers,
    )


async def _conversation_db_count(workspace_id: str) -> int:
    async with SessionFactory() as session:
        return (
            await session.execute(
                select(func.count())
                .select_from(Conversation)
                .where(Conversation.workspace_id == workspace_id)
            )
        ).scalar_one()


async def _set_status(membership_id: str, status: str) -> None:
    async with SessionFactory() as session:
        member = await session.get(WorkspaceMember, membership_id)
        assert member is not None
        member.status = status
        await session.commit()


async def _create_key(client, headers, name: str, permissions: list[str]) -> dict:
    resp = await client.post(
        "/api/v1/api-keys", json={"name": name, "permissions": permissions}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _key_headers(raw: str, ws_id: str) -> dict:
    return {"Authorization": f"Bearer {raw}", "X-Workspace-ID": ws_id}


async def _key_row(key_id: str) -> tuple[int, int, object]:
    async with SessionFactory() as session:
        row = await session.get(ApiKey, key_id)
        assert row is not None
        return row.usage_count, row.usage_window_count, row.last_used_at


# --------------------------------------------------------------- AC-1 (T002)


async def test_designate_remove_happy_paths_and_scope(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    admin = await _add_member(client, owner, ws["id"], "admin@example.com", roles["admin"]["id"])
    target = await _add_member(client, owner, ws["id"], "target@example.com", roles["editor"]["id"])
    upd_role = await _make_role(client, owner_headers, "updater", ["member:update"])
    updater = await _add_member(client, owner, ws["id"], "updater@example.com", upd_role["id"])
    mid = target["member"]["membership_id"]

    # New invitee starts undesignated.
    assert target["member"]["is_support_user"] is False

    resp = await _designate(client, ws_headers(admin["tokens"], ws["id"]), mid)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"id": mid, "is_support_user": True}

    # Repeat designate is an idempotent 200 no-op.
    resp = await _designate(client, owner_headers, mid)
    assert resp.status_code == 200 and resp.json() == {"id": mid, "is_support_user": True}

    resp = await _designate(client, ws_headers(updater["tokens"], ws["id"]), mid, designated=False)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"id": mid, "is_support_user": False}

    # Repeat undesignate is an idempotent 200 no-op.
    resp = await _designate(client, owner_headers, mid, designated=False)
    assert resp.status_code == 200 and resp.json() == {"id": mid, "is_support_user": False}

    await _designate(client, owner_headers, mid)
    # Role change keeps the flag.
    viewer_role = await _role_id(client, owner_headers, "viewer")
    resp = await client.patch(
        f"/api/v1/members/{mid}", json={"role_id": viewer_role}, headers=owner_headers
    )
    assert resp.status_code == 200, resp.text
    assert (await _member_by_id(client, owner_headers, mid))["is_support_user"] is True

    # Designation is per-workspace: same user in a second workspace is not designated.
    ws2 = await create_workspace(client, owner, "Second WS")
    ws2_editor = await _role_id(client, ws_headers(owner, ws2["id"]), "editor")
    joined = await _add_existing(
        client, owner, ws2["id"], "target@example.com", ws2_editor, target["tokens"]
    )
    assert joined["member"]["is_support_user"] is False
    listing = await _support_list(client, ws_headers(owner, ws2["id"]))
    assert listing.status_code == 200 and listing.json() == []


async def _role_id(client, headers, name: str) -> str:
    return (await _roles(client, headers))[name]["id"]


# --------------------------------------------------------------- AC-2 (T003)


async def test_editor_without_member_update_cannot_designate(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    editor = await _add_member(client, owner, ws["id"], "ed@example.com", roles["editor"]["id"])
    target = await _add_member(client, owner, ws["id"], "tgt@example.com", roles["viewer"]["id"])
    mid = target["member"]["membership_id"]
    editor_headers = ws_headers(editor["tokens"], ws["id"])

    resp = await _designate(client, editor_headers, mid)
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "permission_missing"
    assert (await _member_by_id(client, owner_headers, mid))["is_support_user"] is False

    assert (await _designate(client, owner_headers, mid)).status_code == 200
    resp = await _designate(client, editor_headers, mid, designated=False)
    assert resp.status_code == 403 and resp.json()["code"] == "permission_missing"
    assert (await _member_by_id(client, owner_headers, mid))["is_support_user"] is True


# --------------------------------------------------------------- AC-3 (T004)


async def test_support_users_listing_gate_order_and_shape(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    msg_role = await _make_role(
        client, owner_headers, "messenger", ["message:create", "message:read"]
    )
    caller = await _add_member(client, owner, ws["id"], "caller@example.com", msg_role["id"])
    caller_headers = ws_headers(caller["tokens"], ws["id"])

    # Empty before any designation.
    resp = await _support_list(client, caller_headers)
    assert resp.status_code == 200 and resp.json() == []
    assert resp.headers["X-Total-Count"] == "0"

    ada = await _add_member(
        client,
        owner,
        ws["id"],
        "ada@example.com",
        roles["editor"]["id"],
        first_name="Ada",
        last_name="Lovelace",
    )
    sam1 = await _add_member(
        client,
        owner,
        ws["id"],
        "sam1@example.com",
        roles["editor"]["id"],
        first_name="Sam",
        last_name="Smith",
    )
    sam2 = await _add_member(
        client,
        owner,
        ws["id"],
        "sam2@example.com",
        roles["editor"]["id"],
        first_name="Sam",
        last_name="Stone",
    )
    await _add_member(client, owner, ws["id"], "bob@example.com", roles["editor"]["id"])
    carol = await _add_member(client, owner, ws["id"], "carol@example.com", roles["editor"]["id"])
    ivan = await _add_member(client, owner, ws["id"], "ivan@example.com", roles["editor"]["id"])

    for member in (ada, sam1, sam2, carol, ivan):
        designated = await _designate(client, owner_headers, member["member"]["membership_id"])
        assert designated.status_code == 200, designated.text
    # Suspended and invited designated members are excluded.
    suspended = await client.post(
        f"/api/v1/members/{carol['member']['membership_id']}/suspend", headers=owner_headers
    )
    assert suspended.status_code == 200, suspended.text
    await _set_status(ivan["member"]["membership_id"], "invited")

    resp = await _support_list(client, caller_headers)
    assert resp.status_code == 200, resp.text
    entries = resp.json()
    assert resp.headers["X-Total-Count"] == str(len(entries))
    assert {e["id"] for e in entries} == {ada["id"], sam1["id"], sam2["id"]}
    for entry in entries:
        assert set(entry) == {"id", "display_name", "avatar_url"}
    # Order by (display_name, id); the two Sams tie on name, so id decides.
    assert entries == sorted(entries, key=lambda e: (e["display_name"], e["id"]))
    names = {e["id"]: e["display_name"] for e in entries}
    assert names[sam1["id"]] == names[sam2["id"]] == "Sam S."

    # member:read alone does not satisfy the listing gate.
    read_role = await _make_role(client, owner_headers, "reader", ["member:read"])
    reader = await _add_member(client, owner, ws["id"], "reader@example.com", read_role["id"])
    resp = await _support_list(client, ws_headers(reader["tokens"], ws["id"]))
    assert resp.status_code == 403 and resp.json()["code"] == "permission_missing"

    # A suspended caller is refused with no member data.
    resp = await _support_list(client, ws_headers(carol["tokens"], ws["id"]))
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "not_a_member"


# --------------------------------------------------------------- AC-5 (T005)


async def test_initiation_refused_without_member_read(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    msg_role = await _make_role(
        client, owner_headers, "messenger", ["message:create", "message:read"]
    )
    caller = await _add_member(client, owner, ws["id"], "caller@example.com", msg_role["id"])
    designated = await _add_member(
        client, owner, ws["id"], "des@example.com", roles["editor"]["id"]
    )
    plain = await _add_member(client, owner, ws["id"], "plain@example.com", roles["editor"]["id"])
    suspended = await _add_member(client, owner, ws["id"], "sus@example.com", roles["editor"]["id"])
    invited = await _add_member(client, owner, ws["id"], "inv@example.com", roles["editor"]["id"])
    assert (
        await _designate(client, owner_headers, designated["member"]["membership_id"])
    ).status_code == 200
    assert (
        await _designate(client, owner_headers, suspended["member"]["membership_id"])
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/members/{suspended['member']['membership_id']}/suspend",
            headers=owner_headers,
        )
    ).status_code == 200
    await _set_status(invited["member"]["membership_id"], "invited")

    caller_headers = ws_headers(caller["tokens"], ws["id"])
    before = await _conversation_db_count(ws["id"])

    # Non-designated active member: 403 permission_missing, nothing created.
    resp = await _create_conversation(client, caller_headers, [plain["id"]])
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "permission_missing"
    assert "member:read" in resp.json()["detail"]
    assert await _conversation_db_count(ws["id"]) == before

    # Mixed list: whole request refused, no partial creation.
    resp = await _create_conversation(client, caller_headers, [designated["id"], plain["id"]])
    assert resp.status_code == 403 and resp.json()["code"] == "permission_missing"
    assert await _conversation_db_count(ws["id"]) == before

    # Unknown / invited / suspended ids keep the existing 400 (active check first).
    for bad_id in (str(uuid.uuid4()), invited["id"], suspended["id"]):
        resp = await _create_conversation(client, caller_headers, [bad_id])
        assert resp.status_code == 400, resp.text
        assert resp.json()["code"] == "conversation_participant_not_member"
    assert await _conversation_db_count(ws["id"]) == before


# --------------------------------------------------------------- AC-4 (T006)


async def test_initiation_to_designated_without_member_read(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    msg_role = await _make_role(
        client, owner_headers, "messenger", ["message:create", "message:read"]
    )
    caller = await _add_member(client, owner, ws["id"], "caller@example.com", msg_role["id"])
    designated = await _add_member(
        client, owner, ws["id"], "des@example.com", roles["editor"]["id"]
    )
    assert (
        await _designate(client, owner_headers, designated["member"]["membership_id"])
    ).status_code == 200

    resp = await _create_conversation(
        client, ws_headers(caller["tokens"], ws["id"]), [designated["id"]]
    )
    assert resp.status_code == 201, resp.text
    assert {p["id"] for p in resp.json()["participants"]} == {caller["id"], designated["id"]}

    # Creator listed among participants is not an "other" participant.
    resp = await _create_conversation(
        client, ws_headers(caller["tokens"], ws["id"]), [caller["id"], designated["id"]]
    )
    assert resp.status_code == 201, resp.text


# --------------------------------------------------------------- AC-6 (T007)


async def test_member_read_holder_unchanged(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    editor = await _add_member(client, owner, ws["id"], "ed@example.com", roles["editor"]["id"])
    designated = await _add_member(
        client, owner, ws["id"], "des@example.com", roles["editor"]["id"]
    )
    plain = await _add_member(client, owner, ws["id"], "plain@example.com", roles["editor"]["id"])
    assert (
        await _designate(client, owner_headers, designated["member"]["membership_id"])
    ).status_code == 200

    editor_headers = ws_headers(editor["tokens"], ws["id"])
    members = await _members(client, editor_headers)
    assert len(members) == 4  # owner + editor + designated + plain
    for entry in members:
        assert "is_support_user" in entry
    by_email = {m["email"]: m["is_support_user"] for m in members}
    assert by_email["des@example.com"] is True
    assert by_email["plain@example.com"] is False

    resp = await _create_conversation(client, editor_headers, [plain["id"]])
    assert resp.status_code == 201, resp.text


# --------------------------------------------------------------- AC-7 (T008)


async def test_existing_participant_keeps_access_after_undesignation(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    msg_role = await _make_role(
        client, owner_headers, "messenger", ["message:create", "message:read"]
    )
    caller = await _add_member(client, owner, ws["id"], "caller@example.com", msg_role["id"])
    designated = await _add_member(
        client, owner, ws["id"], "des@example.com", roles["editor"]["id"]
    )
    mid = designated["member"]["membership_id"]
    assert (await _designate(client, owner_headers, mid)).status_code == 200

    caller_headers = ws_headers(caller["tokens"], ws["id"])
    conv = await _create_conversation(client, caller_headers, [designated["id"]])
    assert conv.status_code == 201, conv.text
    conv_id = conv.json()["id"]

    assert (await _designate(client, owner_headers, mid, designated=False)).status_code == 200
    got = await client.get(f"/api/v1/conversations/{conv_id}", headers=caller_headers)
    assert got.status_code == 200, got.text
    sent = await client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"body": "still here"},
        headers=caller_headers,
    )
    assert sent.status_code == 201, sent.text

    # Non-active members cannot be designated (409) or added as participants (400).
    other = await _add_member(client, owner, ws["id"], "oth@example.com", roles["editor"]["id"])
    other_mid = other["member"]["membership_id"]
    for status in ("invited", "suspended"):
        await _set_status(other_mid, status)
        resp = await _designate(client, owner_headers, other_mid)
        assert resp.status_code == 409, resp.text
        assert resp.json()["code"] == "member_not_designatable"
        resp = await _create_conversation(client, owner_headers, [other["id"]])
        assert (
            resp.status_code == 400 and resp.json()["code"] == "conversation_participant_not_member"
        )


# --------------------------------------------------------------- AC-8 (T009)


async def test_lifecycle_suspend_reactivate_remove_rejoin(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    msg_role = await _make_role(
        client, owner_headers, "messenger", ["message:create", "message:read"]
    )
    caller = await _add_member(client, owner, ws["id"], "caller@example.com", msg_role["id"])
    caller_headers = ws_headers(caller["tokens"], ws["id"])
    target = await _add_member(client, owner, ws["id"], "tgt@example.com", roles["editor"]["id"])
    mid = target["member"]["membership_id"]

    def listed_ids(resp) -> set[str]:
        assert resp.status_code == 200, resp.text
        return {e["id"] for e in resp.json()}

    assert (await _designate(client, owner_headers, mid)).status_code == 200
    assert target["id"] in listed_ids(await _support_list(client, caller_headers))

    # Suspended designated member disappears; undesignation while suspended succeeds.
    assert (
        await client.post(f"/api/v1/members/{mid}/suspend", headers=owner_headers)
    ).status_code == 200
    assert target["id"] not in listed_ids(await _support_list(client, caller_headers))
    assert (await _designate(client, owner_headers, mid, designated=False)).status_code == 200
    assert (
        await client.post(f"/api/v1/members/{mid}/reactivate", headers=owner_headers)
    ).status_code == 200
    assert target["id"] not in listed_ids(await _support_list(client, caller_headers))

    # Designate again, suspend, reactivate: flag retained, listed again.
    assert (await _designate(client, owner_headers, mid)).status_code == 200
    assert (
        await client.post(f"/api/v1/members/{mid}/suspend", headers=owner_headers)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/members/{mid}/reactivate", headers=owner_headers)
    ).status_code == 200
    assert target["id"] in listed_ids(await _support_list(client, caller_headers))

    # Removed and rejoined via a fresh invite: starts undesignated.
    removed = await client.delete(f"/api/v1/members/{mid}", headers=owner_headers)
    assert removed.status_code == 204, removed.text
    rejoined = await _add_existing(
        client, owner, ws["id"], "tgt@example.com", roles["editor"]["id"], target["tokens"]
    )
    assert rejoined["member"]["membership_id"] != mid
    assert rejoined["member"]["is_support_user"] is False
    assert target["id"] not in listed_ids(await _support_list(client, caller_headers))


# --------------------------------------------------------------- AC-9 (T010)


async def test_audit_service_direct(app_client):
    client = app_client
    owner, owner_id, ws, roles = await _setup(client)
    target = await _add_member(client, owner, ws["id"], "tgt@example.com", roles["editor"]["id"])
    mid = target["member"]["membership_id"]
    bus = RecordingBus()

    async def call(workspace_id: str, designated: bool):
        async with SessionFactory() as session:
            actor = await session.get(User, owner_id)
            return await WorkspaceService(session, bus).set_support_designation(
                workspace_id, mid, designated, actor=actor
            )

    await call(ws["id"], True)
    assert bus.actions() == ["member.support_designated"]
    payload = bus.audit()[0][0]
    assert payload["workspace_id"] == ws["id"]
    assert payload["actor_user_id"] == owner_id
    assert payload["resource_type"] == "member"
    assert payload["resource_id"] == mid
    assert payload["details"] == {"user_id": target["id"], "is_support_user": True}

    # Idempotent no-op: no second audit entry.
    await call(ws["id"], True)
    assert bus.actions() == ["member.support_designated"]

    await call(ws["id"], False)
    assert bus.actions() == ["member.support_designated", "member.support_undesignated"]
    assert bus.audit()[-1][0]["details"] == {"user_id": target["id"], "is_support_user": False}

    await call(ws["id"], False)
    assert len(bus.audit()) == 2

    # Non-active designate: 409, no audit.
    await _set_status(mid, "suspended")

    async def call_expecting(exc_type, workspace_id: str, member_id: str, designated: bool):
        async with SessionFactory() as session:
            actor = await session.get(User, owner_id)
            with pytest.raises(exc_type) as caught:
                await WorkspaceService(session, bus).set_support_designation(
                    workspace_id, member_id, designated, actor=actor
                )
            return caught.value.code

    assert await call_expecting(WorkspaceConflict, ws["id"], mid, True) == "member_not_designatable"
    assert len(bus.audit()) == 2

    # Cross-workspace / missing target: 404 member_not_found, no audit.
    ws2 = await create_workspace(client, owner, "Second WS")
    assert await call_expecting(WorkspaceError, ws2["id"], mid, True) == "member_not_found"
    assert (
        await call_expecting(WorkspaceError, ws["id"], str(uuid.uuid4()), True)
        == "member_not_found"
    )
    assert len(bus.audit()) == 2


# --------------------------------------------------------------- AC-10 (T011, F1)


async def test_api_keys_judged_by_own_list(app_client):
    client = app_client
    owner, owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    designated = await _add_member(
        client, owner, ws["id"], "des@example.com", roles["editor"]["id"]
    )
    plain = await _add_member(client, owner, ws["id"], "plain@example.com", roles["editor"]["id"])
    des_mid = designated["member"]["membership_id"]
    ws_id = ws["id"]

    # Key with member:update designates; audit actor is the key owner.
    upd_key = await _create_key(client, owner_headers, "upd", ["member:update"])
    resp = await _designate(client, _key_headers(upd_key["key"], ws_id), des_mid)
    assert resp.status_code == 200, resp.text
    await wait_for_audit_action(ws_id, "member.support_designated")
    async with SessionFactory() as session:
        rows = (
            (
                await session.execute(
                    select(AuditLogEntry).where(
                        AuditLogEntry.workspace_id == ws_id,
                        AuditLogEntry.action == "member.support_designated",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert rows and rows[-1].actor_user_id == owner_id
    assert rows[-1].details["user_id"] == designated["id"]

    # Key without member:update is refused even though the owner holds it.
    weak_key = await _create_key(client, owner_headers, "weak", ["message:create"])
    resp = await _designate(client, _key_headers(weak_key["key"], ws_id), des_mid, designated=False)
    assert resp.status_code == 403 and resp.json()["code"] == "permission_missing"
    assert (await _member_by_id(client, owner_headers, des_mid))["is_support_user"] is True

    # Key with message:create only: lists, initiates to designated, refused to others.
    msg_key = await _create_key(client, owner_headers, "msg", ["message:create", "message:read"])
    msg_headers = _key_headers(msg_key["key"], ws_id)
    listing = await _support_list(client, msg_headers)
    assert listing.status_code == 200, listing.text
    assert {e["id"] for e in listing.json()} == {designated["id"]}
    resp = await _create_conversation(client, msg_headers, [designated["id"]])
    assert resp.status_code == 201, resp.text
    before = await _conversation_db_count(ws_id)
    resp = await _create_conversation(client, msg_headers, [plain["id"]])
    assert resp.status_code == 403 and resp.json()["code"] == "permission_missing"
    assert await _conversation_db_count(ws_id) == before

    # F1: [message:create, member:read] initiates to anyone; the probe must not
    # charge the key a second time (route dep already charged once).
    both_key = await _create_key(
        client, owner_headers, "both", ["message:create", "message:read", "member:read"]
    )
    resp = await _create_conversation(client, _key_headers(both_key["key"], ws_id), [plain["id"]])
    assert resp.status_code == 201, resp.text
    usage = await _key_row(both_key["id"])
    assert usage[0] == 1 and usage[1] == 1, usage

    # F1: [member:read] only -> listing 403; initiation 403 at the existing
    # MESSAGE_CREATE route dep (necessary, not sufficient), and uncharged.
    read_key = await _create_key(client, owner_headers, "readonly", ["member:read"])
    read_headers = _key_headers(read_key["key"], ws_id)
    resp = await _support_list(client, read_headers)
    assert resp.status_code == 403 and resp.json()["code"] == "permission_missing"
    resp = await _create_conversation(client, read_headers, [designated["id"]])
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "permission_missing"
    assert "message:create" in resp.json()["detail"]
    assert (await _key_row(read_key["id"]))[0] == 0


# --------------------------------------------------------------- AC-11 (T012)


async def test_no_category_surface(app_client):
    client = app_client
    owner, _owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    target = await _add_member(client, owner, ws["id"], "tgt@example.com", roles["editor"]["id"])
    mid = target["member"]["membership_id"]

    resp = await _designate(client, owner_headers, mid)
    assert set(resp.json()) == {"id", "is_support_user"}
    listing = await _support_list(client, owner_headers)
    assert listing.status_code == 200
    for entry in listing.json():
        assert set(entry) == {"id", "display_name", "avatar_url"}
        assert "category" not in entry and "purpose" not in entry
    resp = await _designate(client, owner_headers, mid, designated=False)
    assert set(resp.json()) == {"id", "is_support_user"}


# --------------------------------------------------------------- F3 helper


async def test_principal_has_permission_mirrors_require_permission(app_client):
    client = app_client
    owner, owner_id, ws, roles = await _setup(client)
    owner_headers = ws_headers(owner, ws["id"])
    editor = await _add_member(client, owner, ws["id"], "ed@example.com", roles["editor"]["id"])
    msg_role = await _make_role(
        client, owner_headers, "messenger", ["message:create", "message:read"]
    )
    messenger = await _add_member(client, owner, ws["id"], "msg@example.com", msg_role["id"])
    ws2 = await create_workspace(client, owner, "Second WS")

    read_key = await _create_key(client, owner_headers, "reader", ["member:read"])
    editor_key = await _create_key(
        client, ws_headers(editor["tokens"], ws["id"]), "edkey", ["member:read"]
    )
    counters_before = {
        read_key["id"]: await _key_row(read_key["id"]),
        editor_key["id"]: await _key_row(editor_key["id"]),
    }

    async def probe(user_id: str, permission: str, workspace_id: str, key_id: str | None = None):
        async with SessionFactory() as session:
            user = await session.get(User, user_id)
            api_key = await session.get(ApiKey, key_id) if key_id else None
            principal = AuthPrincipal(user=user, api_key=api_key)
            return await principal_has_permission(session, principal, workspace_id, permission)

    # Session branch: wildcard owner, role lists, no-membership.
    assert await probe(owner_id, MEMBER_READ, ws["id"]) is True  # owner role carries "*"
    assert await probe(editor["id"], MEMBER_READ, ws["id"]) is True
    assert await probe(editor["id"], MEMBER_UPDATE, ws["id"]) is False
    assert await probe(messenger["id"], MEMBER_READ, ws["id"]) is False
    assert await probe(messenger["id"], MESSAGE_CREATE, ws["id"]) is True
    assert await probe(editor["id"], MEMBER_READ, ws2["id"]) is False  # not a member there

    # Key branch: own list only, workspace scope enforced.
    assert await probe(owner_id, MEMBER_READ, ws["id"], read_key["id"]) is True
    assert await probe(owner_id, MEMBER_UPDATE, ws["id"], read_key["id"]) is False
    assert await probe(owner_id, MEMBER_READ, ws2["id"], read_key["id"]) is False

    # Suspended member: session probe False, and their key reads False too.
    suspended_resp = await client.post(
        f"/api/v1/members/{editor['member']['membership_id']}/suspend", headers=owner_headers
    )
    assert suspended_resp.status_code == 200, suspended_resp.text
    assert await probe(editor["id"], MEMBER_READ, ws["id"]) is False
    assert await probe(editor["id"], MEMBER_READ, ws["id"], editor_key["id"]) is False

    # The probe is read-only: no record_key_use charge on either key.
    for key_id, before in counters_before.items():
        assert await _key_row(key_id) == before
