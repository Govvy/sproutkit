from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.crud import InvalidQuery, apply_query, parse_query
from src.api.deps import (
    get_container,
    get_current_user,
    get_current_workspace_id,
    get_optional_workspace_id,
    require_key_permission,
    require_permission,
    require_session_user,
    resolve_auth_principal,
)
from src.api.errors import ApiError, api_error
from src.core.dates import ensure_utc, iso_or_none, now_utc
from src.core.permissions import MEMBER_CREATE, MEMBER_DELETE
from src.db.session import get_db
from src.models.core import Invitation
from src.models.workspace import Role
from src.schemas.api import InvitationCreate
from src.services.workspaces import (
    WorkspaceConflict,
    WorkspaceError,
    WorkspaceForbidden,
    WorkspaceService,
)

logger = logging.getLogger(__name__)

# Backend API path, mounted under /api/v1 by src/main.py — not the frontend
# route (src.core.routes.INVITATIONS_ROUTE).
router = APIRouter(prefix="/invitations", tags=["invitations"])

_INVITATION_FILTERABLE = {"status", "email"}
_INVITATION_SORTABLE = {"created_at", "status", "expires_at"}
# Newest first, id breaking created_at ties — see _MEMBER_DEFAULT_ORDER.
_INVITATION_DEFAULT_ORDER = (Invitation.created_at.desc(), Invitation.id.desc())


def _invite_dict(i: Invitation) -> dict:
    expired = (
        i.status == "pending" and i.expires_at is not None and ensure_utc(i.expires_at) < now_utc()
    )
    return {
        "id": i.id,
        "workspace_id": i.workspace_id,
        "email": i.email,
        "role_id": i.role_id,
        "invited_by_user_id": i.invited_by_user_id,
        "token": i.token,
        "status": i.status,
        "expires_at": iso_or_none(i.expires_at),
        "accepted_at": iso_or_none(i.accepted_at),
        "created_at": iso_or_none(i.created_at),
        "expired": expired,
    }


@router.get("")
async def list_invitations(
    request: Request,
    response: Response,
    workspace_id: str = Depends(get_current_workspace_id),
    _=Depends(require_permission(MEMBER_CREATE)),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Invitation).where(Invitation.workspace_id == workspace_id)
    try:
        spec = parse_query(request)
        stmt = apply_query(
            stmt, Invitation, spec, sortable=_INVITATION_SORTABLE, filterable=_INVITATION_FILTERABLE
        )
    except InvalidQuery as exc:
        raise api_error(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from None
    count = await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    total = count.scalar_one()
    if not spec.sort_by:
        stmt = stmt.order_by(*_INVITATION_DEFAULT_ORDER)
    stmt = stmt.offset(spec.offset).limit(spec.limit)
    rows = await db.execute(stmt)
    response.headers["X-Total-Count"] = str(total)
    return [_invite_dict(i) for i in rows.scalars().all()]


@router.post("", status_code=201)
async def create_invitation(
    body: InvitationCreate,
    request: Request,
    workspace_id: str = Depends(get_current_workspace_id),
    user=Depends(get_current_user),
    _=Depends(require_permission(MEMBER_CREATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    service = WorkspaceService(db, container.bus)
    workspace = await service.get_workspace(workspace_id)
    if workspace is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace not found", code="workspace_not_found")
    role = await db.get(Role, body.role_id)
    if role is None or role.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown role for this workspace",
            code="role_not_found",
        )
    try:
        await service.require_can_invite_to(workspace_id, role, actor=user)
        invite = await service.create_invitation(
            workspace=workspace,
            email=body.email,
            role=role,
            invited_by=user,
            ip_address=request.client.host if request.client else None,
        )
    except WorkspaceForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except WorkspaceError as exc:
        raise api_error(status.HTTP_409_CONFLICT, exc) from None
    return _invite_dict(invite)


@router.delete("/{invitation_id}", status_code=204)
async def revoke_invitation(
    invitation_id: str,
    request: Request,
    workspace_id: str = Depends(get_current_workspace_id),
    # Session-only: the service-layer guard is an owner/admin *role* check, which
    # an API key would inherit from its creator.
    user=Depends(require_session_user),
    _=Depends(require_permission(MEMBER_DELETE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    try:
        await WorkspaceService(db, container.bus).revoke_invitation(
            workspace_id,
            invitation_id,
            actor=user,
            ip_address=request.client.host if request.client else None,
        )
    except WorkspaceForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except WorkspaceError as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None


@router.post("/accept")
async def accept_invitation(
    token: str,
    request: Request,
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MEMBER_CREATE)),
    workspace_id: str | None = Depends(get_optional_workspace_id),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    if principal.api_key is not None:
        # API keys may only act on invitations inside their own workspace.
        invite = (
            await db.execute(select(Invitation).where(Invitation.token == token))
        ).scalar_one_or_none()
        if invite is None or invite.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "invitation not found in this workspace",
                code="invitation_not_found",
            )
    try:
        workspace = await WorkspaceService(db, container.bus).accept_invitation(
            token, user, ip_address=request.client.host if request.client else None
        )
    except WorkspaceError as exc:
        raise api_error(status.HTTP_400_BAD_REQUEST, exc) from None
    return {"workspace_id": workspace.id, "workspace_name": workspace.name}


@router.get("/mine")
async def my_invitations(
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MEMBER_CREATE)),
    workspace_id: str | None = Depends(get_optional_workspace_id),
    db: AsyncSession = Depends(get_db),
):
    rows = await WorkspaceService(db).list_received_invitations(user)
    if principal.api_key is not None:
        # API keys are workspace-scoped: only their workspace's invitations.
        rows = [(i, w, u) for i, w, u in rows if i.workspace_id == workspace_id]
    return [
        {
            **_invite_dict(i),
            "workspace_name": w.name,
            "invited_by_name": u.display_name,
        }
        for i, w, u in rows
    ]


@router.post("/{invitation_id}/resend", status_code=200)
async def resend_invitation(
    invitation_id: str,
    request: Request,
    workspace_id: str = Depends(get_current_workspace_id),
    # Session-only: the service-layer guard is an owner/admin *role* check, which
    # an API key would inherit from its creator and use to act as the owner.
    user=Depends(require_session_user),
    _=Depends(require_permission(MEMBER_CREATE)),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    try:
        invite = await WorkspaceService(db, container.bus).resend_invitation(
            workspace_id,
            invitation_id,
            actor=user,
            ip_address=request.client.host if request.client else None,
        )
    except WorkspaceForbidden as exc:
        raise api_error(status.HTTP_403_FORBIDDEN, exc) from None
    except WorkspaceConflict as exc:
        raise api_error(status.HTTP_409_CONFLICT, exc) from None
    except WorkspaceError as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    return _invite_dict(invite)


@router.post("/{invitation_id}/decline")
async def decline_invitation(
    invitation_id: str,
    request: Request,
    user=Depends(get_current_user),
    principal=Depends(resolve_auth_principal),
    _=Depends(require_key_permission(MEMBER_CREATE)),
    workspace_id: str | None = Depends(get_optional_workspace_id),
    db: AsyncSession = Depends(get_db),
    container=Depends(get_container),
):
    if principal.api_key is not None:
        invite = await db.get(Invitation, invitation_id)
        if invite is None or invite.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND,
                "invitation not found in this workspace",
                code="invitation_not_found",
            )
    try:
        invite = await WorkspaceService(db, container.bus).decline_invitation(
            invitation_id,
            user,
            ip_address=request.client.host if request.client else None,
        )
    except WorkspaceConflict as exc:
        raise api_error(status.HTTP_409_CONFLICT, exc) from None
    except WorkspaceError as exc:
        raise api_error(status.HTTP_404_NOT_FOUND, exc) from None
    return _invite_dict(invite)
