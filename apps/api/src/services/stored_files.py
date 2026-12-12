from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.dates import ensure_utc, now_utc
from src.core.errors import CodedError
from src.events.bus import EventBus
from src.events.publisher import publish_audit
from src.models.stored_file import StoredFile, StoredFileStatus
from src.models.workspace import Workspace
from src.storage.base import NotFound as StorageNotFound
from src.storage.base import StorageAdapter
from src.storage.factory import build_storage


class StoredFileError(CodedError):
    code = "stored_file_error"


class StoredFileNotFound(StoredFileError):
    code = "stored_file_not_found"


class StoredFileConflict(StoredFileError):
    code = "stored_file_conflict"


def _owner_pair(owner_type: str | None, owner_id: str | None) -> tuple[str | None, str | None]:
    """Both-or-neither owner reference; empty strings count as absent."""
    owner_type = owner_type or None
    owner_id = owner_id or None
    if (owner_type is None) != (owner_id is None):
        raise StoredFileError(
            "owner_type and owner_id must be supplied together",
            code="stored_file_owner_incomplete",
        )
    return owner_type, owner_id


class StoredFileService:
    """File lifecycle helpers (#1848). Service-layer only: every scoped
    method enforces the workspace inside the query; membership/permission
    checks belong to the later endpoint layer (#1849). Callable with no
    request/user context when workspace (or, for the internal queries, the
    instant/key) is supplied explicitly."""

    def __init__(
        self,
        session: AsyncSession,
        bus: EventBus | None = None,
        storage: StorageAdapter | None = None,
    ) -> None:
        self._session = session
        self._bus = bus
        self._storage = storage if storage is not None else build_storage()

    async def _audit(self, record: StoredFile, action: str, actor_user_id: str | None) -> None:
        if actor_user_id is None:
            return
        await publish_audit(
            self._bus,
            workspace_id=record.workspace_id,
            resource_type="stored_file",
            resource_id=record.id,
            action=action,
            actor_user_id=actor_user_id,
            details={
                "key": record.key,
                "owner_type": record.owner_type,
                "owner_id": record.owner_id,
            },
        )

    async def _scoped(self, workspace_id: str, file_id: str) -> StoredFile | None:
        stmt = select(StoredFile).where(
            StoredFile.id == file_id, StoredFile.workspace_id == workspace_id
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def register_file(
        self,
        *,
        workspace_id: str,
        key: str,
        owner_type: str | None = None,
        owner_id: str | None = None,
        actor_user_id: str | None = None,
    ) -> StoredFile:
        try:
            self._storage.validate_key(key)
        except ValueError as exc:
            raise StoredFileError(
                f"invalid storage key: {exc}", code="stored_file_key_invalid"
            ) from exc
        owner_type, owner_id = _owner_pair(owner_type, owner_id)
        if await self._session.get(Workspace, workspace_id) is None:
            raise StoredFileNotFound("workspace not found", code="stored_file_workspace_not_found")
        existing = (
            await self._session.execute(select(StoredFile).where(StoredFile.key == key))
        ).scalar_one_or_none()
        if existing is not None:
            raise StoredFileConflict(f"storage key already registered: {key!r}")
        record = StoredFile(
            workspace_id=workspace_id,
            key=key,
            status=StoredFileStatus.PENDING.value,
            owner_type=owner_type,
            owner_id=owner_id,
            created_by_user_id=actor_user_id,
        )
        self._session.add(record)
        try:
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            raise StoredFileConflict(f"storage key already registered: {key!r}") from None
        await self._session.refresh(record)
        await self._audit(record, "stored_file.registered", actor_user_id)
        return record

    async def complete_file(
        self, *, workspace_id: str, file_id: str, actor_user_id: str | None = None
    ) -> StoredFile:
        record = await self._scoped(workspace_id, file_id)
        if record is None:
            raise StoredFileNotFound("stored file not found")
        if record.status == StoredFileStatus.READY.value:
            return record
        try:
            obj = await self._storage.head(record.key)
        except StorageNotFound:
            raise StoredFileError(
                "stored object does not exist", code="stored_file_object_missing"
            ) from None
        result = await self._session.execute(
            update(StoredFile)
            .where(
                StoredFile.id == file_id,
                StoredFile.workspace_id == workspace_id,
                StoredFile.status == StoredFileStatus.PENDING.value,
            )
            .values(
                size=obj.size,
                content_type=obj.content_type,
                sha256=obj.sha256,
                status=StoredFileStatus.READY.value,
                updated_at=now_utc(),
            )
        )
        if result.rowcount == 0:
            await self._session.rollback()
            fresh = await self._scoped(workspace_id, file_id)
            if fresh is not None and fresh.status == StoredFileStatus.READY.value:
                return fresh
            raise StoredFileNotFound("stored file not found")
        await self._session.commit()
        await self._session.refresh(record)
        await self._audit(record, "stored_file.completed", actor_user_id)
        return record

    async def get_file(self, *, workspace_id: str, file_id: str) -> StoredFile | None:
        return await self._scoped(workspace_id, file_id)

    async def list_files(
        self,
        *,
        workspace_id: str,
        owner_type: str | None = None,
        owner_id: str | None = None,
        status: str | StoredFileStatus | None = None,
    ) -> list[StoredFile]:
        owner_type, owner_id = _owner_pair(owner_type, owner_id)
        stmt = select(StoredFile).where(StoredFile.workspace_id == workspace_id)
        if owner_type is not None:
            stmt = stmt.where(StoredFile.owner_type == owner_type, StoredFile.owner_id == owner_id)
        if status is not None:
            stmt = stmt.where(
                StoredFile.status
                == (status.value if isinstance(status, StoredFileStatus) else status)
            )
        stmt = stmt.order_by(StoredFile.created_at.asc(), StoredFile.id.asc())
        return list((await self._session.execute(stmt)).scalars().all())

    async def delete_file(
        self, *, workspace_id: str, file_id: str, actor_user_id: str | None = None
    ) -> None:
        record = await self._scoped(workspace_id, file_id)
        if record is None:
            raise StoredFileNotFound("stored file not found")
        await self._storage.delete(record.key)
        await self._session.delete(record)
        await self._session.commit()
        await self._audit(record, "stored_file.deleted", actor_user_id)

    async def delete_files_by_owner(
        self,
        *,
        workspace_id: str,
        owner_type: str,
        owner_id: str,
        actor_user_id: str | None = None,
    ) -> int:
        owner_type, owner_id = _owner_pair(owner_type, owner_id)
        if owner_type is None:
            raise StoredFileError(
                "owner_type and owner_id must be supplied together",
                code="stored_file_owner_incomplete",
            )
        stmt = (
            select(StoredFile)
            .where(
                StoredFile.workspace_id == workspace_id,
                StoredFile.owner_type == owner_type,
                StoredFile.owner_id == owner_id,
            )
            .order_by(StoredFile.created_at.asc(), StoredFile.id.asc())
        )
        records = list((await self._session.execute(stmt)).scalars().all())
        for record in records:
            await self._storage.delete(record.key)
            await self._session.delete(record)
            await self._session.commit()
            await self._audit(record, "stored_file.deleted", actor_user_id)
        return len(records)

    async def list_pending_created_before(self, *, before: datetime) -> list[StoredFile]:
        stmt = (
            select(StoredFile)
            .where(
                StoredFile.status == StoredFileStatus.PENDING.value,
                StoredFile.created_at < ensure_utc(before),
            )
            .order_by(StoredFile.created_at.asc(), StoredFile.id.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_file_by_key(self, *, key: str) -> StoredFile | None:
        stmt = select(StoredFile).where(StoredFile.key == key)
        return (await self._session.execute(stmt)).scalar_one_or_none()
