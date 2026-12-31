"""Deleting job history: many runs must not exceed Postgres's argument limit."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import event, func, insert, select

from src.core.dates import now_utc
from src.db.session import SessionFactory, engine
from src.jobs.builtin import retention_cleanup
from src.models.jobs import JobDefinition, JobLogEntry, JobRun
from src.services.jobs import JobService

# asyncpg refuses a statement with more arguments than this. Some SQLite builds
# allow more, so the test counts them.
POSTGRES_MAX_ARGUMENTS = 32767
OLD_RUNS = POSTGRES_MAX_ARGUMENTS + 1


class _Ctx:
    def session(self):
        return SessionFactory()


async def _nightly() -> None:
    await retention_cleanup(_Ctx())


async def _pruning() -> None:
    async with SessionFactory() as session:
        assert await JobService(session).prune_history(retention=1) == OLD_RUNS


@pytest.mark.parametrize("clean_up", [_nightly, _pruning])
async def test_clean_up_handles_more_runs_than_postgres_takes_arguments(app_client, clean_up):
    now = now_utc()
    old = now - timedelta(days=400)
    async with SessionFactory() as session:
        definition = JobDefinition(key="test.history", name="History", cron_schedule="* * * * *")
        session.add(definition)
        await session.flush()
        recent = JobRun(definition_id=definition.id, scheduled_at=now)
        session.add(recent)
        await session.flush()
        ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(OLD_RUNS)]
        await session.execute(
            insert(JobRun),
            [
                {"id": i, "definition_id": definition.id, "scheduled_at": old, "created_at": old}
                for i in ids
            ],
        )
        await session.execute(
            insert(JobLogEntry),
            [{"run_id": i, "ts": now, "message": "m"} for i in (ids[0], ids[-1], recent.id)],
        )
        await session.commit()
        recent_id = recent.id

    argument_counts = []

    def count(conn, cursor, statement, parameters, context, executemany):
        if not executemany:
            argument_counts.append(len(parameters))

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        await clean_up()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)

    assert max(argument_counts) <= POSTGRES_MAX_ARGUMENTS
    async with SessionFactory() as session:
        runs = select(JobRun.id).where(JobRun.definition_id == definition.id)
        assert (await session.execute(runs)).scalars().all() == [recent_id]
        logs = select(func.count()).select_from(JobLogEntry)
        assert (await session.execute(logs)).scalar_one() == 1
