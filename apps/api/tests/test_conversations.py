"""Conversation participants: the message:update route guard, set_participants,
and mention-driven participant additions."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from src.db.session import SessionFactory
from src.models.conversation import Conversation, Message
from src.models.core import Notification
from tests.conftest import (
    auth_headers,
    create_workspace,
    register_user,
    ws_headers,
)


async def _me_id(client, tokens) -> str:
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(tokens))
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


async def _add_member(client, owner_tokens, ws, email: str, role_name: str) -> dict:
    roles = (await client.get("/api/v1/roles", headers=ws_headers(owner_tokens, ws["id"]))).json()
    role = next(r for r in roles if r["name"] == role_name)
    invite = (
        await client.post(
            "/api/v1/invitations",
            json={"email": email, "role_id": role["id"]},
            headers=ws_headers(owner_tokens, ws["id"]),
        )
    ).json()
    tokens = await register_user(client, email)
    await client.post(
        "/api/v1/invitations/accept",
        params={"token": invite["token"]},
        headers=auth_headers(tokens),
    )
    return {"tokens": tokens, "id": await _me_id(client, tokens)}


async def _setup(client, *, role_name: str = "editor"):
    """Owner with a workspace plus two joined members."""
    owner = await register_user(client, "owner@example.com")
    ws = await create_workspace(client, owner, "Acme Corp")
    owner_id = await _me_id(client, owner)
    members = [
        await _add_member(client, owner, ws, "a@example.com", role_name),
        await _add_member(client, owner, ws, "b@example.com", role_name),
    ]
    return {"tokens": owner, "id": owner_id}, ws, members


async def _open_conversation(client, owner, ws, members):
    resp = await client.post(
        "/api/v1/conversations",
        json={
            "title": "Kickoff",
            "participant_user_ids": [members[0]["id"], members[1]["id"]],
            "initial_message": "hello",
        },
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _ids(conversation: dict) -> set[str]:
    return {p["id"] for p in conversation["participants"]}


# ------------------------------------------------------------- set_participants


async def test_owner_removes_a_participant(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    path = f"/api/v1/conversations/{conv['id']}/participants"

    resp = await app_client.patch(
        path,
        json={"participant_user_ids": [owner["id"], members[0]["id"]]},
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 200, resp.text
    assert _ids(resp.json()) == {owner["id"], members[0]["id"]}

    # The removed user loses access; the kept one keeps it.
    gone = await app_client.get(
        f"/api/v1/conversations/{conv['id']}", headers=ws_headers(members[1]["tokens"], ws["id"])
    )
    assert gone.status_code == 403, gone.text
    kept = await app_client.get(
        f"/api/v1/conversations/{conv['id']}", headers=ws_headers(members[0]["tokens"], ws["id"])
    )
    assert kept.status_code == 200, kept.text


async def test_owner_adds_a_participant(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    outsider = await _add_member(app_client, owner["tokens"], ws, "c@example.com", "viewer")

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={
            "participant_user_ids": [
                owner["id"],
                members[0]["id"],
                members[1]["id"],
                outsider["id"],
            ]
        },
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 200, resp.text
    assert outsider["id"] in _ids(resp.json())


async def test_editor_can_edit_participants(app_client):
    owner, ws, members = await _setup(app_client, role_name="editor")
    conv = await _open_conversation(app_client, owner, ws, members)

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={"participant_user_ids": [members[0]["id"]]},
        headers=ws_headers(members[0]["tokens"], ws["id"]),
    )
    assert resp.status_code == 200, resp.text
    assert _ids(resp.json()) == {members[0]["id"]}


async def test_viewer_cannot_edit_participants(app_client):
    owner, ws, members = await _setup(app_client, role_name="viewer")
    conv = await _open_conversation(app_client, owner, ws, members)

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={"participant_user_ids": [members[0]["id"]]},
        headers=ws_headers(members[0]["tokens"], ws["id"]),
    )
    assert resp.status_code == 403, resp.text
    assert "message:update" in resp.text


async def test_cannot_remove_yourself(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={"participant_user_ids": [members[0]["id"], members[1]["id"]]},
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 400, resp.text
    assert "remove yourself" in resp.text


async def test_non_participant_cannot_edit_participants(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    outsider = await _add_member(app_client, owner["tokens"], ws, "c@example.com", "editor")

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={"participant_user_ids": [owner["id"]]},
        headers=ws_headers(outsider["tokens"], ws["id"]),
    )
    assert resp.status_code == 403, resp.text


async def test_cannot_add_non_member_user(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    stranger = await register_user(app_client, "stranger@example.com")

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={"participant_user_ids": [owner["id"], await _me_id(app_client, stranger)]},
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 400, resp.text
    assert "not members of this workspace" in resp.text


async def test_participant_list_is_deduplicated(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)

    resp = await app_client.patch(
        f"/api/v1/conversations/{conv['id']}/participants",
        json={
            "participant_user_ids": [
                owner["id"],
                members[0]["id"],
                members[0]["id"],
                "  ",
                members[0]["id"],
            ]
        },
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 200, resp.text
    assert _ids(resp.json()) == {owner["id"], members[0]["id"]}


# -------------------------------------------------------------------- mentions


async def test_former_members_receive_nothing_new(app, app_client, monkeypatch):
    """Removed and suspended members stay listed on the conversation, but a new
    message or title must not reach them."""
    client = app_client
    owner, ws, (removed, suspended) = await _setup(client)
    member = await _add_member(client, owner["tokens"], ws, "c@example.com", "viewer")
    headers = ws_headers(owner["tokens"], ws["id"])
    opened = await client.post(
        "/api/v1/conversations",
        json={
            "title": "Kickoff",
            "participant_user_ids": [removed["id"], suspended["id"], member["id"]],
            "initial_message": "hello",
        },
        headers=headers,
    )
    assert opened.status_code == 201, opened.text
    conversation = f"/api/v1/conversations/{opened.json()['id']}"

    rows = (await client.get("/api/v1/members", headers=headers)).json()
    membership = {r["id"]: r["membership_id"] for r in rows}
    gone = await client.delete(f"/api/v1/members/{membership[removed['id']]}", headers=headers)
    assert gone.status_code == 204, gone.text
    paused = await client.post(
        f"/api/v1/members/{membership[suspended['id']]}/suspend", headers=headers
    )
    assert paused.status_code == 200, paused.text

    pushed: dict[str, set[str]] = {}

    async def push_many(user_ids, payload, event=None):
        pushed.setdefault(event, set()).update(user_ids)

    monkeypatch.setattr(app.state.container.connection_manager, "push_many", push_many)
    sent = await client.post(f"{conversation}/messages", json={"body": "secret"}, headers=headers)
    assert sent.status_code == 201, sent.text
    renamed = await client.patch(conversation, json={"title": "New title"}, headers=headers)
    assert renamed.status_code == 200, renamed.text
    for _ in range(100):
        if len(pushed) == 2:
            break
        await asyncio.sleep(0.02)

    assert len(pushed) == 2, pushed
    for event, user_ids in pushed.items():
        assert user_ids == {owner["id"], member["id"]}, event

    async with SessionFactory() as session:
        for _ in range(100):
            notified = set(
                (
                    await session.execute(
                        select(Notification.user_id).where(Notification.body == "secret")
                    )
                ).scalars()
            )
            if notified:
                break
            await asyncio.sleep(0.02)
    assert notified == {member["id"]}


async def test_mention_adds_the_user_to_the_conversation(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    outsider = await _add_member(app_client, owner["tokens"], ws, "c@example.com", "viewer")

    before = await app_client.get(
        f"/api/v1/conversations/{conv['id']}", headers=ws_headers(outsider["tokens"], ws["id"])
    )
    assert before.status_code == 403, before.text

    resp = await app_client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"body": "hi @Cee", "mentioned_user_ids": [outsider["id"]]},
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["body"] == "hi @Cee"

    after = await app_client.get(
        f"/api/v1/conversations/{conv['id']}", headers=ws_headers(outsider["tokens"], ws["id"])
    )
    assert after.status_code == 200, after.text
    assert outsider["id"] in _ids(after.json())


async def test_mention_of_a_non_member_is_rejected(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    stranger = await register_user(app_client, "stranger@example.com")

    resp = await app_client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"body": "hi", "mentioned_user_ids": [await _me_id(app_client, stranger)]},
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 400, resp.text
    assert "not members of this workspace" in resp.text


async def test_message_without_mentions_leaves_participants_alone(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)

    resp = await app_client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"body": "plain reply"},
        headers=ws_headers(owner["tokens"], ws["id"]),
    )
    assert resp.status_code == 201, resp.text
    after = await app_client.get(
        f"/api/v1/conversations/{conv['id']}", headers=ws_headers(owner["tokens"], ws["id"])
    )
    assert _ids(after.json()) == {owner["id"], members[0]["id"], members[1]["id"]}


# ------------------------------------------------------------- list sort guard


async def test_list_rejects_malformed_sort(app_client):
    """Both conversation list routes reject what `apply_query` rejects (#969).

    These two sites once read `sort_order[0]` instead of calling `apply_query`,
    so a surplus order was 422 on `/api/v1/workspaces` and 200 here; both now
    call `apply_query` (#2061). `sort[]` with no order still works:
    `parse_query` pads it to `asc`.
    """
    client = app_client
    owner, ws, members = await _setup(client)
    conv = await _open_conversation(client, owner, ws, members)
    headers = ws_headers(owner["tokens"], ws["id"])
    paths = ("/api/v1/conversations", f"/api/v1/conversations/{conv['id']}/messages")

    for path in paths:
        for query in (
            "sort[]=title&order[]=asc&order[]=desc",
            "_sort=title&_order=asc,desc",
            "order[]=desc",
            "_order=desc",
        ):
            resp = await client.get(f"{path}?{query}", headers=headers)
            assert resp.status_code == 422, (path, query, resp.text)
            assert "same number of entries" in resp.json()["detail"]

        resp = await client.get(f"{path}?sort[]=created_at", headers=headers)
        assert resp.status_code == 200, resp.text


async def test_list_sorts_by_uppercase_order(app_client):
    """`_order=DESC` must sort like `desc` on both conversation list routes (#963).

    `apply_query` compares the direction against the literal "desc", so it has
    to arrive normalized from `parse_query`; an unnormalized `DESC` took the asc
    branch. The seeded stamps run against the insertion order, so a desc read
    must reverse it while a rowid-ordered read would leave it unchanged.
    """
    client = app_client
    owner, ws, members = await _setup(client)
    conv = await _open_conversation(client, owner, ws, members)
    other = await _open_conversation(client, owner, ws, members)
    headers = ws_headers(owner["tokens"], ws["id"])
    sent = []
    for body in ("first", "second"):
        resp = await client.post(
            f"/api/v1/conversations/{conv['id']}/messages", json={"body": body}, headers=headers
        )
        assert resp.status_code == 201, resp.text
        sent.append(resp.json()["id"])

    old_stamp = datetime(2026, 1, 1, tzinfo=UTC)
    async with SessionFactory() as session:
        # Every row starts at the base stamp, then each gets a distinct later
        # one, so no pair ties. `conv` precedes `other` and the initial message
        # precedes the posted ones, so the desc read is the reverse of the
        # insertion order a rowid-ordered read would return.
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conv["id"])
            .values(created_at=old_stamp, updated_at=old_stamp)
        )
        await session.execute(
            update(Conversation)
            .where(Conversation.id == other["id"])
            .values(created_at=old_stamp + timedelta(days=2), updated_at=old_stamp)
        )
        await session.execute(
            update(Message)
            .where(Message.conversation_id == conv["id"])
            .values(created_at=old_stamp, updated_at=old_stamp)
        )
        await session.execute(
            update(Message)
            .where(Message.id == sent[0])
            .values(created_at=old_stamp + timedelta(days=1), updated_at=old_stamp)
        )
        await session.execute(
            update(Message)
            .where(Message.id == sent[1])
            .values(created_at=old_stamp + timedelta(days=2), updated_at=old_stamp)
        )
        await session.commit()

    resp = await client.get(
        "/api/v1/conversations", params={"_sort": "created_at", "_order": "DESC"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert [c["id"] for c in resp.json()] == [other["id"], conv["id"]]

    resp = await client.get(
        f"/api/v1/conversations/{conv['id']}/messages",
        params={"_sort": "created_at", "_order": "DESC"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert [m["id"] for m in resp.json()] == [sent[1], sent[0], conv["first_message"]["id"]]


async def test_text_only_shapes_gain_empty_attachments(app_client):
    owner, ws, members = await _setup(app_client)
    conv = await _open_conversation(app_client, owner, ws, members)
    assert conv["first_message"]["attachments"] == []
    headers = ws_headers(owner["tokens"], ws["id"])

    resp = await app_client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"body": "plain reply"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    sent = resp.json()
    assert sent["attachments"] == []
    for field in ("id", "conversation_id", "sender_id", "body", "created_at"):
        assert field in sent

    listed = await app_client.get(f"/api/v1/conversations/{conv['id']}/messages", headers=headers)
    assert listed.status_code == 200, listed.text
    assert all(m["attachments"] == [] for m in listed.json())
    assert {m["body"] for m in listed.json()} == {"hello", "plain reply"}


# ------------------------------------------------------ list via apply_query


async def test_conversation_list_query_contract(app_client):
    """`GET /conversations` goes through `apply_query` (CONV-API-02, #2061).

    Pins what the Inbox sends (`archived=`, `q=`, `_sort=last_message_at`),
    the order when no sort is sent (latest activity first), an explicit sort, the empty
    `?sort[]=` (#1055), and that an unknown filter is now refused rather than
    silently ignored.
    """
    client = app_client
    owner, ws, members = await _setup(client)
    headers = ws_headers(owner["tokens"], ws["id"])
    older = await _open_conversation(client, owner, ws, members)
    newer = await _open_conversation(client, owner, ws, members)
    renamed = await client.patch(
        f"/api/v1/conversations/{newer['id']}", json={"title": "Budget"}, headers=headers
    )
    assert renamed.status_code == 200, renamed.text

    async def ids(query: str) -> list[str]:
        resp = await client.get(f"/api/v1/conversations?{query}", headers=headers)
        assert resp.status_code == 200, (query, resp.text)
        assert resp.headers["X-Total-Count"] == str(len(resp.json()))
        return [c["id"] for c in resp.json()]

    # Default: most recent activity first. A reply moves `older` to the top.
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    async with SessionFactory() as session:
        await session.execute(
            update(Conversation).where(Conversation.id == older["id"]).values(last_message_at=stamp)
        )
        await session.execute(
            update(Conversation)
            .where(Conversation.id == newer["id"])
            .values(last_message_at=stamp + timedelta(days=1))
        )
        await session.commit()
    assert await ids("") == [newer["id"], older["id"]]
    # The Inbox's own request (InboxPage sorts explicitly).
    assert await ids("_sort=last_message_at&_order=desc") == [newer["id"], older["id"]]
    assert await ids("_sort=last_message_at&_order=asc") == [older["id"], newer["id"]]
    assert await ids("sort[]=") == [newer["id"], older["id"]]
    assert await ids("_sort=,&_order=,") == [newer["id"], older["id"]]

    # Explicit sort: "Budget" < "Kickoff".
    assert await ids("_sort=title&_order=asc") == [newer["id"], older["id"]]
    assert await ids("_sort=title&_order=desc") == [older["id"], newer["id"]]

    # A tie on the sorted column falls back to `created_at`, not to the uuid4 `id`.
    tied = await _open_conversation(client, owner, ws, members)
    low, high = sorted([older["id"], tied["id"]])
    async with SessionFactory() as session:
        for conv_id, offset in ((high, 0), (low, 1)):
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conv_id)
                .values(created_at=stamp + timedelta(minutes=offset))
            )
        await session.commit()
    assert await ids("_sort=title&_order=asc") == [newer["id"], high, low]
    assert await ids("_sort=title&_order=desc") == [low, high, newer["id"]]
    shelved = await client.patch(
        f"/api/v1/conversations/{tied['id']}/archive", json={"archived": True}, headers=headers
    )
    assert shelved.status_code == 200, shelved.text

    # The Inbox's search and archive filters still reach the service.
    assert await ids("q_like=budg") == [newer["id"]]
    assert await ids("q=kick") == [older["id"]]
    archived = await client.patch(
        f"/api/v1/conversations/{older['id']}/archive", json={"archived": True}, headers=headers
    )
    assert archived.status_code == 200, archived.text
    assert await ids("archived=false") == [newer["id"]]
    assert sorted(await ids("archived=true")) == sorted([older["id"], tied["id"]])
    assert len(await ids("archived=null")) == 3

    # Not a column filter on this route: refused, where it used to be ignored.
    for query in ("title=Budget", "workspace_id=x", "filter[title][eq]=Budget"):
        resp = await client.get(f"/api/v1/conversations?{query}", headers=headers)
        assert resp.status_code == 422, (query, resp.text)
        assert "filter on unknown field" in resp.json()["detail"]
    resp = await client.get("/api/v1/conversations?_sort=updated_at", headers=headers)
    assert resp.status_code == 422, resp.text


async def test_message_list_query_contract(app_client):
    """`GET /conversations/{id}/messages` goes through `apply_query` (#2061).

    Oldest first by default, `desc` reverses it, `?sort[]=` is no sort
    (#1055), and an unknown filter is refused. A query error answers 422
    before the conversation lookup (an unknown filter used to be ignored, so
    that request got 404).
    """
    client = app_client
    owner, ws, members = await _setup(client)
    headers = ws_headers(owner["tokens"], ws["id"])
    conv = await _open_conversation(client, owner, ws, members)
    for body in ("second", "third"):
        resp = await client.post(
            f"/api/v1/conversations/{conv['id']}/messages", json={"body": body}, headers=headers
        )
        assert resp.status_code == 201, resp.text
    path = f"/api/v1/conversations/{conv['id']}/messages"
    # Distinct stamps: rows posted in one test can share `created_at`, and the
    # `id` tie-break (a uuid4) would then decide the order.
    base = datetime(2026, 1, 1, tzinfo=UTC)
    async with SessionFactory() as session:
        for i, body in enumerate(("hello", "second", "third")):
            await session.execute(
                update(Message)
                .where(Message.conversation_id == conv["id"], Message.body == body)
                .values(created_at=base + timedelta(minutes=i))
            )
        await session.commit()

    async def bodies(query: str) -> list[str]:
        resp = await client.get(f"{path}?{query}", headers=headers)
        assert resp.status_code == 200, (query, resp.text)
        assert resp.headers["X-Total-Count"] == "3"
        return [m["body"] for m in resp.json()]

    assert await bodies("") == ["hello", "second", "third"]
    assert await bodies("sort[]=") == ["hello", "second", "third"]
    assert await bodies("_sort=created_at&_order=desc") == ["third", "second", "hello"]
    assert await bodies("_start=1&_end=2") == ["second"]

    resp = await client.get(f"{path}?sender_id=x", headers=headers)
    assert resp.status_code == 422, resp.text
    assert "filter on unknown field" in resp.json()["detail"]
    missing = "/api/v1/conversations/00000000-0000-0000-0000-000000000000/messages"
    assert (await client.get(missing, headers=headers)).status_code == 404
    assert (await client.get(f"{missing}?sender_id=x", headers=headers)).status_code == 422


async def test_list_query_params_cannot_reach_hidden_rows(app_client):
    """No filter, sort, search or id parameter widens what a caller can read (#2061)."""
    client = app_client
    owner, ws, members = await _setup(client)
    headers = ws_headers(owner["tokens"], ws["id"])
    mine = await _open_conversation(client, owner, ws, members)

    # Owner is in neither: one in the same workspace, one in another.
    async def hidden_conversation(user, workspace, participants) -> dict:
        resp = await client.post(
            "/api/v1/conversations",
            json={
                "title": "Secret",
                "participant_user_ids": participants,
                "initial_message": "classified",
            },
            headers=ws_headers(user, workspace["id"]),
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    hidden = await hidden_conversation(members[0]["tokens"], ws, [members[1]["id"]])
    outsider = await register_user(client, "outsider@example.com")
    other_ws = await create_workspace(client, outsider, "Other Corp")
    colleague = await _add_member(client, outsider, other_ws, "c@example.com", "editor")
    foreign = await hidden_conversation(outsider, other_ws, [colleague["id"]])

    for extra in (hidden["id"], foreign["id"]):
        for query in (f"id={extra}", f"ids[]={extra}", "q=classified", "q_like=Secret"):
            for archived in ("false", "null"):
                resp = await client.get(
                    f"/api/v1/conversations?{query}&archived={archived}", headers=headers
                )
                assert resp.status_code == 200, (query, resp.text)
                assert resp.json() == [], query
                assert resp.headers["X-Total-Count"] == "0"
    # `ids[]` binds to the UUID column, so a malformed one is the app-wide 404.
    bad = await client.get("/api/v1/conversations?ids[]=not-a-uuid", headers=headers)
    assert bad.status_code == 404, bad.text
    both = await client.get(
        f"/api/v1/conversations?ids[]={mine['id']}&ids[]={hidden['id']}", headers=headers
    )
    assert [c["id"] for c in both.json()] == [mine["id"]]
    assert both.headers["X-Total-Count"] == "1"

    # A message id from another conversation selects nothing from this one.
    theirs = await client.get(
        f"/api/v1/conversations/{hidden['id']}/messages",
        headers=ws_headers(members[0]["tokens"], ws["id"]),
    )
    resp = await client.get(
        f"/api/v1/conversations/{mine['id']}/messages?ids[]={theirs.json()[0]['id']}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []
    assert resp.headers["X-Total-Count"] == "0"

    for field in ("id", "workspace_id", "last_message_preview", "archived_at", "last_read_at"):
        resp = await client.get(f"/api/v1/conversations?_sort={field}", headers=headers)
        assert resp.status_code == 422, (field, resp.text)
    for query in ("_sort=body", "_sort=sender_id", "body_like=class", "conversation_id=x"):
        resp = await client.get(
            f"/api/v1/conversations/{mine['id']}/messages?{query}", headers=headers
        )
        assert resp.status_code == 422, (query, resp.text)


async def test_message_list_query_errors_hide_conversation_existence(app_client):
    """A rejected query answers the same whether or not the conversation is there (#2061)."""
    client = app_client
    owner, ws, members = await _setup(client)
    conv = await _open_conversation(client, owner, ws, members)
    outsider = await register_user(client, "outsider@example.com")
    other_ws = await create_workspace(client, outsider, "Other Corp")
    missing = "00000000-0000-0000-0000-000000000000"
    other_headers = ws_headers(outsider, other_ws["id"])

    async def answer(conversation_id: str, query: str, headers: dict) -> tuple[int, dict]:
        resp = await client.get(
            f"/api/v1/conversations/{conversation_id}/messages?{query}", headers=headers
        )
        return resp.status_code, resp.json()

    for query in ("body=hello", "_sort=body", "_order=sideways", "_start=2&_end=1"):
        existing = await answer(conv["id"], query, other_headers)
        assert existing[0] == 422, (query, existing)
        assert existing == await answer(missing, query, other_headers)
    # Another workspace's conversation looks exactly like a missing one.
    for query in ("", f"ids[]={missing}", "ids[]=not-a-uuid"):
        existing = await answer(conv["id"], query, other_headers)
        assert existing[0] == 404, (query, existing)
        assert existing == await answer(missing, query, other_headers)
