# Feature Specification: CI upgrade test from each supported previous release tag to HEAD

**Issue**: #1978  **Status**: Clarified  **Areas**: area:infra-ci

## User Scenarios and Testing

### User Story 1 - A previous release's database upgrades to HEAD (Priority: P1)

A maintainer changes migrations or the Alembic setup. CI builds a database from
the migration chain of each supported previous release tag, then upgrades it to
the current tree with `make api-migrate` alone. An upgrade failure that adopters
would hit (a moved or removed revision, an unresolvable parent, a failing
migration) fails the CI job before release.

**Independent test**: Run the job on the current tree with the tag list holding `v0.2.0`; it passes. Make a template revision that `v0.2.0` records unresolvable in a scratch copy; the job fails.
**Acceptance scenarios**:
1. Given a database built from the `v0.2.0` migration chain, When `make api-migrate` runs on the current tree, Then it exits 0.
2. Given the upgraded database, When `make db-check` runs on the current tree, Then it passes.
3. Given a tag that is listed but cannot be resolved in the checkout, When the job runs, Then it fails instead of skipping that tag.

### User Story 2 - Data in template and project tables survives (Priority: P1)

Before the upgrade the job writes one row into a template-owned table and one
row into a project-owned table of the old database. After the upgrade both rows
are still present with the same content.

**Independent test**: Seed both rows, upgrade, read both rows back.
**Acceptance scenarios**: 1. Given one row in a template table and one in a project table, When the upgrade finishes, Then both rows are readable and unchanged. 2. Given a migration that drops or rewrites either table, When the job runs, Then it fails.

### User Story 3 - A project migration chained on the old project root still applies (Priority: P1)

A project that followed an earlier release added its own migration chained on
that release's project branch head. The job adds such a migration to the
current tree for the run and upgrades. It applies, and the history still has
one template head and one project head.

**Independent test**: Add a project migration whose parent is the tag's project head, upgrade, check the recorded revisions and heads.
**Acceptance scenarios**: 1. Given a project migration chained on the tag's project head, When `make api-migrate` runs, Then the migration is recorded as applied. 2. Given that state, When `alembic heads` runs, Then it reports exactly one template head and one project head.

### User Story 4 - Adding a release to the supported list is one edit (Priority: P2)

At each release the maintainer adds the new tag to one list. The job picks it
up with no workflow edit. `docs/UPGRADING.md` tells the maintainer to do this.

**Independent test**: Add a tag to the list in a scratch copy; the job runs for it.
**Acceptance scenarios**: 1. Given the list holds two tags, When the job runs, Then it upgrades a database from each. 2. Given the upgrade docs, When the release steps are read, Then they say to add the new tag to the list.

### User Story 5 - The job is documented where CI checks are listed (Priority: P3)

A maintainer finds the job, what it runs and how to run it locally in the CI docs.

**Independent test**: Read the CI check tables.
**Acceptance scenarios**: 1. Given the fleet and CI documentation, When the job tables are read, Then the job is listed with what it verifies and the local command.

## Requirements

- **FR-001**: The CI MUST contain a job that, for each tag in the supported-tags list, builds a database from that tag's migration chain, upgrades it to the current tree with `make api-migrate`, and fails on any error.
- **FR-002**: The job MUST run `make db-check` against the current tree after each upgrade.
- **FR-003**: Before the upgrade the job MUST write at least one row to a template-owned table and one row to a project-owned table, and after it MUST assert both rows are present and unchanged.
- **FR-004**: For each tag the job MUST add a project migration chained on that tag's project branch head to the current tree, upgrade, and assert that it is recorded as applied and that the history has exactly one template head and one project head.
- **FR-005**: The supported previous tags MUST be listed in one place in the repository. The job MUST read that list and MUST NOT repeat the tag names.
- **FR-006**: The initial list MUST contain `v0.2.0`.
- **FR-007**: A tag in the list that is missing from the checkout MUST fail the job.
- **FR-008**: The temporary project migration, the scratch databases and any started database process MUST be removed or stopped when the job ends, on success and on failure.
- **FR-009**: `docs/UPGRADING.md` MUST say to add the new release tag to the list at each release.
- **FR-010**: The job MUST be listed, with what it verifies and how to run it locally, in `docs/FLEET.md` and in the CI check table of the architecture docs.
- **FR-011**: The job MUST NOT run in a repository created from the template, where the template's tags are not guaranteed to exist.

## Acceptance Criteria

- **AC-1**: CI upgrades a database built from the `v0.2.0` migration chain to the current tree with `make api-migrate` alone, and the job fails when the command exits non-zero. (covers FR-001, FR-006)
- **AC-2**: After each upgrade the job runs `make db-check` and the job fails when it exits non-zero. (covers FR-002)
- **AC-3**: The job reads one row back from a template table and one from a project table after the upgrade, and fails if either is missing or changed. (covers FR-003)
- **AC-4**: The job adds a project migration chained on the tag's project head, upgrades, and fails unless that migration is recorded as applied and `alembic heads` lists exactly one template head and one project head. (covers FR-004)
- **AC-5**: The tag names appear in exactly one file in the repository outside docs and the changelog, and adding a tag to that file makes the job upgrade a database from it with no other edit. (covers FR-005)
- **AC-6**: A listed tag that does not resolve makes the job fail with a message naming the tag. (covers FR-007)
- **AC-7**: After a run, whether it passed or failed, the working tree has no leftover project migration, and no scratch database directory or database process started by the job remains. (covers FR-008)
- **AC-8**: `docs/UPGRADING.md` says to add the new tag to the supported-tags list at each release. (covers FR-009)
- **AC-9**: The job appears in the job table of `docs/FLEET.md` and in the check table of the CI architecture page, each with what it verifies and the local command. (covers FR-010)
- **AC-10**: In a repository other than the template repository the job is skipped by its condition and does not fail the workflow. (covers FR-011)

## Edge Cases

- A tag whose project branch head is not its root: the chained migration uses the tag's head, not a fixed revision id.
- A tag older than a table used for seeding: the seeded tables must exist in every listed tag; adding a tag where they do not is a job failure to fix, not a skip.
- Two listed tags: each runs on its own fresh database; one failing tag does not hide the other (both results are reported).
- Concurrent runs on one runner: scratch databases must not share a directory.
- An empty list or comment-only lines: the job fails, since it would otherwise pass without testing anything.
- Alembic runs for the old chain on the old tag's own migration files; the job must not mix the old files into the current tree.

## Out of Scope

- Downgrades.
- Application-level tests against an upgraded database beyond the two seeded rows.
- NATS stream, config-path and Helm moves described in `docs/UPGRADING.md` sections 6 and 7.
- Changes to migrations, to `make api-migrate` or to `make db-check`.
- Running in derived repositories.
- Marking the job as a required check in branch protection.

## Clarifications

- Q: Where does the single list of supported tags live, and what does it hold? -> A: One plain-text file in the repository, one tag per line, read by the job; the workflow and the test script hold no tag names. The initial content is `v0.2.0` and `v0.3.0`: `v0.2.0` is required by the issue, and `v0.3.0` is the latest published release, which this change would otherwise leave outside the list (the issue says to add each new tag at release). (chosen by agent; sources: issue body "Scope" and AC-3, `CHANGELOG.md`, `git tag`)
- Q: How is the project migration chained on the old project root obtained? -> A: The old project root revision ships in each tag's own migration files. The job adds one throwaway no-op project migration to the current tree whose parent is the project head of the tag's chain, removes it afterwards, and asserts it is recorded. This mirrors an adopter's migration and the existing sqlite test for the `v0.2.0` bridge. (chosen by agent; sources: issue body AC-2, `docs/MIGRATIONS.md` "The v0.2.0 bridge revision", issue #1967 spec)
- Q: Which database does the job use? -> A: The default database of `make api-migrate`, the embedded Postgres in a scratch directory, because the issue requires `make api-migrate` alone and `scripts/db-check.sh` uses the same scratch-directory approach. The old chain is applied with the old tag's own migration files against the same database. (chosen by agent; sources: issue body "Scope", `docs/MIGRATIONS.md`, `.agents/areas/infra-ci.md`)
- Q: Where is the job documented? -> A: `docs/FLEET.md` ("Jobs in `ci.yml`" table) and `docs/architecture/CI-CD.md` ("Checks" table), because both list every job in `ci.yml`. (chosen by agent; sources: issue body AC-4, `.agents/areas/infra-ci.md`)
- Q: Does the job run in derived repositories? -> A: No. It is gated on the template repository name, as the `template-paths` job already gates on it, because tags are guaranteed only there. (chosen by agent; sources: `docs/UPGRADING.md` section 1, existing `ci.yml` precedent, `docs/product/UPDATE-PATH.md`)
