"""WebSocket session manager: per-user connections with realtime push.

Every connected frontend registers (user_id, websocket). Realtime events
published by workflows (in-process or via NATS subscribers) call `push`,
which queues the event for all sessions of the target user. Each session has
its own sender task, so a client that stops reading delays nobody else.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Iterable

from fastapi import WebSocket

logger = logging.getLogger(__name__)

# A client that accepts nothing for this long, or falls this many events
# behind, is dropped. The web app reconnects by itself.
SEND_TIMEOUT_SECONDS = 10.0
MAX_QUEUED_EVENTS = 1000


class _Session:
    def __init__(self, ws: WebSocket) -> None:
        self._ws = ws
        self._queue: asyncio.Queue[dict] = asyncio.Queue(MAX_QUEUED_EVENTS)
        self.sender = asyncio.create_task(self._send_queued())

    def enqueue(self, message: dict) -> None:
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull:
            logger.warning("ws client is too far behind, dropping session")
            self.sender.cancel()

    async def _send_queued(self) -> None:
        """Send queued events in order; return once the client is unusable."""
        while True:
            message = await self._queue.get()
            try:
                async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
                    await self._ws.send_json(message)
            except TimeoutError:
                logger.warning("ws client stopped reading, dropping session")
                return
            except Exception:
                logger.warning("ws send failed, dropping session", exc_info=True)
                return


class ConnectionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, dict[WebSocket, _Session]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def connect(self, user_id: str, ws: WebSocket) -> asyncio.Task[None]:
        """Register the session for realtime fan-out and return its sender task.

        The caller performs the protocol handshake (accept + auth), and must
        end the connection when the task finishes: the client is then unusable.
        """
        session = _Session(ws)
        async with self._lock:
            self._sessions[user_id][ws] = session
        logger.debug("ws connected: user=%s", user_id)
        return session.sender

    async def disconnect(self, user_id: str, ws: WebSocket) -> None:
        async with self._lock:
            sessions = self._sessions.get(user_id)
            if sessions:
                session = sessions.pop(ws, None)
                if session is not None:
                    session.sender.cancel()
                if not sessions:
                    self._sessions.pop(user_id, None)

    def active_sessions(self) -> int:
        return sum(len(v) for v in self._sessions.values())

    async def push(
        self,
        user_id: str,
        payload: dict,
        *,
        notification: dict | None = None,
        event: str | None = None,
    ) -> None:
        """Queue an event for every live session of `user_id`, without waiting."""
        message = {
            "event": event or "notification.created",
            "data": notification if notification is not None else payload,
        }
        for session in list(self._sessions.get(user_id, {}).values()):
            session.enqueue(message)

    async def push_many(
        self,
        user_ids: Iterable[str],
        payload: dict,
        *,
        event: str | None = None,
    ) -> None:
        """Queue an event for every live session of each user."""
        for user_id in user_ids:
            await self.push(user_id=user_id, payload=payload, event=event)
