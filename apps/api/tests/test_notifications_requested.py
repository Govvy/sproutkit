"""`notifications.requested` entry point: publisher helper, delivery handler
(per-recipient channel/idempotency), and member-handler migration (AC-1..AC-17).
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import logging
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

import src.email.factory as factory
from src.db.session import SessionFactory, engine
from src.events.bus import EventMetadata
from src.events.publisher import request_notification
from src.events.subjects import Subjects
from src.models.audit import AuditLogEntry
from src.models.core import Notification
from src.models.workspace import User
from src.services.notifications import NotificationService
from tests.bus_doubles import RecordingBus, ReplayBus
from tests.conftest import register_user

SRC = Path(__file__).resolve().parents[1] / "src"
WS = "00000000-0000-0000-0000-000000000000"


class _RecordingCM:
    def __init__(self) -> None:
        self.pushed: list[dict] = []

    async def push(self, user_id=None, payload=None, **kwargs) -> None:
        self.pushed.append({"user_id": user_id, "payload": payload})

    async def push_many(self, *args, **kwargs) -> None: ...


def _payload(**overrides) -> dict:
    payload = {
        "workspace_id": WS,
        "user_ids": [str(uuid.uuid4())],
        "type": "member_joined",
        "title": "A joined",
        "body": "a joined",
        "metadata": {"workspace_name": "Acme"},
        "source_event_id": f"evt-{uuid.uuid4()}",
    }
    payload.update(overrides)
    return payload


async def _deliver(payload: dict, bus=None, correlation_id="corr-1"):
    bus = bus if bus is not None else RecordingBus()
    async with SessionFactory() as session:
        await NotificationService(session, bus).deliver_requested(
            payload, correlation_id=correlation_id
        )
    return bus


async def _rows(user_id: str, type: str = "member_joined") -> list[Notification]:
    async with SessionFactory() as session:
        result = await session.execute(
            select(Notification)
            .where(Notification.user_id == user_id, Notification.type == type)
            .order_by(Notification.created_at)
        )
        rows = list(result.scalars().all())
        for row in rows:
            await session.refresh(row)
        return rows


async def _count(user_id: str, type: str = "member_joined") -> int:
    return len(await _rows(user_id, type))


async def _set_channel(user_id: str, channel: str, type: str = "member_joined") -> None:
    async with SessionFactory() as session:
        await NotificationService(session).upsert_channels(user_id, {type: channel})


async def _me(client, tokens) -> dict:
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _wired():
    from src.events.factory import WorkflowRegistry
    from src.workflows import build_workflows

    bus = ReplayBus()
    cm = _RecordingCM()
    registry = WorkflowRegistry(bus)
    build_workflows(registry, bus, cm)
    return bus, registry, cm


# --- AC-2 publisher (T002) -------------------------------------------------


async def test_publisher_no_bus_is_noop():
    await request_notification(
        None, workspace_id=WS, user_ids=["u1"], type="t", title="T", source_event_id="e1"
    )


async def test_publisher_missing_source_event_id_publishes_nothing():
    bus = RecordingBus()
    await request_notification(
        bus, workspace_id=WS, user_ids=["u1"], type="t", title="T", source_event_id=None
    )
    await request_notification(
        bus, workspace_id=WS, user_ids=["u1"], type="t", title="T", source_event_id=""
    )
    assert bus.events == []


async def test_publisher_exact_payload_and_no_session():
    bus = RecordingBus()
    users = ["u1", "u2"]
    await request_notification(
        bus,
        workspace_id=WS,
        user_ids=users,
        type="member_joined",
        title="T",
        body="B",
        metadata={"k": 1},
        source_event_id="evt-9",
        correlation_id="corr-9",
    )
    assert "session" not in inspect.signature(request_notification).parameters
    assert len(bus.events) == 1
    subject, payload, correlation, transient = bus.events[0]
    assert subject == Subjects.NOTIFICATIONS_REQUESTED
    assert correlation == "corr-9"
    assert transient is False
    assert payload == {
        "workspace_id": WS,
        "user_ids": ["u1", "u2"],
        "type": "member_joined",
        "title": "T",
        "body": "B",
        "metadata": {"k": 1},
        "source_event_id": "evt-9",
    }
    assert payload["user_ids"] is not users


async def test_publisher_failure_propagates():
    class _Boom(RecordingBus):
        async def publish(self, *a, **k):
            raise RuntimeError("bus down")

    with pytest.raises(RuntimeError, match="bus down"):
        await request_notification(
            _Boom(), workspace_id=WS, user_ids=["u"], type="t", title="T", source_event_id="e"
        )


# --- AC-3/AC-4 validation + defaults (T003) --------------------------------


async def test_delivery_top_level_workspace_authoritative_and_defaults():
    user_id = str(uuid.uuid4())
    payload = _payload(
        user_ids=[user_id],
        workspace_id=WS,
        metadata={"workspace_id": "ws-meta", "workspace_name": "Acme"},
    )
    del payload["body"]
    bus = await _deliver(payload)
    (row,) = await _rows(user_id)
    assert row.workspace_id == WS
    assert row.body is None
    assert row.payload["workspace_name"] == "Acme"
    assert row.payload["source_event_id"] == payload["source_event_id"]
    fanout = bus.by_subject(Subjects.NOTIFICATIONS_CREATED)
    assert len(fanout) == 1
    assert fanout[0][1] == "corr-1"


@pytest.mark.parametrize(
    "drop",
    ["workspace_id", "type", "title", "source_event_id"],
)
async def test_delivery_missing_required_creates_nothing(drop, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    user_id = str(uuid.uuid4())
    payload = _payload(user_ids=[user_id])
    del payload[drop]
    await _deliver(payload)
    assert await _rows(user_id) == []
    assert sent == []


async def test_delivery_empty_user_ids_creates_nothing(monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    await _deliver(_payload(user_ids=[]))
    await _deliver(_payload(user_ids=["", None]))
    async with SessionFactory() as session:
        count = (await session.execute(select(func.count()).select_from(Notification))).scalar_one()
    assert count == 0
    assert sent == []


# --- AC-5/AC-6 channels (T003) ----------------------------------------------


async def test_delivery_off_channel_creates_nothing(app_client, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    user_id = str(uuid.uuid4())
    await _set_channel(user_id, "off")
    bus = await _deliver(_payload(user_ids=[user_id]))
    assert await _rows(user_id) == []
    assert sent == []
    assert bus.by_subject(Subjects.NOTIFICATIONS_CREATED) == []


async def test_delivery_inapp_and_no_preference_create_row_only(app_client, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    inapp_id, nopref_id = str(uuid.uuid4()), str(uuid.uuid4())
    await _set_channel(inapp_id, "in-app")
    await _deliver(_payload(user_ids=[inapp_id, nopref_id]))
    assert await _count(inapp_id) == 1
    assert await _count(nopref_id) == 1
    assert sent == []


async def test_delivery_email_channel_row_email_fanout_no_audit(app_client, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "req-email@example.com")
    me = await _me(app_client, tokens)
    await _set_channel(me["id"], "email")
    sent.clear()  # drop registration verification emails
    bus = await _deliver(
        _payload(
            user_ids=[me["id"]],
            title="Hello Title",
            body="Body text",
            metadata={"workspace_name": "Acme Corp"},
        )
    )
    assert await _count(me["id"]) == 1
    assert len(sent) == 1
    assert sent[0].to == "req-email@example.com"
    assert sent[0].subject == "Hello Title"
    assert "Body text" in sent[0].text_body
    assert "Acme Corp" in sent[0].text_body
    assert "unsubscribe?token=" in sent[0].text_body
    assert len(bus.by_subject(Subjects.NOTIFICATIONS_CREATED)) == 1
    assert bus.audit() == []


# --- AC-7 email failure audits (T004) ---------------------------------------


async def test_delivery_email_no_recipient_audits_and_keeps_row():
    ghost = str(uuid.uuid4())
    await _set_channel(ghost, "email")
    bus = await _deliver(_payload(user_ids=[ghost]))
    assert await _count(ghost) == 1
    assert bus.actions() == ["notification.email_failed"]
    payload = bus.audit()[0][0]
    assert payload["details"] == {
        "user_id": ghost,
        "type": "member_joined",
        "email": None,
        "reason": "no_recipient",
    }
    assert payload["resource_type"] == "notification"
    assert bus.audit()[0][1] == "corr-1"


async def test_delivery_email_no_address_audits_and_keeps_row(app_client):
    from src.models.workspace import User

    tokens = await register_user(app_client, "req-noaddr@example.com")
    me = await _me(app_client, tokens)
    async with SessionFactory() as session:
        user = await session.get(User, me["id"])
        user.email = ""
        await session.commit()
    await _set_channel(me["id"], "email")
    bus = await _deliver(_payload(user_ids=[me["id"]]))
    assert await _count(me["id"]) == 1
    assert bus.audit()[0][0]["details"] == {
        "user_id": me["id"],
        "type": "member_joined",
        "email": "",
        "reason": "no_email",
    }


async def test_delivery_email_send_failed_audits_and_keeps_row(app_client, monkeypatch):
    async def _send(msg):
        return False

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "req-sendfail@example.com")
    me = await _me(app_client, tokens)
    await _set_channel(me["id"], "email")
    bus = await _deliver(_payload(user_ids=[me["id"]]))
    assert await _count(me["id"]) == 1
    assert bus.audit()[0][0]["details"]["reason"] == "send_failed"
    assert bus.audit()[0][0]["details"]["email"] == "req-sendfail@example.com"


# --- AC-8 redelivery (T004) ---------------------------------------------------


async def test_redelivery_no_second_row_email_fanout_or_audit(app_client, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "req-redeliver@example.com")
    me = await _me(app_client, tokens)
    await _set_channel(me["id"], "email")
    sent.clear()
    bus, registry, cm = _wired()
    await registry.wire()
    payload = _payload(user_ids=[me["id"]])
    await bus.publish(Subjects.NOTIFICATIONS_REQUESTED, payload, correlation_id="corr-r")
    assert await _count(me["id"]) == 1
    assert len(sent) == 1
    assert len(cm.pushed) == 1
    await bus.redeliver(Subjects.NOTIFICATIONS_REQUESTED)
    assert await _count(me["id"]) == 1
    assert len(sent) == 1
    assert len(cm.pushed) == 1


async def test_redelivery_no_recipient_audit_stays_one_db_row():
    ghost = str(uuid.uuid4())
    await _set_channel(ghost, "email")
    bus, registry, _cm = _wired()
    await registry.wire()
    await bus.publish(Subjects.NOTIFICATIONS_REQUESTED, _payload(user_ids=[ghost]))

    async def audit_rows() -> list[AuditLogEntry]:
        async with SessionFactory() as session:
            result = await session.execute(
                select(AuditLogEntry).where(AuditLogEntry.action == "notification.email_failed")
            )
            return list(result.scalars().all())

    assert len(await audit_rows()) == 1
    await bus.redeliver(Subjects.NOTIFICATIONS_REQUESTED)
    assert await _count(ghost) == 1
    assert len(await audit_rows()) == 1


async def test_redelivery_delivers_not_yet_delivered_recipients():
    first_id, second_id = str(uuid.uuid4()), str(uuid.uuid4())
    payload = _payload(user_ids=[first_id], source_event_id="evt-shared")
    await _deliver(payload)
    await _deliver({**payload, "user_ids": [first_id, second_id]})
    assert await _count(first_id) == 1
    assert await _count(second_id) == 1


# --- #2014 conversation_message: no-immediate-email delivery rule (T001/T002) --

CONV = "conversation_message"


def _conv_payload(user_ids, **overrides) -> dict:
    return _payload(type=CONV, user_ids=user_ids, **overrides)


async def test_conversation_message_channel_matrix(app_client, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "conv-email2014@example.com")
    me = await _me(app_client, tokens)
    sent.clear()
    off_id, inapp_id, nopref_id = (str(uuid.uuid4()) for _ in range(3))
    await _set_channel(off_id, "off", type=CONV)
    await _set_channel(inapp_id, "in-app", type=CONV)
    await _set_channel(me["id"], "email", type=CONV)
    bus = await _deliver(_conv_payload([off_id, inapp_id, nopref_id, me["id"]]))
    assert await _rows(off_id, CONV) == []
    assert await _count(inapp_id, CONV) == 1
    assert await _count(nopref_id, CONV) == 1
    assert await _count(me["id"], CONV) == 1
    assert sent == []
    assert bus.audit() == []


async def test_conversation_message_email_missing_user_keeps_row_no_audit():
    ghost = str(uuid.uuid4())
    await _set_channel(ghost, "email", type=CONV)
    bus = await _deliver(_conv_payload([ghost]))
    assert await _count(ghost, CONV) == 1
    assert bus.audit() == []


async def test_conversation_message_email_no_address_keeps_row_no_audit(app_client):
    tokens = await register_user(app_client, "conv-noaddr2014@example.com")
    me = await _me(app_client, tokens)
    async with SessionFactory() as session:
        user = await session.get(User, me["id"])
        user.email = ""
        await session.commit()
    await _set_channel(me["id"], "email", type=CONV)
    bus = await _deliver(_conv_payload([me["id"]]))
    assert await _count(me["id"], CONV) == 1
    assert bus.audit() == []


async def test_conversation_message_existing_row_redelivery_no_email_or_audit(
    app_client, monkeypatch
):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "conv-redeliver2014@example.com")
    me = await _me(app_client, tokens)
    await _set_channel(me["id"], "email", type=CONV)
    sent.clear()
    bus = RecordingBus()
    payload = _conv_payload([me["id"]])
    await _deliver(payload, bus=bus)
    await _deliver(payload, bus=bus)
    assert await _count(me["id"], CONV) == 1
    assert sent == []
    assert bus.audit() == []


async def test_conversation_message_existing_row_missing_and_no_address_no_audit(app_client):
    ghost = str(uuid.uuid4())
    await _set_channel(ghost, "email", type=CONV)
    tokens = await register_user(app_client, "conv-redeliver-noaddr@example.com")
    me = await _me(app_client, tokens)
    async with SessionFactory() as session:
        user = await session.get(User, me["id"])
        user.email = ""
        await session.commit()
    await _set_channel(me["id"], "email", type=CONV)
    bus = RecordingBus()
    payload = _conv_payload([ghost, me["id"]])
    await _deliver(payload, bus=bus)
    await _deliver(payload, bus=bus)
    assert await _count(ghost, CONV) == 1
    assert await _count(me["id"], CONV) == 1
    assert bus.audit() == []


async def test_conversation_message_channel_change_to_email_between_attempts_no_email(
    app_client, monkeypatch
):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "conv-channelchange@example.com")
    me = await _me(app_client, tokens)
    await _set_channel(me["id"], "in-app", type=CONV)
    bus = RecordingBus()
    payload = _conv_payload([me["id"]])
    await _deliver(payload, bus=bus)
    await _set_channel(me["id"], "email", type=CONV)
    sent.clear()
    await _deliver(payload, bus=bus)
    assert await _count(me["id"], CONV) == 1
    assert sent == []
    assert bus.audit() == []


async def test_conversation_message_off_then_email_creates_row_no_email_or_audit(monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    user_id = str(uuid.uuid4())
    await _set_channel(user_id, "off", type=CONV)
    bus = RecordingBus()
    payload = _conv_payload([user_id])
    await _deliver(payload, bus=bus)
    assert await _rows(user_id, CONV) == []
    await _set_channel(user_id, "email", type=CONV)
    await _deliver(payload, bus=bus)
    assert await _count(user_id, CONV) == 1
    assert sent == []
    assert bus.audit() == []


# --- AC-9 concurrent duplicates, single process (T004) -----------------------


async def test_concurrent_duplicates_one_row_at_most_one_email(app_client, monkeypatch):
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        await asyncio.sleep(0)  # yield while delivery holds the stripe
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    tokens = await register_user(app_client, "req-concurrent@example.com")
    me = await _me(app_client, tokens)
    await _set_channel(me["id"], "email")
    sent.clear()
    payload = _payload(user_ids=[me["id"]])
    bus = RecordingBus()

    async def run():
        async with SessionFactory() as session:
            await NotificationService(session, bus).deliver_requested(payload)

    await asyncio.gather(run(), run())
    assert await _count(me["id"]) == 1
    assert len(sent) == 1
    assert len(bus.by_subject(Subjects.NOTIFICATIONS_CREATED)) == 1


def test_concurrent_duplicates_across_two_event_loops(monkeypatch, caplog):
    # R1: stripe locks created on one loop must not be reused on a later loop
    # in the same process. Two sequential asyncio.run() executions deliver the
    # same payload concurrently (gather); the second loop must find the
    # existing row and skip as a duplicate, not skip via the delivery-failed
    # except (asserted via caplog, since deliver_requested returns None).
    sent: list = []

    async def _send(msg):
        sent.append(msg)
        await asyncio.sleep(0)  # yield while delivery holds the stripe
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    user_id = str(uuid.uuid4())
    payload = _payload(user_ids=[user_id])
    bus = RecordingBus()

    async def _run_once(seed_user: bool) -> int:
        # Pooled aiosqlite connections belong to the loop that opened them;
        # start each run from an empty pool and leave it empty for the next.
        await engine.dispose()
        if seed_user:
            async with SessionFactory() as session:
                session.add(User(id=user_id, email=f"{user_id}@example.com", display_name="T"))
                await session.commit()
            await _set_channel(user_id, "email")

        async def run():
            async with SessionFactory() as session:
                await NotificationService(session, bus).deliver_requested(payload)

        await asyncio.gather(run(), run())
        count = await _count(user_id)
        await engine.dispose()
        return count

    with caplog.at_level(logging.DEBUG, logger="src.services.notifications"):
        assert asyncio.run(_run_once(seed_user=True)) == 1
        assert len(sent) == 1
        assert asyncio.run(_run_once(seed_user=False)) == 1
    assert len(sent) == 1
    assert len(bus.by_subject(Subjects.NOTIFICATIONS_CREATED)) == 1
    assert "delivery failed" not in caplog.text
    assert "different event loop" not in caplog.text


# --- AC-10 multi-recipient + isolation (T004) ---------------------------------


async def test_multi_recipient_duplicates_and_empties_collapse():
    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    await _deliver(_payload(user_ids=[u1, u1, "", None, u2, u1]))
    assert await _count(u1) == 1
    assert await _count(u2) == 1


async def test_isolation_handled_email_error_keeps_row_others_delivered(app_client, monkeypatch):
    from src.email.base import EmailSendError

    sent: list = []

    async def _send(msg):
        if msg.to == "req-mid@example.com":
            raise EmailSendError("smtp down")
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)
    ids = []
    for name in ("req-first", "req-mid", "req-third"):
        tokens = await register_user(app_client, f"{name}@example.com")
        me = await _me(app_client, tokens)
        ids.append(me["id"])
        await _set_channel(me["id"], "email")
    sent.clear()
    bus = await _deliver(_payload(user_ids=ids))
    for uid in ids:
        assert await _count(uid) == 1
    assert [m.to for m in sent] == ["req-first@example.com", "req-third@example.com"]
    assert bus.actions() == ["notification.email_failed"]
    assert bus.audit()[0][0]["details"]["reason"] == "send_failed"
    assert bus.audit()[0][0]["details"]["user_id"] == ids[1]


async def test_isolation_session_aborting_error_rolls_back_and_continues(monkeypatch):
    from sqlalchemy import text

    u1, bad, u3 = (str(uuid.uuid4()) for _ in range(3))
    original = NotificationService.create

    async def _flaky(self, **kwargs):
        if kwargs.get("user_id") == bad:
            # Poison the shared session the way a real flush/commit failure
            # would; without rollback the next recipient hits
            # PendingRollbackError.
            await self._session.execute(text("SELECT * FROM no_such_table_xyz"))
        return await original(self, **kwargs)

    monkeypatch.setattr(NotificationService, "create", _flaky)
    async with SessionFactory() as session:
        await NotificationService(session, RecordingBus()).deliver_requested(
            _payload(user_ids=[u1, bad, u3])
        )
        # Session usable afterwards on the same instance.
        count = (await session.execute(select(func.count()).select_from(Notification))).scalar_one()
    assert count == 2
    assert await _count(u1) == 1
    assert await _count(bad) == 0
    assert await _count(u3) == 1


# --- AC-11..AC-14 member handler capture (T005) ------------------------------


class _CaptureRegistry:
    def __init__(self) -> None:
        self.handlers: dict[str, object] = {}

    def register(self, subject, handler, *, fanout: bool = False) -> None:
        self.handlers[subject] = handler


def _capture(bus=None):
    from src.workflows import build_workflows

    # Reuse _CaptureRegistry defined below at call time? (defined above)
    bus = bus if bus is not None else RecordingBus()
    registry = _CaptureRegistry()
    build_workflows(registry, bus, _RecordingCM())
    return bus, registry.handlers


async def test_invited_handler_publishes_preserving_content():
    bus, handlers = _capture()
    handler = handlers[Subjects.WORKSPACE_MEMBER_INVITED]
    metadata = EventMetadata(
        subject=Subjects.WORKSPACE_MEMBER_INVITED, event_id="evt-inv", correlation_id="corr-inv"
    )
    await handler(
        {
            "user_id": str(uuid.uuid4()),
            "workspace_id": WS,
            "workspace_name": "Acme",
            "invitation_id": "inv-1",
            "invited_by": "Owner",
            # no title/body: defaults apply
        },
        metadata,
    )
    events = bus.by_subject(Subjects.NOTIFICATIONS_REQUESTED)
    assert len(events) == 1
    payload, correlation, _t = events[0]
    assert correlation == "corr-inv"
    assert len(payload["user_ids"]) == 1
    assert payload["workspace_id"] == WS
    assert payload["type"] == "workspace_invitation"
    assert payload["title"] == "You were invited to a workspace"
    assert payload["body"] == ""
    assert payload["source_event_id"] == "evt-inv"
    assert payload["metadata"]["url"]
    assert payload["metadata"]["invitation_id"] == "inv-1"
    assert payload["metadata"]["invited_by"] == "Owner"
    assert payload["metadata"]["workspace_name"] == "Acme"

    bus2, handlers2 = _capture()
    await handlers2[Subjects.WORKSPACE_MEMBER_INVITED](
        {"workspace_id": WS},
        EventMetadata(subject=Subjects.WORKSPACE_MEMBER_INVITED, event_id="evt-x"),
    )
    assert bus2.by_subject(Subjects.NOTIFICATIONS_REQUESTED) == []


async def _seed_members(rows: list[tuple[str, str]]) -> str:
    from src.models.workspace import ACTIVE_MEMBERSHIP_STATUSES, WorkspaceMember  # noqa: F401

    workspace_id = str(uuid.uuid4())
    async with SessionFactory() as session:
        for user_id, status in rows:
            session.add(
                WorkspaceMember(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    role_id=str(uuid.uuid4()),
                    status=status,
                )
            )
        await session.commit()
    return workspace_id


async def test_joined_handler_two_variants_and_exclusions():
    inviter, joiner, m2, m3, inactive = (str(uuid.uuid4()) for _ in range(5))
    workspace_id = await _seed_members(
        [
            (inviter, "active"),
            (joiner, "active"),
            (m2, "active"),
            (m3, "active"),
            (inactive, "suspended"),
        ]
    )
    bus, handlers = _capture()
    metadata = EventMetadata(
        subject=Subjects.WORKSPACE_MEMBER_JOINED, event_id="evt-join", correlation_id="corr-j"
    )
    await handlers[Subjects.WORKSPACE_MEMBER_JOINED](
        {
            "workspace_id": workspace_id,
            "user_id": joiner,
            "workspace_name": "Acme",
            "user_name": "Jo",
            "invited_by_user_id": inviter,
        },
        metadata,
    )
    events = bus.by_subject(Subjects.NOTIFICATIONS_REQUESTED)
    assert len(events) == 2
    by_recipients = {tuple(p["user_ids"]): p for p, _c, _t in events}
    assert (inviter,) in by_recipients
    assert by_recipients[(inviter,)]["body"] == "Jo accepted your invitation to the Acme workspace."
    member_payloads = [p for p in events if p[0]["user_ids"] != [inviter]]
    assert len(member_payloads) == 1
    assert set(member_payloads[0][0]["user_ids"]) == {m2, m3}
    assert member_payloads[0][0]["body"] == "Jo joined the Acme workspace."
    for payload, correlation, _t in events:
        assert correlation == "corr-j"
        assert payload["workspace_id"] == workspace_id
        assert payload["type"] == "member_joined"
        assert payload["title"] == "Jo joined Acme"
        assert payload["source_event_id"] == "evt-join"

    # Missing workspace/joiner: nothing.
    bus2, handlers2 = _capture()
    await handlers2[Subjects.WORKSPACE_MEMBER_JOINED](
        {"workspace_id": workspace_id},
        EventMetadata(subject=Subjects.WORKSPACE_MEMBER_JOINED, event_id="evt-y"),
    )
    assert bus2.by_subject(Subjects.NOTIFICATIONS_REQUESTED) == []


async def test_joined_selection_before_publish_probe_read_failure(monkeypatch):
    """PC-04: membership read raising must yield zero publishes."""
    import src.workflows as workflows_module

    inviter, joiner = str(uuid.uuid4()), str(uuid.uuid4())
    workspace_id = str(uuid.uuid4())
    real_factory = workflows_module.SessionFactory

    class _SelectiveSession:
        def __init__(self) -> None:
            self._real = real_factory()

        async def __aenter__(self):
            await self._real.__aenter__()
            return self

        async def __aexit__(self, *a):
            return await self._real.__aexit__(*a)

        async def execute(self, stmt, *a, **k):
            if "workspace_members" in str(stmt).lower():
                raise SQLAlchemyError("membership read failed", {}, Exception("boom"))
            return await self._real.execute(stmt, *a, **k)

        def __getattr__(self, name):
            return getattr(self._real, name)

    monkeypatch.setattr(workflows_module, "SessionFactory", lambda: _SelectiveSession())
    bus, handlers = _capture()
    with pytest.raises(SQLAlchemyError):
        await handlers[Subjects.WORKSPACE_MEMBER_JOINED](
            {
                "workspace_id": workspace_id,
                "user_id": joiner,
                "workspace_name": "Acme",
                "user_name": "Jo",
                "invited_by_user_id": inviter,
            },
            EventMetadata(subject=Subjects.WORKSPACE_MEMBER_JOINED, event_id="evt-probe"),
        )
    assert bus.by_subject(Subjects.NOTIFICATIONS_REQUESTED) == []


async def test_role_changed_and_removed_handlers_publish():
    bus, handlers = _capture()
    role_user, removed_user = str(uuid.uuid4()), str(uuid.uuid4())
    await handlers[Subjects.WORKSPACE_MEMBER_ROLE_CHANGED](
        {
            "workspace_id": WS,
            "workspace_name": "Acme Corp",
            "user_id": role_user,
            "changed_by_user_id": "someone-else",
            "changed_by_name": "Test U.",
            "from_role": "editor",
            "to_role": "viewer",
        },
        EventMetadata(
            subject=Subjects.WORKSPACE_MEMBER_ROLE_CHANGED,
            event_id="evt-role",
            correlation_id="corr-role",
        ),
    )
    await handlers[Subjects.WORKSPACE_MEMBER_REMOVED](
        {
            "workspace_id": WS,
            "workspace_name": "Acme Corp",
            "user_id": removed_user,
            "removed_by_name": "Admin A.",
        },
        EventMetadata(
            subject=Subjects.WORKSPACE_MEMBER_REMOVED,
            event_id="evt-rem",
            correlation_id="corr-rem",
        ),
    )
    events = bus.by_subject(Subjects.NOTIFICATIONS_REQUESTED)
    assert len(events) == 2
    role_payload, role_corr, _ = events[0]
    assert role_corr == "corr-role"
    assert role_payload["user_ids"] == [role_user]
    assert role_payload["type"] == "member_role_changed"
    assert role_payload["title"] == "Your role changed in Acme Corp"
    assert role_payload["body"] == "Test U. changed your role from editor to viewer."
    assert role_payload["source_event_id"] == "evt-role"
    assert role_payload["metadata"]["from_role"] == "editor"
    assert role_payload["metadata"]["to_role"] == "viewer"
    assert role_payload["metadata"]["changed_by"] == "Test U."
    rem_payload, rem_corr, _ = events[1]
    assert rem_corr == "corr-rem"
    assert rem_payload["user_ids"] == [removed_user]
    assert rem_payload["type"] == "member_removed"
    assert rem_payload["title"] == "You were removed from Acme Corp"
    assert rem_payload["body"] == "Admin A. removed you from the Acme Corp workspace."
    assert rem_payload["source_event_id"] == "evt-rem"


# --- AC-15 guard (T006) -------------------------------------------------------


def test_guard_no_removed_helper_or_private_delivery_access():
    forbidden_attr = {"_find_by_source_event", "_payload", "_audit_email_failure"}
    violations = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "_create_notification":
                violations.append(f"{path}:{node.lineno} references _create_notification")
            if isinstance(node, ast.Attribute) and node.attr == "_create_notification":
                violations.append(f"{path}:{node.lineno} references _create_notification")
            if (
                isinstance(node, ast.Attribute)
                and node.attr in forbidden_attr
                and path.resolve() != (SRC / "services/notifications.py").resolve()
                # A class calling its own same-named private (e.g.
                # AuditService._find_by_source_event) is not delivery access.
                and not (isinstance(node.value, ast.Name) and node.value.id == "self")
            ):
                violations.append(f"{path}:{node.lineno} accesses {node.attr}")
            if isinstance(node, ast.FunctionDef) and node.name == "_create_notification":
                violations.append(f"{path}:{node.lineno} defines _create_notification")
    assert not violations, violations


def test_guard_member_handlers_do_not_create_resolve_or_send():
    tree = ast.parse((SRC / "workflows/__init__.py").read_text())
    member_handlers = {
        "on_member_invited",
        "on_member_joined",
        "on_member_role_changed",
        "on_member_removed",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name in member_handlers:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                    assert sub.func.attr not in {"create", "resolve_channel", "send_email"}, (
                        f"{node.name} calls .{sub.func.attr} at line {sub.lineno}"
                    )
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    assert sub.func.id not in {"send_email"}, node.name
    # #2014 (F2): the conversation handler must have no session at all after
    # migration — no preference read, no direct write, no delivery access.
    source = (SRC / "workflows/__init__.py").read_text()
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_conversation_message":
            segment = ast.get_source_segment(source, node) or ""
            for name in ("NotificationPreference", "SessionFactory"):
                assert name not in segment, f"on_conversation_message references {name}"
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                    assert sub.func.attr not in {
                        "create",
                        "create_many",
                        "resolve_channel",
                        "send_email",
                    }, f"on_conversation_message calls .{sub.func.attr} at line {sub.lineno}"
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    assert sub.func.id not in {
                        "send_email",
                        "NotificationPreference",
                        "SessionFactory",
                    }, node.name
                if isinstance(sub, ast.Name):
                    assert sub.id not in {"NotificationPreference", "SessionFactory"}, (
                        f"on_conversation_message references {sub.id} at line {sub.lineno}"
                    )
                if isinstance(sub, ast.Attribute):
                    assert sub.attr not in {"NotificationPreference", "SessionFactory"}, (
                        f"on_conversation_message references .{sub.attr} at line {sub.lineno}"
                    )
            break


# --- AC-10 guard (T008) ---------------------------------------------------------

_DELIVERY_ALLOW_PREFERENCE_FILES = {
    "services/notifications.py",  # delivery code itself
    "models/core.py",  # the preference table definition (ClassDef, not a read)
    "models/__init__.py",  # pure re-export import, not a read
}
_DELIVERY_ALLOW_SEND_FILES = {
    "services/notifications.py",  # delivery code itself (incl. the digest method)
    "email/factory.py",  # the send implementation (a def, not a call)
}
_DELIVERY_ALLOW_SEND_FUNCTIONS = {
    # (rel path, enclosing function): the only non-delivery senders.
    ("workflows/__init__.py", "on_invitation_created"),  # invitation email, not a user notification
    ("api/routes/auth.py", "_send_verification"),
    ("api/routes/auth.py", "forgot_password"),
}


def _delivery_offenders(source: str, rel: str) -> list[str]:
    """Flag preference reads and notification sends outside delivery code.

    Flags `NotificationPreference` name/attribute references and import
    bindings, and `send_email` name/attribute calls and import bindings.
    File-scoped allowances exempt whole modules for their category;
    function-scoped allowances exempt sends inside the named function only.
    """
    tree = ast.parse(source)
    # (lineno, kind, enclosing function or "" at module level)
    found: list[tuple[int, str, str]] = []

    def visit(node: ast.AST, func_stack: tuple[str, ...]) -> None:
        enclosing = func_stack[-1] if func_stack else ""
        if isinstance(node, ast.Name) and node.id == "NotificationPreference":
            found.append((node.lineno, "preference", enclosing))
        elif isinstance(node, ast.Attribute) and node.attr == "NotificationPreference":
            found.append((node.lineno, "preference", enclosing))
        elif isinstance(node, (ast.ImportFrom, ast.Import)):
            for alias in node.names:
                if (
                    alias.name == "NotificationPreference"
                    or alias.asname == "NotificationPreference"
                ):
                    found.append((node.lineno, "preference", enclosing))
                    break
                if alias.name == "send_email" or alias.asname == "send_email":
                    found.append((node.lineno, "send-import", enclosing))
                    break
        elif isinstance(node, ast.Call):
            called = node.func
            if isinstance(called, ast.Name) and called.id == "send_email":
                found.append((node.lineno, "send-call", enclosing))
            elif isinstance(called, ast.Attribute) and called.attr == "send_email":
                found.append((node.lineno, "send-call", enclosing))
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, func_stack + (child.name,))
            else:
                visit(child, func_stack)

    visit(tree, ())
    offenders: list[str] = []
    for lineno, kind, enclosing in found:
        if kind == "preference":
            if rel in _DELIVERY_ALLOW_PREFERENCE_FILES:
                continue
            offenders.append(f"{rel}:{lineno} references NotificationPreference")
            continue
        if rel in _DELIVERY_ALLOW_SEND_FILES:
            continue
        if (rel, enclosing) in _DELIVERY_ALLOW_SEND_FUNCTIONS:
            continue
        verb = "imports" if kind == "send-import" else "calls"
        offenders.append(f"{rel}:{lineno} {verb} send_email")
    return offenders


def test_guard_notification_delivery_ownership():
    """AC-10/AC-1: only delivery code reads preferences or sends user mail."""
    offenders: list[str] = []
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        offenders.extend(_delivery_offenders(path.read_text(), rel))
    assert not offenders, offenders


def test_guard_delivery_offenders_name_synthetic_violations():
    """AC-10: the detector fails on new offenders (proves the guard bites)."""
    # (a) Preference name reference in an unlisted module.
    offenders = _delivery_offenders(
        "from src.db.session import SessionFactory\n\n\n"
        "async def widgets_handler(session, user_id):\n"
        "    row = await session.get(NotificationPreference, user_id)\n",
        "api/routes/widgets.py",
    )
    assert len(offenders) == 1
    assert offenders[0].startswith("api/routes/widgets.py:5")
    assert "NotificationPreference" in offenders[0]
    # (b) Plain send_email call in an unlisted function.
    offenders = _delivery_offenders(
        "async def widgets_handler(session, user):\n"
        "    from src.email.factory import send_email\n"
        "    await send_email(make(user.email))\n",
        "api/routes/widgets.py",
    )
    assert any(
        o.startswith("api/routes/widgets.py:3") and "calls send_email" in o for o in offenders
    )
    # (c) Attribute send call outside the allowed auth functions.
    offenders = _delivery_offenders(
        "async def reset_something(session, user):\n"
        "    await email_factory.send_email(make(user.email))\n",
        "api/routes/auth.py",
    )
    assert len(offenders) == 1
    assert offenders[0].startswith("api/routes/auth.py:2")
    # (d) The allowed invitation sender passes.
    offenders = _delivery_offenders(
        "async def on_invitation_created(session, payload):\n    await send_email(make(payload))\n",
        "workflows/__init__.py",
    )
    assert offenders == []
    # (e) Aliased imports in an unlisted module still offend.
    offenders = _delivery_offenders(
        "from src.email.factory import send_email as mail\n"
        "from src.models.core import NotificationPreference as NP\n",
        "api/routes/widgets.py",
    )
    assert len(offenders) == 2
    assert all(o.startswith("api/routes/widgets.py:") for o in offenders)


async def test_delivery_of_unregistered_type_succeeds_but_preference_write_rejected():
    """AC-5 (#2013): delivery never consults the registry; preference writes do."""
    user_id = str(uuid.uuid4())
    await _deliver(_payload(type="zz_unregistered_2013", user_ids=[user_id]))
    assert await _count(user_id, "zz_unregistered_2013") == 1
    async with SessionFactory() as session:
        with pytest.raises(ValueError, match="unknown type"):
            await NotificationService(session).upsert_channels(
                user_id, {"zz_unregistered_2013": "email"}
            )
