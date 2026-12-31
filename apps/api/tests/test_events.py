import asyncio
import functools
import uuid

import pytest

from src.events.bus import subject_matches
from src.events.factory import WorkflowRegistry
from src.events.inprocess import InProcessEventBus


def test_subject_wildcards():
    assert subject_matches("notifications.*", "notifications.created")
    assert subject_matches("workspaces.>", "workspaces.member.invited")
    assert not subject_matches("notifications", "notifications.created")
    assert not subject_matches("workspaces.*", "other.created")


async def test_inprocess_pubsub():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append((payload, metadata))

    await bus.subscribe("workspaces.member.invited", handler)
    await bus.start()
    await bus.publish("workspaces.member.invited", {"user_id": "u1"})
    await asyncio.sleep(0.05)
    await bus.stop()

    assert len(received) == 1
    assert received[0][0] == {"user_id": "u1"}
    assert received[0][1].subject == "workspaces.member.invited"


async def test_inprocess_wildcard_subscription():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append(payload)

    await bus.subscribe("notifications.>", handler)
    await bus.start()
    await bus.publish("notifications.created", {"id": "n1"})
    await bus.publish("notifications.updated", {"id": "n1"})
    await bus.publish("other", {"id": "x"})
    await asyncio.sleep(0.05)
    await bus.stop()

    assert len(received) == 2


async def test_inprocess_buffers_publishes_until_start():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append(payload)

    await bus.subscribe("workspaces.created", handler)
    # Published before start: must be buffered and delivered after start.
    await bus.publish("workspaces.created", {"workspace_id": "w1"})
    assert received == []
    await bus.start()
    await asyncio.sleep(0.05)
    await bus.stop()
    assert received == [{"workspace_id": "w1"}]


async def test_inprocess_publish_after_stop_is_dropped():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append(payload)

    await bus.subscribe("workspaces.created", handler)
    await bus.start()
    await asyncio.sleep(0.01)
    await bus.stop()
    await bus.publish("workspaces.created", {"workspace_id": "w2"})
    await asyncio.sleep(0.05)
    assert received == []


async def test_inprocess_unsubscribe_stops_delivery():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append(payload)

    sub_id = await bus.subscribe("workspaces.created", handler)
    await bus.start()
    await bus.publish("workspaces.created", {"workspace_id": "w1"})
    await asyncio.sleep(0.05)
    assert len(received) == 1
    await bus.unsubscribe(sub_id)
    await bus.publish("workspaces.created", {"workspace_id": "w2"})
    await asyncio.sleep(0.05)
    assert len(received) == 1
    await bus.stop()


async def test_inprocess_resubscribe_replaces_handler():
    bus = InProcessEventBus()
    first = []
    second = []

    async def handler_a(payload, metadata):
        first.append(payload)

    async def handler_b(payload, metadata):
        second.append(payload)

    await bus.subscribe("workspaces.created", handler_a)
    await bus.start()
    await bus.publish("workspaces.created", {"workspace_id": "w1"})
    await asyncio.sleep(0.05)
    assert len(first) == 1

    # Re-subscribing the same subject replaces the handler (and its task).
    await bus.subscribe("workspaces.created", handler_b)
    await bus.publish("workspaces.created", {"workspace_id": "w2"})
    await asyncio.sleep(0.05)
    assert len(first) == 1  # stale handler task cancelled, no duplicate delivery
    assert second == [{"workspace_id": "w2"}]
    await bus.stop()


async def test_inprocess_transient_and_durable_are_equivalent():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append(payload)

    await bus.subscribe("notifications.created", handler, fanout=True)
    await bus.start()
    await bus.publish("notifications.created", {"id": "n1"}, transient=True)
    await bus.publish("workspaces.created", {"id": "w1"})
    await asyncio.sleep(0.05)
    await bus.stop()
    assert len(received) == 1


async def test_inprocess_wait_idle_drains_deliveries():
    bus = InProcessEventBus()
    received = []

    async def handler(payload, metadata):
        received.append(payload)

    await bus.subscribe("workspaces.created", handler)
    await bus.start()
    await bus.publish("workspaces.created", {"workspace_id": "w1"})
    await bus.publish("workspaces.created", {"workspace_id": "w2"})
    await bus.wait_idle()
    await bus.stop()

    assert received == [{"workspace_id": "w1"}, {"workspace_id": "w2"}]


async def test_inprocess_wait_idle_returns_when_idle():
    bus = InProcessEventBus()
    await bus.start()
    await bus.wait_idle()
    await bus.stop()


async def test_workflow_registry_wiring(app_client):
    from src.container import Container
    from src.events.nats import STREAM_SUBJECTS
    from src.events.subjects import ALL, TRANSIENT_SUBJECTS, Subjects
    from src.workflows import build_workflows

    container = Container()
    registry = WorkflowRegistry(container.bus)
    build_workflows(registry, container.bus, container.connection_manager)
    assert set(registry.subjects) == {
        "workspaces.member.invited",
        "workspaces.member.joined",
        "workspaces.member.role_changed",
        "workspaces.member.removed",
        "workspaces.invitation.created",
        "workspaces.created",
        "audit.entry.created",
        "apikeys.created",
        "apikeys.revoked",
        "apikeys.updated",
        "jobs.execute",
        "notifications.requested",
        "notifications.created",
        "conversations.message.created",
        "conversations.message.live",
        "conversations.renamed",
    }
    durable = [s for s in ALL if s not in TRANSIENT_SUBJECTS]
    assert all(registry.handler_names(s) for s in durable)
    assert {s for s in registry.subjects if s not in TRANSIENT_SUBJECTS} == set(durable)
    requested = Subjects.NOTIFICATIONS_REQUESTED
    assert requested in ALL
    assert requested not in TRANSIENT_SUBJECTS
    assert any(subject_matches(stream, requested) for stream in STREAM_SUBJECTS)
    assert len(registry.handler_names(requested)) == 1
    await registry.wire()
    await registry.start()
    await registry.stop()


async def _noop(payload, metadata):
    return None


def test_registry_several_names_on_one_subject():
    registry = WorkflowRegistry(InProcessEventBus())

    async def first(payload, metadata): ...

    async def second(payload, metadata): ...

    registry.register("demo.ping", first)
    registry.register("demo.ping", second)
    assert registry.handler_names("demo.ping") == ["first", "second"]
    assert registry.subjects == ["demo.ping"]


def test_registry_duplicate_subject_and_name_raises():
    registry = WorkflowRegistry(InProcessEventBus())
    registry.register("demo.ping", _noop)
    with pytest.raises(ValueError, match="demo.ping"):
        registry.register("demo.ping", _noop)


def test_registry_lambda_and_partial_need_a_name():
    registry = WorkflowRegistry(InProcessEventBus())
    with pytest.raises(ValueError, match="name="):
        registry.register("demo.ping", lambda p, m: None)
    with pytest.raises(ValueError, match="name="):
        registry.register("demo.ping", functools.partial(_noop))
    registry.register("demo.ping", functools.partial(_noop), name="partial_handler")
    registry.register("demo.ping", lambda p, m: None, name="lambda_handler")
    assert registry.handler_names("demo.ping") == ["partial_handler", "lambda_handler"]


@pytest.mark.parametrize("bad", ["", "1abc", "a-b", "a.b", "a b"])
def test_registry_rejects_invalid_explicit_name(bad):
    registry = WorkflowRegistry(InProcessEventBus())
    with pytest.raises(ValueError, match="name"):
        registry.register("demo.ping", _noop, name=bad)


async def test_inprocess_two_handlers_on_one_subject_each_run_once():
    bus = InProcessEventBus()
    registry = WorkflowRegistry(bus)
    first, second = [], []

    async def handler_a(payload, metadata):
        first.append(payload)

    async def handler_b(payload, metadata):
        second.append(payload)

    registry.register("demo.ping", handler_a)
    registry.register("demo.ping", handler_b)
    await registry.wire()
    await registry.start()
    await bus.publish("demo.ping", {"n": 1})
    await bus.wait_idle()
    await registry.stop()
    assert first == [{"n": 1}]
    assert second == [{"n": 1}]


async def test_inprocess_failing_handler_does_not_affect_the_other():
    bus = InProcessEventBus()
    registry = WorkflowRegistry(bus)
    ok = []

    async def broken(payload, metadata):
        raise RuntimeError("boom")

    async def healthy(payload, metadata):
        ok.append(payload)

    registry.register("demo.ping", broken)
    registry.register("demo.ping", healthy)
    await registry.wire()
    await registry.start()
    await bus.publish("demo.ping", {"n": 1})
    await bus.publish("demo.ping", {"n": 2})
    await bus.wait_idle()
    await registry.stop()
    assert ok == [{"n": 1}, {"n": 2}]


async def test_nats_failed_event_waits_longer_before_each_redelivery():
    """The attempts must outlast a short database outage, not run out at once."""
    from types import SimpleNamespace

    from src.events.nats import MAX_DELIVER, NatsEventBus

    delays: list[float] = []

    class FakeMsg:
        subject = "audit.entry.created"
        data = b'{"metadata": {"subject": "audit.entry.created"}, "payload": {}}'

        def __init__(self, attempt: int) -> None:
            self.metadata = SimpleNamespace(num_delivered=attempt)

        async def nak(self, delay: float | None = None) -> None:
            delays.append(delay or 0)

    async def handler(_payload, _metadata):
        raise ConnectionError("database restarting")

    callback = NatsEventBus("nats://unused:4222")._deliver_js(handler)
    for attempt in range(1, MAX_DELIVER + 1):
        await callback(FakeMsg(attempt))

    # The server ignores the wait after the last attempt.
    waits = delays[: MAX_DELIVER - 1]
    assert waits[0] >= 1
    assert waits == sorted(waits)
    assert sum(waits) >= 10 * 60


async def test_template_and_project_handler_on_workspaces_created_run_once(monkeypatch):
    from unittest.mock import AsyncMock

    from src.events.subjects import Subjects
    from src.realtime.manager import ConnectionManager
    from src.services.jobs import JobService
    from src.workflows import build_workflows

    sync = AsyncMock()
    monkeypatch.setattr(JobService, "sync_definitions", sync)
    project_calls = []

    async def project_on_workspace_created(payload, metadata):
        project_calls.append(payload)

    bus = InProcessEventBus()
    registry = WorkflowRegistry(bus)
    build_workflows(registry, bus, ConnectionManager())
    registry.register(Subjects.WORKSPACE_CREATED, project_on_workspace_created)
    assert registry.handler_names(Subjects.WORKSPACE_CREATED) == [
        "on_workspace_created",
        "project_on_workspace_created",
    ]
    await registry.wire()
    await registry.start()
    payload = {"workspace_id": str(uuid.uuid4()), "name": "W"}
    await bus.publish(Subjects.WORKSPACE_CREATED, payload)
    await bus.wait_idle()
    await registry.stop()
    assert sync.await_count == 1
    assert project_calls == [payload]


async def test_workflow_registry_covers_all_subjects(app_client):
    from src.container import Container
    from src.events.factory import WorkflowRegistry
    from src.events.subjects import ALL, TRANSIENT_SUBJECTS
    from src.workflows import build_workflows

    container = Container()
    registry = WorkflowRegistry(container.bus)
    build_workflows(registry, container.bus, container.connection_manager)

    registered = registry.subjects

    for subject in ALL:
        if subject in TRANSIENT_SUBJECTS:
            continue
        assert registered.count(subject) == 1, f"durable subject {subject!r} has no workflow"
    for subject in TRANSIENT_SUBJECTS:
        assert subject in ALL, f"transient subject {subject!r} is not in ALL"
        handlers = registry._entries.get(subject, {})
        assert handlers, f"transient subject {subject!r} has no workflow"
        assert all(fanout for (_, fanout) in handlers.values()), (
            f"transient subject {subject!r} is not registered with fanout=True"
        )
    for subject in registered:
        assert subject in ALL, f"registered subject {subject!r} is not in ALL"


async def test_nats_client_never_stops_reconnecting(monkeypatch):
    """A long NATS outage must not close the client for good.

    CI has no NATS server, so this pins the option instead of an outage.
    """
    import nats

    from src.events.nats import NatsEventBus

    options: dict = {}

    async def connect(_url, **kwargs):
        options.update(kwargs)
        raise ConnectionError("no server in this test")

    monkeypatch.setattr(nats, "connect", connect)
    with pytest.raises(ConnectionError):
        await NatsEventBus("nats://unused:4222").start()
    # nats-py enforces only a positive limit.
    assert options.get("max_reconnect_attempts") == -1
