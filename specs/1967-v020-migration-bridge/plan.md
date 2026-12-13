# Plan: Upgrade bridge for databases migrated at v0.2.0 (#1967)

Source: `specs/1967-v020-migration-bridge/spec.md` (Status: Clarified), FR-001..FR-009, AC-1..AC-7.

## Approach

A `v0.2.0` database records two revisions in `alembic_version`: the project root
`20261120132303` and the old template revision `20261122221005` (demo_widgets).
`dev` no longer has `20261122221005`, so Alembic cannot load the revision map for
that database. Two edits restore it:

1. **Bridge on the template branch.** Add `alembic/versions/20261122221005_*.py`
   with `revision = "20261122221005"`, `down_revision = "0020"`, empty
   `upgrade()` and `downgrade()`. It becomes the template head (it was the template
   head in `v0.2.0` too), so `alembic upgrade heads` on a `v0.2.0` database finds
   every recorded revision and has nothing to run on the template branch.
2. **Create `demo_widgets` in the project root revision.** The project root
   `20261120132303` (currently an empty `pass`) gets the demo table and index (the
   body of the current `20261201125644` migration), and `20261201125644` is
   deleted. On a fresh database the root runs and creates the table. On a `v0.2.0`
   database the root is already applied, so it does not run, and the table already
   exists from the old template revision.

Why the table creation goes in the root and not in a sibling revision. A
`down_revision` chain `root -> 20261201125644` makes `20261201125644` the project
head. A project migration chained on the root, as `v0.2.0` instructs, becomes a
second project head, and `make db-check` fails (issue AC-2). The project's
migration must not be edited (issue Decision). A trial of both layouts on SQLite
(a `v0.2.0` database built from the tag, plus a root-chained project migration)
confirmed: the sibling layout ends with three heads, the root layout ends with one
template head and one project head and upgrades both a `v0.2.0` database and an
empty one. The root-with-a-guard variant is not needed, because the root never
runs on a database that has the table.

Considered and rejected: a template-branch revision with a merge or a `depends_on`
link to the project branch (collapses branches, fails db-check check 1); a
documented `alembic stamp` step (violates the owner Decision: no manual step).

Database trial for AC-1: a `v0.2.0` database upgraded on the trial layout ended at
`20261122221005` and `20261120132303` (plus a throwaway project migration in the chained case), with the table untouched.

## Files to change

- `apps/api/alembic/versions/20261122221005_demo_widgets_bridge.py` — new no-op
  revision (id `20261122221005`, parent `0020`, label inherited from `0001`'s
  `template` branch label).
- `apps/api/alembic/project_versions/20261120132303_project_branch_root.py` — create
  `demo_widgets` and `ix_demo_widgets_workspace_id` in `upgrade()`, drop them in
  `downgrade()`; keep `branch_labels = ("project",)` and `depends_on = "0020"`.
- `apps/api/alembic/project_versions/20261201125644_demo_widgets.py` — delete.
- `apps/api/tests/test_alembic_v020_upgrade.py` — new test, see Test plan.
- `apps/api/src/project/__init__.py` — docstring: the demo migration is the project
  root revision, not a separate file (removal text names it).
- `docs/MIGRATIONS.md` — new subsection under "Two branches" (or next to "Release
  squashes"): the no-op bridge revision, why it exists, remove it only with a
  release squash, and the stamp guidance for databases that recorded
  `20261201125644`.
- `CHANGELOG.md` — `[Unreleased]` entry (Changed/Fixed): the demo migration moved
  to the project branch, `v0.2.0` databases and projects upgrade with
  `make api-migrate` alone, and the one-line `alembic stamp` for a database
  created from untagged `dev` that recorded `20261201125644`.
- `specs/1908-extension-area-ownership/*` — not edited.

Confirmed with `ls`/`grep`: the migration files above, `docs/MIGRATIONS.md`,
`CHANGELOG.md` ("## [Unreleased]" is empty), `apps/api/tests/` (flat layout),
`Makefile` targets `api-migrate`, `db-check`, `api-test`.

## Data and contract changes

- Persisted data: no schema change on any upgrade path. A fresh database gets the
  same `demo_widgets` table as today, created by a different revision. Revision id
  `20261201125644` disappears; no release recorded it.
- Revision graph: the template head becomes `20261122221005` (was `0020`); the
  project head stays the root `20261120132303` (was `20261201125644`). `0020` stays
  the root's `depends_on`.
- Public interfaces, config and dependencies: None.
- Ownership: the project root is a project-owned path (`TEMPLATE_PATHS`). Changing it
  is a template change to a file the project owns; an adopter who left the file
  untouched merges it cleanly (stated in the changelog).

## Test plan

Write first, run against current `dev` to see the failure, then implement.

New file `apps/api/tests/test_alembic_v020_upgrade.py` (sync tests; each runs
`alembic` as a subprocess with `DATABASE_URL` pointing at a scratch SQLite file in
`tmp_path`, so `src.settings` loads the scratch URL; alembic is an installed
dependency of the API):

- Helper builds the `v0.2.0` state without the tag: upgrade a scratch database to
  `0020`, create the `demo_widgets` table and index with plain SQL (the `v0.2.0`
  revision body), insert one row, then `alembic stamp 20261122221005
  20261120132303` (the two ids `v0.2.0` records). The ids are constants in the test.
- AC-1/AC-4: upgrade with `alembic upgrade heads`; assert exit 0, `alembic_version`
  holds the template head and the project head, the demo row is still there, the
  table exists once.
- AC-2/AC-5: a second case adds a project migration chained on `20261120132303` in a
  temp directory added to `version_locations` through a temp copy of `alembic.ini`
  (absolute `script_location`); assert `alembic heads` prints exactly one
  `(template)` and one `(project)` head, upgrade exits 0 and the project migration
  is applied.
- AC-3: an empty scratch database upgrades to both heads; `demo_widgets` exists once.
- Run `make db-check` (CI job `db-check`) for AC-2/AC-3 on the real Postgres path;
  it also proves autogenerate is empty with the table in the root.
- AC-5 negative check, once by hand: run the new test on `dev` without the bridge and
  confirm it fails with "Can't locate revision".

One-time manual check against the real tag (AC-1, not committed): extract `v0.2.0`'s
`apps/api` into a temp dir, upgrade a scratch SQLite database with it, then run
`alembic upgrade heads` from the fixed checkout on the same file. Repeat with a
project migration chained on `20261120132303`.

Smoke test: `cd apps/api && uv run alembic upgrade heads` on a scratch database
(the documented `make api-migrate` command) and `make api-test` for the full suite.

Docs (AC-6, AC-7) are checked by reading `CHANGELOG.md` `[Unreleased]` and the new
`docs/MIGRATIONS.md` subsection.

## Risks

- Editing the project-owned root: an adopter who edited the root file gets a merge
  conflict. Low: `make db-new-project` generates it as an empty `pass`, and `v0.2.0`
  tells adopters to chain on it, not edit it.
- A database created from untagged `dev` after #1931 records `20261201125644` and
  fails after this change. No release carries the id. The changelog gives the stamp.
  Not covered by the issue's "no manual step" Decision; stated in the spec.
- The bridge stays until a release squash. Squash docs already require stamping.
- SQLite versus Postgres: trial run was SQLite; `make db-check` runs the Postgres
  upgrade for the fresh path. The `v0.2.0` upgrade on Postgres has no CI coverage
  (the new test is SQLite); the revisions run no DDL on that path, so the dialect
  does not matter.
- The test shells out to `alembic`; it must not touch `apps/api/dev.db` (scratch
  `DATABASE_URL`, `tmp_path` only).

## Rollback

Fix forward only. A revert removes `20261122221005` again and breaks every
database migrated with the fix, and a fresh database would create `demo_widgets`
twice. Once any database has migrated, keep the bridge file and the root body.
