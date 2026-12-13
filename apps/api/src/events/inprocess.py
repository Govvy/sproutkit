from __future__ import annotations

import asyncio
import logging
import uuid

from src.events.bus import (
    EventBus,
    EventEnvelope,
    EventMetadata,
    SubscriberHandler,
    subject_matches,
)

logger = logging.getLogger(__name__)


class InProcessEventBus(EventBus):
    """Development event bus: async in-process pub/sub.

    Deliveries are enqueued per subscription so a slow handler never blocks
    publishers. Subscribers registered *before* start() will receive events;
    publishes issued before start() are buffered in the per-subscription
    queues and delivered once start() spawns the consumer tasks.

    Lifecycle semantics:
    - `start()` may be called once per run (idempotent); buffered publishes
      are delivered after it returns.
    - `unsubscribe()` cancels the consumer task; re-registering the same
      `(subject, name)` replaces the handler and cancels the stale task.
    - `stop()` cancels all consumer tasks; publishes after stop are dropped
      with a warning.
    """

    name = "inprocess"

    def __init__(self) -> None:
        self._handlers: dict[tuple[str, str], SubscriberHandler] = {}
        self._queues: dict[tuple[str, str], asyncio.Queue[EventEnvelope]] = {}
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._in_flight = 0
        self._in_flight_lock = asyncio.Lock()
        self._started = False
        self._stopped = False

    async def publish(
        self,
        subject: str,
        payload: dict,
        *,
        correlation_id: str | None = None,
        transient: bool = False,
    ) -> None:
        if self._stopped:
            logger.warning("dropping publish to %s: bus is stopped", subject)
            return
        envelope = EventEnvelope(
            metadata=EventMetadata(subject=subject, correlation_id=correlation_id or ""),
            payload=payload,
        )
        matched = 0
        for (sub, _), queue in list(self._queues.items()):
            if subject_matches(sub, subject):
                queue.put_nowait(envelope)
                matched += 1
        logger.debug("published %s (%d subscriber queues)", subject, matched)

    async def subscribe(
        self,
        subject: str,
        handler: SubscriberHandler,
        *,
        fanout: bool = False,
        name: str = "default",
    ) -> str:
        key = (subject, name)
        stale = self._tasks.pop(key, None)
        if stale is not None:
            stale.cancel()
            logger.warning("replacing existing handler %s for %s", name, subject)
        self._handlers[key] = handler
        self._queues[key] = asyncio.Queue()
        subscription_id = f"{subject}:{name}:{uuid.uuid4().hex[:8]}"
        if self._started:
            self._tasks[key] = asyncio.create_task(self._consume(key, self._queues[key], handler))
        return subscription_id

    async def unsubscribe(self, subscription_id: str) -> None:
        subject, name, _ = subscription_id.rsplit(":", 2)
        key = (subject, name)
        self._handlers.pop(key, None)
        self._queues.pop(key, None)
        task = self._tasks.pop(key, None)
        if task is not None:
            task.cancel()

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._stopped = False
        for key, handler in self._handlers.items():
            self._tasks[key] = asyncio.create_task(self._consume(key, self._queues[key], handler))
        logger.info("in-process event bus started (%d subscriptions)", len(self._tasks))

    async def stop(self) -> None:
        self._started = False
        self._stopped = True
        # Let an in-flight handler finish its write before cancelling: a
        # cancel landing mid-transaction leaves sqlite locked for teardown.
        for _ in range(250):
            async with self._in_flight_lock:
                if self._in_flight == 0:
                    break
            await asyncio.sleep(0.02)
        tasks = list(self._tasks.values())
        self._tasks.clear()
        async with self._in_flight_lock:
            self._in_flight = 0
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def wait_idle(self) -> None:
        """Wait until every queued delivery has run its handler.

        `Queue.join` tracks items from the synchronous `put_nowait` in
        `publish` until the matching `task_done` after the handler finishes,
        so unlike polling `_in_flight` there is no gap between `queue.get()`
        and the `_in_flight += 1` in `_consume`.
        """
        await asyncio.gather(*(q.join() for q in list(self._queues.values())))

    async def _consume(
        self, key: tuple[str, str], queue: asyncio.Queue[EventEnvelope], handler: SubscriberHandler
    ) -> None:
        subject = f"{key[0]}/{key[1]}"
        logger.debug("subscriber %s consuming", subject)
        while True:
            envelope = await queue.get()
            async with self._in_flight_lock:
                self._in_flight += 1
            try:
                await handler(envelope.payload, envelope.metadata)
            except Exception:
                logger.exception("subscriber %s failed for %s", subject, envelope.metadata.subject)
            finally:
                async with self._in_flight_lock:
                    self._in_flight -= 1
                queue.task_done()
