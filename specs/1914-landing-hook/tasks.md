# Tasks — #1914 Project hook for the post-login landing page and the home route

## Phase 1 — Setup and tests first

- [ ] T001 [AC-1] apps/web — baseline gate green before changes: `npm run build` and `npm test` from `apps/web/` (commands per `AGENTS.md` and `.agents/areas/web-app.md`; CI `web-build`/`web-test`). Record the result so a pre-existing failure is not attributed to this change.
- [ ] T002 [AC-1,AC-2,AC-3,AC-4,AC-5,AC-6,AC-7] apps/web/src/lib/postAuthLanding.test.ts — NEW: failing `node --test` tests for the pure resolvers (plain `.ts`, relative `.ts` imports per CONV-FE-07): no hook → `/`; sync and async hook → its path; invitation token wins and a valid recorded destination wins, hook spy never called in either branch; off-origin-looking recorded destinations fall through to the hook; throwing/rejecting hook → `/` with `console.error` captured; `null`/`undefined`/`""`/`/`/protocol-relative/absolute hook results → `/`; query/fragment results kept.

## Phase 2 — Implementation

- [ ] T003 [AC-2,AC-3,AC-4,AC-5,AC-6,AC-7] apps/web/src/lib/postAuthLanding.ts — NEW: `ProjectLandingHook` type; `resolvePostAuthLanding(hook)` (await, `sameOriginPath` normalisation, `/` fallback, `[postAuthLanding]` log on failure); `resolveAfterAuthRedirect({ invitationToken, recordedDest, hook })` (invitation → recorded → hook precedence, importing `./sameOriginPath.ts`).
- [ ] T004 [AC-1] apps/web/src/project/landing.ts — NEW project-owned stub: `projectLandingPath` typed as `ProjectLandingHook | null`, default `null`, doc comment with sync/async examples; runtime-import free. No existing file under `src/project/` is edited.
- [ ] T005 [AC-1,AC-2,AC-6] apps/web/src/providers/authProvider.ts — make `afterAuthRedirect` async: keep the store side effects and order (`pendingInvitationStore`/`returnToStore`), delegate the decision to `resolveAfterAuthRedirect` with the hook from `../project/landing`; `await` it in `login` and `register` `redirectTo`.
- [ ] T006 [P] [AC-2] apps/web/src/pages/LoginPage.tsx — 2FA branch only: `navigate(await afterAuthRedirect(), { replace: true })`. Password branch unchanged (uses the provider's `redirectTo`).
- [ ] T007 [P] [AC-2] apps/web/src/components/AuthConfig.tsx — `OAuthCallbackPage`: `navigate(await afterAuthRedirect(), { replace: true })` inside the existing exchange `.then`. `oauth-callback.ts` unchanged.
- [ ] T008 [AC-8,AC-9] apps/web/src/App.tsx — index route component in place of the bare `DashboardPage`: zero workspaces (via `useWorkspace()`) → render `DashboardPage`; otherwise resolve `resolvePostAuthLanding(projectLandingPath)` once on mount, `<Navigate … replace>` to a usable non-`/` path, else render `DashboardPage` (including while pending).

## Phase 3 — Polish

- [ ] T009 [AC-1,AC-2] apps/web — affected e2e green against the shipped null stub: `npx playwright test e2e/signin-return-to.spec.ts e2e/oauth-callback.spec.ts e2e/security-2fa-login.spec.ts` (mocked API; no backend). Smoke: `npm run build && npm test` green, and sign-in-return-to still lands on `/` with a recorded destination replayed.
- [ ] T010 [polish] docs/UPGRADING.md — §4 stable-surface paragraph for `projectLandingPath`: the shipped stub, the one-time add for existing projects, no action needed to keep current behaviour; quote the one-line release note from `plan.md` for the PR body.
- [ ] T011 [AC-1] apps/web — final quality gate and diff audit: `npm run build` + `npm test` green; `git diff --name-only` shows only the files in `plan.md` (template-owned edits plus the two new lib files and the `landing.ts` stub), no existing `src/project/` file modified, `src/types.ts` untouched.
