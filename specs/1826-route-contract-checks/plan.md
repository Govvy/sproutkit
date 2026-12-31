# Plan: route contract checks (#1826)

Spec: `specs/1826-route-contract-checks/spec.md` (Status: Clarified).
Area context: present and read (`.agents/areas/api-http.md`).
CONV IDs touched: CONV-API-02, CONV-API-03, CONV-API-04, CONV-API-06.
No runtime change (Gate 0: tests for documented conventions). No DECISIONS entry needed:
no Known deviation is added; the conversations allowlist is temporary in-test data
referencing this issue as its follow-up (per spec clarification).

## Approach

One new pytest module, `apps/api/tests/test_route_contract.py`, introspects the live
FastAPI app (`src/main.py`, same `app` fixture pattern as `tests/conftest.py`) and asserts
five properties. Route identity is always `(method, path)` from FastAPI's route objects;
`status_code=None` means the framework default 200. Source checks (header/helper usage,
error responses, datetime serialization) run on each endpoint's function source, so a
failure names the offending method and path and no hardcoded route list exists (FR-009).

Why this shape: the conventions are already stated as greps in CONVENTIONS.md; a pytest
over `app.routes` turns the same checks per-route with named failures, which is exactly
what AC-2/AC-3/AC-4 need. File-level greps cannot name the route; per-route introspection can.

- DELETE must declare 204 (CONV-API-03). Holds today (13 routes, all explicit).
- POST that creates a resource must declare 201 (CONV-API-03). Holds for resource routes;
  every other POST without 201 goes on `ACTION_ALLOWLIST` keyed by `(method, path)` with
  one reason comment each: suspend, reactivate, transfer, accept, decline, redeliver,
  resend variants, token routes (`/auth/login`, `/auth/refresh`, `/auth/oauth/token`,
  2fa login), credential routes (forgot/reset/verify password, 2fa setup/enable/disable,
  change-password, logout), all enumerated programmatically by the build stage.
  `rotate-secret` and job `execute` already declare 201, so they need no entry.
- Any endpoint whose source sets `X-Total-Count` must call `apply_query` (CONV-API-02).
  Granularity is the endpoint function, not the line: `workspaces.py::list_workspaces`
  sets `"1"` in an early API-key branch but calls `apply_query` later in the same function,
  so a line-level check would false-positive. `conversations.py::list_conversations` and
  `list_messages` (GET `/api/v1/conversations`, GET
  `/api/v1/conversations/{conversation_id}/messages`) use `parse_query` with service-layer
  sorting and never call `apply_query` — the Known deviation — so both go on a temporary
  allowlist with a TODO naming #1826 (spec clarification chose allowlist over migration).
- No endpoint builds `JSONResponse` for errors (CONV-API-04; holds: no match in routes today).
- No `isoformat()` in route sources (CONV-API-06; holds: no match in `api/` today).
- Scope is the mounted app: `project/router.py` (demo widgets) sets `X-Total-Count`
  without `apply_query` but is not mounted in `main.py`, so app introspection excludes it.
  If it is ever mounted, the test fails — that is the desired fail-closed behavior.

## Files to change

- `apps/api/tests/test_route_contract.py` (new, only file): the five checks, the two
  allowlists (`ACTION_ALLOWLIST`, temporary conversations entries), synthetic-route
  red-green tests for the check predicates, all keyed by `(method, path)`.
- No runtime, schema, config, or docs changes. `git status` after the change shows one file.

## Data and contract changes

None. Test-only; no public interfaces, schemas, persisted data, config, or dependencies.

## Test plan (tests first, per AC)

1. (AC-1) New suite passes on the branch with both allowlists; passes alongside the full
   API suite (`make api-test`) with no runtime change.
2. (AC-2/AC-3/AC-4) Negative coverage without touching runtime code: the check predicates
   are pure functions over `(method, path, status_code, source)`-shaped doubles, so tests
   feed synthetic routes (DELETE without 204, POST create without 201, header without
   helper) and assert failure naming method and path. No production file is mutated.
3. (AC-5) Read: every allowlist entry is a `(method, path)` tuple and every action POST
   entry has a reason comment.
4. (AC-6) Read: the two conversations entries carry a TODO referencing #1826, or the file
   is gone because the migration landed.
5. Smoke test: `cd apps/api && uv run --extra dev pytest tests/test_route_contract.py -q`
   (boots the real app through the existing `app` fixture); then `make api-lint`.

## Risks

- Allowlist completeness for POST: any missed non-201 action route fails the suite. This
  is fail-closed by design; the build stage enumerates all POST routes programmatically
  rather than hand-listing.
- `status_code=None` (framework default 200) must be normalized before comparison, or every
  default-200 action route misreads.
- Non-APIRoute entries (mounts, static) in `app.routes` must be skipped or the loop crashes.
- An allowlist that outlives its reason becomes permanent: the conversations entries carry
  the #1826 TODO so the follow-up migration stays tracked.

## Rollback

Delete `apps/api/tests/test_route_contract.py`. Nothing else changed, so no migration,
config, or data rollback exists.
