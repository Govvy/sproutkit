from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.crud import InvalidQuery, apply_query, parse_query
from src.api.deps import (
    get_container,
    get_current_user,
    get_current_workspace_id,
    principal_has_permission,
    require_key_permission,
    require_permission,
    resolve_auth_principal,
)
from src.api.errors import ApiError, api_error
from src.core.permissions import MEMBER_READ, MESSAGE_CREATE, MESSAGE_READ, MESSAGE_UPDATE
from src.db.session import get_db
from src.models.conversation import Conversation, Message
from src.schemas.api import (
    ConversationArchive,
    ConversationCreate,
    ConversationParticipantsUpdate,
    ConversationRead,
    ConversationUpdate,
    MessageCreate,
)
from src.services.conversations import (
    ConversationError,
    ConversationForbidden,
    ConversationNotFound,
    ConversationService,
    MessageAttachmentsTooMany,
)
from src.services.stored_files import (
    StoredFileConflict,
    StoredFileNotFound,
    StoredFileTooLarge,
    StoredFileTypeNotAllowed,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/conversations", tags=["conversations"])

_CONVERSATION_SORTABLE = {"last_message_at", "created_at", "title"}
# No column filters: `archived` and `q` are handled by the service, not as columns.
_CONVERSATION_FILTERABLE: set[str] = set()
_MESSAGE_SORTABLE = {"created_at"}
_MESSAGE_FILTERABLE: set[str] = set()


def _parse_archived(raw: str | None) -> bool | None:
    """`?archived=` (or `filter[archived]=`): default False, null-ish means all."""
    if raw is None:
        return False
    lv = raw.strip().lower()
    if lv in ("true", "1"):
        return True
    if lv in ("null", "none", ""):
        return None
    return False


@router.get("/unread-count")
async def unread_count(
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    # principal check already done via require_key_permission for API keys;
    # session users always pass
    service = ConversationService(db, container.bus)
    try:
        data = await service.get_unread_counts(workspace_id=workspace_id, user_id=user.id)
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    return data


@router.get("")
async def list_conversations(
    request: Request,
    response: Response,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    try:
        spec = parse_query(request)
    except InvalidQuery as exc:
        raise api_error(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from None

    # `archived` and `q` are not columns: the service turns them into the
    # participant join and the cross-field search, so they leave the spec
    # before `apply_query`, which rejects any filter not in the allowlist.
    archived_raw: str | None = None
    q: str | None = None
    column_filters = []
    for fname, op, value in spec.filters:
        if fname == "archived":
            archived_raw = value
        elif fname == "q":
            q = value
        else:
            column_filters.append((fname, op, value))
    spec.filters = column_filters
    # `parse_query` skips a bare `?q=` (cross-field search is the caller's).
    q = request.query_params.get("q", q)
    archived = _parse_archived(archived_raw)

    service = ConversationService(db, container.bus)
    stmt = service.conversation_list_stmt(
        user_id=user.id, workspace_id=workspace_id, archived=archived, q=q
    )
    # Ties on the requested column order by `created_at` before `apply_query`'s `id`.
    if spec.sort_by and "created_at" not in spec.sort_by:
        spec.sort_by.append("created_at")
        spec.sort_order.append(spec.sort_order[-1])
    try:
        stmt = apply_query(
            stmt,
            Conversation,
            spec,
            sortable=_CONVERSATION_SORTABLE,
            filterable=_CONVERSATION_FILTERABLE,
        )
    except InvalidQuery as exc:
        raise api_error(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from None
    if not spec.sort_by:
        stmt = stmt.order_by(*ConversationService.DEFAULT_ORDER)
    try:
        items, total = await service.conversation_page(
            stmt,
            workspace_id=workspace_id,
            user_id=user.id,
            offset=spec.offset,
            limit=spec.limit,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None

    response.headers["X-Total-Count"] = str(total)
    return items


@router.post("", status_code=201)
async def create_conversation(
    body: ConversationCreate,
    request: Request,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_CREATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        conv, msg = await service.create_conversation(
            workspace_id=workspace_id,
            creator=user,
            title=body.title,
            participant_user_ids=body.participant_user_ids,
            initial_message=body.initial_message,
            creator_has_member_read=await principal_has_permission(
                db, principal, workspace_id, MEMBER_READ
            ),
            ip_address=request.client.host if request.client else None,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    # Return conversation with first_message embedded for client convenience;
    # dataProvider will read top-level id.
    conv["first_message"] = msg
    return conv


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        data = await service.get_conversation(
            workspace_id=workspace_id, conversation_id=conversation_id, user_id=user.id
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    return data


@router.patch("/{conversation_id}")
async def update_conversation(
    conversation_id: str,
    body: ConversationUpdate,
    request: Request,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_CREATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    if body.title is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "title is required", code="conversation_title_required"
        )
    service = ConversationService(db, container.bus)
    try:
        data = await service.rename(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            title=body.title,
            actor_user_id=user.id,
            actor_type="user",
            ip_address=request.client.host if request.client else None,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return data


@router.patch("/{conversation_id}/participants")
async def update_participants(
    conversation_id: str,
    body: ConversationParticipantsUpdate,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    # Role-gated, unlike the other conversation routes: require_permission is
    # the guard that checks the caller's role for session users.
    _=Depends(require_permission(MESSAGE_UPDATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        data = await service.set_participants(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            actor_user_id=user.id,
            participant_user_ids=body.participant_user_ids,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return data


@router.patch("/{conversation_id}/read")
async def mark_read(
    conversation_id: str,
    body: ConversationRead,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        data = await service.mark_read(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            user_id=user.id,
            last_read_message_id=body.last_read_message_id,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return data


@router.patch("/{conversation_id}/unread")
async def mark_unread(
    conversation_id: str,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        data = await service.mark_unread(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            user_id=user.id,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return data


@router.patch("/{conversation_id}/archive")
async def archive_conversation(
    conversation_id: str,
    body: ConversationArchive,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        data = await service.set_archived(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            user_id=user.id,
            archived=body.archived,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return data


@router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: str,
    request: Request,
    response: Response,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_READ)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        spec = parse_query(request)
        stmt = apply_query(
            service.message_list_stmt(conversation_id),
            Message,
            spec,
            sortable=_MESSAGE_SORTABLE,
            filterable=_MESSAGE_FILTERABLE,
            default_sort=(("created_at", "asc"),),
        )
    except InvalidQuery as exc:
        raise api_error(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from None
    try:
        items, total = await service.message_page(
            stmt,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            user_id=user.id,
            offset=spec.offset,
            limit=spec.limit,
        )
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    response.headers["X-Total-Count"] = str(total)
    return items


@router.post("/{conversation_id}/messages", status_code=201)
async def send_message(
    conversation_id: str,
    body: MessageCreate,
    request: Request,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MESSAGE_CREATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = ConversationService(db, container.bus)
    try:
        msg = await service.send_message(
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            sender=user,
            body=body.body,
            mentioned_user_ids=body.mentioned_user_ids,
            attachment_file_ids=body.attachment_file_ids,
            ip_address=request.client.host if request.client else None,
        )
    except MessageAttachmentsTooMany as exc:
        raise api_error(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from None
    except StoredFileNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except StoredFileConflict as exc:
        raise api_error(status.HTTP_409_CONFLICT, exc) from None
    except StoredFileTypeNotAllowed as exc:
        raise api_error(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, exc) from None
    except StoredFileTooLarge as exc:
        raise api_error(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, exc) from None
    except ConversationForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except ConversationNotFound as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    except ConversationError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return msg
