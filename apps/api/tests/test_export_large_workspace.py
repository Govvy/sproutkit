"""The workspace export has to work above Postgres' limit of 32767 parameters."""

from __future__ import annotations

from sqlalchemy import insert

from src.models.conversation import Conversation, Message
from src.models.workspace import Role, User, Workspace, WorkspaceMember
from src.services.search_export import SearchExportService
from tests.test_oauth_linking import pg_session_factory, postgres_url  # noqa: F401

CONVERSATIONS = 32_768


async def test_export_covers_more_conversations_than_one_query_takes(pg_session_factory):  # noqa: F811
    async with pg_session_factory() as session:
        user = User(email="export-owner@example.com", display_name="Owner")
        session.add(user)
        await session.flush()
        workspace = Workspace(name="Large", slug="large", created_by_user_id=user.id)
        session.add(workspace)
        await session.flush()
        role = Role(workspace_id=workspace.id, name="owner", permissions=["*"])
        session.add(role)
        await session.flush()
        session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role_id=role.id))
        await session.execute(
            insert(Conversation),
            [
                {"workspace_id": workspace.id, "title": "c", "created_by_user_id": user.id}
                for _ in range(CONVERSATIONS - 1)
            ],
        )
        last = Conversation(workspace_id=workspace.id, title="last", created_by_user_id=user.id)
        session.add(last)
        await session.flush()
        session.add(
            Message(conversation_id=last.id, sender_type="user", sender_id=user.id, body="hello")
        )
        await session.commit()

        bundle = await SearchExportService(session).export_json(
            workspace_id=workspace.id, user_id=user.id
        )

    assert len(bundle["conversations"]) == CONVERSATIONS
    assert [m["body"] for m in bundle["messages"]] == ["hello"]
    assert bundle["truncated"] is False
