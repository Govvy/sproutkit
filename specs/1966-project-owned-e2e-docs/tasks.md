# Tasks: Project-owned paths for web e2e tests and adopter docs (#1966)

Spec: `specs/1966-project-owned-e2e-docs/spec.md`. Plan: `plan.md` in the same directory.

## Phase 1 - Setup and tests first

- [x] T001 [AC-2] scripts/check-template-paths.test.sh — add changed files under `apps/web/e2e/project/` and `docs/project/` to the first scenario and assert neither is reported; run it and confirm it fails before the manifest change
- [x] T002 [P] [AC-3] apps/web/e2e/project/ — record the baseline: the directory does not exist, then add a temporary passing `*.spec.ts` for T008 (not committed)

## Phase 2 - Implementation

- [x] T003 [AC-1] TEMPLATE_PATHS — add `apps/web/e2e/project/**` and `docs/project/**`
- [x] T004 [P] [AC-4] apps/web/e2e/project/README.md — placeholder stating the directory is project-owned
- [x] T005 [P] [AC-4] docs/project/README.md — placeholder stating the directory is project-owned
- [x] T006 [P] [AC-5] docs/UPGRADING.md — add both paths to the skipped-paths list in section 2
- [x] T007 [P] [AC-5] docs/product/ADMISSION.md — add the Gate 2 rule naming the project-owned paths

## Phase 3 - Polish

- [x] T008 [AC-3] apps/web/e2e/project/ — run the temporary spec through `make web-test-e2e` (no config change), then delete it
- [x] T009 [AC-1] scripts/check-template-paths.sh — run the self-test (green) and the smoke run `bash scripts/check-template-paths.sh HEAD~1 HEAD`
- [x] T010 [AC-6] TEMPLATE_PATHS — compare the project-owned path lists in the manifest, UPGRADING section 2 and ADMISSION Gate 2
- [x] T011 [AC-6] repo — `git status --short` and `git diff` review; confirm no temporary spec is staged
