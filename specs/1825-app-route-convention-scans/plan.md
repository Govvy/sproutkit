# Plan — #1825 Web route convention scans

Source: `specs/1825-app-route-convention-scans/spec.md` (Status: Draft). No spec rewrite; requirements below track FR/AC from that file.

## Approach

Add one plain `.ts` test module, `apps/web/src/app-routes.test.ts`, that reads `apps/web/src/App.tsx` (and `apps/web/src/providers/accessControlProvider.ts` for the permission keys) as text with `readFileSync` + `fileURLToPath`, following `single-workspace-subscriber.test.ts` and `error-title.test.ts`. No runtime import of `.tsx` (CONV-FE-07: `node --test` cannot load `.tsx` or resolve `@/`).

Three narrow scans, one assertion family each:

1. **AUTH-04 layout guard** — locate the `<Authenticated key="app">` subtree in the text; collect every `<Route path="...">` outside it and assert the set equals the documented public set (`/login`, `/register`, `/forgot-password`, `/reset-password`, `/invitations/accept`, `/oauth/callback`, `/verify-email`, plus the `path="*"` wildcards). Anything else outside fails.
2. **AUTH-05 permission coverage** — extract `name: "..."` entries from the `resources={` array in `App.tsx`; extract keys from `BUILT_IN_PERMISSION_MAP` plus `projectPermissionMap` in `accessControlProvider.ts`; assert every resource has a key except exactly the four allowlisted exceptions (`notifications` — key-only scopes; `admin-users`, `admin-workspaces`, `admin-audit` — `AdminLayout` blocks non-superusers), each asserted with its reason.
3. **FE-01 create pairing** — extract resources declaring `create: "..."` and assert a matching `<Route path="...">` exists for each (today: `workspaces`, `api-keys`, `webhooks`).

Failure style: one failing name per assertion message (`assert.ok(..., \`route ...\`)`), never a bare `assert.match` that echoes the whole file (FR-006). Each assertion matches one route path or resource name and fails loudly if the registry shape changes instead of falling back to a broad pattern (FR-007); the committed-manifest fallback stays a separate decision.

Why this shape: it is the smallest change that turns three `read:` clauses into runnable checks, reuses the two existing text-scan patterns already in the repo, and adds no toolchain (FR-004).

## Files to change

- `apps/web/src/app-routes.test.ts` (new) — the three scans above; only file with runtime effect (test-only).
- `specs/1825-app-route-convention-scans/plan.md`, `tasks.md`, `checklist.md` (this change) — planning outputs next to `spec.md`.

## Data and contract changes

None. No public interfaces, schemas, persisted data, config, or dependencies. No runtime, routing, or guard behaviour change (spec Out of Scope).

## Test plan

Written first, per AC (mutation checks done by temporarily editing a copy or a scratch edit, then reverting):

- AC-1: `cd apps/web && npm test` passes with the new file included.
- AC-2: move one private route (e.g. `api-keys`) outside the `/` layout — scan fails naming that path; revert.
- AC-3: add a `resources` entry with no `PERMISSION_MAP` key — scan fails naming that resource; revert.
- AC-4: add a `create:` with no matching `<Route path>` — scan fails naming that resource; revert.
- AC-5: add one extra public route or one extra unmapped resource — suite fails (exact-set assertion).
- AC-6: inspect each failure output — names the offender, contains no registry dump.
- Smoke test: `cd apps/web && npm run build` (`tsc --noEmit` + `vite build`, per `package.json` and CI `web-build`) passes unchanged — the change adds a `.test.ts` file excluded from the build.

Quality gate (from `AGENTS.md`, `.agents/areas/web-app.md`, `.github/workflows/ci.yml`): `cd apps/web && npm test` (`web-test` job) and `cd apps/web && npm run build` (`web-build` job). No lint script exists for web; no API/DB changes so no `ruff`/`db-check`.

## Risks

- JSX regex brittleness if `App.tsx` is restructured (nested layouts, new pathless wrappers) — mitigated by narrow assertions that fail loudly (FR-007).
- Generated routes (`projectRoutes.map`, `userSettings.sections.map`) cannot be resolved by text scan — scanner must fail loudly rather than silently pass (spec Edge Cases).
- Wildcard/catch-all placement (`path="*"` inside vs outside the `/` layout) — asserted exactly; a moved splat fails by design.
- Hidden resources (`meta: { hide: true }`) are not exempt — only the four documented exceptions pass.

## Rollback

Delete `apps/web/src/app-routes.test.ts`. No other file changes, so no migration or config revert needed.
