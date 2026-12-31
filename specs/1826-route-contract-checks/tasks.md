# Tasks: route contract checks (#1826)

## Phase 1: Setup and tests first

- [ ] T001 [P] [AC-7] Baseline: run neighboring tests `cd apps/api && uv run --extra dev pytest tests/test_crud.py tests/test_uuid_ids.py -q` and `make api-lint` — record green before change
- [ ] T002 [P] [AC-1] Probe (scratch, not committed): list `(method, path, status_code)` for all APIRoutes from `apps/api/src/main.py` app — confirm DELETE set, POST-without-201 set, and `X-Total-Count` endpoint set match plan.md

## Phase 2: Implementation

- [ ] T003 [AC-1, AC-2] `apps/api/tests/test_route_contract.py` — DELETE-must-declare-204 check over `app.routes`, failure names method and path, plus synthetic-route negative test
- [ ] T004 [AC-1, AC-3, AC-5] `apps/api/tests/test_route_contract.py` — POST-create-must-declare-201 check with `ACTION_ALLOWLIST` keyed by `(method, path)`, one reason comment per entry, plus synthetic-route negative test
- [ ] T005 [AC-1, AC-4, AC-6] `apps/api/tests/test_route_contract.py` — `X-Total-Count`-requires-`apply_query` check at endpoint-function granularity with temporary conversations allowlist (2 entries) carrying TODO referencing #1826, plus synthetic-route negative test
- [ ] T006 [AC-1] `apps/api/tests/test_route_contract.py` — no-`JSONResponse`-for-errors and no-`isoformat()` checks over route sources

## Phase 3: Polish

- [ ] T007 [AC-7] Quality gate: `make api-test` (full suite) and `make api-lint` pass; `git status --short` shows only `apps/api/tests/test_route_contract.py`
- [ ] T008 [AC-5, AC-6] Read-through: every allowlist entry keyed by `(method, path)`, every action entry has a reason comment, conversations entries carry the #1826 TODO
