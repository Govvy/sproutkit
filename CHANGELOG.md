# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.1] - 2026-12-11

Upgrade-hardening release. A project on `v0.3.0` takes this tag with
`make upstream-pull TAG=v0.3.1` or the manual steps in `docs/UPGRADING.md`
section 2. No adopter action is required for a project that follows the
template migration rule below. Each adopter action is marked "Action".

### Added

- `make upstream-pull TAG=vX.Y.Z` takes a template release into a root checkout
  (merge) or a prefix checkout (squashed subtree pull), records the tag in
  `.template-version`, runs the path report and then `make db-check`. It never
  pushes. `docs/UPGRADING.md` names it as the preferred path and keeps the
  manual steps. No adopter action; use it if you want (#1983).
- `make upgrade-check` and the CI job `upgrade-check` upgrade each tag listed in
  `scripts/upgrade-tags.txt` (`v0.2.0`, `v0.3.0`) to the current tree with
  `make api-migrate` and assert the result. The job runs only in the template
  repository. Maintainer tooling only; no adopter action (#1985).

### Changed

- `make db-check` fails when a template migration in `apps/api/alembic/versions/`
  depends on a project migration (`down_revision` or `depends_on` names a
  revision in `apps/api/alembic/project_versions/`). Before, this passed with two
  heads left. A project migration that depends on a template migration still
  passes. Action: if a template-side revision of your project depends on a
  project revision, `make db-check` now fails; move that revision to
  `apps/api/alembic/project_versions/` or remove the dependency (#1982).
- `make release-notes` fails when `TEMPLATE_PATHS` gains or loses a pattern in
  the range and `CHANGELOG.md` has no added line naming it, so a promotion
  cannot change the project-owned paths silently. `docs/UPGRADING.md` section 7
  is one ordered list that starts with a before-you-pull step. Maintainer
  tooling and docs only; no adopter action (#1981, #1984).

## [0.3.0] - 2026-12-09

Third template release. A project seeded from `v0.2.0` takes this tag by
following `docs/UPGRADING.md` section 2 and then section 7, which includes the
section 6 steps. Each adopter action is marked "Action" below.

### Added

- Project-owned paths `apps/api/tests/project/**`, `apps/web/e2e/project/**`
  and `docs/project/**`: put your own API tests, web e2e specs and docs there
  and template updates do not touch them (#1973).
- Adopter events on NATS: a subject can have several handlers, each with its own
  durable consumer (#1975). Action: before the first start of the new API
  build, drain and delete the old NATS stream (`SAAS_TEMPLATE`, or a work-queue
  `SPROUTKIT`) as described in `docs/UPGRADING.md` section 6.
- The product name is configurable through `APP_NAME` (API) and `VITE_APP_NAME`
  (web). Defaults are `sproutkit-api` and `SproutKit` (#1958).
- `make release-candidate SHA=<sha>` for a local click-through of a promotion
  candidate; it does not push, merge or tag (#1941).
- `docs/UPGRADING.md` documents the conflict rule for the first template sync
  (#1953), importing and updating as a git subtree (#1924), and the one-time
  rename moves (#1938).
- `docs/FLEET.md` documents the host-enforced branch model (#1937).

### Changed

- The template is rebranded from `saas-template` to SproutKit (#1911, #1938).
  Action: follow `docs/UPGRADING.md` section 7, which includes the
  one-time moves of section 6. The app reads and writes only the new names, so
  local data looks missing until it is moved:
  - Embedded Postgres data `~/.local/share/saas-template/pgdata` moves to
    `~/.local/share/sproutkit/pgdata`; the config file
    `~/.config/saas-template/.env` moves to `~/.config/sproutkit/.env`.
  - The database and role `saas_template` are renamed to `sproutkit`.
  - Compose volumes `saas-template_saas_template_pg` and
    `saas-template_saas_template_nats` move to `sproutkit_sproutkit_pg` and
    `sproutkit_sproutkit_nats`.
  - The NATS stream `SAAS_TEMPLATE` becomes `SPROUTKIT` (drain first, see
    #1975 above).
  - The Helm chart `infra/helm/saas-template` becomes `infra/helm/sproutkit`;
    delete the old workloads before `helm upgrade`.
  - Packages are renamed `sproutkit-api` and `sproutkit-web`; run
    `make api-install` and `make web-install`. Update an `APP_NAME` override.
- The demo extension is removable in one step: the `demo_widgets` migration
  moves to the project Alembic branch, and a derived project fully owns
  `apps/api/src/project/` (#1931). `TEMPLATE_PATHS` and the docs match.
- Project migrations generate portably: `make db-new-project` labels only the
  root, and `StringUUID` and `now()` render as `sa.Uuid()` and
  `sa.func.now()` for unedited SQLite and Postgres upgrades (#1933). Template
  branch migrations render portably as well (#1936).
- `scripts/check-template-paths.sh` is prefix-aware, so an update is reported
  correctly when the template is imported as a git subtree (#1924).
- The API pins Python 3.12 in `apps/api/.python-version`, so `uv sync` picks
  3.12 on machines whose default Python is newer (#1954). Run `make api-install`
  again.
- The web image and CI build on Node 24, read from `.nvmrc` (#1955).
- The web app and API ask search engines not to index them by default: robots
  meta tag, `robots.txt`, and an `X-Robots-Tag` header on nginx and API
  responses (#1956).
- The template URL in `docs/UPGRADING.md` points to `kinged007/saas-template`,
  and the template-paths CI self-test runs in the template repo (#1971).
- Maintainer tooling only, no adopter action: `make help` points the
  `label-contract` target at `docs/FLEET.md` (#1925), source-guard retargets a
  PR only on a violation (#1932), the merge queue uses the newest check run per
  name (#1939), fleet docs count only non-backlog PRs toward WIP (#1943),
  D-09 localisation is recorded as plumbing (#1935).
- Test-only, no runtime change: guard-coverage accepts externally registered
  permissions (#1940) and narrows its blanket `except` to
  `ModuleNotFoundError` (#1947); the API test suite no longer reads the
  developer's `.env` files (#1960).

### Fixed

- Workspace settings tabs added with `workspaceSettings.register()` open their
  own page (#1972). Action: add `import "./workspaceSettings";` to
  `apps/web/src/project/index.ts` once; see `docs/UPGRADING.md` section 4.
- Databases migrated at `v0.2.0` upgrade with `make api-migrate` alone (#1974). #1931
  moved the `demo_widgets` migration off the template branch, so the revision
  `20261122221005` that a `v0.2.0` database records no longer existed. The
  template branch keeps it as a no-op revision
  (`apps/api/alembic/versions/20261122221005_demo_widgets_bridge.py`), and the
  `demo_widgets` table is created by the project branch root. A project
  migration chained on `20261120132303` keeps working with no edit.
- The project-owned file
  `apps/api/alembic/project_versions/20261120132303_project_branch_root.py` now
  creates `demo_widgets`, and `20261201125644_demo_widgets.py` is deleted. The
  path check (`scripts/check-template-paths.sh`) skips project-owned files, so
  review this file in the update diff. An adopter who left the root unchanged
  merges it cleanly.
- A database created from untagged `dev` after #1931 records `20261201125644`.
  No release carries that revision. Run
  `cd apps/api && uv run alembic stamp --purge heads` once, then
  `make api-migrate`. Plain `alembic stamp heads` fails on the unknown revision.
  Do this only if the database has the `demo_widgets` table.

## [0.2.0] - 2026-12-01

Second template release. It carries the seven update-path slices
(#1799, #1800, #1801, #1804, #1812, #1813, #1879), so a project seeded from
`v0.1.0` takes this tag by following `docs/UPGRADING.md` alone.

- Seed commits: `v0.1.0` seeds `779577e` (left exactly as published);
  `v0.2.0` seeds `d6bd2c8` (`dev` head at release time).
- Adopter branch: `dev` until the promotion pipeline lands; `v0.2.0` is an
  ancestor of `dev`.

### Added

- API project extension seams: routers, models, settings, workflows, jobs and
  permissions load from `apps/api/src/project/` via `EXTENSION_MODULES` with no
  template edits; removable `demo_*` example included (#1812).
- Web project extension seams: resources, routes, menu items, permission map
  and types in `apps/web/src/project/` (#1879).
- `TEMPLATE_PATHS` manifest, `scripts/check-template-paths.sh` rename report
  and advisory CI job: names which paths the template owns and which a derived
  project owns (#1813).
- Project Alembic branch root (`20261120132303_project_branch_root.py`) with
  `Makefile` / `db-check` support for the second migration branch (#1804).
- `docs/UPGRADING.md` seed/update procedure as merged to `dev` (#1801).

### Fixed

- `make db-new` emits 14-digit timestamp revision ids per D-04, so a template
  migration and a project migration never share an id (#1800).

### Removed

- 44 generated and agent-local files untracked and ignored, so a fresh clone no
  longer carries `_bmad-output/`, `review-artifacts/`, `.codesight/` or
  `plans/` (#1799).

## [0.1.0] - 2026-11-20

### Added

- `docs/UPGRADING.md`: the one supported seed path (pinned release tag/commit,
  read-only `template` remote) and the per-release update procedure
  (`template-sync/<tag>` branch, merge, review, verify). First release tag `v0.1.0`.
