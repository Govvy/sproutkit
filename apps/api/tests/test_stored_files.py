"""StoredFileService lifecycle tests (#1848): pending→ready, workspace
isolation, deletion, internal pending-age/by-key queries, and audit.

Storage is the in-memory adapter injected into the service; failure modes
come from tiny adapter subclasses and (for the duplicate-register race) a
session wrapper whose first commit raises IntegrityError — deterministic,
no threads or timing.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, StatementError

from src.core.dates import now_utc
from src.db.base import MalformedUUIDError
from src.db.session import SessionFactory
from src.models.conversation import Conversation, ConversationParticipant, Message
from src.models.stored_file import StoredFile
from src.services.auth import AuthService
from src.services.conversations import ConversationNotFound, ConversationService
from src.services.stored_files import (
    StoredFileConflict,
    StoredFileError,
    StoredFileNotFound,
    StoredFileService,
)
from src.services.workspaces import WorkspaceService
from src.storage.base import StorageUnavailable, StoredObject
from src.storage.memory import MemoryStorageAdapter
from tests.bus_doubles import RecordingBus


@pytest.fixture
async def bus():
    return RecordingBus()


@pytest.fixture
async def storage():
    return MemoryStorageAdapter()


@pytest.fixture
async def seeded(bus):
    async with SessionFactory() as session:
        owner = await AuthService(session, bus).register(
            email="owner@example.com",
            password="Password123!",
            first_name="O",
            last_name="W",
        )
        ws_a = await WorkspaceService(session, bus).create_workspace(
            name="A", slug="ws-a", description=None, owner=owner
        )
        ws_b = await WorkspaceService(session, bus).create_workspace(
            name="B", slug="ws-b", description=None, owner=owner
        )
    bus.events.clear()
    return owner, ws_a.id, ws_b.id


class FailingDeleteStorage(MemoryStorageAdapter):
    """Delete raises StorageUnavailable for fail_keys, or on the Nth call."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_keys: set[str] = set()
        self.fail_on_call: int | None = None
        self.delete_calls = 0

    async def delete(self, key: str) -> None:
        self.delete_calls += 1
        if key in self.fail_keys or self.delete_calls == self.fail_on_call:
            raise StorageUnavailable(f"storage down for {key}")
        await super().delete(key)


class EmptyDigestStorage(MemoryStorageAdapter):
    """Head mimics the S3 driver for externally-written objects: sha256=""."""

    async def head(self, key: str) -> StoredObject:
        obj = await super().head(key)
        return StoredObject(
            key=obj.key, size=obj.size, content_type=obj.content_type, sha256="", etag=obj.etag
        )


async def _svc(session, bus, storage, **kwargs):
    return StoredFileService(session, bus, storage, **kwargs)


async def register(bus, storage, workspace_id, key, **kwargs):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).register_file(
            workspace_id=workspace_id, key=key, **kwargs
        )


async def complete(bus, storage, workspace_id, file_id, **kwargs):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).complete_file(
            workspace_id=workspace_id, file_id=file_id, **kwargs
        )


async def get(bus, storage, workspace_id, file_id):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).get_file(
            workspace_id=workspace_id, file_id=file_id
        )


async def list_files(bus, storage, workspace_id, **kwargs):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).list_files(
            workspace_id=workspace_id, **kwargs
        )


async def delete(bus, storage, workspace_id, file_id, **kwargs):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).delete_file(
            workspace_id=workspace_id, file_id=file_id, **kwargs
        )


async def delete_by_owner(bus, storage, workspace_id, **kwargs):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).delete_files_by_owner(
            workspace_id=workspace_id, **kwargs
        )


async def by_key(bus, storage, key):
    async with SessionFactory() as session:
        return await (await _svc(session, bus, storage)).get_file_by_key(key=key)


async def row_count() -> int:
    async with SessionFactory() as session:
        return (await session.execute(select(func.count()).select_from(StoredFile))).scalar_one()


async def backdate(file_id: str, when) -> None:
    async with SessionFactory() as session:
        row = await session.get(StoredFile, file_id)
        assert row is not None
        row.created_at = when
        await session.commit()


async def ready_file(bus, storage, workspace_id, key, data=b"data", content_type="text/plain"):
    rec = await register(bus, storage, workspace_id, key)
    await storage.put(key, data, content_type=content_type)
    return await complete(bus, storage, workspace_id, rec.id)


# --------------------------------------------------------------------- AC-2


async def test_register_creates_pending_record(bus, storage, seeded):
    owner, ws_a, _ = seeded
    owner_id = str(uuid.uuid4())
    rec = await register(
        bus,
        storage,
        ws_a,
        "docs/a.txt",
        owner_type="message",
        owner_id=owner_id,
        actor_user_id=owner.id,
    )
    assert rec.status == "pending"
    assert rec.workspace_id == ws_a
    assert rec.key == "docs/a.txt"
    assert rec.size is None and rec.content_type is None and rec.sha256 is None
    assert rec.owner_type == "message" and rec.owner_id == owner_id
    assert rec.created_by_user_id == owner.id
    assert rec.created_at is not None and rec.updated_at is not None


async def test_register_without_actor_or_owner(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "plain.bin")
    assert rec.owner_type is None and rec.owner_id is None
    assert rec.created_by_user_id is None


async def test_register_rejects_nonexistent_workspace(bus, storage, seeded):
    with pytest.raises(StoredFileNotFound) as exc:
        await register(bus, storage, str(uuid.uuid4()), "x.bin")
    assert exc.value.code == "stored_file_workspace_not_found"
    assert await row_count() == 0


@pytest.mark.parametrize(
    "bad_key",
    ["", "/lead.bin", "a/../b.bin", "a//b.bin", "a/./b.bin", "k" * 1025],
    ids=["empty", "leading-slash", "dotdot", "empty-segment", "dot-segment", "too-long"],
)
async def test_register_rejects_invalid_keys(bus, storage, seeded, bad_key):
    _, ws_a, _ = seeded
    with pytest.raises(StoredFileError) as exc:
        await register(bus, storage, ws_a, bad_key)
    assert exc.value.code == "stored_file_key_invalid"
    assert await row_count() == 0


async def test_register_accepts_max_length_key(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "k" * 1024)
    assert rec.status == "pending"


@pytest.mark.parametrize(
    "owner_kwargs",
    [
        {"owner_type": "message"},
        {"owner_id": "00000000-0000-0000-0000-000000000001"},
        {"owner_type": "", "owner_id": "00000000-0000-0000-0000-000000000001"},
        {"owner_type": "message", "owner_id": ""},
    ],
    ids=["type-only", "id-only", "empty-type", "empty-id"],
)
async def test_register_rejects_half_present_owner(bus, storage, seeded, owner_kwargs):
    _, ws_a, _ = seeded
    with pytest.raises(StoredFileError) as exc:
        await register(bus, storage, ws_a, "half.bin", **owner_kwargs)
    assert exc.value.code == "stored_file_owner_incomplete"
    assert await row_count() == 0


async def test_register_rejects_duplicate_key_in_both_workspaces(bus, storage, seeded):
    _, ws_a, ws_b = seeded
    await register(bus, storage, ws_a, "dup.bin")
    with pytest.raises(StoredFileConflict):
        await register(bus, storage, ws_a, "dup.bin")
    with pytest.raises(StoredFileConflict):
        await register(bus, storage, ws_b, "dup.bin")
    assert await row_count() == 1


class _CommitBoomSession:
    """Delegates to a real session; the first commit raises IntegrityError.

    Deterministic stand-in for losing the unique-key race at commit time
    (PC-03): the pre-check passes, the insert is pending, commit fails.
    """

    def __init__(self, real) -> None:
        self._real = real
        self.armed = True
        self.rollbacks = 0

    def __getattr__(self, name):
        return getattr(self._real, name)

    async def commit(self) -> None:
        if self.armed:
            self.armed = False
            raise IntegrityError(
                "INSERT INTO stored_files (key) VALUES (?)",
                {},
                Exception("UNIQUE constraint failed: stored_files.key"),
            )
        await self._real.commit()

    async def rollback(self) -> None:
        self.rollbacks += 1
        await self._real.rollback()


async def test_register_maps_commit_integrity_error_to_conflict(bus, storage, seeded):
    _, ws_a, _ = seeded
    async with SessionFactory() as real:
        proxy = _CommitBoomSession(real)
        svc = StoredFileService(proxy, bus, storage)
        with pytest.raises(StoredFileConflict):
            await svc.register_file(workspace_id=ws_a, key="race.bin")
        assert proxy.rollbacks >= 1
        # Session still usable after the mapping rollback; nothing landed.
        assert await svc.get_file_by_key(key="race.bin") is None
    assert await row_count() == 0
    assert bus.actions() == []


# --------------------------------------------------------------------- AC-3


async def test_complete_fills_metadata_from_adapter(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "hello.txt")
    await storage.put("hello.txt", b"hello", content_type="text/plain")
    done = await complete(bus, storage, ws_a, rec.id)
    head = await storage.head("hello.txt")
    assert done.status == "ready"
    assert done.size == head.size == 5
    assert done.content_type == head.content_type == "text/plain"
    assert done.sha256 == head.sha256 == hashlib.sha256(b"hello").hexdigest()
    assert not hasattr(StoredFile, "etag")


async def test_complete_zero_byte_object(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "empty.bin")
    await storage.put("empty.bin", b"")
    done = await complete(bus, storage, ws_a, rec.id)
    assert done.status == "ready"
    assert done.size == 0
    assert done.sha256 == hashlib.sha256(b"").hexdigest()


async def test_complete_missing_object_stays_pending(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "ghost.bin")
    with pytest.raises(StoredFileError) as exc:
        await complete(bus, storage, ws_a, rec.id)
    assert exc.value.code == "stored_file_object_missing"
    still = await get(bus, storage, ws_a, rec.id)
    assert still.status == "pending"
    assert still.size is None and still.content_type is None and still.sha256 is None


async def test_recomplete_ready_is_unchanged(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await ready_file(bus, storage, ws_a, "once.bin")
    again = await complete(bus, storage, ws_a, rec.id)
    assert again.status == "ready"
    assert (again.size, again.content_type, again.sha256) == (
        rec.size,
        rec.content_type,
        rec.sha256,
    )
    assert again.updated_at == rec.updated_at


async def test_complete_records_current_head_after_overwrite(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "swap.bin")
    await storage.put("swap.bin", b"v1", content_type="text/plain")
    await storage.put("swap.bin", b"version-two", content_type="application/json")
    done = await complete(bus, storage, ws_a, rec.id)
    assert done.size == len(b"version-two")
    assert done.content_type == "application/json"
    assert done.sha256 == hashlib.sha256(b"version-two").hexdigest()


async def test_complete_records_empty_sha256_from_head(bus, seeded):
    """PC-01: the plan records exactly what head returns; "" is NOT NULL, so a
    ready row carrying an empty digest is the pinned behaviour for head
    results from externally-written objects."""
    _, ws_a, _ = seeded
    storage = EmptyDigestStorage()
    rec = await register(bus, storage, ws_a, "ext.bin")
    await storage.put("ext.bin", b"abc", content_type="text/plain")
    done = await complete(bus, storage, ws_a, rec.id)
    assert done.status == "ready"
    assert done.sha256 == ""
    assert done.size == 3
    assert done.content_type == "text/plain"
    stored = await get(bus, storage, ws_a, rec.id)
    assert stored.status == "ready" and stored.sha256 == ""


# --------------------------------------------------------------------- AC-4


async def test_cross_workspace_access_behaves_as_absent(bus, storage, seeded):
    _, ws_a, ws_b = seeded
    rec = await ready_file(bus, storage, ws_a, "a-only.txt")

    assert await get(bus, storage, ws_b, rec.id) is None
    assert await list_files(bus, storage, ws_b) == []
    with pytest.raises(StoredFileNotFound):
        await complete(bus, storage, ws_b, rec.id)
    with pytest.raises(StoredFileNotFound):
        await delete(bus, storage, ws_b, rec.id)

    still = await get(bus, storage, ws_a, rec.id)
    assert still is not None and still.status == "ready"
    assert await storage.exists("a-only.txt")


async def test_list_scoped_to_workspace_with_status_and_owner_filters(bus, storage, seeded):
    _, ws_a, ws_b = seeded
    owner_id = str(uuid.uuid4())
    a_ready = await ready_file(bus, storage, ws_a, "a-ready.bin")
    a_pending = await register(
        bus, storage, ws_a, "a-pending.bin", owner_type="message", owner_id=owner_id
    )
    await ready_file(bus, storage, ws_b, "b-ready.bin")

    a_keys = {r.key for r in await list_files(bus, storage, ws_a)}
    assert a_keys == {"a-ready.bin", "a-pending.bin"}
    assert {r.id for r in await list_files(bus, storage, ws_a, status="ready")} == {a_ready.id}
    assert {r.id for r in await list_files(bus, storage, ws_a, status="pending")} == {a_pending.id}
    owned = await list_files(
        bus, storage, ws_a, owner_type="message", owner_id=owner_id, status="pending"
    )
    assert [r.id for r in owned] == [a_pending.id]
    with pytest.raises(StoredFileError) as exc:
        await list_files(bus, storage, ws_a, owner_type="message")
    assert exc.value.code == "stored_file_owner_incomplete"


# ------------------------------------------------------------------ AC-5/6


async def test_delete_ready_removes_object_and_row(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await ready_file(bus, storage, ws_a, "gone.bin", data=b"bye")
    await delete(bus, storage, ws_a, rec.id)
    assert await get(bus, storage, ws_a, rec.id) is None
    assert not await storage.exists("gone.bin")


async def test_delete_pending_never_written_succeeds(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "never.bin")
    await delete(bus, storage, ws_a, rec.id)
    assert await get(bus, storage, ws_a, rec.id) is None


async def test_delete_ready_with_object_already_absent_succeeds(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await ready_file(bus, storage, ws_a, "orphan.bin")
    await storage.delete("orphan.bin")
    await delete(bus, storage, ws_a, rec.id)
    assert await get(bus, storage, ws_a, rec.id) is None


async def test_delete_storage_failure_propagates_and_row_remains(bus, seeded):
    _, ws_a, _ = seeded
    storage = FailingDeleteStorage()
    rec = await ready_file(bus, storage, ws_a, "keep.bin")
    storage.fail_keys = {"keep.bin"}
    with pytest.raises(StorageUnavailable):
        await delete(bus, storage, ws_a, rec.id)
    still = await get(bus, storage, ws_a, rec.id)
    assert still is not None and still.status == "ready"
    storage.fail_keys = set()
    await delete(bus, storage, ws_a, rec.id)
    assert await get(bus, storage, ws_a, rec.id) is None
    assert not await storage.exists("keep.bin")


# --------------------------------------------------------------------- AC-7


async def test_delete_by_owner_removes_only_that_owner_in_workspace(bus, storage, seeded):
    _, ws_a, ws_b = seeded
    owner1 = str(uuid.uuid4())
    owner2 = str(uuid.uuid4())
    t1 = await register(bus, storage, ws_a, "t1.bin", owner_type="message", owner_id=owner1)
    await storage.put("t1.bin", b"1")
    await complete(bus, storage, ws_a, t1.id)
    await register(bus, storage, ws_a, "t2.bin", owner_type="message", owner_id=owner1)
    await storage.put("t2.bin", b"2")
    other = await ready_file(bus, storage, ws_a, "other.bin")
    # other is unowned; add a different-owner file in A and owner1 file in B.
    diff = await register(bus, storage, ws_a, "diff.bin", owner_type="message", owner_id=owner2)
    await storage.put("diff.bin", b"d")
    await complete(bus, storage, ws_a, diff.id)
    in_b = await register(bus, storage, ws_b, "t1-in-b.bin", owner_type="message", owner_id=owner1)
    await storage.put("t1-in-b.bin", b"b")
    await complete(bus, storage, ws_b, in_b.id)
    unowned_pending = await register(bus, storage, ws_a, "free-pending.bin")

    removed = await delete_by_owner(bus, storage, ws_a, owner_type="message", owner_id=owner1)
    assert removed == 2
    for key in ("t1.bin", "t2.bin"):
        assert await by_key(bus, storage, key) is None
        assert not await storage.exists(key)
    for kept in (other, diff, in_b, unowned_pending):
        row = await by_key(bus, storage, kept.key)
        assert row is not None and row.id == kept.id
    assert await storage.exists("other.bin")
    assert await storage.exists("diff.bin")
    assert await storage.exists("t1-in-b.bin")


async def test_delete_by_owner_partial_failure_keeps_remainder(bus, seeded):
    _, ws_a, _ = seeded
    storage = FailingDeleteStorage()
    owner1 = str(uuid.uuid4())
    made = []
    for name in ("p1.bin", "p2.bin", "p3.bin"):
        rec = await register(bus, storage, ws_a, name, owner_type="message", owner_id=owner1)
        await storage.put(name, b"x")
        made.append(await complete(bus, storage, ws_a, rec.id))
    storage.fail_on_call = 2
    with pytest.raises(StorageUnavailable):
        await delete_by_owner(bus, storage, ws_a, owner_type="message", owner_id=owner1)
    remaining = await list_files(bus, storage, ws_a)
    assert len(remaining) == 2
    removed_keys = {"p1.bin", "p2.bin", "p3.bin"} - {r.key for r in remaining}
    assert len(removed_keys) == 1
    assert not await storage.exists(removed_keys.pop())


async def test_delete_by_owner_audit_actor_and_no_actor(bus, storage, seeded):
    """PC-02: one stored_file.deleted per removed record with an actor; none
    without, while both delete."""
    owner, ws_a, _ = seeded
    owner1 = str(uuid.uuid4())
    for name in ("aud1.bin", "aud2.bin"):
        rec = await register(bus, storage, ws_a, name, owner_type="message", owner_id=owner1)
        await storage.put(name, b"x")
        await complete(bus, storage, ws_a, rec.id)
    bus.events.clear()
    removed = await delete_by_owner(
        bus, storage, ws_a, owner_type="message", owner_id=owner1, actor_user_id=owner.id
    )
    assert removed == 2
    assert bus.actions() == ["stored_file.deleted", "stored_file.deleted"]
    for payload, _, _ in bus.audit():
        assert payload["workspace_id"] == ws_a
        assert payload["resource_type"] == "stored_file"
        assert payload["actor_user_id"] == owner.id

    rec = await register(bus, storage, ws_a, "aud3.bin", owner_type="message", owner_id=owner1)
    await storage.put("aud3.bin", b"x")
    bus.events.clear()
    removed = await delete_by_owner(bus, storage, ws_a, owner_type="message", owner_id=owner1)
    assert removed == 1
    assert bus.actions() == []
    assert await by_key(bus, storage, "aud3.bin") is None


# --------------------------------------------------------------------- AC-8


async def test_workspace_delete_removes_rows_only(bus, storage, seeded):
    owner, ws_a, ws_b = seeded
    owner1 = str(uuid.uuid4())
    await register(bus, storage, ws_a, "row-pending.bin", owner_type="message", owner_id=owner1)
    await ready_file(bus, storage, ws_a, "row-ready.bin")
    in_b = await ready_file(bus, storage, ws_b, "row-b.bin")

    async with SessionFactory() as session:
        await WorkspaceService(session, bus).delete_workspace(ws_a, actor=owner)

    async with SessionFactory() as session:
        left_a = (
            await session.execute(
                select(func.count()).select_from(StoredFile).where(StoredFile.workspace_id == ws_a)
            )
        ).scalar_one()
        row_b = await by_key(bus, storage, "row-b.bin")
    assert left_a == 0
    assert row_b is not None and row_b.id == in_b.id
    # Rows-only path: objects are left for the later orphan sweep.
    assert await storage.exists("row-ready.bin")


# --------------------------------------------------------------------- AC-9


async def test_pending_created_before_and_by_key_internal_queries(bus, storage, seeded):
    _, ws_a, ws_b = seeded
    now = now_utc()
    instant = now - timedelta(hours=1)
    old_a = await register(bus, storage, ws_a, "old-a.bin")
    old_b = await register(bus, storage, ws_b, "old-b.bin")
    new_a = await register(bus, storage, ws_a, "new-a.bin")
    at_instant = await register(bus, storage, ws_a, "edge.bin")
    ready_old = await ready_file(bus, storage, ws_a, "old-ready.bin")
    await backdate(old_a.id, now - timedelta(hours=2))
    await backdate(old_b.id, now - timedelta(hours=3))
    await backdate(at_instant.id, instant)
    await backdate(ready_old.id, now - timedelta(hours=4))

    async with SessionFactory() as session:
        svc = await _svc(session, bus, storage)
        found = await svc.list_pending_created_before(before=instant)
        assert {r.id for r in found} == {old_a.id, old_b.id}
        assert new_a.id not in {r.id for r in found}
        hit = await svc.get_file_by_key(key="old-b.bin")
        assert hit is not None and hit.workspace_id == ws_b
        assert await svc.get_file_by_key(key="nope.bin") is None


# -------------------------------------------------------------------- AC-10


async def test_audit_actor_sequence_and_no_actor(bus, storage, seeded):
    owner, ws_a, _ = seeded
    rec = await register(bus, storage, ws_a, "aud.bin", actor_user_id=owner.id)
    assert bus.actions() == ["stored_file.registered"]
    payload = bus.audit()[0][0]
    assert payload["workspace_id"] == ws_a
    assert payload["resource_type"] == "stored_file"
    assert payload["resource_id"] == rec.id
    assert payload["actor_user_id"] == owner.id

    await storage.put("aud.bin", b"hi")
    await complete(bus, storage, ws_a, rec.id, actor_user_id=owner.id)
    assert bus.actions() == ["stored_file.registered", "stored_file.completed"]

    # Re-completing a ready record is not a mutation: no new audit entry.
    await complete(bus, storage, ws_a, rec.id, actor_user_id=owner.id)
    assert bus.actions() == ["stored_file.registered", "stored_file.completed"]

    await delete(bus, storage, ws_a, rec.id, actor_user_id=owner.id)
    assert bus.actions() == [
        "stored_file.registered",
        "stored_file.completed",
        "stored_file.deleted",
    ]

    bus.events.clear()
    rec2 = await register(bus, storage, ws_a, "silent.bin")
    assert rec2.created_by_user_id is None
    await storage.put("silent.bin", b"hi")
    await complete(bus, storage, ws_a, rec2.id)
    await delete(bus, storage, ws_a, rec2.id)
    assert bus.actions() == []


async def test_malformed_workspace_id_rejected_without_row(bus, storage, seeded):
    # Existing identifier handling: SQLAlchemy wraps the StringUUID bind
    # failure in a StatementError whose orig is MalformedUUIDError
    # (src/api/errors.py, is_malformed_uuid_error).
    with pytest.raises(StatementError) as exc:
        await register(bus, storage, "not-a-uuid", "bad-ws.bin")
    assert isinstance(exc.value.orig, MalformedUUIDError)
    assert await row_count() == 0


async def test_complete_after_delete_fails_as_absent(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await ready_file(bus, storage, ws_a, "dead.bin")
    await delete(bus, storage, ws_a, rec.id)
    with pytest.raises(StoredFileNotFound):
        await complete(bus, storage, ws_a, rec.id)
    assert await by_key(bus, storage, "dead.bin") is None


# --------------------------------------------------------------------- #1849
# upload_stream / mint_download_url capabilities (T002-T005).

from src.services.stored_files import (  # noqa: E402
    SNIFFABLE_CONTENT_TYPES,
    StoredFilePolicyError,
    StoredFileTooLarge,
    StoredFileTypeNotAllowed,
    UploadPolicy,
    sanitize_download_name,
    sniff_content_type,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x01png-payload"
PDF_BYTES = b"%PDF-1.7\npdf-payload\n"


async def _chunks(chunks):
    for chunk in chunks:
        yield chunk


async def _upload(bus, storage, workspace_id, source, policy, *, ceiling=None, **kwargs):
    async with SessionFactory() as session:
        svc_kwargs = {} if ceiling is None else {"upload_ceiling_bytes": ceiling}
        svc = StoredFileService(session, bus, storage, **svc_kwargs)
        stream = source if hasattr(source, "__aiter__") else _chunks(source)
        actor = kwargs.pop("actor_user_id", None)
        return await svc.upload_stream(
            workspace_id=workspace_id, actor_user_id=actor, stream=stream, policy=policy, **kwargs
        )


async def _stored_bytes(storage, key) -> bytes:
    return b"".join([chunk async for chunk in storage.get(key)])


async def _object_count(storage) -> int:
    return len((await storage.list()).items)


@pytest.mark.parametrize(
    "window,expected",
    [
        (PNG_BYTES, "image/png"),
        (b"\xff\xd8\xff\xe0jpeg", "image/jpeg"),
        (b"GIF87a\x01\x00", "image/gif"),
        (b"GIF89a\x01\x00", "image/gif"),
        (PDF_BYTES, "application/pdf"),
        (b"PK\x03\x04zip", "application/zip"),
        (b"PK\x05\x06" + b"\x00" * 18, "application/zip"),
        (b"PK\x07\x08span", "application/zip"),
        (b"hello\nworld\n", "text/plain"),
        ("héllo wörld\n".encode(), "text/plain"),
        (b"a", "text/plain"),  # F6: one-byte ASCII text is text/plain (FR-004)
        (b"", None),
        (b"%PDF", None),  # truncated-signature prefix
        (b"GIF8", None),
        (b"\x89PNG", None),
        (b"PK\x03", None),
        (b"\xff\xd8", None),
        (b"\x00\x01\x02\xff\xfe\x80binary", None),
        (b"text\x00with-nul", None),
        (b"\xff\xfe invalid utf-8 \x80\x81", None),
    ],
)
def test_sniff_content_type_table(window, expected):
    assert sniff_content_type(window) == expected


def test_sniffable_set_is_exactly_the_six_types():
    assert SNIFFABLE_CONTENT_TYPES == frozenset(
        {"image/png", "image/jpeg", "image/gif", "application/pdf", "application/zip", "text/plain"}
    )


def test_sanitize_download_name_table():
    assert sanitize_download_name(None, "ws/file.txt") == "file.txt"
    assert sanitize_download_name("../a/b.txt", "ws/file.txt") == ".._a_b.txt"
    assert sanitize_download_name('a"b\\c\rd\ne\x01f.txt', "ws/file.txt") == "a_b_c_d_e_f.txt"
    assert sanitize_download_name("   ", "ws/file.txt") == "file.txt"
    assert sanitize_download_name("", "no-dir") == "no-dir"
    assert sanitize_download_name("文件.pdf", "ws/file.txt") == "__.pdf"
    assert sanitize_download_name("café-文件.pdf", "ws/file.txt") == "café-__.pdf"


async def test_upload_stream_accepts_allowed_and_rejects_policy(bus, storage, seeded):
    _, ws_a, _ = seeded
    rec = await _upload(
        bus,
        storage,
        ws_a,
        [PNG_BYTES],
        UploadPolicy(allowed_content_types=frozenset({"image/png"}), max_bytes=10_000),
    )
    assert rec.status == "ready"
    assert rec.content_type == "image/png"
    assert rec.size == len(PNG_BYTES)
    assert rec.sha256 == hashlib.sha256(PNG_BYTES).hexdigest()
    assert await _stored_bytes(storage, rec.key) == PNG_BYTES

    # Disallowed sniffed type stores nothing.
    before_rows = await row_count()
    before_objects = await _object_count(storage)
    with pytest.raises(StoredFileTypeNotAllowed) as exc:
        await _upload(
            bus,
            storage,
            ws_a,
            [PNG_BYTES],
            UploadPolicy(allowed_content_types=frozenset({"application/pdf"}), max_bytes=10_000),
        )
    assert exc.value.code == "file_type_not_allowed"
    assert await row_count() == before_rows
    assert await _object_count(storage) == before_objects

    # Smaller maximum rejects the same bytes with the size code, no residue.
    with pytest.raises(StoredFileTooLarge) as exc:
        await _upload(
            bus,
            storage,
            ws_a,
            [PNG_BYTES],
            UploadPolicy(
                allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=len(PNG_BYTES) - 1
            ),
        )
    assert exc.value.code == "file_too_large"
    assert await row_count() == before_rows
    assert await _object_count(storage) == before_objects


@pytest.mark.parametrize(
    "policy,ceiling",
    [
        (UploadPolicy(allowed_content_types=frozenset(), max_bytes=100), None),
        (UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=0), None),
        (UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=-5), None),
        (
            UploadPolicy(allowed_content_types=frozenset({"video/mp4"}), max_bytes=100),
            None,
        ),
        (UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=100), 0),
    ],
    ids=["empty-allowlist", "zero-max", "negative-max", "outside-sniffable", "zero-ceiling"],
)
async def test_upload_stream_invalid_policy_stores_nothing(bus, storage, seeded, policy, ceiling):
    _, ws_a, _ = seeded
    with pytest.raises(StoredFilePolicyError) as exc:
        await _upload(bus, storage, ws_a, [PNG_BYTES], policy, ceiling=ceiling)
    assert exc.value.code == "stored_file_policy_invalid"
    assert await row_count() == 0
    assert await _object_count(storage) == 0


async def test_upload_stream_boundary_exact_and_over(bus, storage, seeded):
    _, ws_a, _ = seeded
    exact = b"\x89PNG\r\n\x1a\n" + b"x" * 8  # 16 bytes
    rec = await _upload(
        bus,
        storage,
        ws_a,
        [exact],
        UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=16),
    )
    assert rec.size == 16

    with pytest.raises(StoredFileTooLarge):
        await _upload(
            bus,
            storage,
            ws_a,
            [exact + b"y"],
            UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=16),
        )
    assert await row_count() == 1
    assert await _object_count(storage) == 1


@pytest.mark.parametrize(
    "payload",
    [b"", b"%PDF", b"\x00\xff\xfe random binary \x80\x81"],
    ids=["empty", "truncated", "random-binary"],
)
async def test_upload_stream_undetectable_rejected_no_residue(bus, storage, seeded, payload):
    _, ws_a, _ = seeded
    with pytest.raises(StoredFileTypeNotAllowed):
        await _upload(
            bus,
            storage,
            ws_a,
            [payload] if payload else [],
            UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=10_000),
        )
    assert await row_count() == 0
    assert await _object_count(storage) == 0


async def test_upload_stream_declared_type_rule(bus, storage, seeded):
    _, ws_a, _ = seeded
    policy = UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=10_000)
    rec = await _upload(
        bus, storage, ws_a, [PNG_BYTES], policy, declared_content_type="application/octet-stream"
    )
    assert rec.content_type == "image/png"
    rec = await _upload(
        bus, storage, ws_a, [PNG_BYTES], policy, declared_content_type="image/png; charset=binary"
    )
    assert rec.content_type == "image/png"
    with pytest.raises(StoredFileTypeNotAllowed):
        await _upload(bus, storage, ws_a, [PDF_BYTES], policy, declared_content_type="image/png")
    assert await row_count() == 2


class _RecordingStream:
    """Async iterable counting how many chunks were pulled from it."""

    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.pulled = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.pulled >= len(self._chunks):
            raise StopAsyncIteration
        chunk = self._chunks[self.pulled]
        self.pulled += 1
        return chunk


async def test_upload_stream_multichunk_and_early_stop(bus, storage, seeded):
    owner, ws_a, _ = seeded
    # Multi-chunk concatenation with correct metadata; owner pair round-trips.
    chunks = [PNG_BYTES[:5], PNG_BYTES[5:11], PNG_BYTES[11:], b"tail"]
    owner_id = str(uuid.uuid4())
    policy = UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=10_000)
    rec = await _upload(
        bus,
        storage,
        ws_a,
        chunks,
        policy,
        owner_type="message",
        owner_id=owner_id,
        actor_user_id=owner.id,
    )
    payload = b"".join(chunks)
    assert rec.content_type == "image/png"
    assert rec.size == len(payload)
    assert rec.sha256 == hashlib.sha256(payload).hexdigest()
    assert await _stored_bytes(storage, rec.key) == payload
    assert rec.owner_type == "message"
    assert rec.owner_id == owner_id

    # Early stop inside the sniff window: max 10, 4-byte chunks, stops at pull 3.
    stream = _RecordingStream([b"aaaa"] * 10)
    small = UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=10)
    with pytest.raises(StoredFileTooLarge):
        async with SessionFactory() as session:
            await StoredFileService(session, bus, storage).upload_stream(
                workspace_id=ws_a, actor_user_id=None, stream=stream, policy=small
            )
    assert stream.pulled == 3

    # Early stop past the sniff window: first chunk fills the window, the
    # limiter stops pulling once the effective maximum is crossed.
    first = b"a" * 8192
    stream = _RecordingStream([first] + [b"bbbb"] * 20)
    windowed = UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=8192 + 4)
    with pytest.raises(StoredFileTooLarge):
        async with SessionFactory() as session:
            await StoredFileService(session, bus, storage).upload_stream(
                workspace_id=ws_a, actor_user_id=None, stream=stream, policy=windowed
            )
    assert stream.pulled == 3  # window chunk + two 4-byte chunks that cross the cap
    assert await row_count() == 1  # only the first successful upload remains
    assert await _object_count(storage) == 1


class _FailingPutStorage(MemoryStorageAdapter):
    async def put(self, key, data, *, content_type=None):
        raise StorageUnavailable("storage down")


async def test_upload_stream_storage_failure_no_ready_record(bus, seeded):
    _, ws_a, _ = seeded
    failing = _FailingPutStorage()
    policy = UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=10_000)
    with pytest.raises(StoredFileError) as exc:
        await _upload(bus, failing, ws_a, [PNG_BYTES], policy)
    assert exc.value.code == "storage_unavailable"
    assert await list_files(bus, failing, ws_a) == []


async def test_upload_stream_ceiling_caps_caller_policy(bus, storage, seeded):
    _, ws_a, _ = seeded
    policy = UploadPolicy(allowed_content_types=SNIFFABLE_CONTENT_TYPES, max_bytes=10_000)
    with pytest.raises(StoredFileTooLarge):
        await _upload(bus, storage, ws_a, [PNG_BYTES], policy, ceiling=len(PNG_BYTES) - 1)
    assert await row_count() == 0
    assert await _object_count(storage) == 0


# ------------------------------------------------------------------ #1850 bind


async def _bind(bus, storage, workspace_id, file_id, **kwargs):
    async with SessionFactory() as session:
        return await StoredFileService(session, bus, storage).bind_file(
            workspace_id=workspace_id, file_id=file_id, **kwargs
        )


async def _ready_for(
    bus, storage, workspace_id, key, *, actor=None, data=b"data", ctype="text/plain"
):
    kwargs = {"actor_user_id": actor} if actor else {}
    rec = await register(bus, storage, workspace_id, key, **kwargs)
    await storage.put(key, data, content_type=ctype)
    return await complete(bus, storage, workspace_id, rec.id)


async def _owner_of(bus, storage, workspace_id, file_id):
    row = await get(bus, storage, workspace_id, file_id)
    return None if row is None else (row.owner_type, row.owner_id)


async def test_bind_file_binds_creator_with_audit_and_without_actor_no_audit(bus, storage, seeded):
    owner, ws_a, _ = seeded
    msg_id = str(uuid.uuid4())
    rec = await _ready_for(bus, storage, ws_a, "bind1.txt", actor=owner.id)
    bus.events.clear()
    bound = await _bind(
        bus,
        storage,
        ws_a,
        rec.id,
        owner_type="message",
        owner_id=msg_id,
        actor_user_id=owner.id,
    )
    assert (bound.owner_type, bound.owner_id) == ("message", msg_id)
    assert bus.actions() == ["stored_file.bound"]
    payload = bus.audit()[0][0]
    assert payload["resource_id"] == rec.id
    assert payload["actor_user_id"] == owner.id
    assert payload["details"]["owner_type"] == "message"
    assert payload["details"]["owner_id"] == msg_id

    # No actor: creator check skipped, no audit.
    rec2 = await _ready_for(bus, storage, ws_a, "bind2.txt", actor=owner.id)
    bus.events.clear()
    bound2 = await _bind(bus, storage, ws_a, rec2.id, owner_type="message", owner_id=msg_id)
    assert (bound2.owner_type, bound2.owner_id) == ("message", msg_id)
    assert bus.audit() == []


async def test_bind_file_same_owner_noop_and_different_owner_conflict(bus, storage, seeded):
    owner, ws_a, _ = seeded
    msg_id, other_msg = str(uuid.uuid4()), str(uuid.uuid4())
    rec = await _ready_for(bus, storage, ws_a, "bind3.txt", actor=owner.id)
    await _bind(
        bus,
        storage,
        ws_a,
        rec.id,
        owner_type="message",
        owner_id=msg_id,
        actor_user_id=owner.id,
    )
    before = await get(bus, storage, ws_a, rec.id)
    bus.events.clear()
    again = await _bind(
        bus,
        storage,
        ws_a,
        rec.id,
        owner_type="message",
        owner_id=msg_id,
        actor_user_id=owner.id,
    )
    assert (again.owner_type, again.owner_id) == ("message", msg_id)
    assert again.updated_at == before.updated_at
    assert bus.audit() == []

    with pytest.raises(StoredFileConflict):
        await _bind(
            bus,
            storage,
            ws_a,
            rec.id,
            owner_type="message",
            owner_id=other_msg,
            actor_user_id=owner.id,
        )
    assert await _owner_of(bus, storage, ws_a, rec.id) == ("message", msg_id)


async def test_bind_file_absent_cases_are_not_found_and_ownership_unchanged(bus, storage, seeded):
    owner, ws_a, ws_b = seeded
    msg_id = str(uuid.uuid4())
    pending = await register(bus, storage, ws_a, "bind-pending.txt", actor_user_id=owner.id)
    ready = await _ready_for(bus, storage, ws_a, "bind4.txt", actor=owner.id)
    mine = await _ready_for(bus, storage, ws_a, "bind5.txt", actor=owner.id)

    cases = [
        ("pending", pending.id, ws_a, owner.id),
        ("foreign-workspace", ready.id, ws_b, owner.id),
        ("other-user", mine.id, ws_a, str(uuid.uuid4())),
        ("malformed", "not-a-uuid", ws_a, owner.id),
        ("absent", str(uuid.uuid4()), ws_a, owner.id),
    ]
    for label, file_id, ws_id, actor in cases:
        with pytest.raises(StoredFileNotFound) as exc:
            await _bind(
                bus,
                storage,
                ws_id,
                file_id,
                owner_type="message",
                owner_id=msg_id,
                actor_user_id=actor,
            )
        assert exc.value.code == "stored_file_not_found", label
    assert await _owner_of(bus, storage, ws_a, pending.id) == (None, None)
    assert await _owner_of(bus, storage, ws_a, ready.id) == (None, None)
    assert await _owner_of(bus, storage, ws_a, mine.id) == (None, None)


async def test_bind_file_message_policy(bus, storage, seeded):
    owner, ws_a, _ = seeded

    async def sized(key, size):
        rec = await _ready_for(bus, storage, ws_a, key, actor=owner.id)
        async with SessionFactory() as session:
            row = await session.get(StoredFile, rec.id)
            row.size = size
            await session.commit()
        return rec

    zip_rec = await _ready_for(
        bus,
        storage,
        ws_a,
        "bind.zip",
        actor=owner.id,
        data=b"PK\x03\x04zip",
        ctype="application/zip",
    )
    with pytest.raises(StoredFileTypeNotAllowed) as exc:
        await _bind(
            bus,
            storage,
            ws_a,
            zip_rec.id,
            owner_type="message",
            owner_id=str(uuid.uuid4()),
            actor_user_id=owner.id,
        )
    assert exc.value.code == "file_type_not_allowed"
    assert await _owner_of(bus, storage, ws_a, zip_rec.id) == (None, None)
    # The same ZIP binds to a non-message owner (policy is message-only).
    bound = await _bind(
        bus,
        storage,
        ws_a,
        zip_rec.id,
        owner_type="avatar",
        owner_id=str(uuid.uuid4()),
        actor_user_id=owner.id,
    )
    assert bound.owner_type == "avatar"

    over = await sized("bind-over.txt", 10 * 1024 * 1024 + 1)
    with pytest.raises(StoredFileTooLarge) as exc:
        await _bind(
            bus,
            storage,
            ws_a,
            over.id,
            owner_type="message",
            owner_id=str(uuid.uuid4()),
            actor_user_id=owner.id,
        )
    assert exc.value.code == "file_too_large"

    exact = await sized("bind-exact.txt", 10 * 1024 * 1024)
    bound_exact = await _bind(
        bus,
        storage,
        ws_a,
        exact.id,
        owner_type="message",
        owner_id=str(uuid.uuid4()),
        actor_user_id=owner.id,
    )
    assert bound_exact.owner_type == "message"

    for i, ctype in enumerate(
        ["image/png", "image/jpeg", "image/gif", "application/pdf", "text/plain"]
    ):
        rec = await _ready_for(bus, storage, ws_a, f"bind-allowed-{i}", actor=owner.id, ctype=ctype)
        bound = await _bind(
            bus,
            storage,
            ws_a,
            rec.id,
            owner_type="message",
            owner_id=str(uuid.uuid4()),
            actor_user_id=owner.id,
        )
        assert bound.content_type == ctype


# ------------------------------------------------------------------ #1850 delete_message


async def _seed_conversation(owner_id, workspace_id):
    async with SessionFactory() as session:
        conv = Conversation(
            workspace_id=workspace_id,
            created_by_user_id=owner_id,
            title="Chat",
            last_message_preview="hi",
        )
        session.add(conv)
        await session.flush()
        session.add(
            ConversationParticipant(
                conversation_id=conv.id,
                participant_type="user",
                participant_id=owner_id,
                user_id=owner_id,
                joined_at=now_utc(),
            )
        )
        msgs = []
        for body in ("first", "second"):
            msg = Message(
                conversation_id=conv.id,
                sender_type="user",
                sender_id=owner_id,
                sender_user_id=owner_id,
                body=body,
            )
            session.add(msg)
            await session.flush()
            msgs.append(msg.id)
        await session.commit()
    return msgs


async def _bound_file(bus, storage, workspace_id, key, message_id):
    rec = await register(bus, storage, workspace_id, key, owner_type="message", owner_id=message_id)
    await storage.put(key, b"bytes", content_type="text/plain")
    return await complete(bus, storage, workspace_id, rec.id)


async def _delete_message(bus, storage, workspace_id, message_id, **kwargs):
    async with SessionFactory() as session:
        return await ConversationService(session, bus, storage=storage).delete_message(
            workspace_id=workspace_id, message_id=message_id, **kwargs
        )


async def test_delete_message_removes_only_target_files(bus, storage, seeded):
    owner, ws_a, _ = seeded
    first, second = await _seed_conversation(owner.id, ws_a)
    f1 = await _bound_file(bus, storage, ws_a, "del1.txt", first)
    f2 = await _bound_file(bus, storage, ws_a, "del2.txt", first)
    other = await _bound_file(bus, storage, ws_a, "del-other.txt", second)
    unbound = await _ready_for(bus, storage, ws_a, "del-unbound.txt", actor=owner.id)

    await _delete_message(bus, storage, ws_a, first, actor_user_id=owner.id)

    async with SessionFactory() as session:
        assert await session.get(Message, first) is None
        assert await session.get(Message, second) is not None
    for gone in (f1, f2):
        assert await get(bus, storage, ws_a, gone.id) is None
        assert not await storage.exists(gone.key)
    for kept in (other, unbound):
        row = await get(bus, storage, ws_a, kept.id)
        assert row is not None
        assert await storage.exists(kept.key)
    # Kept files stay mintable at service level.
    async with SessionFactory() as session:
        svc = StoredFileService(session, bus, storage)
        url, _, _ = await svc.mint_download_url(workspace_id=ws_a, file_id=other.id)
        assert url


async def test_delete_message_no_attachments_and_absent_message(bus, storage, seeded):
    owner, ws_a, ws_b = seeded
    first, _second = await _seed_conversation(owner.id, ws_a)
    await _delete_message(bus, storage, ws_a, first)
    async with SessionFactory() as session:
        assert await session.get(Message, first) is None
    with pytest.raises(ConversationNotFound):
        await _delete_message(bus, storage, ws_a, first)
    # Foreign workspace reads as absent.
    with pytest.raises(ConversationNotFound):
        await _delete_message(bus, storage, ws_b, _second)


async def test_delete_message_storage_failure_leaves_remainder_retryable(bus, seeded):
    owner, ws_a, _ = seeded
    storage = FailingDeleteStorage()
    first, _second = await _seed_conversation(owner.id, ws_a)
    for i in range(3):
        await _bound_file(bus, storage, ws_a, f"delfail{i}.txt", first)
    storage.fail_on_call = 2
    with pytest.raises(StorageUnavailable):
        await _delete_message(bus, storage, ws_a, first, actor_user_id=owner.id)
    async with SessionFactory() as session:
        assert await session.get(Message, first) is None
    remaining = await list_files(bus, storage, ws_a, owner_type="message", owner_id=first)
    assert len(remaining) == 2
    removed = {"delfail0.txt", "delfail1.txt", "delfail2.txt"} - {r.key for r in remaining}
    assert len(removed) == 1
    assert not await storage.exists(removed.pop())
    # Remaining records are bound to the deleted message and unmintable via the gate.
    async with SessionFactory() as session:
        gate = ConversationService(session, bus, storage=storage)
        with pytest.raises(StoredFileNotFound):
            await gate.require_message_participant(
                workspace_id=ws_a, message_id=first, user_id=owner.id
            )
    # Retry through owner-based deletion cleans up.
    storage.fail_on_call = None
    removed_count = await delete_by_owner(bus, storage, ws_a, owner_type="message", owner_id=first)
    assert removed_count == 2
    assert await list_files(bus, storage, ws_a, owner_type="message", owner_id=first) == []
