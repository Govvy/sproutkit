"""Storage cleanup job (#1851): sweep categories, fail-closed determination,
per-item skips, lapsed preconditions, paging, idempotence, registration.

Seeding writes StoredFile rows directly (no workspace row is needed: the
model carries no FK) and objects through the injected adapter, so a sweep
run is fully deterministic against a fixed ``now``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

import pydantic
import pytest
from sqlalchemy import select

from src.core.dates import now_utc
from src.db.session import SessionFactory
from src.jobs.builtin import storage_cleanup
from src.jobs.registry import job_registry
from src.models.stored_file import StoredFile
from src.services.stored_files import StoredFileService
from src.storage.base import AccessDenied, ListPage, StorageUnavailable, StoredObject
from src.storage.local import LocalStorageAdapter
from src.storage.memory import MemoryStorageAdapter
from tests.conftest import run_job_via_scheduler
from tests.test_oauth_linking import pg_session_factory, postgres_url  # noqa: F401

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(hours=48)
RECENT = NOW - timedelta(hours=1)


class DoubledStorage(MemoryStorageAdapter):
    """Memory adapter with opt-in failure points for sweep tests."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.fail_head_keys: set[str] = set()
        self.fail_delete_keys: set[str] = set()
        self.fail_list_on_call: int | None = None
        self.list_calls = 0
        self.head_calls: dict[str, int] = {}
        self.head_succeed_from_call: dict[str, int] = {}
        self.stuck_cursor = False

    async def head(self, key: str) -> StoredObject:
        self.head_calls[key] = self.head_calls.get(key, 0) + 1
        if key in self.fail_head_keys:
            raise AccessDenied(f"head refused for {key}")
        succeed_from = self.head_succeed_from_call.get(key)
        if succeed_from is not None and self.head_calls[key] >= succeed_from:
            return StoredObject(key, 1, "text/plain", "a" * 64, "a" * 64)
        return await super().head(key)

    async def delete(self, key: str) -> None:
        if key in self.fail_delete_keys:
            raise StorageUnavailable(f"delete refused for {key}")
        await super().delete(key)

    async def list(self, prefix: str = "", *, page_size: int = 100, cursor=None) -> ListPage:
        self.list_calls += 1
        if self.fail_list_on_call is not None and self.list_calls == self.fail_list_on_call:
            raise StorageUnavailable("listing unavailable")
        if self.stuck_cursor:
            page = await super().list(prefix, page_size=page_size, cursor=None)
            stuck = page.items[0].key if page.items else "stuck"
            return ListPage(page.items, stuck)
        return await super().list(prefix, page_size=page_size, cursor=cursor)


class _FakeCtx:
    """Minimal JobContext stand-in: the handler only needs a session()."""

    def session(self):
        return SessionFactory()


async def _add_record(workspace_id: str, key: str, *, status: str, created_at: datetime) -> str:
    ready = status == "ready"
    async with SessionFactory() as session:
        record = StoredFile(
            workspace_id=workspace_id,
            key=key,
            status=status,
            created_at=created_at,
            updated_at=created_at,
            size=1 if ready else None,
            content_type="text/plain" if ready else None,
            sha256="a" * 64 if ready else None,
        )
        session.add(record)
        await session.commit()
        await session.refresh(record)
        return record.id


async def _record_by_id(file_id: str) -> StoredFile | None:
    async with SessionFactory() as session:
        return await session.get(StoredFile, file_id)


async def _record_by_key(key: str) -> StoredFile | None:
    async with SessionFactory() as session:
        return (
            await session.execute(select(StoredFile).where(StoredFile.key == key))
        ).scalar_one_or_none()


async def _sweep(storage, *, now: datetime = NOW, hours: int = 24):
    async with SessionFactory() as session:
        service = StoredFileService(session, storage=storage)
        return await service.sweep_stale_files(now=now, retention_hours=hours)


async def _run_handler(monkeypatch, storage) -> None:
    monkeypatch.setattr("src.storage.factory.build_storage", lambda: storage)
    await storage_cleanup(_FakeCtx())


async def _seed_mixed(storage, workspace_id: str, *, now: datetime = NOW) -> dict[str, str]:
    """The AC-2 fixture; returns record ids by role (orphan has no record)."""
    old = now - timedelta(hours=48)
    recent = now - timedelta(hours=1)
    await storage.put("ws/orphan.txt", b"orphan", content_type="text/plain")
    ids = {
        "dangling": await _add_record(
            workspace_id, "ws/dangling.txt", status="ready", created_at=recent
        ),
        "expired_obj": await _add_record(
            workspace_id, "ws/expired-obj.txt", status="pending", created_at=old
        ),
        "expired_noobj": await _add_record(
            workspace_id, "ws/expired-noobj.txt", status="pending", created_at=old
        ),
        "live": await _add_record(workspace_id, "ws/live.txt", status="ready", created_at=recent),
        "young": await _add_record(
            workspace_id, "ws/young.txt", status="pending", created_at=recent
        ),
    }
    await storage.put("ws/expired-obj.txt", b"data", content_type="text/plain")
    await storage.put("ws/live.txt", b"data", content_type="text/plain")
    await storage.put("ws/young.txt", b"data", content_type="text/plain")
    return ids


async def _assert_mixed_survivors(storage, ids: dict[str, str]) -> None:
    assert await _record_by_id(ids["dangling"]) is None
    assert await _record_by_id(ids["expired_obj"]) is None
    assert await _record_by_id(ids["expired_noobj"]) is None
    assert not await storage.exists("ws/orphan.txt")
    assert not await storage.exists("ws/expired-obj.txt")
    live = await _record_by_id(ids["live"])
    young = await _record_by_id(ids["young"])
    assert live is not None and live.status == "ready"
    assert young is not None and young.status == "pending"
    assert await storage.exists("ws/live.txt")
    assert await storage.exists("ws/young.txt")


async def _assert_mixed_intact(storage, ids: dict[str, str]) -> None:
    for file_id in ids.values():
        assert await _record_by_id(file_id) is not None
    for key in ("ws/orphan.txt", "ws/expired-obj.txt", "ws/live.txt", "ws/young.txt"):
        assert await storage.exists(key), key


# --------------------------------------------------------------------- T001


def test_settings_default_and_negative_rejected():
    from src.settings import Settings

    assert Settings().storage_abandoned_upload_retention_hours == 24
    with pytest.raises(pydantic.ValidationError):
        Settings(storage_abandoned_upload_retention_hours=-1)


# --------------------------------------------------------------------- T002


async def test_mixed_fixture_memory_adapter():
    storage = MemoryStorageAdapter()
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    counts = await _sweep(storage)

    assert (counts.expired_removed, counts.dangling_removed, counts.orphan_removed) == (2, 1, 1)
    assert counts.total_skipped == 0
    await _assert_mixed_survivors(storage, ids)


async def test_mixed_fixture_local_adapter(tmp_path):
    storage = LocalStorageAdapter(tmp_path)
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    counts = await _sweep(storage)

    assert (counts.expired_removed, counts.dangling_removed, counts.orphan_removed) == (2, 1, 1)
    assert counts.total_skipped == 0
    await _assert_mixed_survivors(storage, ids)


async def test_prefixed_adapter_live_logical_record_survives():
    storage = MemoryStorageAdapter(prefix="pre")
    ws = str(uuid.uuid4())
    live_id = await _add_record(ws, "ws/live.txt", status="ready", created_at=RECENT)
    await storage.put("ws/live.txt", b"data", content_type="text/plain")
    await storage.put("ws/orphan.txt", b"orphan", content_type="text/plain")

    counts = await _sweep(storage)

    assert counts.orphan_removed == 1
    assert counts.total_skipped == 0
    assert await _record_by_id(live_id) is not None
    assert await storage.exists("ws/live.txt")
    assert not await storage.exists("ws/orphan.txt")


async def test_effective_form_expired_pending_counted_once_not_orphan():
    """F1: a pending record stored under the effective (prefixed) key form is
    counted only as expired, never also as an orphan (FR-008 exact counts)."""
    storage = MemoryStorageAdapter(prefix="pre")
    ws = str(uuid.uuid4())
    # register_file with a content_key()-style effective key, object present.
    expired_id = await _add_record(ws, "pre/ws/exp.txt", status="pending", created_at=OLD)
    await storage.put("ws/exp.txt", b"data", content_type="text/plain")
    # A live ready record also stored under the effective form must survive.
    live_id = await _add_record(ws, "pre/ws/live.txt", status="ready", created_at=RECENT)
    await storage.put("ws/live.txt", b"data", content_type="text/plain")
    await storage.put("ws/orphan.txt", b"orphan", content_type="text/plain")

    counts = await _sweep(storage)

    assert counts.expired_removed == 1
    assert counts.orphan_removed == 1  # only ws/orphan.txt, not the expired one
    assert counts.dangling_removed == 0
    assert counts.total_skipped == 0
    assert await _record_by_id(expired_id) is None
    assert not await storage.exists("ws/exp.txt")
    assert await _record_by_id(live_id) is not None
    assert await storage.exists("ws/live.txt")


# --------------------------------------------------------------------- T003


async def test_cutoff_is_strict():
    storage = MemoryStorageAdapter()
    ws = str(uuid.uuid4())
    at_id = await _add_record(
        ws, "ws/at.txt", status="pending", created_at=NOW - timedelta(hours=24)
    )
    older_id = await _add_record(
        ws, "ws/older.txt", status="pending", created_at=NOW - timedelta(hours=24, seconds=1)
    )

    counts = await _sweep(storage)

    assert counts.expired_removed == 1
    assert await _record_by_id(at_id) is not None
    assert await _record_by_id(older_id) is None


async def test_non_default_window_honoured():
    storage = MemoryStorageAdapter()
    ws = str(uuid.uuid4())
    old_id = await _add_record(
        ws, "ws/3h.txt", status="pending", created_at=NOW - timedelta(hours=3)
    )
    young_id = await _add_record(
        ws, "ws/1h.txt", status="pending", created_at=NOW - timedelta(hours=1)
    )

    counts = await _sweep(storage, hours=2)

    assert counts.expired_removed == 1
    assert await _record_by_id(old_id) is None
    assert await _record_by_id(young_id) is not None


async def test_window_zero_disables_expired_only():
    storage = MemoryStorageAdapter()
    ws = str(uuid.uuid4())
    pending_id = await _add_record(ws, "ws/old-pending.txt", status="pending", created_at=OLD)
    dangling_id = await _add_record(ws, "ws/dangling.txt", status="ready", created_at=RECENT)
    await storage.put("ws/orphan.txt", b"orphan", content_type="text/plain")

    counts = await _sweep(storage, hours=0)

    assert counts.expired_removed == 0
    assert counts.dangling_removed == 1
    assert counts.orphan_removed == 1
    assert await _record_by_id(pending_id) is not None
    assert await _record_by_id(dangling_id) is None
    assert not await storage.exists("ws/orphan.txt")


# --------------------------------------------------------------------- T004


async def test_multi_page_listing_and_ready_pages(monkeypatch):
    monkeypatch.setattr("src.services.stored_files.SWEEP_READY_PAGE_SIZE", 2)
    monkeypatch.setattr("src.services.stored_files.SWEEP_LIST_PAGE_SIZE", 2)
    storage = MemoryStorageAdapter()
    ws = str(uuid.uuid4())
    dangling_ids = []
    for i in range(3):
        dangling_ids.append(
            await _add_record(
                ws, f"ws/dangling-{i}.txt", status="ready", created_at=RECENT + timedelta(seconds=i)
            )
        )
    for i in range(3):
        live_id = await _add_record(
            ws, f"ws/live-{i}.txt", status="ready", created_at=RECENT + timedelta(seconds=10 + i)
        )
        await storage.put(f"ws/live-{i}.txt", b"data", content_type="text/plain")
        assert await _record_by_id(live_id) is not None
    for i in range(5):
        await storage.put(f"ws/orphan-{i}.txt", b"orphan", content_type="text/plain")

    counts = await _sweep(storage)

    assert counts.dangling_removed == 3
    assert counts.orphan_removed == 5
    assert counts.total_skipped == 0
    for file_id in dangling_ids:
        assert await _record_by_id(file_id) is None
    for i in range(5):
        assert not await storage.exists(f"ws/orphan-{i}.txt")
    for i in range(3):
        assert await storage.exists(f"ws/live-{i}.txt")


async def test_ready_pages_on_postgres(pg_session_factory):  # noqa: F811
    """SQLite compares an id with any text; Postgres needs its type."""
    async with pg_session_factory() as session:
        # Two share a timestamp, so the page boundary also depends on the id.
        for n, second in enumerate((0, 1, 1, 2, 3)):
            session.add(
                StoredFile(
                    workspace_id=str(uuid.uuid4()),
                    key=f"ws/{n}.txt",
                    status="ready",
                    created_at=RECENT + timedelta(seconds=second),
                    size=1,
                    content_type="text/plain",
                    sha256="a" * 64,
                )
            )
        await session.commit()
        service = StoredFileService(session, storage=MemoryStorageAdapter())
        seen, after = [], None
        while page := await service.list_ready_page(after=after, limit=2):
            seen += [row.key for row in page]
            after = (page[-1].created_at, page[-1].id)

    assert len(seen) == 5
    assert set(seen) == {f"ws/{n}.txt" for n in range(5)}


async def test_non_advancing_cursor_aborts_determination():
    storage = DoubledStorage()
    storage.stuck_cursor = True
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    with pytest.raises(RuntimeError):
        await _sweep(storage)

    await _assert_mixed_intact(storage, ids)


# --------------------------------------------------------------------- T005


async def test_determination_list_failure_first_page_aborts():
    storage = DoubledStorage()
    storage.fail_list_on_call = 1
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    with pytest.raises(RuntimeError):
        await _sweep(storage)

    await _assert_mixed_intact(storage, ids)


async def test_determination_list_failure_later_page_aborts(monkeypatch):
    monkeypatch.setattr("src.services.stored_files.SWEEP_LIST_PAGE_SIZE", 1)
    storage = DoubledStorage()
    storage.fail_list_on_call = 2
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    with pytest.raises(RuntimeError):
        await _sweep(storage)

    await _assert_mixed_intact(storage, ids)


async def test_determination_pending_query_failure_aborts(monkeypatch):
    storage = MemoryStorageAdapter()
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    async def _boom(self, *, before):
        raise RuntimeError("pending query failed")

    monkeypatch.setattr(StoredFileService, "list_pending_created_before", _boom)
    with pytest.raises(RuntimeError):
        await _sweep(storage)

    await _assert_mixed_intact(storage, ids)


async def test_determination_ready_page_failure_aborts(monkeypatch):
    """F4: a failing ready-page query aborts determination with zero deletions."""
    storage = MemoryStorageAdapter()
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    async def _boom(self, **kwargs):
        raise RuntimeError("ready page query failed")

    monkeypatch.setattr(StoredFileService, "list_ready_page", _boom)
    with pytest.raises(RuntimeError):
        await _sweep(storage)

    await _assert_mixed_intact(storage, ids)


async def test_determination_orphan_lookup_failure_aborts(monkeypatch):
    """F4: a failing orphan get_file_by_key aborts determination, zero deletions."""
    storage = MemoryStorageAdapter()
    ids = await _seed_mixed(storage, str(uuid.uuid4()))

    async def _boom(self, *, key):
        raise RuntimeError("orphan lookup failed")

    monkeypatch.setattr(StoredFileService, "get_file_by_key", _boom)
    with pytest.raises(RuntimeError):
        await _sweep(storage)

    await _assert_mixed_intact(storage, ids)


async def test_determination_failure_recorded_failed_by_scheduler(app_client, monkeypatch):
    storage = DoubledStorage()
    storage.fail_list_on_call = 1
    ids = await _seed_mixed(storage, str(uuid.uuid4()), now=now_utc())
    monkeypatch.setattr("src.storage.factory.build_storage", lambda: storage)

    run, _messages = await run_job_via_scheduler("storage.cleanup")

    assert run.status == "failed", run.error
    await _assert_mixed_intact(storage, ids)


# --------------------------------------------------------------------- T006


async def _seed_per_item_failures(storage, *, now: datetime = NOW) -> dict[str, str]:
    ws = str(uuid.uuid4())
    old = now - timedelta(hours=48)
    recent = now - timedelta(hours=1)
    ids = {
        "dangling_fail": await _add_record(
            ws, "ws/dangling-fail.txt", status="ready", created_at=recent
        ),
        "dangling_ok": await _add_record(
            ws, "ws/dangling-ok.txt", status="ready", created_at=recent
        ),
        "expired_fail": await _add_record(
            ws, "ws/expired-fail.txt", status="pending", created_at=old
        ),
        "expired_ok": await _add_record(ws, "ws/expired-ok.txt", status="pending", created_at=old),
    }
    for key in (
        "ws/expired-fail.txt",
        "ws/expired-ok.txt",
        "ws/orphan-fail.txt",
        "ws/orphan-ok.txt",
    ):
        await storage.put(key, b"data", content_type="text/plain")
    storage.fail_head_keys = {"ws/dangling-fail.txt"}
    storage.fail_delete_keys = {"ws/expired-fail.txt", "ws/orphan-fail.txt"}
    return ids


async def test_per_item_failures_skip_only_those_items():
    storage = DoubledStorage()
    ids = await _seed_per_item_failures(storage)

    counts = await _sweep(storage)

    assert (counts.expired_removed, counts.expired_skipped) == (1, 1)
    assert (counts.dangling_removed, counts.dangling_skipped) == (1, 1)
    assert (counts.orphan_removed, counts.orphan_skipped) == (1, 1)
    # Failed items kept intact.
    assert await _record_by_id(ids["dangling_fail"]) is not None
    assert await _record_by_id(ids["expired_fail"]) is not None
    assert await storage.exists("ws/expired-fail.txt")
    assert await storage.exists("ws/orphan-fail.txt")
    # Healthy candidates removed.
    assert await _record_by_id(ids["dangling_ok"]) is None
    assert await _record_by_id(ids["expired_ok"]) is None
    assert not await storage.exists("ws/expired-ok.txt")
    assert not await storage.exists("ws/orphan-ok.txt")


async def test_handler_raises_runtime_error_on_skipped_items(monkeypatch, caplog):
    storage = DoubledStorage()
    ids = await _seed_per_item_failures(storage, now=now_utc())
    caplog.set_level(logging.INFO, logger="src.jobs.builtin")

    with pytest.raises(RuntimeError):
        await _run_handler(monkeypatch, storage)

    assert "1 expired pending upload(s) removed" in caplog.text
    assert "3 skipped (1 expired, 1 dangling, 1 orphan)" in caplog.text
    assert await _record_by_id(ids["expired_fail"]) is not None
    assert await _record_by_id(ids["expired_ok"]) is None


# --------------------------------------------------------------------- T007


async def test_lapsed_orphan_gains_record_before_delete(monkeypatch):
    storage = MemoryStorageAdapter()
    ws = str(uuid.uuid4())
    await storage.put("ws/orphan.txt", b"orphan", content_type="text/plain")
    original = StoredFileService.get_file_by_key
    calls: dict[str, int] = {}

    async def _racing(self, *, key):
        calls[key] = calls.get(key, 0) + 1
        if key == "ws/orphan.txt" and calls[key] == 2:
            self._session.add(
                StoredFile(
                    workspace_id=ws,
                    key=key,
                    status="pending",
                    created_at=now_utc(),
                    updated_at=now_utc(),
                )
            )
            await self._session.commit()
        return await original(self, key=key)

    monkeypatch.setattr(StoredFileService, "get_file_by_key", _racing)
    counts = await _sweep(storage)

    assert counts.total_skipped == 0
    assert counts.orphan_removed == 0
    assert await storage.exists("ws/orphan.txt")
    assert await _record_by_key("ws/orphan.txt") is not None


async def test_lapsed_dangling_object_reappears_before_delete():
    storage = DoubledStorage()
    ws = str(uuid.uuid4())
    record_id = await _add_record(ws, "ws/dangling.txt", status="ready", created_at=RECENT)
    storage.head_succeed_from_call = {"ws/dangling.txt": 2}

    counts = await _sweep(storage)

    assert counts.dangling_removed == 0
    assert counts.total_skipped == 0
    assert await _record_by_id(record_id) is not None


async def test_lapsed_pending_completes_before_delete(monkeypatch):
    storage = MemoryStorageAdapter()
    ws = str(uuid.uuid4())
    record_id = await _add_record(ws, "ws/pending.txt", status="pending", created_at=OLD)
    await storage.put("ws/pending.txt", b"data", content_type="text/plain")
    original = StoredFileService.list_pending_created_before

    async def _racing(self, *, before):
        rows = await original(self, before=before)
        row = await self._session.get(StoredFile, record_id)
        assert row is not None
        row.status = "ready"
        row.size = 1
        row.content_type = "text/plain"
        row.sha256 = "a" * 64
        await self._session.commit()
        return rows

    monkeypatch.setattr(StoredFileService, "list_pending_created_before", _racing)
    counts = await _sweep(storage)

    assert counts.expired_removed == 0
    assert counts.total_skipped == 0
    kept = await _record_by_id(record_id)
    assert kept is not None and kept.status == "ready"
    assert await storage.exists("ws/pending.txt")


# --------------------------------------------------------------------- T008


async def test_handler_logs_counts_and_no_secrets(monkeypatch, caplog):
    from src import settings as settings_module

    storage = MemoryStorageAdapter()
    ids = await _seed_mixed(storage, str(uuid.uuid4()), now=now_utc())
    monkeypatch.setattr(
        settings_module.settings, "storage_s3_secret_access_key", "SENTINELSECRET123"
    )
    caplog.set_level(logging.INFO, logger="src.jobs.builtin")

    await _run_handler(monkeypatch, storage)

    assert "storage cleanup — 2 expired pending upload(s) removed" in caplog.text
    assert "1 dangling record(s) removed" in caplog.text
    assert "1 orphan object(s) removed" in caplog.text
    assert "0 skipped (0 expired, 0 dangling, 0 orphan)" in caplog.text
    assert "SENTINELSECRET123" not in caplog.text
    assert "token=" not in caplog.text
    await _assert_mixed_survivors(storage, ids)


async def test_abort_log_carries_partial_dangling_skips(monkeypatch, caplog):
    """F2: determination abort logs the dangling skips accumulated before it."""
    storage = DoubledStorage()
    ws = str(uuid.uuid4())
    record_id = await _add_record(ws, "ws/dangling-fail.txt", status="ready", created_at=RECENT)
    await storage.put("ws/orphan.txt", b"orphan", content_type="text/plain")
    storage.fail_head_keys = {"ws/dangling-fail.txt"}
    storage.fail_list_on_call = 1
    caplog.set_level(logging.INFO, logger="src.jobs.builtin")

    with pytest.raises(RuntimeError):
        await _run_handler(monkeypatch, storage)

    assert "1 skipped (0 expired, 1 dangling, 0 orphan)" in caplog.text
    assert await _record_by_id(record_id) is not None
    assert await storage.exists("ws/orphan.txt")


# --------------------------------------------------------------------- T009


async def test_second_run_is_idempotent_and_empty_sweep_succeeds(monkeypatch, caplog):
    empty = await _sweep(MemoryStorageAdapter())
    assert (empty.expired_removed, empty.dangling_removed, empty.orphan_removed) == (0, 0, 0)
    assert empty.total_skipped == 0

    storage = MemoryStorageAdapter()
    run_now = now_utc()
    await _seed_mixed(storage, str(uuid.uuid4()), now=run_now)

    first = await _sweep(storage, now=run_now)
    assert first.orphan_removed == 1

    second = await _sweep(storage, now=run_now)
    assert (second.expired_removed, second.dangling_removed, second.orphan_removed) == (0, 0, 0)
    assert second.total_skipped == 0

    caplog.set_level(logging.INFO, logger="src.jobs.builtin")
    await _run_handler(monkeypatch, storage)
    assert "0 skipped (0 expired, 0 dangling, 0 orphan)" in caplog.text


# --------------------------------------------------------------------- T010


def test_job_registered_global_daily():
    spec = job_registry.get("storage.cleanup")
    assert spec is not None
    assert spec.scope == "global"
    assert spec.schedule == "0 6 * * *"
    assert spec.default_enabled is True
    assert spec.missed_policy == "single"
    assert spec.timeout_seconds == 600


async def test_job_dispatched_by_scheduler(app_client, monkeypatch):
    """Smoke: scheduler -> bus -> executor -> handler, context-free (AC-1)."""
    from sqlalchemy import select as sa_select

    from src.db.session import SessionFactory as SF
    from src.models.jobs import JobDefinition

    monkeypatch.setattr("src.storage.factory.build_storage", lambda: MemoryStorageAdapter())

    async with SF() as session:
        definition = (
            await session.execute(
                sa_select(JobDefinition).where(
                    JobDefinition.key == "storage.cleanup",
                    JobDefinition.workspace_id.is_(None),
                )
            )
        ).scalar_one()
        assert definition.enabled is True
        assert definition.cron_schedule == "0 6 * * *"
        assert definition.missed_policy == "single"

    run, messages = await run_job_via_scheduler("storage.cleanup")

    assert run.trigger == "scheduled"
    assert run.status == "success", run.error
    assert any("storage cleanup — 0 expired pending upload(s) removed" in m for m in messages), (
        messages
    )
