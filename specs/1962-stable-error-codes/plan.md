# Plan: Stable error codes on every error response

Source: `specs/1962-stable-error-codes/spec.md`.

## Approach

1. **Core, `apps/api/src/api/errors.py`.**
   - `ApiError(status_code, detail=None, *, code, headers=None)`: an `HTTPException` subclass. Same positional order as `HTTPException`, so converting a call is renaming the class and adding `code=`; `code` is keyword-only and required, so it is never read as `detail`.
   - `CodedError` (`src/core/errors.py`, so services do not import FastAPI): base for service exceptions; class-level default `code`, optional `code=` at the raise site.
   - `api_error(status, exc)`: maps a `CodedError` to an `ApiError` with its message and code.
   - Handlers: `HTTPException` (statuses that forbid a body, e.g. 204/304, stay empty as in FastAPI's default; otherwise adds `code`: the `ApiError` code, else the `2fa_required` code inside `detail`, else `STATUS_CODES[status]`), `RequestValidationError` (`validation_error`, pydantic list kept), unhandled `Exception` (JSON 500 `internal_error`), and the existing malformed-id 404 (now with `not_found`).
   - `STATUS_CODES` is a fixed table: `HTTPStatus` phrases change between Python versions, and a released code must not change.
2. **Services.** Every domain exception base (`WorkspaceError`, `ConversationError`, `AuthError`, `WebhookError`, `ApiKeyError`, `JobError`, `TwoFactorError`, `OAuthError`, `InvalidQuery`, jobs `ValidationError`) and subclass derives from `CodedError` with a default code. Raise sites with a specific meaning pass `code=`.
3. **Routes.** All 227 `HTTPException` calls become `ApiError(..., code=...)` or `api_error(status, exc)`. No status or `detail` changes. Routes that chose a status by comparing message text compare `exc.code` (or the exception class) instead.
4. **Docs.** `docs/API_ERRORS.md` (every code, status, meaning, and how adopters add codes), CONV-API-04 rewritten, `docs/API_VERSIONING.md` recorded correction.
5. **Enforcement.** `tests/test_error_codes.py`: handler behaviour, adopter compatibility (`HTTPException` still works), no `HTTPException(` in template `src/` outside `src/project/`, every code literal documented.

Adopter compatibility: an adopter's `HTTPException(status, detail)` keeps working and gets a status-derived code. `detail` is unchanged for every route, so existing clients and the web dataProvider are unaffected. `src/project/` is excluded from the enforcement test because adopters own it (`TEMPLATE_PATHS`).

Conventions touched: CONV-API-04 (rewritten), CONV-API-05 (malformed-id 404 gains `code`), CONV-API-07 (recorded correction), CONV-DATA-05 (services still raise domain exceptions).

## Test plan

- AC-1: handler tests for `ApiError`, plain `HTTPException`, 422, 404 route, 405, malformed id, 500; the existing suite exercises every route's error paths through the new handler.
- AC-2: `test_template_raises_no_uncoded_http_exception`.
- AC-3: `2fa_required` test; full suite green with no `detail` assertion changes.
- AC-4: `test_every_code_is_documented`.
- Gate: `make api-lint`, `make api-test`, `make db-check` (unchanged models; run for completeness).

## Risks

- **R-1** A converted site changes `detail` or status by mistake. Mitigation: conversion brief forbids it; diff review; full suite.
- **R-2** Codes chosen now become permanent. Mitigation: naming rules in the spec; review of `docs/API_ERRORS.md` as one list.
- **R-3** The 500 handler hides tracebacks. Starlette's `ServerErrorMiddleware` still re-raises after the response, so logging is unchanged.

## Rollback

Revert the PR. No data change.
