"""Tests: the durable message.created consumer and the participant_user_ids normalizer.

The durable consumer publishes one `notifications.requested` request naming
the selected recipients from `participant_user_ids` (#2014); it writes no
rows itself. A malformed payload must be rejected (nothing published); a
valid list must name each non-sender recipient, deduped in first-seen order.
The tail covers the shared normalizer (`_participant_user_ids`) directly:
absent / None / empty list / bare string / non-string, empty,
whitespace-only, or whitespace-padded items / dict payload / dedupe + order,
plus the malformed-field warning (#1514, #1564).
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import select

from src.db.session import SessionFactory
from src.events.bus import EventMetadata
from src.events.factory import WorkflowRegistry
from src.events.subjects import Subjects
from src.models.core import Notification, NotificationPreference
from src.workflows import _participant_user_ids, build_workflows
from tests.bus_doubles import RecordingBus


def _wired() -> tuple:
    bus = RecordingBus()
    registry = WorkflowRegistry(bus)
    build_workflows(registry, bus, connection_manager=None)
    handler = next(iter(registry._entries[Subjects.CONVERSATION_MESSAGE_CREATED].values()))[0]
    return handler, bus


def _published(bus) -> list[tuple[dict, str | None, bool]]:
    return bus.by_subject(Subjects.NOTIFICATIONS_REQUESTED)


def _meta(**overrides) -> EventMetadata:
    values = {"subject": Subjects.CONVERSATION_MESSAGE_CREATED}
    values.update(overrides)
    return EventMetadata(**values)


async def _notification_user_ids() -> list[str]:
    async with SessionFactory() as session:
        result = await session.execute(select(Notification.user_id))
        return sorted(r[0] for r in result.all())


async def test_durable_message_creates_pointer_per_non_sender_recipient():
    handler, bus = _wired()
    sender, recipient_a, recipient_b = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    workspace_id, conversation_id, message_id = (
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        str(uuid.uuid4()),
    )
    await handler(
        {
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "message_id": message_id,
            "sender_id": sender,
            "sender_type": "user",
            "title": "Hello",
            "workspace_name": "Acme",
            "body_preview": "hi there",
            "sender_name": "Sue",
            "participant_user_ids": [recipient_b, sender, recipient_a, sender],
        },
        _meta(event_id="evt-durable-1", correlation_id="corr-durable-1"),
    )

    published = _published(bus)
    assert len(published) == 1
    payload, correlation, _transient = published[0]
    assert payload["user_ids"] == [recipient_b, recipient_a]
    assert payload["workspace_id"] == workspace_id
    assert payload["type"] == "conversation_message"
    assert payload["title"] == "Hello"
    assert payload["body"] == "hi there"
    assert payload["source_event_id"] == "evt-durable-1"
    assert correlation == "corr-durable-1"
    assert payload["metadata"] == {
        "workspace_id": workspace_id,
        "workspace_name": "Acme",
        "conversation_id": conversation_id,
        "message_id": message_id,
        "sender_id": sender,
        "sender_name": "Sue",
    }
    # The handler publishes only; delivery (which writes rows) is not wired here.
    assert await _notification_user_ids() == []


async def test_durable_message_malformed_participants_write_nothing():
    handler, bus = _wired()
    for malformed in (
        "u1",
        ["u1", 42],
        ["u1", ""],
        ["u1", " "],
        ["u1", "u1 "],
        {"a": "b"},
        42,
    ):
        await handler(
            {
                "workspace_id": str(uuid.uuid4()),
                "conversation_id": str(uuid.uuid4()),
                "sender_id": str(uuid.uuid4()),
                "participant_user_ids": malformed,
            },
            _meta(),
        )

    assert _published(bus) == []
    assert await _notification_user_ids() == []


async def test_durable_nonuser_sender_included_and_absent_sender_type_excluded():
    sender = str(uuid.uuid4())
    other = str(uuid.uuid4())
    base = {
        "workspace_id": str(uuid.uuid4()),
        "conversation_id": str(uuid.uuid4()),
        "sender_id": sender,
        "participant_user_ids": [sender, other],
    }
    handler, bus = _wired()
    await handler({**base, "sender_type": "agent"}, _meta())
    assert _published(bus)[0][0]["user_ids"] == [sender, other]

    handler, bus = _wired()
    await handler(base, _meta())
    assert _published(bus)[0][0]["user_ids"] == [other]


async def test_durable_missing_ids_and_empty_selection_publish_nothing():
    handler, bus = _wired()
    sender = str(uuid.uuid4())
    other = str(uuid.uuid4())
    workspace_id = str(uuid.uuid4())
    conversation_id = str(uuid.uuid4())
    cases = (
        {"conversation_id": conversation_id, "sender_id": sender, "participant_user_ids": [other]},
        {"workspace_id": workspace_id, "sender_id": sender, "participant_user_ids": [other]},
        {"workspace_id": workspace_id, "conversation_id": conversation_id, "sender_id": sender},
        {
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "sender_id": sender,
            "participant_user_ids": [],
        },
        {
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "sender_id": sender,
            "sender_type": "user",
            "participant_user_ids": [sender, sender],
        },
    )
    for payload in cases:
        await handler(payload, _meta())
    assert _published(bus) == []


async def test_durable_off_preference_recipient_still_named_in_publish():
    handler, bus = _wired()
    off_recipient, other = str(uuid.uuid4()), str(uuid.uuid4())
    async with SessionFactory() as session:
        session.add(
            NotificationPreference(
                user_id=off_recipient, type="conversation_message", channel="off"
            )
        )
        await session.commit()
    await handler(
        {
            "workspace_id": str(uuid.uuid4()),
            "conversation_id": str(uuid.uuid4()),
            "sender_id": str(uuid.uuid4()),
            "participant_user_ids": [off_recipient, other],
        },
        _meta(),
    )
    published = _published(bus)
    assert len(published) == 1
    assert published[0][0]["user_ids"] == [off_recipient, other]


async def test_durable_title_fallback_chain_and_defaults():
    workspace_id = str(uuid.uuid4())
    conversation_id = str(uuid.uuid4())
    sender_id = str(uuid.uuid4())
    participant_id = str(uuid.uuid4())
    # Title absent -> workspace name; body preview present.
    handler, bus = _wired()
    await handler(
        {
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "sender_id": sender_id,
            "workspace_name": "Acme",
            "body_preview": "preview",
            "participant_user_ids": [participant_id],
        },
        _meta(event_id="evt-title-1", correlation_id="corr-title-1"),
    )
    payload, correlation, _t = _published(bus)[0]
    assert payload["title"] == "Acme"
    assert payload["body"] == "preview"
    assert payload["metadata"]["sender_name"] == "Someone"
    assert payload["metadata"]["message_id"] is None
    assert payload["source_event_id"] == "evt-title-1"
    assert correlation == "corr-title-1"

    # Title and workspace name absent -> "New message"; metadata name defaults
    # to "workspace"; body_preview absent -> "".
    handler, bus = _wired()
    await handler(
        {
            "workspace_id": workspace_id,
            "conversation_id": conversation_id,
            "sender_id": sender_id,
            "participant_user_ids": [participant_id],
        },
        _meta(),
    )
    payload, _c, _t = _published(bus)[0]
    assert payload["title"] == "New message"
    assert payload["body"] == ""
    assert payload["metadata"] == {
        "workspace_id": workspace_id,
        "workspace_name": "workspace",
        "conversation_id": conversation_id,
        "message_id": None,
        "sender_id": sender_id,
        "sender_name": "Someone",
    }


async def test_durable_message_malformed_participants_logs_warning(caplog):
    """A present-but-malformed field logs a warning carrying the event's
    subject and correlation_id so a publisher regression is diagnosable."""
    handler, _bus = _wired()
    with caplog.at_level(logging.WARNING, logger="src.workflows"):
        await handler(
            {
                "workspace_id": str(uuid.uuid4()),
                "conversation_id": str(uuid.uuid4()),
                "sender_id": str(uuid.uuid4()),
                "participant_user_ids": "u1",
            },
            EventMetadata(
                subject=Subjects.CONVERSATION_MESSAGE_CREATED, correlation_id="corr-1514"
            ),
        )

    warnings = [r for r in caplog.records if "malformed participant_user_ids" in r.getMessage()]
    assert len(warnings) == 1
    assert "conversations.message.created" in warnings[0].getMessage()
    assert "corr-1514" in warnings[0].getMessage()


def test_participant_user_ids_rejects_ids_with_surrounding_whitespace():
    """An id with surrounding whitespace is rejected, not stripped: a list like
    ["u1", "u1 "] must not reach the consumers as two entries."""
    assert _participant_user_ids({"participant_user_ids": [" u1"]}) is None
    assert _participant_user_ids({"participant_user_ids": ["u1 "]}) is None
    assert _participant_user_ids({"participant_user_ids": ["u1\t", "\nu1"]}) is None
    assert _participant_user_ids({"participant_user_ids": ["u1", "u1 "]}) is None


def test_participant_user_ids_normalizer():
    assert _participant_user_ids({}) is None
    assert _participant_user_ids({"participant_user_ids": None}) is None
    assert _participant_user_ids({"participant_user_ids": []}) == []
    assert _participant_user_ids({"participant_user_ids": "u1"}) is None
    assert _participant_user_ids({"participant_user_ids": 42}) is None
    assert _participant_user_ids({"participant_user_ids": {"a": "b"}}) is None
    assert _participant_user_ids({"participant_user_ids": ["u1", 42]}) is None
    assert _participant_user_ids({"participant_user_ids": ["u1", ""]}) is None
    assert _participant_user_ids({"participant_user_ids": ["u1", " "]}) is None
    assert _participant_user_ids({"participant_user_ids": ["\t", "\n"]}) is None
    assert _participant_user_ids({"participant_user_ids": ["u2", "u1", "u2"]}) == ["u2", "u1"]


def test_participant_user_ids_empty_list_logs_no_warning(caplog):
    """An explicit `[]` is valid, so it stays silent — only a present-but-
    malformed field warns."""
    with caplog.at_level(logging.WARNING, logger="src.workflows"):
        assert _participant_user_ids({"participant_user_ids": []}) == []

    assert not [r for r in caplog.records if "malformed participant_user_ids" in r.getMessage()]


def test_participant_user_ids_malformed_logs_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="src.workflows"):
        assert (
            _participant_user_ids(
                {"participant_user_ids": "u1"}, subject="subj.x", correlation_id="corr-1"
            )
            is None
        )
        assert _participant_user_ids({}) is None

    warnings = [r for r in caplog.records if "malformed participant_user_ids" in r.getMessage()]
    assert len(warnings) == 1
    assert "subj.x" in warnings[0].getMessage()
    assert "corr-1" in warnings[0].getMessage()


def test_participant_user_ids_malformed_logs_warning_with_ids(caplog):
    """The warning carries conversation_id and workspace_id so triage can jump
    straight to the offending conversation."""
    with caplog.at_level(logging.WARNING, logger="src.workflows"):
        assert (
            _participant_user_ids(
                {
                    "conversation_id": "c-1564",
                    "workspace_id": "w-1564",
                    "participant_user_ids": ["u1", "u1 "],
                },
                subject="subj.x",
                correlation_id="corr-1",
            )
            is None
        )

    warnings = [r for r in caplog.records if "malformed participant_user_ids" in r.getMessage()]
    assert len(warnings) == 1
    assert "c-1564" in warnings[0].getMessage()
    assert "w-1564" in warnings[0].getMessage()
