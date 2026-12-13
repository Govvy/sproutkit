"""Error responses: a stable `code` on every error body, and malformed ids.

Every error body is `{"detail": ..., "code": "<snake_case>"}`. `detail` keeps
the shape FastAPI gives it (a string, the 422 validation list, or the
`2fa_required` object) so existing clients keep working; `code` is what a
client translates (`errors.<code>` in the web catalogs). The codes the template
raises are listed in docs/API_ERRORS.md.

Template code raises `ApiError(status, detail, code=...)`, or a service raises
a `CodedError` subclass (`src/core/errors.py`) and the route maps it with
`api_error(status, exc)`. A plain `HTTPException(status, detail)` in adopter
code still works and gets the status-derived code from STATUS_CODES.

Malformed ids in StringUUID columns:

Every primary key (and every id-shaped FK column) is a `StringUUID`
(`src/db/base.py`), whose `process_bind_param` calls `uuid.UUID(value)` while
binding. A malformed id from a path, query or body field therefore raises out of
the bind processor inside SQLAlchemy, before any route-level `except` clause can
see it, and surfaces as a 500.

The failure is identifiable without guessing: `StringUUID` raises
`MalformedUUIDError`, SQLAlchemy wraps it in a `StatementError` whose `orig` is
that exception, and no other code raises it. Business logic in `src/services/`
raises bare `ValueError`s (see `notifications.py`, `search_export.py`,
`webhooks.py`) and a real database failure surfaces as a `StatementError` whose
`orig` is a driver error, so both keep reporting as 500s.

Handling it here rather than per route keeps the guard in one place: the bind
happens inside `src/services/*.py`, below each route's `except` clauses, so a
route-level guard around the call cannot observe the exception.

`exc.params` is not used to confirm the value: it is `{'pk_1': ...}` for
`db.get` but `[{}]` for a `select().where(...)`, so the same failure has two
shapes depending on which query style reached it.

Body-sourced ids are validated by pydantic (`UUID` in `schemas/api.py`) and so
never reach this handler. 404 is the status for a path or query id, which
addresses a resource; a malformed value on a write path is a bad request and
belongs to its schema's validation. ponytail: add a bad-request branch per
write field when a write route starts binding an unvalidated id.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.utils import is_body_allowed_for_status_code
from sqlalchemy.exc import StatementError
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.core.errors import CodedError
from src.db.base import MalformedUUIDError

logger = logging.getLogger(__name__)

VALIDATION_ERROR = "validation_error"


class ApiError(HTTPException):
    """An HTTPException with a stable `code`.

    Same positional order as HTTPException, so a call converts by renaming the
    class and adding `code=`; keyword-only so it cannot be read as `detail`.
    """

    def __init__(
        self,
        status_code: int,
        detail: object = None,
        *,
        code: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(status_code, detail, headers=dict(headers) if headers else None)
        self.code = code


def api_error(
    status_code: int, exc: CodedError, *, headers: Mapping[str, str] | None = None
) -> ApiError:
    """Map a service exception to the response, keeping its message and code."""
    return ApiError(status_code, str(exc), code=exc.code, headers=headers)


# Fallback codes for an error raised without one. A fixed table, not
# HTTPStatus phrases: those change between Python versions (413, 422).
STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    410: "gone",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: VALIDATION_ERROR,
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


def status_code_name(status_code: int) -> str:
    return STATUS_CODES.get(status_code, "error")


def error_code(exc: StarletteHTTPException) -> str:
    code = getattr(exc, "code", None)
    if code:
        return code
    # The 2fa challenge predates ApiError and carries its code inside detail.
    if isinstance(exc.detail, dict) and isinstance(exc.detail.get("code"), str):
        return exc.detail["code"]
    return status_code_name(exc.status_code)


def register_error_handlers(app: FastAPI) -> None:
    """Add `code` to every HTTPException and validation error body."""

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        headers = getattr(exc, "headers", None)
        if not is_body_allowed_for_status_code(exc.status_code):
            return Response(status_code=exc.status_code, headers=headers)
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": jsonable_encoder(exc.detail), "code": error_code(exc)},
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": jsonable_encoder(exc.errors()), "code": VALIDATION_ERROR},
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # ServerErrorMiddleware sends this body and then re-raises, so the
        # traceback is still logged and raise_app_exceptions tests still see it.
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "internal server error", "code": "internal_error"},
        )

    register_malformed_id_handler(app)


def is_malformed_uuid_error(exc: StatementError) -> bool:
    """True only for a StringUUID bind failure caused by an unparseable id."""
    return isinstance(getattr(exc, "orig", None), MalformedUUIDError)


def register_malformed_id_handler(app: FastAPI) -> None:
    """Map a malformed StringUUID id to 404, leaving other DB errors as 500."""

    @app.exception_handler(StatementError)
    async def _handle_malformed_id(request: Request, exc: StatementError) -> JSONResponse:
        if not is_malformed_uuid_error(exc):
            raise exc
        # debug: the id is attacker-controlled, so this path is a log-volume risk
        # on an unauthenticated-reachable route. The 404 already carries the
        # signal, so nothing about the raw path is logged.
        logger.debug("malformed id on %s -> 404", request.method)
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "not found", "code": "not_found"},
        )
