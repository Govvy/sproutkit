from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable

from src.events.bus import EventBus, EventMetadata
from src.events.inprocess import InProcessEventBus
from src.events.nats import NatsEventBus
from src.settings import settings

logger = logging.getLogger(__name__)

WorkflowHandler = Callable[[dict, EventMetadata], Awaitable[None]]


def build_event_bus() -> EventBus:
    if settings.event_bus_driver.value == "nats":
        return NatsEventBus(settings.nats_url)
    return InProcessEventBus()


_HANDLER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class WorkflowRegistry:
    """Registers event subjects → workflow handlers and wires them to a bus.

    Workflows are plain callables receiving (payload, metadata); the registry
    owns the lifecycle so subscribers are always registered before the bus
    starts (important for the in-process bus, which buffers nothing lost).

    A subject can have several handlers. Each is identified by `(subject, name)`;
    `name` defaults to the function name and is the durable consumer identity on
    NATS, so it must stay stable once deployed.
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._entries: dict[str, dict[str, tuple[WorkflowHandler, bool]]] = {}

    def register(
        self,
        subject: str,
        handler: WorkflowHandler,
        *,
        fanout: bool = False,
        name: str | None = None,
    ) -> None:
        name = name if name is not None else getattr(handler, "__name__", "")
        if not _HANDLER_NAME.match(name):
            raise ValueError(
                f"handler for {subject} has no usable name ({name!r}); "
                "pass name= with letters, digits and underscores"
            )
        handlers = self._entries.setdefault(subject, {})
        if name in handlers:
            raise ValueError(f"duplicate workflow {name} for subject {subject}")
        handlers[name] = (handler, fanout)

    @property
    def subjects(self) -> list[str]:
        return list(self._entries)

    def handler_names(self, subject: str) -> list[str]:
        return list(self._entries.get(subject, {}))

    async def wire(self) -> None:
        for subject, handlers in self._entries.items():
            for name, (handler, fanout) in handlers.items():
                await self._bus.subscribe(subject, handler, fanout=fanout, name=name)
                logger.info("wired workflow %s for %s (fanout=%s)", name, subject, fanout)

    async def start(self) -> None:
        await self._bus.start()

    async def stop(self) -> None:
        await self._bus.stop()
