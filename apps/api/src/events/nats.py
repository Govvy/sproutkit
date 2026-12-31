from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import asdict

import nats
from nats.aio.msg import Msg
from nats.js import JetStreamContext
from nats.js.api import ConsumerConfig, DeliverPolicy
from nats.js.errors import NotFoundError

from src.events.bus import (
    EventBus,
    EventEnvelope,
    EventMetadata,
    PublishError,
    SubscriberHandler,
    SubscriptionError,
    subject_matches,
)
from src.events.subjects import TRANSIENT_SUBJECTS, Subjects

logger = logging.getLogger(__name__)

STREAM_NAME = "SPROUTKIT"
STREAM_SUBJECTS = [
    f"{Subjects.WORKSPACES}.>",
    f"{Subjects.APIKEYS}.>",
    f"{Subjects.AUDIT}.>",
    f"{Subjects.JOBS}.>",
    f"{Subjects.CONVERSATIONS}.>",
    # Exact subject, not `notifications.>`: a wildcard would also capture the
    # transient core-published `notifications.created` fan-out into the stream.
    Subjects.NOTIFICATIONS_REQUESTED,
]
MAX_DELIVER = 10
# Wait before each redelivery of an event whose handler failed. Without a wait
# the server redelivers at once and every attempt is spent within milliseconds.
# Together about 19 minutes, enough for a database restart or failover.
REDELIVERY_DELAYS_SECONDS = (1, 5, 15, 30, 60, 120, 300, 300, 300)
ACK_WAIT_SECONDS = 30.0
STREAM_MAX_AGE_SECONDS = 7 * 24 * 3600.0
UPGRADING_REF = "docs/UPGRADING.md section 6"


def consumer_name(subject: str, name: str) -> str:
    """Durable consumer name for a (subject, handler name) pair.

    Injective: `.` becomes `-`, and the characters that would collide with it
    or are not allowed in a consumer name are escaped with `_`. Handler names
    contain no `-`, so `--` separates the two parts unambiguously.
    """
    escaped = (
        subject.replace("_", "__")
        .replace("-", "_d")
        .replace("*", "_s")
        .replace(">", "_g")
        .replace(".", "-")
    )
    return f"st-{escaped}--{name}"


def _covers(wide: str, narrow: str) -> bool:
    """True when every subject matched by `narrow` is also matched by `wide`."""
    if wide == narrow:
        return True
    wide_tokens, narrow_tokens = wide.split("."), narrow.split(".")
    for i, tok in enumerate(wide_tokens):
        if tok == ">":
            return i < len(narrow_tokens)
        if i >= len(narrow_tokens):
            return False
        if narrow_tokens[i] in ("*", ">"):
            if tok != narrow_tokens[i]:
                return False
        elif not subject_matches(tok, narrow_tokens[i]):
            return False
    return len(wide_tokens) == len(narrow_tokens)


def _minimal(subjects: set[str]) -> list[str]:
    return sorted(s for s in subjects if not any(o != s and _covers(o, s) for o in subjects))


class NatsEventBus(EventBus):
    """Production event bus backed by NATS JetStream.

    - One stream (SPROUTKIT, limits retention, messages kept for
      STREAM_MAX_AGE_SECONDS whether acked or not; storage volume is the only
      other bound) with subjects for each durable namespace (workspaces.>,
      apikeys.>, audit.>, jobs.>, conversations.>) plus every registered
      durable subject. The subject set is reconciled on every start.
    - Each durable subscription (subject, handler name) is its own durable
      consumer, so several handlers on one subject each receive every event.
      Events survive restarts, are delivered with acks, and load-balance across
      replicas (shared durable name = queue-group semantics). Messages are
      acked after the handler completes, nacked on failure (redelivered after
      REDELIVERY_DELAYS_SECONDS, bounded by MAX_DELIVER).
    - Fanout subscriptions (`fanout=True`) use core NATS: every replica
      receives the event, which is what realtime WebSocket push needs.
    - Transient publishes (see Subjects.TRANSIENT_SUBJECTS) go over core
      NATS without persistence; durable subscriptions on transient subjects
      are rejected so a silent "consumer never receives anything" cannot
      happen.
    - Publishes issued before start() are buffered and flushed after the
      stream and subscriptions are ready (same buffering contract as the
      in-process bus).
    """

    name = "nats"

    def __init__(self, url: str, *, queue_group: str = "sproutkit-workers") -> None:
        self._url = url
        self._queue_group = queue_group
        self._nc: nats.NATS | None = None
        self._js: JetStreamContext | None = None
        self._subscriptions: dict[str, tuple[SubscriberHandler, object]] = {}
        self._pending_subs: list[tuple[str, SubscriberHandler, bool, str]] = []
        self._pending_publishes: list[tuple[str, dict, str | None, bool]] = []
        self._tasks: list[asyncio.Task] = []
        self._stream_subjects: set[str] = set()
        self._stream_created = False

    async def publish(
        self,
        subject: str,
        payload: dict,
        *,
        correlation_id: str | None = None,
        transient: bool = False,
    ) -> None:
        if self._nc is None:
            # Not connected yet (startup window): buffer, like the in-process
            # bus buffers until its consumer tasks are running.
            self._pending_publishes.append((subject, payload, correlation_id, transient))
            return
        metadata = EventMetadata(
            subject=subject,
            correlation_id=correlation_id or "",
        )
        envelope = EventEnvelope(metadata=metadata, payload=payload)
        data = json.dumps(asdict(envelope)).encode()
        try:
            if transient or subject in TRANSIENT_SUBJECTS:
                await self._require_nc().publish(subject, data)
            else:
                await self._require_js().publish(subject, data)
        except Exception as exc:
            raise PublishError(f"nats publish failed for {subject}: {exc}") from exc

    async def subscribe(
        self,
        subject: str,
        handler: SubscriberHandler,
        *,
        fanout: bool = False,
        name: str = "default",
    ) -> str:
        sub_id = str(uuid.uuid4())
        if self._nc is None:
            # Not connected yet (workflows are wired before start()): defer.
            self._pending_subs.append((subject, handler, fanout, name))
            return sub_id
        await self._apply_subscription(subject, handler, fanout, name, sub_id)
        return sub_id

    async def unsubscribe(self, subscription_id: str) -> None:
        entry = self._subscriptions.pop(subscription_id, None)
        if entry is None:
            return
        _, sub = entry
        try:
            await sub.unsubscribe()
        except Exception as exc:
            logger.warning("unsubscribe failed for %s: %s", subscription_id, exc)

    async def start(self) -> None:
        if self._nc is not None:
            return
        logger.info("connecting to NATS at %s", self._url)
        # Never stop retrying. The client's default gives up after about two
        # minutes and closes for good, and nothing would then restart this
        # process: every publish would fail until someone did it by hand.
        self._nc = await nats.connect(self._url, max_reconnect_attempts=-1)
        self._js = self._nc.jetstream()
        pending_subs, self._pending_subs = self._pending_subs, []
        durable = {
            s for s, _, fanout, _ in pending_subs if not fanout and s not in TRANSIENT_SUBJECTS
        }
        try:
            await self._ensure_stream(durable)
            for subject, handler, fanout, name in pending_subs:
                await self._apply_subscription(subject, handler, fanout, name)
        except Exception:
            await self._nc.close()
            self._nc = None
            self._js = None
            self._pending_subs = pending_subs
            raise
        self._stream_created = False
        pending_publishes, self._pending_publishes = self._pending_publishes, []
        for subject, payload, correlation_id, transient in pending_publishes:
            await self.publish(subject, payload, correlation_id=correlation_id, transient=transient)
        logger.info("nats event bus started (%d subscriptions)", len(self._subscriptions))

    async def stop(self) -> None:
        if self._nc:
            await self._nc.drain()
            self._nc = None
            self._js = None
        if self._pending_publishes:
            logger.warning("dropping %d buffered publishes at stop", len(self._pending_publishes))
            self._pending_publishes.clear()

    async def wait_idle(self) -> None:
        """No-op: delivery happens server-side, so there is nothing local to
        drain. Tests running against NATS must keep polling the database."""

    async def _apply_subscription(
        self,
        subject: str,
        handler: SubscriberHandler,
        fanout: bool,
        name: str,
        sub_id: str | None = None,
    ) -> None:
        sub_id = sub_id or str(uuid.uuid4())
        if fanout:
            # Core NATS fan-out: every replica receives the event and pushes to
            # its local WebSocket sessions. Perfect for realtime push (no
            # persistence needed — only live connections consume it).
            sub = await self._require_nc().subscribe(
                subject, cb=self._deliver_core(subject, handler)
            )
            self._subscriptions[sub_id] = (handler, sub)
            return
        if subject in TRANSIENT_SUBJECTS:
            raise SubscriptionError(
                f"durable subscription on transient subject {subject} would never receive "
                "messages; subscribe with fanout=True or move the subject to the durable set"
            )
        js = self._require_js()
        if not any(_covers(stored, subject) for stored in self._stream_subjects):
            try:
                await self._ensure_stream({subject})
            except Exception as exc:
                raise SubscriptionError(
                    f"stream {STREAM_NAME} cannot cover subject {subject}: {exc}"
                ) from exc
        policy = DeliverPolicy.ALL if self._stream_created else DeliverPolicy.NEW
        try:
            durable = consumer_name(subject, name)
            sub = await js.subscribe(
                subject,
                queue=durable,
                durable=durable,
                stream=STREAM_NAME,
                manual_ack=True,
                config=ConsumerConfig(
                    ack_wait=ACK_WAIT_SECONDS,
                    max_deliver=MAX_DELIVER,
                    max_ack_pending=500,
                    deliver_policy=policy,
                ),
                cb=self._deliver_js(handler),
            )
        except Exception as exc:
            raise SubscriptionError(f"nats subscribe failed for {subject}: {exc}") from exc
        self._subscriptions[sub_id] = (handler, sub)

    def _require_js(self) -> JetStreamContext:
        if self._js is None:
            raise RuntimeError("nats bus not started; call start() first")
        return self._js

    def _require_nc(self) -> nats.NATS:
        if self._nc is None:
            raise RuntimeError("nats bus not started; call start() first")
        return self._nc

    async def _ensure_stream(self, durable: set[str]) -> None:
        """Create the stream or widen its subject set to cover `durable`.

        The stored set is kept (minus subjects a wildcard now covers), so
        replicas with different registered subjects never remove each other's.
        A rejected or raced create/update is retried once from a fresh read.
        Replicas that start with different sets at the same moment can still
        lose one update; the next start of the losing replica repairs it.
        """
        js = self._require_js()
        needed = set(STREAM_SUBJECTS) | durable
        last_error: Exception | None = None
        for _ in range(2):
            try:
                info = await js.stream_info(STREAM_NAME)
            except NotFoundError:
                try:
                    await js.add_stream(
                        name=STREAM_NAME,
                        subjects=_minimal(needed),
                        retention="limits",
                        max_age=STREAM_MAX_AGE_SECONDS,
                    )
                except Exception as exc:
                    last_error = exc
                    continue
                self._stream_subjects = set(_minimal(needed))
                self._stream_created = True
                logger.info("created jetstream stream %s", STREAM_NAME)
                return
            if info.config.retention == "workqueue":
                raise RuntimeError(
                    f"stream {STREAM_NAME} has work-queue retention; "
                    f"drain and delete it as described in {UPGRADING_REF}"
                )
            stored = set(info.config.subjects)
            wanted = _minimal(stored | needed)
            if set(wanted) == stored:
                self._stream_subjects = stored
                return
            try:
                await js.update_stream(info.config, subjects=wanted)
            except Exception as exc:
                last_error = exc
                continue
            self._stream_subjects = set(wanted)
            logger.info("reconciled stream %s subjects", STREAM_NAME)
            return
        raise await self._stream_error(needed, last_error)

    async def _stream_error(self, needed: set[str], error: Exception | None) -> RuntimeError:
        js = self._require_js()
        others: set[str] = set()
        for subject in sorted(needed):
            try:
                owner = await js.find_stream_name_by_subject(subject)
            except Exception:
                continue
            if owner != STREAM_NAME:
                others.add(owner)
        if others:
            return RuntimeError(
                f"stream(s) {sorted(others)} already cover subjects {sorted(needed)}; "
                f"drain and delete them as described in {UPGRADING_REF}"
            )
        return RuntimeError(
            f"could not set stream {STREAM_NAME} subjects to include {sorted(needed)}: {error}; "
            f"see {UPGRADING_REF} for recovery"
        )

    def _deliver_js(self, handler: SubscriberHandler):
        async def callback(msg: Msg) -> None:
            try:
                envelope = json.loads(msg.data.decode())
                payload = envelope["payload"]
                metadata = EventMetadata(**envelope["metadata"])
                await handler(payload, metadata)
                await msg.ack()
            except Exception:
                logger.exception("handler failed for %s, nacking", msg.subject)
                attempt = min(msg.metadata.num_delivered, len(REDELIVERY_DELAYS_SECONDS))
                await msg.nak(delay=REDELIVERY_DELAYS_SECONDS[attempt - 1])

        return callback

    def _deliver_core(self, subject: str, handler: SubscriberHandler):
        async def callback(msg: nats.aio.msg.Msg) -> None:
            try:
                envelope = json.loads(msg.data.decode())
                payload = envelope["payload"]
                metadata = EventMetadata(**envelope["metadata"])
                await handler(payload, metadata)
            except Exception:
                logger.exception("fanout handler failed for %s", subject)

        return callback
