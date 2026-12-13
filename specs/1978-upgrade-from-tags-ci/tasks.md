# Tasks: #1978

## Phase 1 - Setup and tests first

- [x] T001 [P] [AC-5] scripts/upgrade-tags.txt — add the supported tags `v0.2.0` and `v0.3.0` with a header comment on the format
- [x] T002 [P] [AC-6] scripts/upgrade-check.test.sh — self-test: an empty list and an unresolvable tag both exit non-zero, the tag is named, no database starts
- [x] T003 [AC-1] Makefile — add the `upgrade-check` target, its `.PHONY` entry and a `help` line

## Phase 2 - Implementation

- [x] T004 [AC-5] [AC-6] scripts/upgrade-check.sh — read the tag list (`UPGRADE_TAGS_FILE` override), fail on an empty list or an unresolvable tag naming it
- [x] T005 [AC-1] scripts/upgrade-check.sh — per tag: extract the tag's `apps/api`, build a database in a fresh scratch `EMBEDDED_DB_DIR` with the tag's own alembic
- [x] T006 [AC-3] scripts/upgrade-check.sh — seed one `workspaces` row and one `demo_widgets` row before the upgrade
- [x] T007 [AC-4] scripts/upgrade-check.sh — write a no-op project migration chained on the tag's project head into the current `project_versions/`
- [x] T008 [AC-1] scripts/upgrade-check.sh — run `make api-migrate` from the current tree and fail on a non-zero exit
- [x] T009 [AC-3] [AC-4] scripts/upgrade-check.sh — assert the chained revision is recorded, one template head and one project head, and both seeded rows unchanged
- [x] T010 [AC-2] scripts/upgrade-check.sh — remove the chained migration, `alembic check` per tag; `make db-check` once after the last tag
- [x] T011 [AC-7] scripts/upgrade-check.sh — `trap` cleanup of the chained migration, temp trees and scratch databases on every exit; continue to the next tag after a failure and exit non-zero at the end
- [x] T012 [AC-1] [AC-10] .github/workflows/ci.yml — add job `upgrade-check` gated on the template repository, with full-history tag checkout, uv setup, self-test and `make upgrade-check`

## Phase 3 - Polish

- [x] T013 [P] [AC-8] docs/UPGRADING.md — release step: add the new tag to `scripts/upgrade-tags.txt`
- [x] T014 [P] [AC-9] docs/FLEET.md — row in "Jobs in `ci.yml`"
- [x] T015 [P] [AC-9] docs/architecture/CI-CD.md — row in the checks table
- [x] T016 [P] [AC-9] .agents/areas/infra-ci.md — add the job to the `ci.yml` entry point line
- [x] T017 [AC-7] scripts/upgrade-check.sh — negative runs: broken bridge in a scratch copy fails; after every run no stray migration or temp directory remains
- [x] T018 [AC-1] Makefile — smoke test: `make upgrade-check` and `bash scripts/upgrade-check.test.sh` exit 0
- [x] T019 [AC-2] scripts/upgrade-check.sh — quality gate: `make api-lint`, `make db-check`, `bash scripts/db-check.test.sh`, trailing-newline check on new `*.sh` and `*.md`
