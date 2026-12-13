from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse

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


@router.get("/metrics")
async def metrics() -> PlainTextResponse:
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
