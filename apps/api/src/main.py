from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from src.api.errors import register_error_handlers
from src.api.routes import (
    admin,
    api_keys,
    audit,
    auth,
    conversations,
    invitations,
    jobs,
    members,
    meta,
    notifications,
    oauth,
    profiles,
    roles,
    storage,
    webhooks,
    workspaces,
    ws,
)
from src.container import Container
from src.core.request_id import RequestIdMiddleware
from src.db.session import SessionFactory
from src.events.factory import WorkflowRegistry
from src.extensions import (
    register_extension_jobs,
    register_extension_routes,
    register_extension_workflows,
)
from src.jobs.capture import install_run_capture, uninstall_run_capture
from src.jobs.scheduler import JobScheduler
from src.services.jobs import JobService
from src.services.oauth import untrusted_emails_urls, validated_oauth_providers
from src.services.stored_files import GENERIC_UPLOAD_MAX_BYTES
from src.services.webhook_dispatcher import WebhookDispatcher
from src.settings import settings
from src.workflows import build_workflows

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.check_published_secrets()
    # An emails_url the origin guard refuses can never sign in, so report it at
    # boot. Logged, not raised: SSO is optional per provider, and one bad entry
    # must not keep the API down for everyone else. The check reads the config
    # only, so a provider whose emails_url is anchored by its discovery document
    # is named here and still accepted at the callback.
    _valid_providers, provider_rejections = validated_oauth_providers()
    for rejection in provider_rejections:
        logger.error("oauth provider rejected: %s", rejection)

    untrusted = untrusted_emails_urls()
    if untrusted:
        logger.error(
            "oauth providers whose emails_url is not https on a host their config names "
            "(this check reads the config only, so it can be conservative); sign-in may "
            "fail for: %s",
            ", ".join(untrusted),
        )

    container: Container = app.state.container
    registry = WorkflowRegistry(container.bus)
    build_workflows(registry, container.bus, container.connection_manager, container.cipher)
    register_extension_workflows(
        registry, container.bus, container.connection_manager, container.cipher
    )
    await registry.wire()
    await registry.start()

    # Provision job definitions from the in-code registry (idempotent), then
    # start the due-job scheduler loop. Log capture must be installed before
    # any run can execute.
    async with SessionFactory() as session:
        # Keep system roles converged on the code defaults (e.g. new audit:read
        # permission for admin/owner). Idempotent and cheap.
        from src.services.workspaces import WorkspaceService

        try:
            await WorkspaceService(session).sync_system_role_permissions()
        except Exception:
            logger.exception("failed to sync system role permissions")
        await JobService(session, container.bus, container.cipher).sync_definitions()
    install_run_capture()
    scheduler = JobScheduler(bus=container.bus)
    app.state.job_scheduler = scheduler
    await scheduler.start()
    dispatcher = WebhookDispatcher(secret_store=container.secret_store)
    app.state.webhook_dispatcher = dispatcher
    await dispatcher.start()
    logger.info(
        "event bus (%s) started; workflows: %s",
        container.bus.name,
        ", ".join(registry.subjects),
    )
    try:
        yield
    finally:
        await dispatcher.stop()
        await scheduler.stop()
        uninstall_run_capture()
        await registry.stop()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="General-purpose SproutKit",
    lifespan=lifespan,
)

MULTIPART_OVERHEAD_ALLOWANCE_BYTES = 1024 * 1024


class UploadBodyLimitMiddleware(BaseHTTPMiddleware):
    """Pre-parse Content-Length guard for the upload route (#1849).

    FastAPI parses the multipart body before dependencies run, so only a
    header check here can reject before spooling. Bodies without a usable
    Content-Length pass through; the deployer requirement for those is
    documented beside STORAGE_MAX_UPLOAD_BYTES (F1). The 413 envelope is
    built as a direct JSONResponse: user middleware sits outside the
    exception handlers, so raising would surface as a plain 500 (F4).
    """

    async def dispatch(self, request: Request, call_next):
        if (
            settings.storage_max_upload_bytes > 0
            and request.method == "POST"
            and request.url.path == "/api/v1/storage/files"
        ):
            raw = request.headers.get("content-length")
            if raw is not None:
                try:
                    length = int(raw)
                except ValueError:
                    length = None
                if length is not None:
                    limit = (
                        min(GENERIC_UPLOAD_MAX_BYTES, settings.storage_max_upload_bytes)
                        + MULTIPART_OVERHEAD_ALLOWANCE_BYTES
                    )
                    if length > limit:
                        return JSONResponse(
                            status_code=413,
                            content={"detail": "file too large", "code": "file_too_large"},
                        )
        return await call_next(request)


app.add_middleware(UploadBodyLimitMiddleware)
app.add_middleware(RequestIdMiddleware)
API_VERSION = "v1"
API_VERSION_HEADER = "X-API-Version"


class ApiVersionMiddleware(BaseHTTPMiddleware):
    """Stamp every /api/* response with the API version (see docs/API_VERSIONING.md)."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers[API_VERSION_HEADER] = API_VERSION
        return response


app.add_middleware(ApiVersionMiddleware)


class NoIndexMiddleware(BaseHTTPMiddleware):
    """Ask search engines not to index any API response."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response


app.add_middleware(NoIndexMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-Total-Count",
        "X-API-Version",
        "X-API-Key-Quota",
        "X-API-Key-Remaining",
        "X-API-Key-Window-Reset",
        "X-Request-ID",
    ],
)

app.state.container = Container()

register_error_handlers(app)


@app.get("/")
async def root() -> dict:
    return {
        "service": settings.app_name,
        "api_version": API_VERSION,
        "docs": "/docs",
        "health": "/healthz",
    }


API = "/api/v1"
app.include_router(meta.router, prefix=API)
app.include_router(admin.router, prefix=API)
app.include_router(auth.router, prefix=API)
app.include_router(oauth.router, prefix=API)
app.include_router(workspaces.router, prefix=API)
app.include_router(members.router, prefix=API)
app.include_router(invitations.router, prefix=API)
app.include_router(roles.router, prefix=API)
app.include_router(api_keys.router, prefix=API)
app.include_router(jobs.router, prefix=API)
app.include_router(webhooks.router, prefix=API)
app.include_router(notifications.router, prefix=API)
app.include_router(conversations.router, prefix=API)
app.include_router(profiles.router, prefix=API)
app.include_router(audit.router, prefix=API)
app.include_router(storage.router, prefix=API)
app.include_router(ws.router, prefix=API)

# Project extensions (update-path seam, see src/extensions.py): routers serve
# and job specs register here at import time; workflows load in the lifespan.
register_extension_routes(app)
register_extension_jobs()
