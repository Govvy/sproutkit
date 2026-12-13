"""Integration tests against a real NATS server with JetStream enabled.

These tests are skipped when no NATS server is reachable. Start one with:

    ./scripts/nats.sh start     # or: make nats-up

The NATS URL is resolved in this order:
1. $NATS_URL
2. settings.nats_url (defaults to nats://localhost:4222)
3. the Docker host derived from $DOCKER_HOST (remote docker daemons publish
   the container port on the daemon's host, not on localhost)
"""

from __future__ import annotations

import asyncio
import inspect
import os
import uuid

import nats
import pytest

from src.db.session import SessionFactory
from src.events.bus import SubscriptionError
from src.events.factory import WorkflowRegistry
from src.events.nats import STREAM_NAME, STREAM_SUBJECTS, NatsEventBus, consumer_name
from src.events.subjects import Subjects
from src.realtime.manager import ConnectionManager
from src.services.auth import AuthService
from src.workflows import build_workflows

MAX_DELIVER = 10
ACK_WAIT_SECONDS = 30.0
STREAM_MAX_AGE_SECONDS = 7 * 24 * 3600.0


def _docker_host_from_env() -> str | None:
    docker_host = os.environ.get("DOCKER_HOST", "")
    if docker_host.startswith("tcp://"):
        host = docker_host.split("//")[1].rsplit(":", 1)[0]
        return f"nats://{host}:4222"
    return None


def _url_candidates() -> list[str]:
    from src.settings import settings

    candidates = [os.environ.get("NATS_URL"), settings.nats_url, "nats://localhost:4222"]
    extra = _docker_host_from_env()
    if extra and extra not in candidates:
        candidates.append(extra)
    return [c for c in candidates if c]


async def _nats_reachable(url: str) -> bool:
    try:
        nc = await asyncio.wait_for(
            nats.connect(
                url,
                connect_timeout=1.0,
                allow_reconnect=False,
                max_reconnect_attempts=0,
            ),
            timeout=3,
        )
        await nc.close()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
async def nats_url() -> str:
    for url in _url_candidates():
        if await _nats_reachable(url):
            return url
    pytest.skip(
        "NATS server not reachable; start one with `make nats-up` and set NATS_URL to point at it"
    )


@pytest.fixture
async def clean_stream(nats_url: str) -> None:
    """Recreate the stream so tests see no leftover subjects, consumers or messages."""
    nc = await nats.connect(nats_url, connect_timeout=2.0)
    js = nc.jetstream()
    try:
        await js.delete_stream(STREAM_NAME)
    except Exception:
        pass
    await js.add_stream(
        name=STREAM_NAME,
        subjects=STREAM_SUBJECTS,
        retention="limits",
        max_age=STREAM_MAX_AGE_SECONDS,
    )
    await nc.close()


async def _delete_stream(url: str, name: str = STREAM_NAME) -> None:
    nc = await nats.connect(url, connect_timeout=2.0)
    try:
        await nc.jetstream().delete_stream(name)
    except Exception:
        pass
    await nc.close()


async def _add_stream(url: str, **config) -> None:
    nc = await nats.connect(url, connect_timeout=2.0)
    await nc.jetstream().add_stream(**config)
    await nc.close()


@pytest.fixture
async def bus(nats_url: str, clean_stream: None):
    instance = NatsEventBus(nats_url)
    await instance.start()
    yield instance
    await instance.stop()


def _unique_subject(prefix: str = "workspaces") -> str:
    return f"{prefix}.test-{uuid.uuid4().hex[:12]}"


async def _collect(
    instance: NatsEventBus,
    subject: str,
    *,
    fanout: bool = False,
    name: str = "default",
):
    received: list[tuple[dict, object]] = []

    async def handler(payload, metadata):
        received.append((payload, metadata))

    sub_id = await instance.subscribe(subject, handler, fanout=fanout, name=name)
    return received, sub_id


async def _wait_for(predicate, timeout_secs: float = 5.0, interval: float = 0.02) -> bool:
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_secs
    while loop.time() < deadline:
        result = predicate()
        if inspect.isawaitable(result):
            result = await result
        if result:
            return True
        await asyncio.sleep(interval)
    return False


# ---------------------------------------------------------------- basics


async def test_stream_created_with_expected_subjects(bus: NatsEventBus):
    js = bus._require_js()
    info = await js.stream_info(STREAM_NAME)
    assert set(info.config.subjects) == set(STREAM_SUBJECTS)
    assert info.config.retention == "limits"
    assert info.config.max_age == STREAM_MAX_AGE_SECONDS
    assert not info.config.max_msgs or info.config.max_msgs < 0


async def test_durable_roundtrip(bus: NatsEventBus):
    subject = _unique_subject()
    received, _ = await _collect(bus, subject)
    await bus.publish(subject, {"value": 42}, correlation_id="corr-1")
    assert await _wait_for(lambda: len(received) == 1)
    payload, metadata = received[0]
    assert payload == {"value": 42}
    assert metadata.subject == subject
    assert metadata.correlation_id == "corr-1"


async def test_buffered_publish_before_start(nats_url: str, clean_stream: None):
    instance = NatsEventBus(nats_url)
    subject = _unique_subject()
    received, _ = await _collect(instance, subject)  # subscribe before start
    await instance.publish(subject, {"buffered": True})  # buffered before start
    assert received == []
    await instance.start()
    try:
        assert await _wait_for(lambda: len(received) == 1)
        assert received[0][0] == {"buffered": True}
    finally:
        await instance.stop()


async def test_handler_added_later_gets_no_earlier_events(bus: NatsEventBus):
    subject = _unique_subject()
    await bus.publish(subject, {"before": True})
    received, _ = await _collect(bus, subject, name="late")
    await bus.publish(subject, {"after": True})
    assert await _wait_for(lambda: len(received) == 1)
    await asyncio.sleep(0.3)
    assert [p for p, _ in received] == [{"after": True}]


# ------------------------------------------------------------ transient


async def test_transient_publish_reaches_fanout_and_is_not_persisted(bus: NatsEventBus):
    js = bus._require_js()
    before = (await js.stream_info(STREAM_NAME)).state.messages

    subject = _unique_subject("notifications")
    received, _ = await _collect(bus, subject, fanout=True)
    await bus.publish(subject, {"realtime": True}, transient=True)
    assert await _wait_for(lambda: len(received) == 1)
    assert received[0][0] == {"realtime": True}

    after = (await js.stream_info(STREAM_NAME)).state.messages
    assert after == before  # transient publish never touched JetStream


async def test_durable_subscription_on_transient_subject_rejected(bus: NatsEventBus):
    with pytest.raises(SubscriptionError):
        await bus.subscribe(Subjects.NOTIFICATIONS_CREATED, lambda p, m: None)


async def test_fanout_core_subscription_receives_durable_publish(bus: NatsEventBus):
    subject = _unique_subject()
    fanout_received, _ = await _collect(bus, subject, fanout=True)
    await bus.publish(subject, {"both": True})
    assert await _wait_for(lambda: len(fanout_received) == 1)


# --------------------------------------------------------------- lifecycle


async def test_unsubscribe_stops_delivery(bus: NatsEventBus):
    subject = _unique_subject()
    received, sub_id = await _collect(bus, subject)
    await bus.publish(subject, {"one": 1})
    assert await _wait_for(lambda: len(received) == 1)
    await bus.unsubscribe(sub_id)
    await bus.publish(subject, {"two": 2})
    await asyncio.sleep(0.3)
    assert len(received) == 1


async def test_durable_consumer_config(bus: NatsEventBus):
    subject = _unique_subject()
    durable_name = consumer_name(subject, "default")
    received, sub_id = await _collect(bus, subject)
    await bus.publish(subject, {"cfg": True})
    assert await _wait_for(lambda: len(received) == 1)
    await bus.unsubscribe(sub_id)

    js = bus._require_js()
    consumers = await js.consumers_info(STREAM_NAME)
    consumer = next(c for c in consumers if c.name == durable_name)
    assert consumer.config.max_deliver == MAX_DELIVER
    assert consumer.config.ack_wait == ACK_WAIT_SECONDS
    assert consumer.config.max_ack_pending == 500
    assert consumer.config.filter_subject == subject


# ------------------------------------------------------- end-to-end


async def test_workflow_end_to_end_over_nats(nats_url: str, clean_stream: None):
    """Publish member.invited + audit events over real NATS and verify the
    workflows persist rows and fan out notifications via the transient bus."""
    from sqlalchemy import func, select

    from src.models.audit import AuditLogEntry
    from src.models.core import Notification

    async with SessionFactory() as session:
        user = await AuthService(session).register(
            email="nats-e2e@example.com",
            password="Password123!",
            first_name="NATS",
            last_name="E2E",
        )

    bus_instance = NatsEventBus(nats_url)
    registry = WorkflowRegistry(bus_instance)
    build_workflows(registry, bus_instance, ConnectionManager())
    await registry.wire()
    await registry.start()
    try:
        await bus_instance.publish(
            Subjects.WORKSPACE_MEMBER_INVITED,
            {
                "user_id": user.id,
                "workspace_id": "00000000-0000-0000-0000-000000000001",
                "workspace_name": "NATS Workspace",
                "invitation_id": "00000000-0000-0000-0000-000000000002",
                "invited_by": "Owner",
            },
        )
        await bus_instance.publish(
            Subjects.AUDIT_ENTRY_CREATED,
            {
                "workspace_id": "00000000-0000-0000-0000-000000000001",
                "actor_user_id": user.id,
                "resource_type": "user",
                "resource_id": user.id,
                "action": "user.login",
                "details": {"email": "nats-e2e@example.com"},
                "ip_address": "10.0.0.1",
            },
        )

        async def _notification_persisted() -> bool:
            async with SessionFactory() as session:
                result = await session.execute(
                    select(func.count())
                    .select_from(Notification)
                    .where(Notification.user_id == user.id)
                )
                return result.scalar_one() >= 1

        async def _audit_persisted() -> bool:
            async with SessionFactory() as session:
                result = await session.execute(
                    select(func.count())
                    .select_from(AuditLogEntry)
                    .where(AuditLogEntry.action == "user.login")
                )
                return result.scalar_one() >= 1

        assert await _wait_for(_notification_persisted, timeout_secs=10)
        assert await _wait_for(_audit_persisted, timeout_secs=10)

        async with SessionFactory() as session:
            result = await session.execute(
                select(Notification).where(Notification.user_id == user.id)
            )
            notification = result.scalars().first()
        assert notification.type == "workspace_invitation"
        assert notification.payload["workspace_name"] == "NATS Workspace"
    finally:
        await registry.stop()


# --------------------------------------------- handlers, streams, subjects


def test_consumer_name_is_injective_over_wildcards_and_separators():
    subjects = [
        "demo.*",
        "demo.>",
        "demo.s",
        "demo.g",
        "demo-x",
        "demo.x",
        "demo_x",
        "a.b-c",
        "a-b.c",
    ]
    names = {consumer_name(s, "h") for s in subjects}
    assert len(names) == len(subjects)
    assert consumer_name("demo.>", "h") != consumer_name("demo.*", "h")
    assert all(c not in n for n in names for c in ".*> ")


async def test_adopter_subject_delivered_to_project_handler(nats_url: str, clean_stream: None):
    from src.project.workflows import DEMO_PING, received, register_workflows

    received.clear()
    instance = NatsEventBus(nats_url)
    registry = WorkflowRegistry(instance)
    register_workflows(registry, instance)
    await registry.wire()
    await registry.start()
    try:
        await instance.publish(DEMO_PING, {"n": 1})
        assert await _wait_for(lambda: len(received) == 1)
        assert received[0] == {"n": 1}
        info = await instance._require_js().stream_info(STREAM_NAME)
        assert DEMO_PING in info.config.subjects
    finally:
        await registry.stop()


async def test_two_handlers_on_one_subject_each_receive_once(nats_url: str, clean_stream: None):
    instance = NatsEventBus(nats_url)
    registry = WorkflowRegistry(instance)
    first, second = [], []

    async def template_handler(payload, metadata):
        first.append(payload)

    async def project_handler(payload, metadata):
        second.append(payload)

    registry.register(Subjects.WORKSPACE_CREATED, template_handler)
    registry.register(Subjects.WORKSPACE_CREATED, project_handler)
    await registry.wire()
    await registry.start()
    try:
        await instance.publish(Subjects.WORKSPACE_CREATED, {"workspace_id": "w1"})
        assert await _wait_for(lambda: len(first) == 1 and len(second) == 1)
        await asyncio.sleep(0.3)
        assert len(first) == 1 and len(second) == 1
    finally:
        await registry.stop()


async def test_two_replicas_share_a_consumer_and_handle_each_event_once(
    nats_url: str, clean_stream: None
):
    handled: dict[str, list] = {"a": [], "b": []}
    buses = []
    for replica in handled:
        instance = NatsEventBus(nats_url)
        registry = WorkflowRegistry(instance)

        async def on_created(payload, metadata, replica=replica):
            handled[replica].append(payload["n"])

        registry.register(Subjects.WORKSPACE_CREATED, on_created, name="on_created")
        await registry.wire()
        await registry.start()
        buses.append((registry, instance))
    try:
        for n in range(20):
            await buses[0][1].publish(Subjects.WORKSPACE_CREATED, {"n": n})
        assert await _wait_for(lambda: len(handled["a"]) + len(handled["b"]) >= 20)
        await asyncio.sleep(0.3)
        assert sorted(handled["a"] + handled["b"]) == list(range(20))
    finally:
        for registry, _ in buses:
            await registry.stop()


async def test_failing_handler_is_redelivered_without_rerunning_the_other(
    nats_url: str, clean_stream: None
):
    instance = NatsEventBus(nats_url)
    registry = WorkflowRegistry(instance)
    ok_calls, flaky_calls = [], []

    async def healthy(payload, metadata):
        ok_calls.append(payload)

    async def flaky(payload, metadata):
        flaky_calls.append(payload)
        if len(flaky_calls) == 1:
            raise RuntimeError("boom")

    registry.register(Subjects.WORKSPACE_CREATED, healthy)
    registry.register(Subjects.WORKSPACE_CREATED, flaky)
    await registry.wire()
    await registry.start()
    try:
        await instance.publish(Subjects.WORKSPACE_CREATED, {"workspace_id": "w1"})
        assert await _wait_for(lambda: len(flaky_calls) >= 2, timeout_secs=15)
        await asyncio.sleep(0.3)
        assert len(ok_calls) == 1
    finally:
        await registry.stop()


async def test_work_queue_stream_makes_start_raise_with_upgrade_reference(nats_url: str):
    await _delete_stream(nats_url)
    await _add_stream(nats_url, name=STREAM_NAME, subjects=STREAM_SUBJECTS, retention="workqueue")
    instance = NatsEventBus(nats_url)
    try:
        with pytest.raises(RuntimeError, match=rf"{STREAM_NAME}.*UPGRADING\.md section 6"):
            await instance.start()
    finally:
        await _delete_stream(nats_url)


async def test_old_named_work_queue_stream_makes_start_raise_with_upgrade_reference(
    nats_url: str,
):
    await _delete_stream(nats_url)
    await _delete_stream(nats_url, "SAAS_TEMPLATE")
    await _add_stream(
        nats_url, name="SAAS_TEMPLATE", subjects=STREAM_SUBJECTS, retention="workqueue"
    )
    instance = NatsEventBus(nats_url)
    try:
        with pytest.raises(RuntimeError, match=r"SAAS_TEMPLATE.*UPGRADING\.md section 6"):
            await instance.start()
    finally:
        await _delete_stream(nats_url, "SAAS_TEMPLATE")


async def test_fresh_stream_is_limits_with_age_and_second_start_changes_nothing(nats_url: str):
    await _delete_stream(nats_url)
    first = NatsEventBus(nats_url)
    await first.start()
    info = await first._require_js().stream_info(STREAM_NAME)
    await first.stop()
    assert info.config.retention == "limits"
    assert info.config.max_age == STREAM_MAX_AGE_SECONDS
    assert not info.config.max_msgs or info.config.max_msgs < 0
    second = NatsEventBus(nats_url)
    await second.start()
    again = await second._require_js().stream_info(STREAM_NAME)
    await second.stop()
    assert set(again.config.subjects) == set(info.config.subjects)
    assert again.config == info.config


async def test_stored_narrow_subject_is_replaced_by_needed_wildcard(nats_url: str):
    await _delete_stream(nats_url)
    await _add_stream(
        nats_url,
        name=STREAM_NAME,
        subjects=[*STREAM_SUBJECTS, "demo.ping", "other.x"],
        retention="limits",
    )
    instance = NatsEventBus(nats_url)
    await instance.subscribe("demo.>", lambda p, m: None, name="wild")
    await instance.start()
    try:
        info = await instance._require_js().stream_info(STREAM_NAME)
        assert "demo.>" in info.config.subjects
        assert "demo.ping" not in info.config.subjects
        assert "other.x" in info.config.subjects
    finally:
        await instance.stop()


async def test_rejected_update_raises_naming_the_subjects(nats_url: str):
    await _delete_stream(nats_url)
    await _delete_stream(nats_url, "OTHER_1964")
    await _add_stream(nats_url, name="OTHER_1964", subjects=["demo.taken"], retention="limits")
    instance = NatsEventBus(nats_url)
    await instance.subscribe("demo.taken", lambda p, m: None, name="h")
    try:
        with pytest.raises(RuntimeError, match=r"demo\.taken.*UPGRADING\.md section 6"):
            await instance.start()
    finally:
        await _delete_stream(nats_url, "OTHER_1964")
        await _delete_stream(nats_url)


async def test_publish_between_stream_creation_and_consumer_creation_is_delivered(
    nats_url: str,
):
    await _delete_stream(nats_url)
    instance = NatsEventBus(nats_url)
    received, _ = await _collect(instance, "demo.race", name="h")
    original = instance._apply_subscription

    async def publish_then_subscribe(*args, **kwargs):
        nc = await nats.connect(nats_url, connect_timeout=2.0)
        await nc.jetstream().publish(
            "demo.race", b'{"payload": {"raced": true}, "metadata": {"subject": "demo.race"}}'
        )
        await nc.close()
        await original(*args, **kwargs)

    instance._apply_subscription = publish_then_subscribe
    await instance.start()
    try:
        assert await _wait_for(lambda: len(received) == 1)
        assert received[0][0] == {"raced": True}
    finally:
        await instance.stop()


async def test_uncoverable_subject_raises_subscription_error_naming_it(bus: NatsEventBus):
    nc = await nats.connect(bus._url, connect_timeout=2.0)
    js = nc.jetstream()
    try:
        await js.delete_stream("OTHER_1964")
    except Exception:
        pass
    await js.add_stream(name="OTHER_1964", subjects=["demo.owned"], retention="limits")
    try:
        with pytest.raises(SubscriptionError, match=r"demo\.owned"):
            await bus.subscribe("demo.owned", lambda p, m: None, name="h")
    finally:
        await js.delete_stream("OTHER_1964")
        await nc.close()
