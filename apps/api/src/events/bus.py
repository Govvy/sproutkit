from __future__ import annotations

import logging
import uuid
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

# Reserved key under which a row stores the `EventMetadata.event_id` it was
# derived from, so a redelivered event is recognized as the same one. Internal:
# serializers strip it from the API shape.
SOURCE_EVENT_KEY = "source_event_id"

# A subscriber handler: (payload dict, metadata) -> None
SubscriberHandler = Callable[[dict, "EventMetadata"], Awaitable[None]]


@dataclass
class EventMetadata:
    subject: str
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def as_dict(self) -> dict:
        return {
            "subject": self.subject,
            "event_id": self.event_id,
            "correlation_id": self.correlation_id,
            "occurred_at": self.occurred_at,
        }


@dataclass
class EventEnvelope:
    metadata: EventMetadata
    payload: dict


def subject_matches(subscription: str, subject: str) -> bool:
    """NATS-style wildcard matching: '*' one token, '>' the rest."""
    sub_tokens = subscription.split(".")
    subj_tokens = subject.split(".")
    for i, tok in enumerate(sub_tokens):
        if tok == ">":
            return True
        if i >= len(subj_tokens):
            return False
        if tok != "*" and tok != subj_tokens[i]:
            return False
    return len(sub_tokens) == len(subj_tokens)


class EventBus(ABC):
    """Publish/subscribe contract for domain events.

    Development uses the in-process implementation; production uses NATS
    JetStream. Workflows only depend on this interface.
    """

    @abstractmethod
    async def publish(
        self,
        subject: str,
        payload: dict,
        *,
        correlation_id: str | None = None,
        transient: bool = False,
    ) -> None:
        """Publish an event to a subject.

        `transient=True` marks the event as realtime-only: the NATS backend
        sends it over core NATS without JetStream persistence (used for
        fan-out / publish-only subjects; see Subjects.TRANSIENT_SUBJECTS).
        The in-process backend treats transient and durable identically.
        """

    @abstractmethod
    async def subscribe(
        self,
        subject: str,
        handler: SubscriberHandler,
        *,
        fanout: bool = False,
        name: str = "default",
    ) -> str:
        """Subscribe a handler to a subject (or wildcard). Returns subscription id.

        Several handlers can share a subject when their `name`s differ; each
        receives every event once. Subscribing the same `(subject, name)` again
        replaces the earlier handler. On NATS, `name` is part of the durable
        consumer name, so keep it stable across deployments.

        `fanout=True` marks the subscription as realtime fan-out: every bus
        instance receives the event (used to push WebSocket events in every
        replica). Default (durable) subscriptions are load-balanced across
        instances via JetStream consumers / queue groups.
        """

    @abstractmethod
    async def unsubscribe(self, subscription_id: str) -> None: ...

    @abstractmethod
    async def start(self) -> None:
        """Connect and begin consuming for all registered subscriptions."""

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully stop and disconnect."""

    @abstractmethod
    async def wait_idle(self) -> None:
        """Wait until in-flight deliveries have completed.

        Test-facility drain signal: a test publishes, awaits this, then
        asserts handler side effects without polling the database. Backends
        without local delivery tracking return immediately and guarantee
        nothing — callers on those backends must keep polling.
        """

    @property
    @abstractmethod
    def name(self) -> str: ...


class PublishError(Exception):
    pass


class SubscriptionError(Exception):
    pass
