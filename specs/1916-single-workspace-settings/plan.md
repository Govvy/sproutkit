# Plan: Single-workspace mode shows Workspace Settings by permission (#1916)

Spec: `specs/1916-single-workspace-settings/spec.md` (commit `590cb81e`).
Area context present: `.agents/areas/web-app.md`, `.agents/areas/web-e2e.md` (read).

## Approach

Three render-condition changes in existing web components. No routing, registry,
permission-map, type, i18n, data or server change.

1. **Entry rule (FR-001)** — `apps/web/src/components/AppLayout.tsx`, `UserMenu`
   (lines 302-321): drop `&& identity?.single_workspace !== true` from
   `showWorkspaceSettings` (line 321) and fix its comment (lines 311-314).
   `isWorkspaceAdmin` (lines 316-320) is unchanged: deployment superuser, or
   `isManagerRoleName(myRole)` (line 318; `apps/web/src/pages/role-name.ts:19-22`
   folds case, `admin` or `owner`), or `permissions.includes("*")` /
   `includes("workspace:update")` (lines 319-320), where `permissions` is
   `activeWorkspacePermissions(identity)` (line 308;
   `apps/web/src/utils/permissions.ts:13-20`, active workspace's permissions with
   identity-level fallback) and `myRole` is the active workspace's role
   (line 315). The exported `isWorkspaceAdmin(identity, workspaceId)` in
   `WorkspaceSettingsLayout.tsx:14-23` (used by the layout guard, line 56) has the
   same branches; the two computations already exist side by side and are not
   unified in this change.
   Editor/viewer consequence, unchanged in both modes: the seeded `editor`
   (`apps/api/src/core/permissions.py:158-171`) and `viewer`
   (`permissions.py:172-184`) roles hold `member:read` and `role:read` but not
   `workspace:update` or `*`, and their names are not manager names, so they get
   no entry and access denied on a direct URL today in multi-workspace mode and
   still get neither in single-workspace mode. Holding a section permission alone
   does not admit a user (spec edge cases, clarification 1).
2. **Per-section gating (FR-002, FR-003)** — no code change.
   `apps/web/src/pages/settings/workspace/registry.ts:40-81` declares General
   with no permission (lines 42-48) and Roles `role:read` (line 54), Jobs
   `jobs:read` (line 62), Users `member:read` (line 70), Audit Log `audit:read`
   (line 78); project-registered sections carry their declared `permission`
   (`apps/web/src/pages/settings/types.ts:23-24`). `WorkspaceSettingsLayout.tsx:74-76`
   builds `can` (`*` or exact permission) and `workspaceSettings.getVisible(can)`
   (`types.ts:65-70` filters by `can(section.permission)`); the index redirects to
   the first visible section (layout lines 79-82); a registered section the user
   cannot see redirects to General (layout lines 84-87 via
   `isSectionDenied`, `types.ts:78-83`); unknown keys hit the catch-all
   (`apps/web/src/App.tsx:248-251`). The layout guard (lines 56-71) has no
   single-workspace check, so AC-3's hidden-section plus redirect-to-General
   behaviour is today's behaviour in both modes — verified in code and by
   `registered-section.test.ts:25-38` (hidden and denied without the permission).
   The routes sit inside `<RequireWorkspace />` (`App.tsx:233,243-252`); a
   zero-workspace user is redirected to `/` first (`App.tsx:104-122`), unchanged.
3. **Danger zone split (FR-006)** — `GeneralSection.tsx`: today one condition
   wraps the whole zone, `{!singleWorkspace && (...)}` at line 325 (with
   `singleWorkspace` at line 78), containing the owner-only transfer block
   (lines 336-425, gated by `isOwner = isOwnerRoleName(workspace?.role)`, line 92)
   and the delete block (lines 427-522). Split it: the wrapper renders when
   `!singleWorkspace || isOwner`; the transfer block keeps only its `isOwner`
   gate; the delete block (and the "Deleting a workspace is permanent"
   description, lines 331-333) renders only when `!singleWorkspace`. In
   multi-workspace mode the wrapper condition is always true, so rendering is
   byte-for-byte the same. In single mode an owner sees the zone heading and
   transfer with no delete control or delete copy; a non-owner sees no zone.
4. **Leave hidden in single mode (FR-005, web side)** — audit of every leave
   affordance (`grep -rn "Leave" apps/web/src`): the only one is the profile
   workspaces table, `WorkspacesSection.tsx:107-113` (button at 108-110, gated
   only by `!isOwnerRoleName(w.role)`; `identity` is already fetched at line 31).
   `GeneralSection.tsx` has no leave control (the issue body's claim that it
   already hides leave there does not match the code). Change the cell to: owner
   keeps the existing "Owner cannot leave" text (lines 111-112); non-owner gets
   the Leave button only when `identity?.single_workspace !== true`; otherwise
   the cell renders nothing. No new UI text.

### Leave: server guard deferred to a follow-up issue (decision, with evidence)

The server-side leave rule is **not** changed in this PR. Spec FR-009
("MUST NOT alter server-side authorisation"), Out of Scope (spec lines 78, 81)
and clarification 4 (spec line 88) state the server leave rule is unchanged;
FR-005 is an offering rule for the web UI. Changing the server rule here would
contradict the clarified spec, so the plan records it as a follow-up instead of
silently dropping it (`.jigz/workflows/prompts/merge.md:27,62`: file one issue
per follow-up at merge, at most 5, name them in the merge comment).

Evidence for what happens today if a non-owner leaves via the API in
single-workspace mode:

- `leave_workspace` (`apps/api/src/services/workspaces.py:650-674`) checks only
  membership (lines 658-665) and owner role (lines 667-670,
  `workspace_owner_cannot_leave`), then deletes the membership (line 673). There
  is no single-workspace check. The owner can never leave this way, in either
  mode. `remove_member` (lines 604-648) likewise has no single-workspace check.
- In the same session the user then has zero workspaces: the profile list renders
  `NoWorkspaceCard single` (`WorkspacesSection.tsx:53`; card text and suppressed
  create button at `apps/web/src/components/NoWorkspaceCard.tsx:43-61`), the
  dashboard does the same (`apps/web/src/pages/DashboardPage.tsx:83`), and
  workspace-scoped URLs redirect to `/` (`App.tsx:120`). There is no in-session
  rejoin offer; the card says "Ask an administrator to add you to it."
- The user **is** put back automatically at the next login, registration, token
  refresh or OAuth sign-in: `auth.py:199`, `auth.py:358`, `auth.py:432-439`,
  `routes/oauth.py:461` call `_join_single_workspace_best_effort`
  (`auth.py:114-135`), which calls `join_single_workspace`
  (`services/workspaces.py:180-222`). Because the membership row was deleted, the
  "existing members keep their role" path (lines 205-211) no longer applies: the
  user rejoins with `_single_workspace_role` (`services/workspaces.py:1217-1252`),
  the configured default (`settings.py:205`, `"viewer"`), losing a former
  admin/editor role.
- A server guard to mirror already exists for delete:
  `delete_workspace` rejects in single mode with `WorkspaceForbidden`,
  code `workspace_single_mode_no_delete` (`services/workspaces.py:371-375`);
  create-second is rejected at lines 239-245. Transfer has no mode check and is
  allowed in both modes (`transfer_ownership`, lines 809-821), which is why
  showing transfer in single mode matches the server.

Follow-up to file at merge (proposed title): `fix(api): reject leaving or
removing members of the shared workspace in single-workspace mode`.
Scope for that issue: a `leave_workspace` guard mirroring
`workspace_single_mode_no_delete`, a decision on `remove_member` in single mode
(same auto-rejoin downgrade), API tests next to the existing owner-leave refusal
tests (`apps/api/tests/test_roles.py:1229`), and fixing the now-stale comment at
`apps/api/src/settings.py:192-194` (says the settings entry and the delete
danger-zone are hidden in single mode; after this change the entry and transfer
are shown). This PR edits no file under `apps/api/`.

## Files to change

Implementation:

- `apps/web/src/components/AppLayout.tsx` — line 321: `showWorkspaceSettings`
  becomes `isWorkspaceAdmin`; rewrite the comment at lines 311-314. Nothing else
  in the file (switcher at lines 230-252 and zero-workspace states stay as spec
  FR-005 already requires).
- `apps/web/src/pages/settings/workspace/sections/GeneralSection.tsx` — line 325
  wrapper becomes `(!singleWorkspace || isOwner) && (...)`; gate the description
  at lines 331-333 and the delete block at lines 427-522 on `!singleWorkspace`;
  transfer block (lines 336-425) unchanged apart from sitting outside the old
  mode condition.
- `apps/web/src/pages/settings/profile/sections/WorkspacesSection.tsx` — add the
  single-workspace condition to the Actions cell (lines 106-114) using the
  already-fetched `identity` (line 31); reuse the same expression already used
  at line 53. Leave dialog and `leave()` (lines 56-76, 123-139) unchanged.

Tests (e2e; see Test plan for why no `node --test` extraction):

- `apps/web/e2e/user-menu.spec.ts` — invert the hidden-entry test (lines 22-28)
  to visible-plus-landing in single mode; header comment (lines 6-10) rewritten;
  add editor-like no-entry/no-access cases and the admitted-but-section-denied
  case. The existing multi-owner test (lines 30-36) and non-admin test
  (lines 38-52) stay.
- `apps/web/e2e/danger-zone.spec.ts` — add single-mode owner (transfer visible,
  delete absent) and single-mode non-owner (both absent) cases beside the
  existing multi-mode picker test (lines 31-43, kept unchanged); fix the stale
  comment at line 13.
- `apps/web/e2e/profile-workspaces.spec.ts` (new) — profile Leave in single mode
  (non-owner: no Leave button; owner: "Owner cannot leave" retained) and in
  multi mode (non-owner: Leave button and confirm dialog). Rows must come from
  `lists: { workspaces: [...] }`: the mock answers `[]` by default
  (`mock-api.ts:146-147`), which takes the empty-state branch
  (`WorkspacesSection.tsx:45-54`) instead of the table.
- `apps/web/e2e/workspace-create-cta.spec.ts` — pin AC-5's create-page redirect:
  the locked-out identity (`single_workspace: true, workspaces: []`, line 14)
  opening `/workspaces/create` lands on `/` (`WorkspaceCreatePage.tsx:57-59`).
- `apps/web/e2e/transfer-cap.spec.ts` — drop the `single_workspace: false`
  override in `signIn` (lines 54-56, the mock default is already `true`,
  `mock-api.ts:19`) and fix the stale comment, so the cap-notice tests prove the
  transfer block in single mode.

Unchanged, regression-only: `WorkspaceSettingsLayout.tsx`, `registry.ts`,
`pages/settings/types.ts`, `App.tsx`, `WorkspaceCreatePage.tsx`, `AppLayout`
switcher, `owner-role-case.spec.ts` (multi-mode transfer pair, lines 127-166),
`transfer-ownership.spec.ts` (multi-mode submit flow, line 26).

## Data and contract changes

None. No API, schema, persisted-data, config, dependency, route, permission-map
or `Identity` type change (`single_workspace` already exists at
`apps/web/src/types.ts:112`). No new UI strings, so no i18n keys (CONV-FE-08 not
triggered; all touched pages are pre-localisation legacy pages reusing existing
hardcoded text). Public seam unchanged: `isWorkspaceAdmin` keeps its two existing
definitions and signatures.

## Test plan

No extraction to a plain `.ts` module (CONV-FE-07): the changed conditions are
render branches inside `.tsx` components that Playwright already covers
end-to-end in this repo (`user-menu.spec.ts`, `danger-zone.spec.ts`,
`workspace-switcher.spec.ts`). The underlying pure predicates are unchanged and
already unit-tested (`role-name.test.ts`, `registered-section.test.ts:25-38`);
extracting a boolean helper would test the helper, not the rendering. Existing
`node --test` suites still run under `make web-test`.

Per AC (mocked identities via `mockApi`, `.agents/areas/web-e2e.md:5,14`):

- **AC-1** — `user-menu.spec.ts`: qualified `IDENTITY` (superuser, owner, `*`,
  `mock-api.ts:15-19`) with `single_workspace: true` sees the entry; clicking it
  lands on `/settings/workspace/general` (layout index redirect, lines 79-82).
- **AC-2** — same flow: General's name input (placeholder "My workspace",
  `GeneralSection.tsx:246`) and "Save changes" button render, the rename submits
  against the mock's generic 200 (`mock-api.ts:146-147`); Roles shows "New role"
  (`RolesSection.tsx:317`, precedent `members-role-cap.spec.ts:141`, which
  already reaches `/settings/workspace/roles` under the single-mode mock
  default). Section internals are unchanged by this PR.
- **AC-3** — admitted user with only `workspace:update` (custom role name, not
  superuser, no `*`) in single mode: entry visible, nav lists only General
  (no Roles/Users/Jobs/Audit links), and `/settings/workspace/audit` redirects
  to `/settings/workspace/general` (layout lines 84-87). Project-registered
  sections are covered by the existing unit test, not e2e.
- **AC-4** — editor-like identity (role `editor`, permissions
  `["member:read", "role:read"]`, no superuser) in single mode (and a
  multi-mode mirror): no entry (`AppLayout.tsx:355` gate) and a direct
  `/settings/workspace/roles` visit shows "Access denied" (layout lines 59-71).
- **AC-5** — existing coverage, plus the new create-page pin:
  `workspace-switcher.spec.ts:22-28` (name without picker),
  `workspace-create-cta.spec.ts:32-59,122-129` (zero-workspace surfaces, no
  create affordance), new `/workspaces/create` → `/` case above.
- **AC-6** — `danger-zone.spec.ts` single-mode cases (no delete control) and
  `profile-workspaces.spec.ts` single-mode case (no Leave button for a
  non-owner; owner text retained).
- **AC-7** — `danger-zone.spec.ts` single-mode owner case (transfer combobox
  and "Transfer ownership" button visible with the existing `ADA` candidate,
  lines 19-29) and non-owner case (absent); `transfer-cap.spec.ts` flipped to
  single mode. Multi-mode owner/non-owner pair stays in
  `owner-role-case.spec.ts:127-166`.
- **AC-8** — retained tests: `user-menu.spec.ts:30-36` (multi owner entry),
  `workspace-switcher.spec.ts:30-37,64-75` (picker and create item),
  `danger-zone.spec.ts:31-43` (multi transfer picker), `transfer-ownership.spec.ts`
  (multi submit), profile Leave visible in multi mode (new spec).
- **AC-9** — the on/off matrix above, run targeted during build and in full at
  verify.
- **AC-10** — no server change to test: refusal stays with the existing
  `require_permission` guards (`routes/workspaces.py:256`,
  `routes/roles.py:70`, `routes/members.py:77`, `routes/jobs.py:318`,
  `routes/audit.py:61`) and the build confirms the diff touches no `apps/api/`
  file. No new API tests; `make api-lint`/`make api-test` are not in the gate
  for this web-only change.

Smoke test (smallest real run the repo documents): `make web-build`
(`Makefile:207-209` → `cd apps/web && npm run build`, i.e. `tsc --noEmit` plus
Vite build per `apps/web/package.json`), followed by the targeted Playwright
files (`cd apps/web && npx playwright test e2e/user-menu.spec.ts
e2e/danger-zone.spec.ts e2e/profile-workspaces.spec.ts
e2e/workspace-create-cta.spec.ts e2e/transfer-cap.spec.ts
e2e/workspace-switcher.spec.ts e2e/owner-role-case.spec.ts
e2e/transfer-ownership.spec.ts e2e/routing.spec.ts`); `playwright.config.ts`
starts the dev server itself on port 5317. Full gate at verify:
`make web-test-e2e` (`Makefile:219-220`).

Quality gate (from `Makefile` and `.agents/areas/web-app.md:24-26`,
`web-e2e.md:21-22`): `make web-build`, `make web-test`, targeted e2e during
build, `make web-test-e2e` at verify.

## Risks

- `risk:high` (issue label): authorization-adjacent UI gating. Mitigation: the
  layout guard and every server `require_permission` are untouched; the change
  only stops hiding an entry the layout already admits (CONV-AUTH-05: backend
  remains the authority).
- Danger-zone restructure could alter multi-mode rendering. Mitigation: wrapper
  is `!singleWorkspace || isOwner`, identically true in multi mode; the retained
  multi-mode specs pin the heading, transfer and delete blocks.
- Single-mode owner sees the "Danger zone" heading without the delete
  description (gated at lines 331-333); if that heading reads wrong in review,
  the fallback is to also gate the heading copy — text is existing only.
- Residual server gap: leaving via the API still works in single mode (see
  decision above). Mitigated in-session by the zero-workspace card and undone at
  next refresh/login, at the cost of a role downgrade. Tracked by the follow-up
  issue filed at merge; the stale `settings.py:192-194` comment goes with it.
- `mock-api.ts:19` defaults `single_workspace: true`, so most existing specs
  already run single-mode identities against the settings routes; the entry
  change does not affect direct-URL specs, and the multi-mode specs that pin
  `false` remain the AC-8 regression net.

CONV IDs touched: CONV-AUTH-05 (existing `useCan`/`isWorkspaceAdmin` gating
reused, no new resource or `PERMISSION_MAP` entry). Checked, unchanged:
CONV-AUTH-04 (routes stay inside the `/` layout under `RequireWorkspace`),
CONV-FE-07 (no extraction; rationale above), CONV-FE-08 (no new UI text).
Known deviations noted, not fixed: CONV-FE-04 (`GeneralSection.tsx` already uses
`useNavigate`, listed in CONVENTIONS.md) and CONV-FE-01/02/03 (`RolesSection.tsx`
dialog create) — this change adds neither.

## Rollback

Revert the single implementation commit: the entry, danger-zone wrapper and
profile Leave return to today's conditions. No data, config, migration or
server state to undo; test changes revert with it.
