from __future__ import annotations

import codecs
import logging
import uuid
from collections.abc import AsyncIterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, literal, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.dates import ensure_utc, now_utc
from src.core.errors import CodedError
from src.events.bus import EventBus
from src.events.publisher import publish_audit
from src.models.stored_file import StoredFile, StoredFileStatus
from src.models.workspace import Workspace
from src.storage.base import NotFound as StorageNotFound
from src.storage.base import StorageAdapter, StorageError
from src.storage.factory import build_storage

logger = logging.getLogger(__name__)

SWEEP_READY_PAGE_SIZE = 100
SWEEP_LIST_PAGE_SIZE = 100
SNIFF_WINDOW_BYTES = 8192
GENERIC_UPLOAD_MAX_BYTES = 10 * 1024 * 1024
SNIFFABLE_CONTENT_TYPES = frozenset(
    {"image/png", "image/jpeg", "image/gif", "application/pdf", "application/zip", "text/plain"}
)
MESSAGE_ATTACHMENT_CONTENT_TYPES = SNIFFABLE_CONTENT_TYPES - {"application/zip"}
MESSAGE_ATTACHMENT_MAX_BYTES = GENERIC_UPLOAD_MAX_BYTES
_SNIFF_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "text/plain": ".txt",
}
_BINARY_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"%PDF-", "application/pdf"),
    (b"PK\x03\x04", "application/zip"),
    (b"PK\x05\x06", "application/zip"),
    (b"PK\x07\x08", "application/zip"),
)


def sniff_content_type(window: bytes) -> str | None:
    """Sniffed type from a bounded leading window, or None if undetectable."""
    if not window:
        return None
    for signature, content_type in _BINARY_SIGNATURES:
        if window.startswith(signature):
            return content_type
    # A strict prefix of a binary signature is undetectable, not text.
    for signature, _ in _BINARY_SIGNATURES:
        if len(window) < len(signature) and signature.startswith(window):
            return None
    if b"\x00" in window:
        return None
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        decoder.decode(window, final=False)
    except UnicodeDecodeError:
        return None
    return "text/plain"


def sanitize_download_name(raw: object, key: str) -> str:
    fallback = key.rsplit("/", 1)[-1] or "download"
    if not isinstance(raw, str):
        return fallback
    cleaned = "".join(
        "_" if char in '/\\"' or ord(char) < 32 or ord(char) == 127 or ord(char) > 255 else char
        for char in raw
    )
    return cleaned.strip() or fallback


@dataclass(frozen=True)
class UploadPolicy:
    allowed_content_types: frozenset[str]
    max_bytes: int


class StoredFileError(CodedError):
    code = "stored_file_error"


class StoredFileNotFound(StoredFileError):
    code = "stored_file_not_found"


class StoredFileConflict(StoredFileError):
    code = "stored_file_conflict"


class StoredFileTooLarge(StoredFileError):
    code = "file_too_large"


class StoredFileTypeNotAllowed(StoredFileError):
    code = "file_type_not_allowed"


class StoredFilePolicyError(StoredFileError):
    code = "stored_file_policy_invalid"


@dataclass
class StoredFileSweepCounts:
    expired_removed: int = 0
    dangling_removed: int = 0
    orphan_removed: int = 0
    expired_skipped: int = 0
    dangling_skipped: int = 0
    orphan_skipped: int = 0

    @property
    def total_skipped(self) -> int:
        return self.expired_skipped + self.dangling_skipped + self.orphan_skipped


class SweepDeterminationError(RuntimeError):
    """Determination aborted before any deletion; carries the partial counts
    accumulated up to the abort so the run log does not zero them out."""

    def __init__(self, message: str, counts: StoredFileSweepCounts) -> None:
        super().__init__(message)
        self.counts = counts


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
        upload_ceiling_bytes: int | None = None,
    ) -> None:
        self._session = session
        self._bus = bus
        self._storage = storage if storage is not None else build_storage()
        if upload_ceiling_bytes is None:
            from src.settings import settings

            upload_ceiling_bytes = settings.storage_max_upload_bytes
        self._upload_ceiling_bytes = upload_ceiling_bytes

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

    async def bind_file(
        self,
        *,
        workspace_id: str,
        file_id: str,
        owner_type: str,
        owner_id: str,
        actor_user_id: str | None = None,
        commit: bool = True,
    ) -> StoredFile:
        """Bind a ready unowned file to an owner (#1850).

        With ``commit=False`` the caller owns the transaction and must
        publish the ``stored_file.bound`` audit after committing; this
        method then neither commits nor audits.
        """
        owner_type, owner_id = _owner_pair(owner_type, owner_id)
        if owner_type is None or owner_id is None:
            raise StoredFileError(
                "owner_type and owner_id must be supplied together",
                code="stored_file_owner_incomplete",
            )
        try:
            normalized_id = str(uuid.UUID(file_id))
        except (ValueError, AttributeError, TypeError):
            raise StoredFileNotFound("stored file not found") from None
        record = await self._scoped(workspace_id, normalized_id)
        if record is None or record.status != StoredFileStatus.READY.value:
            raise StoredFileNotFound("stored file not found")
        if actor_user_id is not None and record.created_by_user_id != actor_user_id:
            raise StoredFileNotFound("stored file not found")
        if record.owner_type == owner_type and record.owner_id == owner_id:
            return record
        if record.owner_type is not None or record.owner_id is not None:
            raise StoredFileConflict("stored file is already bound")
        if owner_type == "message":
            if record.content_type not in MESSAGE_ATTACHMENT_CONTENT_TYPES:
                raise StoredFileTypeNotAllowed("file type not allowed for message attachments")
            if record.size is None or record.size > MESSAGE_ATTACHMENT_MAX_BYTES:
                raise StoredFileTooLarge("file too large for message attachments")
        result = await self._session.execute(
            update(StoredFile)
            .where(
                StoredFile.id == normalized_id,
                StoredFile.workspace_id == workspace_id,
                StoredFile.owner_type.is_(None),
                StoredFile.owner_id.is_(None),
            )
            .values(owner_type=owner_type, owner_id=owner_id, updated_at=now_utc())
        )
        if result.rowcount == 0:
            if commit:
                await self._session.rollback()
            else:
                self._session.expire(record)
            fresh = await self._scoped(workspace_id, normalized_id)
            if fresh is not None and (fresh.owner_type, fresh.owner_id) == (owner_type, owner_id):
                return fresh
            if fresh is not None and (fresh.owner_type is not None or fresh.owner_id is not None):
                raise StoredFileConflict("stored file is already bound")
            raise StoredFileNotFound("stored file not found")
        if commit:
            await self._session.commit()
            await self._session.refresh(record)
            await self._audit(record, "stored_file.bound", actor_user_id)
        else:
            await self._session.refresh(record)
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

    async def upload_stream(
        self,
        *,
        workspace_id: str,
        actor_user_id: str | None,
        stream: AsyncIterable[bytes],
        policy: UploadPolicy,
        owner_type: str | None = None,
        owner_id: str | None = None,
        declared_content_type: str | None = None,
    ) -> StoredFile:
        allowed = frozenset(policy.allowed_content_types)
        ceiling = self._upload_ceiling_bytes
        if (
            ceiling <= 0
            or not allowed
            or policy.max_bytes <= 0
            or not allowed <= SNIFFABLE_CONTENT_TYPES
        ):
            raise StoredFilePolicyError("invalid upload policy")
        owner_type, owner_id = _owner_pair(owner_type, owner_id)
        effective_max = min(policy.max_bytes, ceiling)

        iterator = stream.__aiter__()
        buffered: list[bytes] = []
        buffered_len = 0
        pending: bytes | None = None
        exhausted = False
        while buffered_len < SNIFF_WINDOW_BYTES and not exhausted:
            try:
                chunk = await iterator.__anext__()
            except StopAsyncIteration:
                exhausted = True
                break
            if not chunk:
                continue
            chunk = bytes(chunk)
            room = SNIFF_WINDOW_BYTES - buffered_len
            if len(chunk) > room:
                buffered.append(chunk[:room])
                buffered_len += room
                pending = chunk[room:]
                break
            buffered.append(chunk)
            buffered_len += len(chunk)
            if buffered_len > effective_max:
                raise StoredFileTooLarge("file too large")
        if buffered_len > effective_max:
            raise StoredFileTooLarge("file too large")

        sniffed = sniff_content_type(b"".join(buffered))
        if sniffed is None or sniffed not in allowed:
            raise StoredFileTypeNotAllowed("file type not allowed")
        if declared_content_type:
            declared = declared_content_type.split(";")[0].strip().lower()
            if declared and declared != "application/octet-stream" and declared != sniffed:
                raise StoredFileTypeNotAllowed("file type not allowed")

        suffix = _SNIFF_SUFFIXES[sniffed]
        record: StoredFile | None = None
        for attempt in range(2):
            key = f"{workspace_id}/{uuid.uuid4().hex}{suffix}"
            try:
                record = await self.register_file(
                    workspace_id=workspace_id,
                    key=key,
                    owner_type=owner_type,
                    owner_id=owner_id,
                    actor_user_id=actor_user_id,
                )
                break
            except StoredFileConflict:
                if attempt == 1:
                    raise
        assert record is not None  # the loop either registers or raises

        fed = 0
        oversize = False

        async def limited() -> AsyncIterable[bytes]:
            nonlocal fed, oversize
            for part in buffered:
                if fed + len(part) > effective_max:
                    oversize = True
                    remaining = effective_max - fed
                    if remaining > 0:
                        yield part[:remaining]
                    return
                fed += len(part)
                yield part
            if pending:
                if fed + len(pending) > effective_max:
                    oversize = True
                    remaining = effective_max - fed
                    if remaining > 0:
                        yield pending[:remaining]
                    return
                fed += len(pending)
                yield pending
            if not exhausted:
                async for part in iterator:
                    if not part:
                        continue
                    part = bytes(part)
                    if fed + len(part) > effective_max:
                        oversize = True
                        remaining = effective_max - fed
                        if remaining > 0:
                            yield part[:remaining]
                        return
                    fed += len(part)
                    yield part

        async def discard() -> None:
            try:
                await self.delete_file(workspace_id=workspace_id, file_id=record.id)
            except Exception:
                logger.exception("failed to discard rejected upload %s", record.id)

        try:
            await self._storage.put(record.key, limited(), content_type=sniffed)
        except StorageError:
            await discard()
            raise StoredFileError("storage unavailable", code="storage_unavailable") from None
        if oversize:
            await discard()
            raise StoredFileTooLarge("file too large")
        try:
            return await self.complete_file(
                workspace_id=workspace_id, file_id=record.id, actor_user_id=actor_user_id
            )
        except StorageError:
            await discard()
            raise StoredFileError("storage unavailable", code="storage_unavailable") from None

    async def mint_download_url(
        self,
        *,
        workspace_id: str,
        file_id: str,
        expires_in_seconds: int | None = None,
        download_name: str | None = None,
    ) -> tuple[str, datetime, int]:
        try:
            normalized_id = str(uuid.UUID(file_id))
        except (ValueError, AttributeError, TypeError):
            raise StoredFileNotFound("stored file not found") from None
        record = await self._scoped(workspace_id, normalized_id)
        if record is None or record.status != StoredFileStatus.READY.value:
            raise StoredFileNotFound("stored file not found")
        resolved = (
            expires_in_seconds
            if expires_in_seconds is not None
            else self._storage.signed_ttl_seconds
        )
        effective_ttl = min(resolved, 3600)
        if effective_ttl < 1:
            raise StoredFilePolicyError("invalid download expiry")
        name = sanitize_download_name(download_name, record.key)
        try:
            url = await self._storage.signed_url(
                record.key, expires_seconds=effective_ttl, download_name=name
            )
        except StorageNotFound:
            raise StoredFileError("stored object not found", code="storage_not_found") from None
        except StorageError:
            raise StoredFileError("storage unavailable", code="storage_unavailable") from None
        expires_at = now_utc() + timedelta(seconds=effective_ttl)
        return url, expires_at, effective_ttl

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

    async def list_ready_page(
        self, *, after: tuple[datetime, str] | None = None, limit: int
    ) -> list[StoredFile]:
        stmt = select(StoredFile).where(StoredFile.status == StoredFileStatus.READY.value)
        if after is not None:
            after_at, after_id = after
            stmt = stmt.where(
                tuple_(StoredFile.created_at, StoredFile.id)
                # A tuple does not pass its column types on to plain values, and
                # Postgres refuses to compare a uuid with text.
                > tuple_(ensure_utc(after_at), literal(after_id, StoredFile.id.type))
            )
        stmt = stmt.order_by(StoredFile.created_at.asc(), StoredFile.id.asc()).limit(limit)
        return list((await self._session.execute(stmt)).scalars().all())

    async def delete_record_if_current(
        self,
        *,
        file_id: str,
        status: str | StoredFileStatus,
        created_before: datetime | None = None,
    ) -> bool:
        stmt = delete(StoredFile).where(
            StoredFile.id == file_id,
            StoredFile.status == (status.value if isinstance(status, StoredFileStatus) else status),
        )
        if created_before is not None:
            stmt = stmt.where(StoredFile.created_at < ensure_utc(created_before))
        # synchronize_session=False: the default evaluate strategy compares
        # the cutoff in Python, and SQLite rows carry naive datetimes.
        result = await self._session.execute(stmt.execution_options(synchronize_session=False))
        await self._session.commit()
        return (result.rowcount or 0) == 1

    async def _get_file_by_id_fresh(self, file_id: str) -> StoredFile | None:
        stmt = (
            select(StoredFile)
            .where(StoredFile.id == file_id)
            .execution_options(populate_existing=True)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def sweep_stale_files(
        self, *, now: datetime, retention_hours: int
    ) -> StoredFileSweepCounts:
        """Remove expired pending uploads, dangling ready records, and orphan
        objects (#1851). Determination for all three categories completes
        before any deletion; every deletion re-validates its precondition
        against fresh state. A determination failure raises
        SweepDeterminationError with zero deletions; a per-item failure
        skips only that item."""
        counts = StoredFileSweepCounts()
        cutoff = (
            None if retention_hours == 0 else ensure_utc(now) - timedelta(hours=retention_hours)
        )
        prefix = self._storage.prefix

        def logical_form(effective_key: str) -> str:
            if prefix and effective_key.startswith(f"{prefix}/"):
                return effective_key[len(prefix) + 1 :]
            return effective_key

        async def has_record(effective_key: str) -> bool:
            logical = logical_form(effective_key)
            if await self.get_file_by_key(key=logical) is not None:
                return True
            return (
                logical != effective_key
                and await self.get_file_by_key(key=effective_key) is not None
            )

        try:
            expired: list[tuple[str, str]] = []
            if cutoff is not None:
                rows = await self.list_pending_created_before(before=cutoff)
                expired = [(row.id, row.key) for row in rows]

            dangling_ids: list[str] = []
            after: tuple[datetime, str] | None = None
            while True:
                page = await self.list_ready_page(after=after, limit=SWEEP_READY_PAGE_SIZE)
                if not page:
                    break
                for row in page:
                    file_id, key = row.id, row.key
                    try:
                        await self._storage.head(key)
                    except StorageNotFound:
                        dangling_ids.append(file_id)
                    except Exception:
                        counts.dangling_skipped += 1
                last = page[-1]
                after = (ensure_utc(last.created_at), last.id)
                if len(page) < SWEEP_READY_PAGE_SIZE:
                    break

            orphan_keys: list[str] = []
            cursor: str | None = None
            while True:
                page = await self._storage.list(page_size=SWEEP_LIST_PAGE_SIZE, cursor=cursor)
                for obj in page.items:
                    if not await has_record(obj.key):
                        orphan_keys.append(obj.key)
                next_cursor = page.next_cursor
                if next_cursor is None:
                    break
                if cursor is not None and next_cursor <= cursor:
                    raise RuntimeError("storage listing cursor did not advance")
                cursor = next_cursor
        except Exception as exc:
            raise SweepDeterminationError("storage cleanup determination failed", counts) from exc

        if cutoff is not None:
            for file_id, _key in expired:
                try:
                    fresh = await self._get_file_by_id_fresh(file_id)
                    if fresh is None:
                        continue
                    if fresh.status != StoredFileStatus.PENDING.value:
                        continue
                    if ensure_utc(fresh.created_at) >= cutoff:
                        continue
                    await self._storage.delete(fresh.key)
                    removed = await self.delete_record_if_current(
                        file_id=file_id,
                        status=StoredFileStatus.PENDING,
                        created_before=cutoff,
                    )
                except Exception:
                    counts.expired_skipped += 1
                    continue
                if removed:
                    counts.expired_removed += 1

        for file_id in dangling_ids:
            try:
                fresh = await self._get_file_by_id_fresh(file_id)
                if fresh is None or fresh.status != StoredFileStatus.READY.value:
                    continue
                try:
                    await self._storage.head(fresh.key)
                except StorageNotFound:
                    pass
                else:
                    continue
                removed = await self.delete_record_if_current(
                    file_id=file_id, status=StoredFileStatus.READY
                )
            except Exception:
                counts.dangling_skipped += 1
                continue
            if removed:
                counts.dangling_removed += 1

        for effective_key in orphan_keys:
            try:
                if await has_record(effective_key):
                    continue
                await self._storage.delete(effective_key)
            except Exception:
                counts.orphan_skipped += 1
                continue
            counts.orphan_removed += 1

        return counts
