"""Live WebSocket sessions: a client that stops reading affects only itself."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import WebSocketDisconnect

from src.api.routes import ws as ws_route
from src.realtime import manager as manager_module
from src.realtime.manager import ConnectionManager


class FakeSocket:
    """A client that reads everything, or nothing once `stalled` is set."""

    def __init__(self, *, stalled: bool = False) -> None:
        self.stalled = stalled
        self.sent: list[dict] = []
        self.incoming: asyncio.Queue[str | None] = asyncio.Queue()

    async def send_json(self, message: dict) -> None:
        if self.stalled:
            await asyncio.Event().wait()
        self.sent.append(message)

    async def receive_text(self) -> str:
        frame = await self.incoming.get()
        if frame is None:
            raise WebSocketDisconnect()
        return frame


async def _until(condition) -> None:
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def test_stalled_client_does_not_delay_others(monkeypatch):
    monkeypatch.setattr(manager_module, "SEND_TIMEOUT_SECONDS", 0.2)
    manager = ConnectionManager()
    stalled, healthy = FakeSocket(stalled=True), FakeSocket()
    stalled_sender = await manager.connect("stalled", stalled)
    healthy_sender = await manager.connect("healthy", healthy)

    async with asyncio.timeout(0.15):
        for n in range(20):
            await manager.push("stalled", {"n": n})
            await manager.push_many(["stalled", "healthy"], {"n": n}, event="message.created")
        await _until(lambda: len(healthy.sent) == 20)
    assert [m["data"]["n"] for m in healthy.sent] == list(range(20))

    await _until(stalled_sender.done)
    assert not healthy_sender.done()
    await manager.disconnect("stalled", stalled)
    await manager.disconnect("healthy", healthy)
    assert manager.active_sessions() == 0
    await _until(healthy_sender.done)


async def test_client_too_far_behind_is_dropped(monkeypatch):
    monkeypatch.setattr(manager_module, "MAX_QUEUED_EVENTS", 3)
    manager = ConnectionManager()
    socket = FakeSocket(stalled=True)
    sender = await manager.connect("user", socket)
    for n in range(10):
        await manager.push("user", {"n": n})
    await _until(sender.done)
    await manager.disconnect("user", socket)


@pytest.fixture
def endpoint(monkeypatch):
    manager = ConnectionManager()

    async def authenticate(_websocket):
        return SimpleNamespace(id="user")

    monkeypatch.setattr(ws_route, "_authenticate", authenticate)

    def start(socket: FakeSocket) -> asyncio.Task:
        container = SimpleNamespace(connection_manager=manager)
        socket.app = SimpleNamespace(state=SimpleNamespace(container=container))
        return asyncio.create_task(ws_route.websocket_endpoint(socket))

    return manager, start


async def test_endpoint_answers_pings_and_ends_on_disconnect(endpoint):
    manager, start = endpoint
    socket = FakeSocket()
    task = start(socket)
    socket.incoming.put_nowait("not json")
    socket.incoming.put_nowait(json.dumps({"type": "ping"}))
    await _until(lambda: len(socket.sent) == 2)
    assert [m["event"] for m in socket.sent] == ["connected", "pong"]
    assert manager.active_sessions() == 1

    socket.incoming.put_nowait(None)
    await asyncio.wait_for(task, timeout=5)
    assert manager.active_sessions() == 0


async def test_endpoint_ends_when_the_client_stops_reading(endpoint, monkeypatch):
    monkeypatch.setattr(manager_module, "SEND_TIMEOUT_SECONDS", 0.05)
    manager, start = endpoint
    socket = FakeSocket()
    task = start(socket)
    await _until(lambda: len(socket.sent) == 1)
    socket.stalled = True
    await manager.push("user", {})
    await asyncio.wait_for(task, timeout=5)
    assert manager.active_sessions() == 0
