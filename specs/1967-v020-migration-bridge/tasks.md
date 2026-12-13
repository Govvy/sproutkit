# Tasks: #1967 upgrade bridge for databases migrated at v0.2.0

Spec: `specs/1967-v020-migration-bridge/spec.md`. Plan: `plan.md`.

## Phase 1 — Setup and tests first

- [x] T001 [AC-5] apps/api/tests/test_alembic_v020_upgrade.py — helper that builds the `v0.2.0` database state on a scratch SQLite file (upgrade to `0020`, create `demo_widgets` and its index, insert one row, stamp `20261122221005` and `20261120132303`) and a helper that runs `alembic` as a subprocess with `DATABASE_URL`.
- [x] T002 [AC-1, AC-4, AC-5] apps/api/tests/test_alembic_v020_upgrade.py — test: `alembic upgrade heads` on the `v0.2.0` state exits 0, ends at the template and project heads, keeps the demo row, table exists once.
- [x] T003 [AC-2, AC-5] apps/api/tests/test_alembic_v020_upgrade.py — test: a project migration chained on `20261120132303` (temp directory added through a temp `alembic.ini`) upgrades, and `alembic heads` lists one template and one project head.
- [x] T004 [P] [AC-3] apps/api/tests/test_alembic_v020_upgrade.py — test: an empty database upgrades to both heads with `demo_widgets` present once.
- [x] T005 [AC-5] apps/api — run the new tests on the unchanged tree; record that T002 and T003 fail with "Can't locate revision".

## Phase 2 — Implementation

- [x] T006 [AC-1] apps/api/alembic/versions/20261122221005_demo_widgets_bridge.py — add the no-op bridge revision (id `20261122221005`, parent `0020`).
- [x] T007 [AC-2, AC-3] apps/api/alembic/project_versions/20261120132303_project_branch_root.py — create `demo_widgets` and its index in `upgrade()`, drop them in `downgrade()`.
- [x] T008 [AC-2] apps/api/alembic/project_versions/20261201125644_demo_widgets.py — delete the file.
- [x] T009 [AC-1, AC-2, AC-3, AC-4] apps/api — run the new tests; all pass.
- [x] T010 [AC-1, AC-2] scratch dir — one-time manual check against the real `v0.2.0` tag: upgrade a scratch SQLite database with the tag's `apps/api`, then run `alembic upgrade heads` from the fixed checkout, with and without a root-chained project migration; remove the scratch files.

## Phase 3 — Polish

- [x] T011 [P] [AC-7] docs/MIGRATIONS.md — document the no-op bridge revision, why it exists, removal only with a release squash, and the stamp guidance for databases that recorded `20261201125644`.
- [x] T012 [P] [AC-6] CHANGELOG.md — `[Unreleased]` entry for the demo-migration move and the no-manual-step upgrade.
- [x] T013 [P] [polish] apps/api/src/project/__init__.py — update the removal docstring: the demo schema is the project root revision.
- [x] T014 [AC-2, AC-3] Makefile `db-check` — run `make db-check`; must pass.
- [x] T015 [polish] apps/api — smoke test: `uv run alembic upgrade heads` on a scratch database, then `make api-test` and `make api-lint`; review `git diff` for stray files.
