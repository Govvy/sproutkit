# Tasks: #1968

## Phase 1 - Setup and tests first
- [x] T001 [AC-1] repository root — run `git grep -n "kinged007/sproutkit" -- . ':!specs/1968-template-url-fix'` and record the four file hits (the 1968 spec files name the old slug and are excluded) as the failing baseline
- [x] T002 [AC-7] scripts/check-template-paths.test.sh — run it before editing and record that it passes

## Phase 2 - Implementation
- [x] T003 [P] [AC-3] [AC-4] [AC-5] .github/workflows/ci.yml — change the slug to `kinged007/saas-template` in the `continue-on-error` expression, the origin case pattern (exact slug: `*kinged007/saas-template.git|*kinged007/saas-template`) and the template remote URL
- [x] T004 [P] [AC-1] [AC-2] docs/UPGRADING.md — change the clone URL (section 1), the remote URL (section 1) and the subtree remote URL to `https://github.com/kinged007/saas-template.git`
- [x] T005 [AC-6] docs/UPGRADING.md — remove the last row of the section 6 table (repository URL and GitHub redirect)
- [x] T006 [P] [AC-1] docs/product/UPDATE-PATH.md — change the `gh api repos/...` slug in the reproduction block
- [x] T007 [P] [AC-1] specs/1911-sproutkit-rebrand/spec.md — reword the sentence that names the new slug

## Phase 3 - Polish
- [x] T008 [AC-1] repository root — `git grep -n "kinged007/sproutkit" -- . ':!specs/1968-template-url-fix'` returns nothing
- [x] T009 [AC-2] docs/UPGRADING.md — run `git ls-remote --tags` against the documented URL and confirm it succeeds
- [x] T010 [AC-3] [AC-4] [AC-5] .github/workflows/ci.yml — load the workflow with a YAML parser and re-read the template-paths job
- [x] T011 [AC-7] scripts/check-template-paths.test.sh — run it after the edits (smoke test)
- [x] T012 [AC-6] docs/UPGRADING.md — read section 6 and confirm no text implies a slug rename
- [x] T013 polish — run the CI-defined checks that apply to docs and workflow files (`pre-commit run --files <changed files>` if available) and `git diff` review
