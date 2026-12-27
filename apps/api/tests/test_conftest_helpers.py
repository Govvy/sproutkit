"""Contract of the shared conftest helpers.

`expire_invitation` must fail a test that hands it a stale invitation id with
an AssertionError naming the row, not an AttributeError raised while assigning
`expires_at` on the missing row. A malformed id is rejected by the UUID column
type before the helper's guard can matter, so the stale case uses a
well-formed id that simply does not exist.

`wait_for` is the deadline loop behind the api-keys pollers, so it must stop
at the first satisfied poll (never burn the budget), skip polling entirely on
a non-positive budget, propagate a predicate's exception rather than swallow it,
and return False instead of hanging when a predicate never turns true. The
per-test pollers in the other test files still carry their own loops; #695 owns
migrating those.
"""

import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from tests.conftest import expire_invitation, wait_for, wait_for_audit_action

_STALE_ID = "00000000-0000-0000-0000-000000000000"


async def test_expire_invitation_rejects_stale_id():
    with pytest.raises(AssertionError, match=_STALE_ID):
        await expire_invitation(_STALE_ID)


async def test_wait_for_stops_at_the_first_satisfied_poll():
    polls = 0

    def satisfied_on_third_poll() -> bool:
        nonlocal polls
        polls += 1
        return polls >= 3

    started = asyncio.get_running_loop().time()
    assert await wait_for(satisfied_on_third_poll, timeout_secs=5, interval=0.01)
    assert polls == 3
    assert asyncio.get_running_loop().time() - started < 0.5


async def test_wait_for_awaits_an_async_predicate():
    """A coroutine object is always truthy, so only the awaited result counts."""
    polls = 0

    async def no_row_yet() -> str | None:
        nonlocal polls
        polls += 1
        return "audit row" if polls >= 2 else None

    assert await wait_for(no_row_yet, timeout_secs=5, interval=0.01)
    assert polls == 2


async def test_wait_for_does_not_poll_a_non_positive_budget():
    polls = 0

    def predicate() -> bool:
        nonlocal polls
        polls += 1
        return True

    assert not await wait_for(predicate, timeout_secs=0, interval=0.01)
    assert polls == 0


async def test_wait_for_propagates_a_predicate_exception():
    async def boom() -> None:
        raise RuntimeError("fetchval failed")

    with pytest.raises(RuntimeError, match="fetchval failed"):
        await wait_for(boom, timeout_secs=5, interval=0.01)


async def test_wait_for_returns_false_when_the_predicate_never_satisfies():
    assert not await wait_for(lambda: False, timeout_secs=0.05, interval=0.01)


async def test_wait_for_audit_action_polls_again_for_a_row_that_lands_late(monkeypatch):
    """Without this, a helper that gave up after one look would pass every
    exhaustion test: both report the missing action."""
    from src.db import session as db_session
    from src.models.audit import AuditLogEntry

    real_factory = db_session.SessionFactory
    workspace_id = str(uuid4())
    polls = 0

    @asynccontextmanager
    async def landing_after_the_first_poll():
        nonlocal polls
        polls += 1
        async with real_factory() as session:
            yield session
        if polls == 1:
            async with real_factory() as session:
                session.add(
                    AuditLogEntry(
                        workspace_id=workspace_id,
                        resource_type="workspace",
                        resource_id=workspace_id,
                        action="workspace.created",
                    )
                )
                await session.commit()

    monkeypatch.setattr(db_session, "SessionFactory", landing_after_the_first_poll)
    assert await wait_for_audit_action(workspace_id, "workspace.created") == ["workspace.created"]
    assert polls == 2
