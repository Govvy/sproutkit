# Tasks: #1962 stable error codes

Spec: `specs/1962-stable-error-codes/spec.md`.

## Phase 1 — Tests first

- [x] T001 [AC-1, AC-2, AC-3, AC-4] apps/api/tests/test_error_codes.py — handler behaviour, adopter compatibility, `2fa_required`, enforcement and documentation tests.

## Phase 2 — Implementation

- [x] T002 [AC-1] apps/api/src/api/errors.py — `ApiError`, `CodedError`, `api_error`, `STATUS_CODES`, handlers; apps/api/src/main.py registers them.
- [x] T003 [AC-1] apps/api/src/services/*.py, src/api/crud.py, src/jobs/registry.py — domain exceptions derive from `CodedError`; specific `code=` at raise sites.
- [x] T004 [AC-1, AC-2] apps/api/src/api/deps.py, routes/*.py, core/security/*.py, services/profiles.py, profile_helpers.py, search_export.py — 227 `HTTPException` calls to `ApiError` / `api_error`, status and `detail` unchanged (AST comparison against `origin/dev`).

## Phase 3 — Polish

- [x] T005 [AC-4] docs/API_ERRORS.md — code list.
- [x] T006 [polish] docs/architecture/CONVENTIONS.md (CONV-API-04), docs/API_VERSIONING.md (recorded correction).
- [x] T007 [polish] `make api-lint`, `make api-test`, `make db-check`.
