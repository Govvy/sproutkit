# Tasks: #1951 workspace default locale

Spec: `specs/1951-workspace-default-locale/spec.md`. Conventions: see plan.md.

## Phase 1 — Tests first

- [x] T001 [AC-2, AC-3, AC-4] apps/api/tests/test_workspaces.py — tests for default null, set, omit, clear, list read, audit, 403 for editor/viewer, 200 for admin, 422 `unsupported_locale`; run and watch them fail.

## Phase 2 — Implementation

- [x] T002 [AC-3] apps/api/src/core/locales.py — `SUPPORTED_LOCALES`.
- [x] T003 [AC-1] apps/api/src/models/workspace.py — nullable `default_locale` column.
- [x] T004 [AC-1] apps/api/alembic/versions/ — `make db-new m="workspace default locale"`; review the generated file.
- [x] T005 [AC-3] apps/api/src/schemas/api.py — `WorkspaceUpdate.default_locale` and validator.
- [x] T006 [AC-4] apps/api/src/services/workspaces.py — store, audit.
- [x] T007 [AC-2, AC-4] apps/api/src/api/routes/workspaces.py — pass the field only when set.
- [x] T008 [AC-4] apps/api/src/services/serializers.py — return the field.

## Phase 3 — Polish

- [x] T009 [polish] docs/ARCHITECTURE.md — Workspace entity line.
- [x] T010 [AC-1] scratch SQLite and Postgres downgrade/upgrade of the new revision.
- [x] T011 [polish] `make api-lint`, `make api-test`, `make db-check`; `git status --short` holds only intended files.
