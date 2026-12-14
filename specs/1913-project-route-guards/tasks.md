# Tasks: Project route guards (#1913)

## Setup and tests first

- [x] T001 [AC-8, AC-11, AC-12] apps/web/src/lib/projectAccess.test.ts — unit tests first (red): fail-closed normalization for absent/invalid values, partition into workspace/user/public buckets, menu predicate (no-workspace pass-through for "user"/"public", named-permission rule with a workspace, invalid menu access treated as workspace rule)
- [x] T002 [P] [AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8, AC-11, AC-12, AC-13] apps/web/e2e/project-route-guards.spec.ts — e2e specs first (red) against demo "user"/"public" entries: renders per guard kind, sign-in redirect + return-to, home redirect + announcement once, signed-in frame present/absent, menu visibility per identity; AC-8 e2e half: the default (workspace-bucket) entry never renders signed out (PC-5)
- [x] T003 [P] [AC-9, AC-10] apps/web/e2e/signin-workspace-header.spec.ts — extend seeded previous-session selection pattern: signed-in no-workspace user on the "user" demo page sends no stale workspace header; signed-out variant (PC-1): seed whose tf_identity still lists the stale workspace alongside the per-user selection, open the "public" demo page, assert no header on the named captured GET /api/v1/auth/config request (the public demo's useAuthConfig call; assert at least one captured); PC-2 positive regression: a seeded valid selection (present in the cached identity's workspaces) still sends X-Workspace-ID on a named captured request (red)

## Implementation

- [x] T004 [AC-8] apps/web/src/lib/projectAccess.ts — implement ProjectAccess type, normalizeProjectAccess (fail-closed), route partition helper, and menu visibility predicate (plain .ts, CONV-FE-07); seam input contract (PC-6): normalize/partition accept `{path: string; access?: unknown}` entries (existing adopter entries are relative paths with no access), and a toAbsolutePath helper strips leading slashes then prepends one for the public bucket
- [x] T005 [AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7] apps/web/src/App.tsx — partition projectRoutes via the lib helper: workspace bucket stays in RequireWorkspace, user bucket inside Authenticated outside RequireWorkspace, public bucket inside WorkspaceProvider outside Authenticated as absolute paths
- [x] T006 [AC-11, AC-12, AC-13] apps/web/src/components/AppLayout.tsx — add access?: ProjectAccess to MenuItem; project-group filter delegates to the lib predicate with hasWorkspace from the workspace context, built-in items unchanged
- [x] T007 [P] [AC-1, AC-4, AC-11, AC-13] apps/web/src/project/DemoPage.tsx — add ungated static demo components for the "user" and "public" entries; existing DemoPage untouched
- [x] T008 [P] [AC-1, AC-4, AC-6, AC-11, AC-13] apps/web/src/project/index.ts — named route-entry type with access field; add "user"/"public" demo entries at relative paths `project-demo-user` / `project-demo-public` (absolute `/project-demo-user` / `/project-demo-public`) with matching menu items (existing project-demo entry unchanged, no access); demo entries are seed examples to replace or remove (PC-3)
- [x] T009 [AC-9, AC-10] apps/web/src/providers/dataProvider.ts — interceptor sends a store-fallback workspace id only when it is in the cached identity's workspaces list, and sends no workspace header at all without an access token (PC-1: covers the in-memory committed id on a signed-out cold load)
- [x] T010 [AC-9, AC-10] apps/web/src/contexts/WorkspaceContext.tsx — clear stored per-user selection and active id when the settled identity does not contain the stored id / holds no workspace; do not auto-select (commit to the in-memory id) while signed out (PC-1)

## Polish

- [x] T011 [AC-14] docs/architecture/CONVENTIONS.md — CONV-AUTH-04 text and Check: public set gains project-declared "public" routes as a class (seven enumerated paths unchanged)
- [x] T012 [AC-14] docs/UPGRADING.md — §4 stable surface: describe access values for routes and menu items, the workspace default, the permission interaction, and the "public" effect; additive, no adopter action required; state that the demo entries are seed examples to replace or remove (PC-3)
- [x] T013 [AC-14] apps/web/src/project/index.ts — seam doc comment: access field guidance for route and menu entries, the relative-path convention (paths are relative to the `/` layout; the public bucket renders them absolute) (PC-6), and demo entries as seed examples to replace or remove (PC-3)
- [x] T014 [AC-14] docs/product/ADMISSION.md — §3 edit-point table: re-measure App.tsx and AppLayout.tsx line counts after the changes (Gate 2), and update or remove the measured-at/total footer sentence so the stated total matches the rows (PC-4)
- [x] T015 [AC-15] Makefile targets — run quality gate: make web-test, make web-build, targeted e2e (project-route-guards, signin-workspace-header) plus regression specs workspace-guard-redirect, workspace-create-cta, routing, signin-return-to, workspace-switcher (PC-2); fix until green
