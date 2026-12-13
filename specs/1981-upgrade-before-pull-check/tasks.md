# Tasks: #1981

## Phase 1: Setup and tests first

- [x] T001 [AC-5] scripts/release-notes.test.sh — add `TEMPLATE_PATHS` and `CHANGELOG.md` to the `init` commit (before the `base` tag; the lone `git revert base` still targets the seed commit) so existing ranges keep an unchanged path list; assert empty stderr and stdout starting with `## Slices`; existing assertions still pass
- [x] T002 [AC-2] scripts/release-notes.test.sh — failing test: added pattern, no CHANGELOG line, expect non-zero exit and the pattern named
- [x] T003 [P] [AC-3] scripts/release-notes.test.sh — failing test: removed pattern, no CHANGELOG line, expect non-zero exit
- [x] T004 [AC-4] scripts/release-notes.test.sh — test: changed patterns all mentioned in added CHANGELOG lines, expect exit 0 and the usual report
- [x] T005 [AC-6] scripts/release-notes.test.sh — edge cases: comment-only edit passes, mention only at BASE fails, partial mention names only the missing pattern, glob characters match literally, missing `TEMPLATE_PATHS` at BASE (exit 1, names every HEAD pattern) and at HEAD (exit 1, names every BASE pattern), comment-only `TEMPLATE_PATHS`, HEAD behind BASE passes; update the final PASS line

## Phase 2: Implementation

- [x] T006 [AC-2] scripts/release-notes.sh — read `TEMPLATE_PATHS` at BASE and HEAD, compute added and removed patterns (ignore blanks and comments)
- [x] T007 [AC-2] scripts/release-notes.sh — read lines added to `CHANGELOG.md` in `BASE..HEAD`, fail with exit 1 and a message naming each unmentioned pattern before the report prints
- [x] T008 [AC-5] scripts/release-notes.sh — skip the check when the path list is unchanged; update the header comment (usage and exit codes)
- [x] T009 [P] [AC-1] docs/UPGRADING.md — section 7: add step 1 "before you pull" naming `apps/api/tests/project/**`, `apps/web/e2e/project/**`, `docs/project/**` and what to move, placed before the merge step
- [x] T010 [AC-7] docs/UPGRADING.md — section 7: renumber all steps in execution order, name the section 6 rows and sections 2 to 4 steps where they run, remove the old step 6 duplicate
- [x] T011 [AC-8] docs/UPGRADING.md — add the per-release section convention (before-you-pull, merge, numbered steps, cross-references by section and step)

## Phase 3: Polish

- [x] T012 [P] [AC-8] docs/FLEET.md — describe the path-list check in the `scripts/release-notes.sh` row and the release-notes enforcement row
- [x] T013 [P] [AC-9] CHANGELOG.md — name `apps/api/tests/project/**` in the `[0.3.0]` Added entry; add the `[Unreleased]` maintainer-tooling entry (check plus section 7 reorder; no adopter action)
- [x] T014 [AC-6] scripts/release-notes.test.sh — run `bash scripts/release-notes.test.sh`
- [x] T015 [AC-4] Makefile — smoke test `make -n release-notes BASE=main HEAD=dev` and `make release-notes BASE=v0.2.0 HEAD=HEAD`; the first (dry run) exits 0; the second exits 1 until T013 lands, then exits 0
- [x] T016 [AC-8] docs — quality gate: `git diff` review, trailing newline check on changed `.sh` and `.md` files (CI job `trailing-newline`), `bash scripts/check-label-contract.sh`
