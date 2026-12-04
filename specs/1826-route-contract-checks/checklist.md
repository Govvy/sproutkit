# Checklist: route contract checks (#1826)

- [x] CHK001 Is AC-1 measurable? Yes: `pytest tests/test_route_contract.py -q` green with allowlists, plus `make api-test` green (T001, T007).
- [x] CHK002 Does every FR have a task? FR-001/FR-008→T003, FR-002→T004, FR-003/FR-007→T004+T008, FR-004→T005, FR-005/FR-006→T006, FR-009→T003–T006 (live `app.routes`, no hardcoded list).
- [x] CHK003 Is every AC covered? AC-1→T002–T007, AC-2→T003, AC-3→T004, AC-4→T005, AC-5→T004+T008, AC-6→T005+T008, AC-7→T001+T007.
- [x] CHK004 Are allowlists keyed by `(method, path)`, never index? T004/T005 mandate tuple keys; T008 re-reads them.
- [x] CHK005 Does each action POST entry carry a reason comment? T004 requires it; T008 verifies.
- [x] CHK006 Does the conversations entry reference #1826 as follow-up? T005 mandates the TODO; T008 verifies. No migration task exists (Gate 0: no runtime change, per spec clarification).
- [x] CHK007 Do failures name method and path? T003/T004/T005 assert it via synthetic-route negative tests (FR-008).
- [x] CHK008 Is scope limited to test-only with no runtime change? T007 checks `git status` shows only the new test file.
- [x] CHK009 Does the `X-Total-Count` check avoid the workspaces false positive? Plan mandates endpoint-function granularity (early `"1"` branch + later `apply_query` in one function); T005 implements it.
- [x] CHK010 Is the quality gate named with its source? `make api-test` / `make api-lint` from the root `Makefile` (same commands as `.agents/areas/api-http.md` checks).
