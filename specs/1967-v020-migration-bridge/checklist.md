# Checklist: #1967

- [x] CHK001 Is every FR covered by at least one AC? (FR-001..FR-009 map to AC-1..AC-7 in the spec.)
- [x] CHK002 Does every AC appear in a task? (AC-1..AC-7 in T002..T014.)
- [x] CHK003 Is AC-2 measurable? (head count by label plus `make db-check` exit code.)
- [x] CHK004 Does the plan keep the issue Decision: no `alembic_version` edit, no `down_revision` edit, no manual step?
- [x] CHK005 Does the plan state why the demo table is created in the project root and not a sibling revision? (second project head, db-check fails.)
- [x] CHK006 Does the test avoid the real tag and the developer's `dev.db`? (state built in the test; scratch SQLite in `tmp_path`.)
- [x] CHK007 Is the one case the Decision does not reach (databases that recorded `20261201125644`) stated in spec, plan and changelog task?
- [x] CHK008 Is rollback described, including the effect on already upgraded databases?
- [x] CHK009 Are the quality gate commands named with their source? (`make db-check`, `make api-test`, `make api-lint`: Makefile and `.agents/areas/api-domain.md`.)
- [x] CHK010 Is the Postgres coverage gap for the `v0.2.0` upgrade stated?
