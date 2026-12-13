# Plan — #1914 Project hook for the post-login landing page and the home route

Source: `specs/1914-landing-hook/spec.md` (Status: Clarified). Requirements taken from the spec; no spec rewrite. Areas: `area:web-app` (`.agents/areas/web-app.md` read). Conventions touched: CONV-FE-07 (testable logic in a plain `.ts` module), CONV-AUTH-04 (home route stays inside the `/` authenticated layout; no new public route), CONV-FE-04 (route-level `<Navigate>`, as `RequireWorkspace` already does).

## Approach

One project-supplied value, `projectLandingPath`, shipped as a null stub in a new project-owned file, consulted in exactly two places: the post-auth landing decision (step 3, after invitation and recorded destination) and the `/` index route. Adopters set it by editing only that project-owned file; leaving it `null` keeps today's behaviour byte-for-byte in effect.

- New pure module `apps/web/src/lib/postAuthLanding.ts` holds the decision logic with no store, DOM or alias imports (runtime import: `./sameOriginPath.ts` with the `.ts` extension, per CONV-FE-07):
  - `resolvePostAuthLanding(hook)` — awaits the hook, returns its result normalised through `sameOriginPath`, and returns `/` for a missing hook, an empty/off-origin-looking result, or a throw/reject (logged with a `[postAuthLanding]` `console.error`, matching the `[error-boundary]`/`[tokenStore]` precedent). The hook is injected as a parameter so `node --test` can exercise every branch (AC-2, AC-6, AC-7) without importing the auth provider or the project demo package.
  - `resolveAfterAuthRedirect({ invitationToken, recordedDest, hook })` — pure precedence: invitation URL when a token is present; the normalised recorded destination when valid; otherwise `resolvePostAuthLanding(hook)`. The hook is never called in the first two branches (AC-3, AC-4).
- `apps/web/src/providers/authProvider.ts`: `afterAuthRedirect` becomes `async`. It keeps the existing store side effects in the existing order (`pendingInvitationStore.get()` + `returnToStore.clear()` when an invitation is present, otherwise `returnToStore.take()`), then delegates to `resolveAfterAuthRedirect` with `projectLandingPath` imported from `../project/landing`. `login` and `register` already return its value as `redirectTo`, so they gain an `await` and nothing else — that covers password sign-in and registration (registration reaches the provider through `useRegister` in `RegisterPage.tsx`, which needs no change).
- Remaining callers, confirmed by `grep -rn afterAuthRedirect apps/web/src`: the 2FA branch of `pages/LoginPage.tsx` (`navigate(await afterAuthRedirect(), …)`) and `OAuthCallbackPage` in `components/AuthConfig.tsx` (await inside the existing `.then`). The password branch of `LoginPage.tsx` uses `res.redirectTo` from the provider and is unchanged. `components/oauth-callback.ts` is unchanged.
- Home route (`App.tsx`): the index route renders a small local component in place of the bare `DashboardPage`. It reads `useWorkspace()` (the index route already sits inside `WorkspaceProvider`): with zero workspaces it renders `DashboardPage` directly, so the no-workspace card still shows and the workspace guard's redirect to `/` terminates there (AC-9). Otherwise it resolves the hook once on mount: a usable path other than `/` renders `<Navigate … replace>` to it (AC-8); `/`, a missing/declining hook, or a failure renders `DashboardPage`. While the hook is pending it renders `DashboardPage` (no blank screen; a brief dashboard paint before redirecting is accepted — see Risks). The `/login` and `/register` routes' authenticated `<Navigate to="/">` already land on this component, so an already-signed-in visit to those routes follows the hook with no further change (CONV-AUTH-04 unchanged: no route moves in or out of the layout).
- New `apps/web/src/project/landing.ts`: the project-owned stub. It exports `projectLandingPath` typed by the `ProjectLandingHook` type from the lib module (`import type`, erased at runtime), defaulting to `null`, with a doc comment showing the sync/async examples from the issue. It imports no runtime code, so `node --test` loads it (and the lib module) without React, the `@/` alias, or the `.tsx` demo page that `project/index.ts` pulls in — which is why this is a sibling file rather than another export of `project/index.ts`, and why no existing project-owned file is edited.

Admission notes (for plan-check):

- Gate 2: `apps/*/src/project/**` is project-owned (`TEMPLATE_PATHS` line 18). This change adds one new stub file there and edits no existing project-owned file — the same shape as #1965 shipping `project/workspaceSettings.ts` (an empty registration stub). Adopters edit only `landing.ts` afterwards. `docs/UPGRADING.md` §4 gains the additive note (existing projects add the same stub once; no action needed to keep current behaviour), following the workspace-settings paragraph already there. One web area, no rename/move/deletion, no `src/types.ts` change.
- Gate 3: this is the close call, stated plainly. The justification is the #1795 precedent: `src/project/` already houses the template's stable adopter seams (`projectResources`, `projectRoutes`, `projectMenuItems`, `projectPermissionMap`), consumed by one-time spreads in `App.tsx`/`AppLayout.tsx`/`accessControlProvider.ts`. Without this seam every adopter must edit two template-owned edit points (ADMISSION §3: `App.tsx`, and the auth provider) to change the landing page, and re-merge those edits on every update. One typed, null-by-default value in the existing project package removes that per-adopter edit point instead of adding a framework: no registry, no plugin loader, no runtime discovery — a single exported constant, imported directly by its two template call sites. If plan-check judges this an override layer under Gate 3, that verdict needs the maintainer (§5 exception); the plan does not hide that call.
- Gate 0: milestone 3, started per dispatch. Gate 1: plumbing (identity/sign-in landing), not a domain feature.

Why not `projectHomeElement` (the issue's alternative): two seam values for one decision would let the landing page and the home page disagree, and an element cannot express a state-dependent redirect (the only-record example). The redirect shape keeps one value and one fallback rule serving both routes.

## Files to change

- NEW `apps/web/src/lib/postAuthLanding.ts` — `ProjectLandingHook` type, `resolvePostAuthLanding`, `resolveAfterAuthRedirect`, `resolveHomeRoute` (the pure home-route decision: zero workspaces → dashboard, usable hook path → navigate, otherwise dashboard) (AC-2–AC-9).
- NEW `apps/web/src/lib/postAuthLanding.test.ts` — `node --test` coverage of every branch above, written first (AC-1–AC-9).
- NEW `apps/web/src/project/landing.ts` — project-owned stub: `export const projectLandingPath: ProjectLandingHook | null = null` with doc comment (AC-1 default; the file adopters edit).
- `apps/web/src/providers/authProvider.ts` — async `afterAuthRedirect` delegating to the lib module; `await` in `login`/`register` `redirectTo` (AC-1, AC-2, AC-6).
- `apps/web/src/pages/LoginPage.tsx` — `await` in the 2FA branch only (AC-2).
- `apps/web/src/components/AuthConfig.tsx` — `await` in `OAuthCallbackPage`'s `.then` navigation (AC-2).
- `apps/web/src/App.tsx` — local home-route component at the index route, delegating the decision to `resolveHomeRoute` (zero-workspace → `DashboardPage`; resolved hook path → `<Navigate replace>`; otherwise `DashboardPage`) (AC-8, AC-9).
- `docs/UPGRADING.md` — §4 stable-surface paragraph for `projectLandingPath` (polish).

Unchanged, deliberately: `pages/RegisterPage.tsx` (provider `redirectTo` path), `components/oauth-callback.ts`, `lib/sameOriginPath.ts` (reused), `types.ts`, and every existing file under `src/project/` (including `project/index.ts`).

## Data and contract changes

New TypeScript-only contracts: the `ProjectLandingHook` type, the two resolver functions (internal to the web app), and `projectLandingPath` as a new stable-surface export (UPGRADING §4). No backend, schema, migration, config, env-var, dependency, or URL changes. Behaviour change is opt-in only: with the shipped `null` stub every flow and the home route behave as today. The one release-note line for the squash commit: `Added a project landing-path hook (apps/web/src/project/landing.ts): set projectLandingPath to change where sign-in lands and what / shows; null (the shipped stub) keeps current behaviour. Existing projects add the stub file once — see docs/UPGRADING.md §4.`

## Test plan

Unit tests first (CONV-FE-07 pattern: plain `.ts`, relative `.ts` imports, `node:assert`/`node:test`, as in `lib/sameOriginPath.test.ts` and `components/oauth-callback.test.ts`):

- AC-1/AC-2: resolver with no hook, a sync hook, and an async hook — `/`, `/things`, `/things`.
- AC-3/AC-4: invitation token and valid recorded destination win over a hook, with a spy asserting the hook is never called; invitation URL shape matches today's (`/invitations/accept?token=…`).
- AC-5: recorded destinations `//evil.example/x`, `/\evil.example/x` fall through to the hook.
- AC-6: throwing and rejecting hooks resolve to `/`, the sign-in-facing result is the fallback, and `console.error` is captured (stub/restore pattern from `utils/storage.test.ts`).
- AC-7: hook returning `null`, `undefined`, `""`, `/`, `//evil.example/x`, `https://evil.example/x` all resolve to `/`; a result with query/fragment (`/things?x=1#y`) is kept.

Caller wiring (AC-2 across the four flows) cannot be unit-imported (`authProvider.ts`/`LoginPage.tsx`/`AuthConfig.tsx` pull providers, alias imports and `.tsx`), so it is proven by `tsc` (a missed `await` is a type error: `Promise<string>` is not assignable to the navigation targets) plus the existing e2e specs, which already pin sign-in landing, the OAuth exchange, and the 2FA round trip against the shipped null stub.

Smoke test (smallest real run): `cd apps/web && npm run build && npm test`, then the existing browser flow `apps/web/e2e/signin-return-to.spec.ts` (mocked API, no backend) confirming a null hook still lands sign-ins on `/` and the recorded destination still replays.

Quality gate (from `AGENTS.md` Frontend notes and `.agents/areas/web-app.md` Checks; CI jobs `web-build`/`web-test`, Node 24): `cd apps/web && npm run build` (runs `tsc --noEmit` first) and `cd apps/web && npm test`. Affected e2e: `cd apps/web && npx playwright test e2e/signin-return-to.spec.ts e2e/oauth-callback.spec.ts e2e/security-2fa-login.spec.ts` (scripts in `apps/web/package.json`). Baseline first (T001) so a pre-existing failure is not attributed to this change.

## Risks

- Gate 3 judgement: a reviewer may read any hook as an override layer. Mitigation is the recorded justification above (removes a per-adopter edit to two template-owned files; #1795 placement; null default). If rejected, the fallback is documenting the auth-provider/App.tsx edit points — that is a plan-check/maintainer decision, not a build-time one.
- Missed caller: `afterAuthRedirect` has exactly four call sites (grep-confirmed: `authProvider` login/register, `LoginPage` 2FA, `AuthConfig` OAuth). Making it async turns any missed `await` into a `tsc` error, and T001's baseline plus the build gate catch it.
- Redirect loop: hook path is workspace-scoped and the user has no workspace, or the hook returns `/`. Closed by construction: home component renders the default page for zero-workspace users and for a `/` result, and the pure resolver only ever returns a same-origin path or `/`.
- Dashboard flash: while an async hook resolves on `/`, `DashboardPage` paints briefly before the redirect. Accepted (no blank screen, Gate 4); only visible when an adopter sets an async hook.
- Hook never settles: sign-in navigation and the home redirect wait on it. Specified out of scope (no timeout AC); a failing hook still falls back per AC-6.
- Adopter upgrade: an adopter copy without `project/landing.ts` fails `tsc` loudly on the new import — intended (Gate 4, never silent), with the one-time stub step in UPGRADING §4.

## Rollback

Two levels, no data involved. Adopter-level: set `projectLandingPath` back to `null` — landing and `/` return to current behaviour with no template change. Template-level: revert the branch commits (or the squash commit). The resolver module, the async signature, the two `await` call sites and the home-route component all revert together; `project/landing.ts` can stay or go harmlessly. No migration, config or persisted state to undo.
