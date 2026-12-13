"""Storage downloads and workspace file endpoints (#1846, #1849).

The signed-token download verifies the token minted by
`StorageAdapter.signed_url`, then streams the object through the same
adapter. Upload and mint (#1849) are thin routes over
`StoredFileService.upload_stream` / `mint_download_url`; minting reuses
`adapter.signed_url`, so the local/memory drivers return addresses on
the unchanged token download route and the S3 driver presigns a GET.
"""

from __future__ import annotations

import uuid
from typing import NoReturn

import jwt
from fastapi import APIRouter, Body, Depends, File, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_container,
    get_current_workspace_id,
    require_permission,
    resolve_auth_principal,
)
from src.api.errors import ApiError, api_error
from src.core.dates import iso_or_none
from src.core.permissions import FILE_CREATE, FILE_READ
from src.db.session import get_db
from src.schemas.api import MintDownloadUrlRequest
from src.services.conversations import ConversationService
from src.services.serializers import stored_file_to_dict
from src.services.stored_files import (
    GENERIC_UPLOAD_MAX_BYTES,
    SNIFFABLE_CONTENT_TYPES,
    StoredFileError,
    StoredFileNotFound,
    StoredFilePolicyError,
    StoredFileService,
    StoredFileTooLarge,
    StoredFileTypeNotAllowed,
    UploadPolicy,
    sanitize_download_name,
)
from src.settings import settings
from src.storage.base import (
    AccessDenied,
    NotFound,
    StorageError,
    StorageUnavailable,
    verify_download_token,
)
from src.storage.factory import build_storage

router = APIRouter(tags=["storage"])


def _download_name(raw: object, key: str) -> str:
    return sanitize_download_name(raw, key)


def _stored_file_service(db: AsyncSession, container) -> StoredFileService:
    try:
        storage = build_storage()
    except (StorageError, ValueError):
        raise ApiError(503, "storage unavailable", code="storage_unavailable") from None
    return StoredFileService(db, container.bus, storage=storage)


def _raise_for_stored_file_error(exc: StoredFileError) -> NoReturn:
    if isinstance(exc, StoredFileTooLarge):
        raise api_error(413, exc) from None
    if isinstance(exc, StoredFileTypeNotAllowed):
        raise api_error(415, exc) from None
    if isinstance(exc, StoredFilePolicyError):
        raise ApiError(503, "storage unavailable", code="storage_unavailable") from None
    if isinstance(exc, StoredFileNotFound):
        raise api_error(404, exc) from None
    if exc.code == "storage_not_found":
        raise api_error(404, exc) from None
    raise ApiError(503, "storage unavailable", code="storage_unavailable") from None


@router.post("/storage/files", status_code=201)
async def upload_file(
    file: UploadFile = File(...),
    workspace_id: str = Depends(get_current_workspace_id),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_permission(FILE_CREATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    ceiling = settings.storage_max_upload_bytes
    if ceiling > 0 and file.size is not None:
        if file.size > min(GENERIC_UPLOAD_MAX_BYTES, ceiling):
            raise ApiError(413, "file too large", code="file_too_large")
    service = _stored_file_service(db, container)

    async def spool():
        while True:
            chunk = await file.read(64 * 1024)
            if not chunk:
                break
            yield chunk

    try:
        record = await service.upload_stream(
            workspace_id=workspace_id,
            actor_user_id=principal.user.id,
            stream=spool(),
            policy=UploadPolicy(
                allowed_content_types=SNIFFABLE_CONTENT_TYPES,
                max_bytes=GENERIC_UPLOAD_MAX_BYTES,
            ),
            declared_content_type=file.content_type,
        )
    except StoredFileError as exc:
        _raise_for_stored_file_error(exc)
    except StorageError:
        raise ApiError(503, "storage unavailable", code="storage_unavailable") from None
    return stored_file_to_dict(record)


@router.post("/storage/files/{file_id}/download-url")
async def mint_download_url(
    file_id: str,
    body: MintDownloadUrlRequest | None = Body(default=None),
    workspace_id: str = Depends(get_current_workspace_id),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_permission(FILE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = _stored_file_service(db, container)
    try:
        try:
            normalized_id = str(uuid.UUID(file_id))
        except (ValueError, AttributeError, TypeError):
            raise StoredFileNotFound("stored file not found") from None
        record = await service.get_file(workspace_id=workspace_id, file_id=normalized_id)
        if record is not None and record.owner_type == "message" and record.owner_id:
            await ConversationService(db, container.bus).require_message_participant(
                workspace_id=workspace_id,
                message_id=record.owner_id,
                user_id=principal.user.id,
            )
        url, expires_at, effective_ttl = await service.mint_download_url(
            workspace_id=workspace_id,
            file_id=normalized_id,
            expires_in_seconds=body.expires_in_seconds if body is not None else None,
            download_name=body.download_name if body is not None else None,
        )
    except StoredFileError as exc:
        _raise_for_stored_file_error(exc)
    except StorageError:
        raise ApiError(503, "storage unavailable", code="storage_unavailable") from None
    return {
        "url": url,
        "expires_at": iso_or_none(expires_at),
        "expires_in_seconds": effective_ttl,
    }


@router.get("/storage/download")
async def download(token: str):
    try:
        claims = verify_download_token(token)
    except jwt.InvalidTokenError:
        raise ApiError(403, "invalid or expired download URL", code="storage_url_invalid") from None
    key = claims.get("key")
    if not isinstance(key, str) or not key:
        raise ApiError(403, "invalid or expired download URL", code="storage_url_invalid")
    try:
        storage = build_storage()
    except (StorageError, ValueError):
        raise ApiError(503, "storage unavailable", code="storage_unavailable") from None
    try:
        # The token key is already effective (prefix applied at mint time);
        # it must not be re-prefixed or re-checked against the logical limit.
        head = await storage._head_effective(key)
    except NotFound:
        raise ApiError(404, "stored object not found", code="storage_not_found") from None
    except (AccessDenied, StorageUnavailable):
        raise ApiError(503, "storage unavailable", code="storage_unavailable") from None
    except ValueError:
        raise ApiError(403, "invalid or expired download URL", code="storage_url_invalid") from None
    filename = _download_name(claims.get("name"), key)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}

    async def stream():
        async with storage._open_effective(key) as chunks:
            async for chunk in chunks:
                yield chunk

    return StreamingResponse(stream(), media_type=head.content_type, headers=headers)
