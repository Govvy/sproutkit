# Plan: CI upgrade test from each supported previous release tag to HEAD

**Issue**: #1978  **Spec**: `specs/1978-upgrade-from-tags-ci/spec.md`

## Approach

One shell script, `scripts/upgrade-check.sh`, run by `make upgrade-check` and by a new `ci.yml` job. It follows the shape of `scripts/db-check.sh` (scratch `EMBEDDED_DB_DIR`, `trap` cleanup, embedded Postgres, `uv run alembic`).

The list of supported tags is `scripts/upgrade-tags.txt`: one tag per line, `#` comments and blank lines ignored. Only this file names tags (initial content `v0.2.0`, `v0.3.0`).

For each tag the script:
1. Fails if the list has no tag, or if `git rev-parse --verify <tag>^{commit}` fails (names the tag).
2. Extracts the tag's `apps/api` with `git archive` into a temp directory. The old tree supplies the old `alembic.ini`, `env.py` and revision files. Alembic runs from the old tree with the current checkout's virtualenv (`UV_PROJECT_ENVIRONMENT`, `uv run --no-sync`), so no per-tag dependency install is needed. This was tried by hand for `v0.2.0` against the current tree and worked.
3. Uses a fresh scratch `EMBEDDED_DB_DIR`, runs `alembic upgrade heads` from the old tree, then seeds one row into `workspaces` (template table) and one into `demo_widgets` (project table, created by the project root of both tags) with a short Python snippet through the API's own settings URL and asyncpg.
4. Reads the tag's project head from `alembic heads` in the old tree (the line labelled `(project)`) and writes a no-op project migration chained on it into the current `apps/api/alembic/project_versions/`. A `trap` removes the file on every exit.
5. Runs `make api-migrate` from the current tree.
6. Asserts: `alembic check` reports no drift on the upgraded database; the chained revision is in `alembic_version`; `alembic heads` in the current tree reports one `(template)` and one `(project)` head; both seeded rows read back with the seeded values.
7. Removes the chained migration. `alembic check` has already run against the upgraded database (step 6). After the last tag the script runs `make db-check` once on the unmodified tree (its own scratch DB).

A failure on one tag is recorded and the loop continues; the script exits non-zero at the end and prints which tags failed.

`scripts/upgrade-check.test.sh` runs the real script with `UPGRADE_TAGS_FILE` pointing at an empty list and at a list with an unresolvable tag, and asserts it exits non-zero with the tag named, before any database starts. It follows `scripts/db-check.test.sh`.

CI: a job `upgrade-check` in `ci.yml` with `if: github.repository == 'kinged007/saas-template'`, `timeout-minutes: 20`, a checkout with `fetch-depth: 0` and `fetch-tags: true` (as `template-paths`), `setup-uv`, `uv sync --extra dev`, the self-test, then `make upgrade-check`.

## Files to change

- `scripts/upgrade-check.sh` (new): the script above.
- `scripts/upgrade-tags.txt` (new): supported tags.
- `scripts/upgrade-check.test.sh` (new): self-test of tag validation.
- `Makefile`: `upgrade-check` target, `.PHONY` entry and a `help` line.
- `.github/workflows/ci.yml`: job `upgrade-check`.
- `docs/UPGRADING.md`: release step "add the new tag to `scripts/upgrade-tags.txt`".
- `docs/FLEET.md`: row in "Jobs in `ci.yml`".
- `docs/architecture/CI-CD.md`: row in the checks table.
- `.agents/areas/infra-ci.md`: add the job to the `ci.yml` entry-point line (area context stays accurate).

## Data and contract changes

None for the application. New repository interface: `scripts/upgrade-tags.txt` (format above) and `make upgrade-check`. No new dependency: `git`, `tar`, `uv`, and `asyncpg` already in the API environment.

## Test plan

Tests first, per AC:
- AC-6 and the empty-list edge case: `scripts/upgrade-check.test.sh` (empty list fails; unresolvable tag fails and is named).
- AC-1 to AC-5, AC-7: the script itself is the check; run `make upgrade-check` locally with the real list and confirm exit 0. Negative runs on a scratch copy: (a) a list holding a tag whose chain the current tree cannot resolve (simulate by deleting the bridge revision from the scratch tree) must exit non-zero; (b) after any run `git status --short` shows no stray migration and no `saas-upgrade-*` temp directory remains.
- AC-5: `grep -rn 'v0\.2\.0' scripts .github Makefile` shows the tag only in `scripts/upgrade-tags.txt`.
- AC-8, AC-9, AC-10: read the docs and the `if:` condition.
- Smoke test: `make upgrade-check` is the smallest real run of the artifact (migration chain of a real tag against the current tree); also `bash scripts/upgrade-check.test.sh`.

## Risks

- Seeding assumes `workspaces` and `demo_widgets` in every listed tag. A later release that drops `demo_widgets` fails the job until the seed row moves to a table that exists in all tags. The spec treats this as a failure to fix, not a skip.
- The old tree runs with the current dependencies. A tag whose `env.py` imports something removed from the current environment fails; that is a real upgrade-path signal but can also be a tooling false positive. Failure messages name the tag and the phase (`building old database` or `upgrade to HEAD`) and print the alembic output; the script blanks `DATABASE_URL` and `USE_SQLITE` so local settings cannot redirect it.
- Wall time: one embedded Postgres start and two migrations per tag. Two tags is acceptable for CI; the list grows by one per release.
- `fetch-tags` in CI must provide the tags; a shallow checkout without them fails with the tag named (AC-6), which is the intended behaviour.

## Rollback

Remove the `upgrade-check` job from `ci.yml`, then delete the three scripts, the Makefile target and the doc rows. Nothing else depends on them. If the job is red for a tooling reason, set its `if:` to `false` while fixing.
