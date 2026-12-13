# Plan: Project-owned paths for web e2e tests and adopter docs (#1966)

Source: `specs/1966-project-owned-e2e-docs/spec.md` (Status: Clarified). No plan-check revise verdict exists.

## Approach

Add two patterns to the ownership manifest, `apps/web/e2e/project/**` and `docs/project/**`. The path-check script reads the manifest line by line, so it needs no code change. Extend its self-test with a change under each path. Ship a `README.md` placeholder in each directory. Add the two paths to the project-owned lists in `docs/UPGRADING.md` section 2 and to one new rule in `docs/product/ADMISSION.md` Gate 2.

The Playwright `testDir` is `./e2e` and its default match is `*.spec.ts` and `*.test.ts` recursively, so a spec under `e2e/project/` runs with no config change. `README.md` is not matched. `apps/web/tsconfig.json` includes `e2e`; a README is not type-checked.

Edits to `docs/UPGRADING.md` and `TEMPLATE_PATHS` are single-line additions in the existing lists, so they merge independently of #1968 (which edits UPGRADING URLs and the `ci.yml` template-paths job).

## Files to change

- `TEMPLATE_PATHS`: add `apps/web/e2e/project/**` and `docs/project/**` after `apps/api/tests/project/**`.
- `scripts/check-template-paths.test.sh`: add a changed file under each new path in the first scenario (before the rename commit and again in the update commit) and assert neither appears in the report.
- `apps/web/e2e/project/README.md`: new; states the directory is project-owned and that `*.spec.ts` files here run in `make web-test-e2e`.
- `docs/project/README.md`: new; states the directory is project-owned.
- `docs/UPGRADING.md`: in section 2, add the two paths to the list of skipped paths (line 98-100).
- `docs/product/ADMISSION.md`: add one Gate 2 checkbox: the change does not edit paths listed in `TEMPLATE_PATHS` (named: the existing project paths plus the two new ones).
- `.agents/areas/infra-ci.md`: not changed (it already names `TEMPLATE_PATHS`).

## Data and contract changes

The `TEMPLATE_PATHS` manifest gains two patterns. No schema, API, dependency or runner config change.

## Test plan

- AC-1, AC-2: extend `scripts/check-template-paths.test.sh` first (red: with the manifest unchanged, the new files leak into the report), then add the manifest lines (green). Run `bash scripts/check-template-paths.test.sh`.
- AC-3: place a temporary passing spec in `apps/web/e2e/project/`, run it with `cd apps/web && timeout 300 npx playwright test e2e/project` and then confirm `make web-test-e2e` lists it; remove the temporary spec afterwards.
- AC-4: `ls` both placeholders.
- AC-5, AC-6: `grep` the two paths in `TEMPLATE_PATHS`, `docs/UPGRADING.md` and `docs/product/ADMISSION.md`.
- Smoke test: `bash scripts/check-template-paths.sh HEAD~1 HEAD` in the worktree prints a report with exit 0.

## Risks

- A temporary spec for AC-3 must not be committed.
- The `make web-test-e2e` command needs the chromium browser from the shared Playwright cache; if it is missing, install with `npx playwright install chromium`.
- The #1968 agent edits nearby lines in `docs/UPGRADING.md`; keep the edit to the one list.

## Rollback

Revert the commit. The manifest, placeholders and docs have no runtime effect.
