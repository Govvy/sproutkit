from __future__ import annotations

import asyncio
import hmac
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse

from src.api.errors import ApiError
from src.core.metrics import render_prometheus
from src.settings import settings
from src.storage.base import StorageError
from src.storage.factory import build_storage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["meta"])

READYZ_STORAGE_TIMEOUT_SECONDS = 6.0


@router.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "service": settings.app_name}


def _metrics_token_matches(request: Request, configured: str) -> bool:
    # Manual parse, not HTTPBearer (api/deps.py): the house dependency reads
    # headers.get (first duplicate only) and partitions on one space, leaving
    # trailing words inside the credential. Here: exactly one Authorization
    # header (counted on the raw list Starlette delivers), a case-insensitive
    # "bearer" scheme, and exactly one credential token after a whitespace run.
    values = [v for k, v in request.headers.raw if k.lower() == b"authorization"]
    if len(values) != 1:
        return False
    parts = values[0].split()
    if len(parts) != 2 or parts[0].lower() != b"bearer":
        return False
    return hmac.compare_digest(parts[1], configured.encode("utf-8"))


@router.get("/metrics")
async def metrics(request: Request) -> PlainTextResponse:
    configured = settings.metrics_token or ""
    if not configured.strip():
        if settings.environment == "development":
            return PlainTextResponse(render_prometheus(), media_type="text/plain; version=0.0.4")
        raise ApiError(404, "not found", code="not_found")
    if not _metrics_token_matches(request, configured):
        raise ApiError(401, "unauthorized", code="unauthorized")
    return PlainTextResponse(render_prometheus(), media_type="text/plain; version=0.0.4")


@router.get("/readyz")
async def readyz(request: Request, response: Response) -> dict:
    storage_ready = False
    try:
        storage = build_storage()
    except (StorageError, ValueError):
        storage = None
    if storage is not None:
        try:
            storage_ready = await asyncio.wait_for(
                storage.ready(), timeout=READYZ_STORAGE_TIMEOUT_SECONDS
            )
        except Exception:
            storage_ready = False
    body = {
        "status": "ok" if storage_ready else "not_ready",
        "event_bus": request.app.state.container.bus.name,
        "ws_sessions": request.app.state.container.connection_manager.active_sessions(),
        "storage_ready": bool(storage_ready),
    }
    if not storage_ready:
        response.status_code = 503
    return body
