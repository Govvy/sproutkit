# Plan: Project routes choose their guard (#1913)

Spec: `specs/1913-project-route-guards/spec.md` (AC-1..AC-15, FR-001..FR-013).
Areas: `area:web-app`, `area:web-e2e` — both area files present and read
(`.agents/areas/web-app.md`, `.agents/areas/web-e2e.md`); no missing area context.

## Approach

Add an `access` field (`"workspace" | "user" | "public"`, absent/invalid =
`"workspace"`) to the two project seam lists — `projectRoutes` and
`projectMenuItems` in `apps/web/src/project/index.ts` — and map each value to
an existing route group in `apps/web/src/App.tsx`:

- `"workspace"` (default): today's group, inside `<RequireWorkspace />`
  (`App.tsx:233`, map at `App.tsx:259-263`). Unchanged behaviour (AC-6, AC-7).
- `"user"`: inside the authenticated `/` layout (`App.tsx:207-217`) but
  **outside** `<RequireWorkspace />`, next to the existing workspace-free
  signed-in routes (`settings/profile` `App.tsx:265-272`). Renders in the
  signed-in frame with the workspace context available; signed-out visitors
  hit the existing `<Authenticated fallback={<ToLogin />}>` which records the
  return destination (`App.tsx:75-81`) — AC-1, AC-2, AC-3.
- `"public"`: inside `<WorkspaceProvider>` (`App.tsx:200-206`) but **outside**
  the authenticated `/` layout, as absolute paths next to the existing
  inside-provider public routes (`/forgot-password` `App.tsx:284`,
  `/invitations/accept` `App.tsx:287-294`) — AC-4, AC-5, AC-10.

Normalization, partitioning and the menu-visibility predicate live in one new
plain-`.ts` module, `apps/web/src/lib/projectAccess.ts`, following
CONV-FE-07 (`docs/architecture/CONVENTIONS.md:302-308`) and the
`lib/postAuthLanding.ts` precedent (its `ProjectLandingHook` type lives in
the lib module, `postAuthLanding.ts:3`, and `src/project/landing.ts:1`
imports it). `App.tsx` and `AppLayout.tsx` consume the module; the module
unit tests prove the classification/matching logic, and e2e specs prove the
rendered behaviour (see Testability decision). Fail-closed normalization
(AC-8) is in the same module: any value other than the three declared ones —
including `undefined` — normalizes to `"workspace"` for both routes and menu
items (FR-002).

### Decision 1 — Testability (AC-1..AC-13 with only a demo route shipped)

Two layers, neither sufficient alone:

- **(a) Plain-`.ts` helper + `node --test`** (`lib/projectAccess.ts` +
  `lib/projectAccess.test.ts`, CONV-FE-07). Proves: fail-closed
  normalization incl. invalid values (unit half of AC-8 — the only place an
  invalid value can be expressed without shipping a deliberately broken demo
  route), partition of a route list into the three buckets, and the
  menu-visibility predicate (no-workspace pass-through for
  `"user"`/`"public"`, named-permission rule with a workspace — AC-11/AC-12
  logic). Does **not** prove: that `App.tsx` wires each bucket to the right
  guard/frame, redirects, header behaviour, or actual sidebar rendering.
- **(b) E2e against shipped demo routes.** A spec-only route cannot exist:
  Playwright drives the built bundle and `e2e/mock-api.ts` only intercepts
  `/api/v1/**` (`mockApi`, `e2e/fixtures.ts` registers it per-spec); routes
  come from the app source. Existing specs confirm the pattern —
  `workspace-guard-redirect.spec.ts`, `workspace-create-cta.spec.ts`,
  `routing.spec.ts`, `signin-return-to.spec.ts` all `page.goto()` routes
  that exist in `App.tsx`, varying only the mocked identity
  (`{ ...IDENTITY, workspaces: [] }`). So the smallest genuine coverage is
  to ship two demo entries (`"user"`, `"public"`) in
  `apps/web/src/project/index.ts` — the file whose stated purpose is proving
  the seams (`project/DemoPage.tsx` doc comment) — and a template-owned e2e
  spec at `apps/web/e2e/project-route-guards.spec.ts` (top level, **not**
  `apps/web/e2e/project/`, which is project-owned per `TEMPLATE_PATHS:21`
  and would ship template proof specs to adopters).
  Editing `src/project/` in this repo is precedented: `git log` on
  `src/project/index.ts` shows template commits `b8818404` (#1879, add
  seams) and `81b2bcaa` (#1972). Gate 2's "do not edit project-owned paths"
  (`docs/product/ADMISSION.md:54-57`) constrains template *updates* to
  adopters' copies; the template shipping its own demo is the existing
  shape, and `docs/UPGRADING.md` §4 already documents this seam.

Demo-page constraint found in code: `DemoPage` gates on
`useCan({ resource: "project-demo", action: "list" })`
(`project/DemoPage.tsx:41`), which resolves through
`activeWorkspacePermissions` (`providers/accessControlProvider.ts:95-101`) —
empty for a no-workspace user, so it renders "Access denied", not content.
Reusing `DemoPage` unchanged for the `"user"`/`"public"` entries would fail
AC-1/AC-4. Plan: add two small static, ungated demo components in
`project/DemoPage.tsx` (no `useCan`, no data call — same frontend-only shape
as the existing demo) and point the new entries at them. Existing `DemoPage`
and the default demo entry stay untouched (point 7).

### Decision 2 — Stale workspace header (AC-9/FR-008, #951)

Trace: `providers/dataProvider.ts:41-51` — the axios request interceptor
sets `X-Workspace-ID` from `getActiveWorkspaceId() ?? workspaceStore.get(cached?.id) ?? workspaceStore.get()`.
On a cold load the in-memory id is `null`, so the **store fallback** wins:
`utils/storage.ts:159-172` returns the per-user stored selection (adopting
the legacy shared key on a miss) with no check that the id belongs to the
cached identity or is still held. `contexts/WorkspaceContext.tsx:255-258`
(auto-selection effect) returns early on zero workspaces and never clears
the stored/active id. Result: a returning user who now holds no workspace —
or a signed-out cold load of a public page with a previous session's
selection in storage — sends the stale id. `e2e/signin-workspace-header.spec.ts`
already proves the credential-post half is clean (via `resetSessionState()`,
`storage.ts:192-196`, on sign-in paths); the cold-load data-request half is
open (#951) and AC-9/AC-10 require it for `"user"`/`"public"` pages.

**Decision: fix the root cause, not the route partition.** Route-aware
header suppression would mean location/flag plumbing inside the global
axios interceptor (`dataProvider.ts:24-53`) — a hot path — and would leave
every built-in workspace-free page (`settings/profile`,
`workspaces/create`, …) still leaking the stale header. Root-cause scope:

1. `dataProvider.ts` interceptor: a **store-fallback** id is sent only if it
   is present in the cached identity's `workspaces` list
   (`identityStore.get()`, already read at `dataProvider.ts:45`). The
   in-memory active id (set by context/login paths) is untouched.
2. `WorkspaceContext.tsx`: when the settled identity does not contain the
   stored/active id (including the zero-workspace branch at `:255-258`),
   clear the stored selection for that user and `setActiveWorkspaceId(null)`,
   so the stale id cannot be re-adopted from the legacy key.

Both are hot paths — flagged in Risks; regression tests are e2e (seeded
localStorage exactly like `seedOutgoingSelection` in
`signin-workspace-header.spec.ts`, then open the `"user"` page as a
signed-in no-workspace user / the `"public"` page signed out, and assert no
`/api/v1` request carries the stale id). If this fix is deferred instead,
AC-9/AC-10 cannot pass — the plan does not defer it.

### Decision 3 — `"public"` placement and CONV-AUTH-04

Placement: **inside `WorkspaceProvider`, outside the authenticated `/`
layout** (`App.tsx:284-294` siblings). Evidence: the provider renders
children while signed out (`WorkspaceContext.tsx:356-361`), so a cold
signed-out load renders immediately with an empty workspace list (AC-4,
AC-10); a signed-in visitor waits for identity settle (`:369-392` returns
`null` while loading) but is never redirected (AC-5) — the same
blank-then-render shape `workspace-guard-redirect.spec.ts` already accepts
for slow identity. This matches the spec clarification that a public page
inside the provider subtree renders signed-out. Top-level placement (like
`/login`, `App.tsx:301-308`) is rejected: those routes sit outside because
wrapping them would remount the provider mid-OAuth-exchange
(`App.tsx:194-199`) — no such need applies to project pages, and the
interceptor (the actual header source) is global either way, so top-level
placement would not fix AC-10 by itself.

CONV-AUTH-04 same-change updates (`docs/architecture/CONVENTIONS.md:186-193`):
reword the public set so it gains the class "project-declared routes whose
`access` is `"public"`" alongside the seven enumerated paths, and update its
Check (`grep -c "<Authenticated"` still prints `3`; the read half becomes:
every route outside the `/` layout is either one of the seven or mapped
from `projectRoutes` with normalized access `"public"`). No test currently
enforces the public set — the `node --test` check in the table at
`CONVENTIONS.md:382` is tracked as #1825, not implemented — so no test
update is needed; grep confirms no other reference enforces it.

### Decision 4 — Types and seam ownership

- `ProjectAccess` type + `normalizeProjectAccess` + partition + menu
  predicate: `apps/web/src/lib/projectAccess.ts` (template-owned lib,
  CONV-FE-07 plain `.ts`; precedent `ProjectLandingHook` in
  `lib/postAuthLanding.ts:3`, imported by `project/landing.ts:1`).
- `MenuItem` gains `access?: ProjectAccess` where it already lives
  (`components/AppLayout.tsx:70-78`, template-owned). `project/index.ts`
  already imports `MenuItem` from there (`project/index.ts:4`), so adopters
  get the field — and its guidance via the type — without editing
  template-owned files per page.
- `projectRoutes` entry type: replace the inline
  `{ path: string; element: ReactNode }` (`project/index.ts:21`, in the
  adopter-owned file) with a named exported type in that file carrying
  `access?: ProjectAccess` (imported type from the lib module, same
  direction as `landing.ts`). Adopters edit only `src/project/`.
- Docs: `docs/UPGRADING.md` §4 (stable surface lists the
  `src/project/index.ts` exports, ~L158-167) gains the access paragraph in
  the same shape as the workspace-settings precedent (~L175-184);
  `project/index.ts` seam doc comment (`:8-15`) gains the access guidance.
- Admission Gate 2: `App.tsx`/`AppLayout.tsx` are edit points
  (`ADMISSION.md:59-60`, §3 table `:124-125` lists 294/421 lines; actual now
  325/464 — already stale before this change). Task: update the §3 table
  rows for both files with re-measured counts in the same change.
  `TEMPLATE_PATHS:18` (`apps/*/src/project/**`) is untouched — no ownership
  change.

### Decision 5 — Menu waiver (AC-11..AC-13) and CONV-AUTH-05

Today `SidebarNav.can()` (`AppLayout.tsx:115-121`) is
`p === null || permissions.includes("*") || permissions.includes(p)` over
`activeWorkspacePermissions(identity)` (`:119`), applied to all groups
incl. the project group (`:152-161`). Plan: keep `can()` for built-in
items; for project items call the lib predicate
(`projectMenuItemVisible({ access, permission }, { hasWorkspace, permissions })`)
where `hasWorkspace` comes from the workspace context/identity (not the
permissions list — `utils/permissions.ts` falls back to top-level identity
permissions, which must not decide membership). Predicate: normalized
`"workspace"` → today's rule exactly; `"user"`/`"public"` → if no
workspace, visible regardless of named permission; if a workspace is held,
today's named-permission rule decides (AC-11, AC-12, AC-13). Built-in
items carry no `access` → normalize to `"workspace"` → unchanged.

CONV-AUTH-05 analysis (`CONVENTIONS.md:194-204`): no rule text change.
The predicate is UI visibility only, same class as `can()` today; the
server remains the authority — workspace-scoped endpoints require the
header and membership server-side (`apps/api/src/api/deps.py:228-242`,
`get_current_workspace_id` raises 400 `workspace_header_required`; sample
consumers `api/routes/members.py:76ff`). A no-workspace user reaching a
`"user"` page can only get data from identity-scoped endpoints (which
check the token identity server-side); a `"public"` page must call only
public/identity endpoints (spec Out of Scope). The waiver grants no data
access.

### Decision 6 — Fail-closed normalization (AC-8)

Single point: `normalizeProjectAccess(value: unknown): ProjectAccess` in
`lib/projectAccess.ts` returns the value only if it is exactly
`"workspace"`, `"user"` or `"public"`; everything else (absent, typo,
wrong type) → `"workspace"`. Used by the route partition in `App.tsx` and
by the menu predicate in `AppLayout.tsx`, so route and menu sides cannot
drift. Unit-tested with invalid inputs (`"User"`, `"none"`, `null`, `42`).

### Decision 7 — Demo page

No change to the existing `project-demo` resource/route/menu entry or to
`DemoPage`'s gated render: it stays the default (`"workspace"`) demo and
exercises AC-6/AC-7. Only additions: two ungated static demo components +
`"user"`/`"public"` route and menu entries (Decision 1).

## Files to change

| Path | What |
|---|---|
| `apps/web/src/lib/projectAccess.ts` (new) | `ProjectAccess` type, `normalizeProjectAccess`, route partition, menu predicate. Plain `.ts`, runtime imports relative with `.ts` extension (CONV-FE-07). |
| `apps/web/src/lib/projectAccess.test.ts` (new) | `node --test` unit tests: normalization fail-closed, partition, menu predicate (AC-8, AC-11/12 logic). |
| `apps/web/src/App.tsx` | Partition `projectRoutes` via lib helper into the three existing groups; `"public"` mapped as absolute paths inside the provider; update the `:259-260` comment. Edit-point line count shifts (Admission task below). |
| `apps/web/src/components/AppLayout.tsx` | `MenuItem.access?: ProjectAccess`; project-group filter delegates to the lib predicate with `hasWorkspace` from workspace context. |
| `apps/web/src/project/index.ts` | Named route-entry type with `access`; add `"user"`/`"public"` demo route + menu entries; seam doc comment gains access guidance. |
| `apps/web/src/project/DemoPage.tsx` | Add two ungated static demo components for the `"user"`/`"public"` entries. Existing component untouched. |
| `apps/web/src/providers/dataProvider.ts` | Interceptor: store-fallback workspace id validated against cached identity's workspaces before sending (Decision 2). |
| `apps/web/src/contexts/WorkspaceContext.tsx` | Clear stored/active workspace id when settled identity lacks it / holds none (Decision 2). |
| `apps/web/e2e/project-route-guards.spec.ts` (new) | Template-owned e2e: AC-1..AC-8, AC-11..AC-13 against the demo entries with mocked identities. |
| `apps/web/e2e/signin-workspace-header.spec.ts` | Extend seeded-selection pattern: AC-9/AC-10 cold-load assertions. |
| `docs/architecture/CONVENTIONS.md` | CONV-AUTH-04 text + Check reworded for project-declared public routes (Decision 3). CONV-AUTH-05/FE-07 unchanged. |
| `docs/UPGRADING.md` | §4 stable-surface: access values, default, permission interaction, `"public"` effect (AC-14). |
| `docs/product/ADMISSION.md` | §3 edit-point table: re-measure `App.tsx`/`AppLayout.tsx` rows (Gate 2). |

## Data and contract changes

- **Seam contract (additive, compatible):** `projectRoutes` entries and
  `MenuItem`s gain an optional `access` field. Absent = today's behaviour,
  so existing adopter code compiles and behaves identically (AC-6/AC-7);
  no rename/removal, no `TEMPLATE_PATHS` change, no release-note rename
  entry needed. Runtime-invalid values fail closed to `"workspace"`.
- No API, schema, persisted-data, config or dependency changes. No new
  env vars. The stale-header fix changes only which requests carry the
  existing `X-Workspace-ID` header (requests that should never have
  carried the stale id — behaviour change is the fix, #951).

## Test plan

Unit (`make web-test`, `node --test`, CONV-FE-07) — written first, red:
- `projectAccess.test.ts`: normalize valid/absent/invalid (AC-8); partition
  of mixed lists incl. invalid → workspace bucket (AC-8); menu predicate —
  no-workspace + `"user"`/`"public"` visible incl. permission-named,
  with-workspace named-permission held/lacked/none (AC-11/AC-12 logic),
  default/workspace items unchanged, invalid menu access → workspace rule.

E2e (`make web-test-e2e`, Playwright, mocked API; CI runs e2e on
`main`/dispatch only per `.agents/areas/web-e2e.md`, so the local targeted
run is the gate) — new `project-route-guards.spec.ts` + extended
`signin-workspace-header.spec.ts`, identities via `{ ...IDENTITY, workspaces: [] }`
as in `workspace-guard-redirect.spec.ts`:
- AC-1: signed-in/no-workspace opens demo `"user"` page — content renders
  in the signed-in frame (sidebar visible), no redirect, no
  workspace-required announcement (single-toast check like
  `workspace-guard-redirect.spec.ts`).
- AC-2: signed-in/with-workspace opens `"user"` page — renders.
- AC-3: signed-out opens `"user"` page → `/login` with return-to recorded;
  sign in as no-workspace user → lands back on the page (pattern of
  `signin-return-to.spec.ts`).
- AC-4: signed-out cold load of `"public"` page — renders, no sidebar/
  signed-in frame (`page.getByRole` landmark absence), no `/login` redirect.
- AC-5: signed-in opens `"public"` page — renders in place, no redirect.
- AC-6: signed-in/with-workspace opens default demo page — renders
  (existing `project-demo` entry; also guards the untouched path).
- AC-7: signed-in/no-workspace opens default demo page — redirect to `/`
  with the existing announcement once, demo content absent.
- AC-8: unit normalization (above) + e2e: invalid-bucket route is the
  workspace bucket proven by AC-7; signed-out never renders it (AC-3-path
  assertion on the default entry). No shipped invalid demo route — see Risks.
- AC-9: seeded previous-session selection (from
  `signin-workspace-header.spec.ts`) + signed-in no-workspace identity →
  open `"user"` page → no captured request carries the stale id.
- AC-10: same seed, signed out → open `"public"` page → renders, no
  captured request carries a workspace header.
- AC-11: signed-in/no-workspace sidebar shows the `"user"` menu item;
  clicking it renders its page.
- AC-12: with-workspace identities with/without the named permission —
  item hidden/shown (identity crafted per `workspace-create-cta.spec.ts`
  precedent); permission-less `"user"` item shown.
- AC-13: signed-in/no-workspace sees the `"public"` menu item; signed-out
  on the same address sees no signed-in menu.
- AC-14: docs tasks (CONVENTIONS/UPGRADING/ADMISSION counts) — verified by
  grep in the docs tasks.
- AC-15: the suites above; pass = `make web-test`, `make web-build`,
  targeted e2e specs plus regression run of `workspace-guard-redirect`,
  `workspace-create-cta`, `routing`, `signin-return-to`,
  `signin-workspace-header`.

Smoke (smallest documented real run): `make web-build` (tsc + build,
`Makefile:207-209`) then the targeted Playwright specs via
`make web-test-e2e` (`Makefile:219-220`, includes
`npx playwright install chromium`) filtered to the touched spec files.

## Risks

- **Testability residual:** unit tests prove classification, e2e proves the
  three buckets end-to-end via demo entries. The composition argument for
  AC-8's signed-out half (invalid → workspace bucket → `RequireWorkspace` +
  `Authenticated`, proven by AC-7/AC-3-path e2e) is indirect by design — no
  deliberately-invalid route ships in the demo. Accepting this is a
  judgement call for plan-check; weakening AC-8 instead was rejected.
- **Stale-header fix touches hot paths** (`dataProvider.ts` interceptor on
  every request; `WorkspaceContext.tsx` selection lifecycle). Mitigations:
  in-memory active id path untouched; validation only on the store
  fallback; existing header/guard e2e suites re-run. Residual: a cached
  identity stale in the *adding* direction (user just added to a workspace
  not yet in the cached identity) drops the header until identity refresh
  — fail-safe direction (server rejects/needs header) rather than leaking
  a wrong scope.
- **Public-route blank-while-loading:** signed-in cold load of a
  `"public"` page renders nothing until identity settles
  (`WorkspaceContext.tsx:369-392`). No redirect (AC-5 holds), but a slow
  `/auth/me` delays first paint; accepted, matches inside-provider
  precedents (`/forgot-password`).
- **Menu predicate input:** `hasWorkspace` must come from
  identity/context workspaces, not `activeWorkspacePermissions` (which
  falls back to top-level identity permissions, `utils/permissions.ts`) —
  using the wrong source would resurrect the hiding bug AC-11 targets.
- **Adopters' demo divergence:** new demo entries live in
  `src/project/`; template updates will conflict-free merge for adopters
  who replaced the demo, and §4 docs state no action is required.

## Rollback

Revert the PR commit(s). The change is additive at the seam (optional
field; absent = old behaviour), so reverting restores today's routing
exactly; no data migration, no persisted state depends on `access`. The
header fix reverts with it (restoring #951 behaviour). Docs revert with
the code — CONV-AUTH-04 text and code must revert together to keep the
public set statement true.
