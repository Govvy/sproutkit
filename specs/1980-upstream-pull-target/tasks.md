# Tasks: #1980

## Phase 1 - Setup and tests first
- [x] T001 [AC-1] scripts/upstream-pull.test.sh — fixture helpers (template repo with annotated `v0.2`, root and prefix adopter repos, cleanup trap) and argument-validation cases for missing and empty `TAG`
- [x] T002 [AC-2] scripts/upstream-pull.test.sh — dirty-tree case
- [x] T003 [AC-3] scripts/upstream-pull.test.sh — missing `template` remote and unknown tag cases
- [x] T004 [AC-4] scripts/upstream-pull.test.sh — root checkout happy path with stubbed db-check
- [x] T005 [AC-5] scripts/upstream-pull.test.sh — prefix checkout happy path (skip with a message when `git subtree` is missing)
- [x] T006 [AC-6] scripts/upstream-pull.test.sh — conflict case leaves `.template-version` unchanged
- [x] T007 [AC-7] scripts/upstream-pull.test.sh — failing path report skips db-check
- [x] T008 [AC-8] scripts/upstream-pull.test.sh — no push, no extra commit, next steps printed
- [x] T009 [AC-9] scripts/upstream-pull.test.sh — annotated versus lightweight tag give the same tree

## Phase 2 - Implementation
- [x] T010 [AC-1] [AC-2] [AC-3] scripts/upstream-pull.sh — argument, remote, clean-tree and tag checks before any change
- [x] T011 [AC-4] [AC-5] scripts/upstream-pull.sh — root versus prefix detection, merge or squashed subtree pull, unrelated-histories handling
- [x] T012 [AC-6] [AC-4] scripts/upstream-pull.sh — pull failure message, `.template-version` write after success, "nothing to pull" case
- [x] T013 [AC-7] [AC-4] scripts/upstream-pull.sh — path report from the pre-pull commit, then db-check via `UPSTREAM_PULL_DB_CHECK` default
- [x] T014 [AC-8] scripts/upstream-pull.sh — next-steps output, no push or extra commit
- [x] T015 [AC-1] Makefile — `.PHONY` entry, help line, `upstream-pull` target

## Phase 3 - Polish
- [x] T016 [AC-11] docs/UPGRADING.md — preferred path in §2 and §5, manual steps kept
- [x] T017 [AC-10] .github/workflows/ci.yml — run the new test in the existing `template-paths` job
- [x] T018 [AC-11] .agents/areas/infra-ci.md — list the target under entry points
- [x] T019 [AC-1] Smoke test: `make upstream-pull` without `TAG`, `make help`
- [x] T020 [AC-10] Quality gate: `bash scripts/upstream-pull.test.sh`, `bash scripts/check-template-paths.test.sh`, `make db-check`, pre-commit hooks on changed files
