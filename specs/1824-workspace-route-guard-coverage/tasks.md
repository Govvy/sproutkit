# Tasks: #1824 — Per-route permission guard coverage

## Phase 1 — Setup and tests first

- [ ] T001 [AC-7] apps/api/tests/test_roles.py — read `_guarded_permissions` / `test_permission_registry_covers_route_guards` and the `app` fixture in `apps/api/tests/conftest.py`; confirm the dependant-traversal shape to reuse.
- [ ] T002 [P] [AC-5] docs/architecture/CONVENTIONS.md — confirm the three allowlist categories and exact member routes (CONV-AUTH-01 target-scoped, CONV-AUTH-02 deployment-wide, CONV-AUTH-03 Known deviations for jobs.py).
- [ ] T003 [P] [AC-6] apps/api/tests/test_roles.py — measure current totals (all routes / workspace-scoped / guarded) against the 124 / 60 / 60 pins; record any drift for the test.

## Phase 2 — Implementation

- [ ] T004 [AC-1] apps/api/tests/test_roles.py — add the dependant-walk coverage test with the (method, path)-keyed allowlist, reason comments, pinned totals, and method/path/handler failure output.
- [ ] T005 [AC-2] apps/api/tests/test_roles.py — temporary mutation: add an unguarded workspace-scoped route to a guarded router, confirm the test fails naming method, path, and handler; revert.
- [ ] T006 [AC-3] apps/api/tests/test_roles.py — temporary mutation: remove `Depends(require_permission(...))` from one existing route, confirm failure; revert.
- [ ] T007 [AC-4] apps/api/tests/test_roles.py — temporary mutation: add a route at a new path, confirm no allowlist entry covers it; revert.

## Phase 3 — Polish

- [ ] T008 [polish] apps/api/tests/test_roles.py — run the smoke test `cd apps/api && uv run pytest tests/test_roles.py -q --tb=short -p no:cacheprovider`, then the quality gate `make api-lint` and `make api-test` from the repo root; verify the CONV-AUTH-01 check-candidates row in docs/architecture/CONVENTIONS.md is still accurate.
