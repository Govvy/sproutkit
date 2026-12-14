# Tasks — #1916 Single-workspace Workspace Settings visibility

## Phase 1: Setup and tests first

- [x] T001 [AC-1] [AC-2] apps/web/e2e/user-menu.spec.ts — invert the hidden-entry test (lines 22-28) to entry-visible in single mode, click through to `/settings/workspace/general`, assert General rename submits (PATCH captured, "Workspace updated") and Roles create-role and edit-role submit (dialogs close, requests captured) — plan-check F2 fold; rewrite the header comment (lines 6-10). Fails before the fix.
- [x] T002 [AC-4] apps/web/e2e/user-menu.spec.ts — editor-like identity (role `editor`, permissions `member:read` + `role:read`, not superuser) in single mode, plus a multi-mode mirror: no entry, and a direct `/settings/workspace/roles` visit shows "Access denied". Fails on the direct-URL half only if the guard changes; pins the unchanged editor/viewer consequence.
- [x] T003 [AC-3] apps/web/e2e/user-menu.spec.ts — admitted user holding only `workspace:update` (custom role, no `*`, not superuser) in single mode: entry visible, nav lists only General, `/settings/workspace/audit` redirects to `/settings/workspace/general`.
- [x] T004 [P] [AC-6] [AC-7] apps/web/e2e/danger-zone.spec.ts — single-mode owner with the `ADA` candidate sees Transfer ownership and no Delete workspace control; single-mode non-owner admin sees neither. Fix the stale comment at line 13. Existing multi-mode picker test unchanged.
- [x] T005 [P] [AC-6] [AC-8] apps/web/e2e/profile-workspaces.spec.ts — new spec: rows via `lists: { workspaces: [...] }`; single-mode non-owner sees no Leave button, single-mode owner keeps "Owner cannot leave", multi-mode non-owner sees Leave and its confirm dialog (cancel, do not submit).
- [x] T006 [P] [AC-5] apps/web/e2e/workspace-create-cta.spec.ts — locked-out identity opening `/workspaces/create` lands on `/`.
- [x] T007 [P] [AC-7] apps/web/e2e/transfer-cap.spec.ts — drop the `single_workspace: false` override (lines 54-56) so the cap tests run in single mode; replace the stale comment.

## Phase 2: Implementation

- [x] T008 [P] [AC-1] [AC-2] apps/web/src/components/AppLayout.tsx — `showWorkspaceSettings` is `isWorkspaceAdmin` only (line 321); rewrite the comment at lines 311-314. No other change in the file. (Retagged `[AC-2]` per plan-check F2.)
- [x] T009 [P] [AC-6] [AC-7] apps/web/src/pages/settings/workspace/sections/GeneralSection.tsx — danger-zone wrapper becomes `!singleWorkspace || isOwner` (line 325); delete description (lines 331-333) and delete block (lines 427-522) gated on `!singleWorkspace`; transfer block unchanged.
- [x] T010 [P] [AC-6] [AC-8] apps/web/src/pages/settings/profile/sections/WorkspacesSection.tsx — non-owner Leave button renders only when `single_workspace` is not true (Actions cell, lines 106-114, identity already at line 31); owner text and dialog unchanged.

## Phase 3: Polish

- [x] T011 [AC-9] apps/web — targeted e2e: `cd apps/web && npx playwright test e2e/user-menu.spec.ts e2e/danger-zone.spec.ts e2e/profile-workspaces.spec.ts e2e/workspace-create-cta.spec.ts e2e/transfer-cap.spec.ts e2e/workspace-switcher.spec.ts e2e/owner-role-case.spec.ts e2e/transfer-ownership.spec.ts e2e/routing.spec.ts` (config starts its own dev server on :5317).
- [x] T012 [AC-9] Makefile — quality gate: `make web-build` and `make web-test`; full `make web-test-e2e` at verify. No `apps/api` files touched, so `make api-lint`/`make api-test` are out of this gate.
- [x] T013 [AC-10] apps/api/src/services/workspaces.py — no edit: confirm `git diff --name-only` contains no `apps/api/` path, so server refusal (existing `require_permission` guards) is unchanged and FR-009 holds.
- [ ] T014 [AC-6] [Polish] GitHub issues — at merge, file the follow-up `fix(api): reject leaving or removing members of the shared workspace in single-workspace mode` (server `leave_workspace`/`remove_member` guard mirroring `workspace_single_mode_no_delete`, API tests, stale `settings.py:192-194` comment) and name it in the merge comment per merge.md.
