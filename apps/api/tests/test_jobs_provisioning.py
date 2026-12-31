"""Several API servers provision job definitions; each job must exist once."""

import asyncio

from sqlalchemy import func, select

from src.core.dates import now_utc
from src.db.session import SessionFactory
from src.jobs.registry import job_registry
from src.models.jobs import JobDefinition, JobRun
from src.services.jobs import JobService
from tests.test_oauth_linking import pg_session_factory, postgres_url  # noqa: F401

KEY = "system.retention_cleanup"


async def _sync(factory) -> None:
    async with factory() as session:
        await JobService(session).sync_definitions()


async def test_servers_starting_together_create_each_job_once(pg_session_factory):  # noqa: F811
    """On Postgres: SQLite has one writer, so it cannot show this race."""
    await asyncio.gather(*(_sync(pg_session_factory) for _ in range(4)))

    async with pg_session_factory() as session:
        rows = (
            await session.execute(
                select(JobDefinition.key, func.count()).group_by(JobDefinition.key)
            )
        ).all()
    expected = {spec.key: 1 for spec in job_registry.all() if spec.scope == "global"}
    assert expected
    assert dict(rows) == expected


async def test_sync_merges_duplicates_and_keeps_their_runs():
    """Before, a duplicate raised here, so no server could start again."""
    await _sync(SessionFactory)
    async with SessionFactory() as session:
        kept = (
            await session.execute(select(JobDefinition).where(JobDefinition.key == KEY))
        ).scalar_one()
        copy = JobDefinition(
            key=kept.key,
            name=kept.name,
            cron_schedule=kept.cron_schedule,
            created_at=now_utc().replace(year=2100),
        )
        session.add(copy)
        await session.flush()
        run = JobRun(definition_id=copy.id, scheduled_at=now_utc())
        session.add(run)
        await session.commit()
        kept_id, run_id = kept.id, run.id

    await _sync(SessionFactory)

    async with SessionFactory() as session:
        ids = (
            (await session.execute(select(JobDefinition.id).where(JobDefinition.key == KEY)))
            .scalars()
            .all()
        )
        assert ids == [kept_id]
        assert (await session.get(JobRun, run_id)).definition_id == kept_id
