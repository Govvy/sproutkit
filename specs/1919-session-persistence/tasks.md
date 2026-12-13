# Tasks: session persistence across reload (#1919)

Phases: Setup and tests first, Implementation, Polish. `[P]` marks tasks that
can run in parallel with neighbours (different files, no dependency). Every
AC appears in at least one task; every task names an AC or a polish purpose.

## Setup and tests first

- [ ] T001 [P] [AC-4] apps/web/src/providers/dataProvider.ts — failing test: boot with no `sessionHint` marker / cleared local storage but a valid cookie sends exactly one refresh and authenticates; boot with no live cookie sends exactly one refresh, is rejected, and shows sign-in (marker gate in `ensureSession()`).
- [ ] T002 [P] [AC-7] apps/web/src/providers/authProvider.ts — failing test: after `logout()` completes revocation (`clearForUser` path), boot does not restore the session (single rejected refresh, stays on sign-in); a failed `/auth/logout` revocation is not silently treated as a completed sign-out.
- [ ] T003 [P] [AC-3] apps/web/src/providers/dataProvider.ts — failing tests: `isAccessTokenExpired` honors `exp` with skew (future-`exp` sent as-is, past-`exp` refreshed before use, unparseable sent without client-side logout).
- [ ] T004 [AC-1] apps/web/src/providers/authProvider.ts — failing test: reload with still-valid session restores authenticated state on the same page with no credential prompt (`check()` + `getIdentity()` boot ordering).
- [ ] T005 [AC-2] apps/web/src/providers/dataProvider.ts — failing test: boot with no in-memory token but live cookie sends exactly one silent refresh and authenticates (`ensureSession()` / `tryRefresh()`), independent of any local marker.
- [ ] T006 [AC-5] apps/web/src/providers/dataProvider.ts — failing test: 3+ simultaneous boot-time callers with expired token produce exactly one refresh POST (shared `refreshPromise` single-flight).
- [ ] T007 [AC-6] apps/web/src/providers/dataProvider.ts — failing test: server-rejected cookie session redirects to sign-in exactly once with no further refresh attempts (`forceLogout()` + `session revoked` fast path + `onError()`).
- [ ] T008 [AC-8] apps/web/src/providers/dataProvider.ts — failing test: stalled refresh POST settles boot to authenticated-or-sign-in within the documented bound (timeout path).

## Implementation

- [ ] T009 [AC-4,AC-7] apps/web/src/utils/storage.ts + apps/web/src/providers/dataProvider.ts — remove the marker: delete `SESSION_KEY` (`tf_has_session`) and the `sessionHint` helpers and their calls in `tokenStore.setTokens`/`clear`/`clearForUser`; make `ensureSession()` always call `tryRefresh()` (drop the gate and import).
- [ ] T010 [AC-1,AC-2,AC-7] apps/web/src/providers/authProvider.ts — fix boot restore: `check()` silent-refresh trigger and `getIdentity()` so it ensures the session instead of returning `null` before the refresh settles; make `logout()` reliable (await/confirm `/auth/logout` revocation before `clearForUser`/redirect, surface or retry failure) so a failed revocation cannot be silently undone by the next boot.
- [ ] T011 [AC-2,AC-3,AC-5,AC-8] apps/web/src/providers/dataProvider.ts — fix `ensureSession()` / `tryRefresh()` single-flight, refresh-before-send on expired token, and bounded timeout; keep the `capturedAccess` sign-out-race guard.
- [ ] T012 [AC-6] apps/web/src/providers/dataProvider.ts — fix dead-session path: single `forceLogout()` redirect with `returnToStore` replay, `session revoked` fast path, no retry loops.
- [ ] T013 [P] [AC-5] apps/web/src/providers/refreshLock.ts — only if T006 proves cross-tab double refresh: adjust `withRefreshLock` usage so the losing tab does not issue a second rotation; otherwise leave untouched.
- [ ] T014 [P] [AC-1,AC-2] apps/web/src/utils/credentialPost.ts — only if the session audit finds a credential path gap: keep `postCredentials` reset ordering covering session establishment; otherwise leave untouched.
- [ ] T018 [AC-4] apps/web/e2e/mock-api.ts + apps/web/e2e/signin-return-to.spec.ts — remove `tf_has_session` seeding from `mockApi` and `mockApiTwoFactor` (and any dead seeding in `profile-form.spec.ts`); make the mock set the session on `POST /auth/login` and update the sign-in tests that pre-flip via `api.signIn()` (notably "a 401 mid-session records the current page and replays it after sign-in") so a re-check on `/login` cannot restore the session before the form is filled.

## Polish

- [ ] T015 [polish] apps/web/src/providers/authProvider.ts — re-run full AC test set plus `cd apps/web && npm test` (web-test) until green.
- [ ] T016 [polish] apps/web/src/providers/dataProvider.ts — smoke test via `make dev` (api :8000, web :5173): sign in, reload seconds later stays authenticated; clear local storage only, reload stays authenticated via the cookie; expired-token reload restores silently; sign-out reload stays signed out (no resurrection); logged-out load shows sign-in after one accepted 401 refresh.
- [ ] T017 [polish] specs/1919-session-persistence/plan.md — run quality gate `cd apps/web && npm run build` (web-build: `tsc --noEmit` + Vite) and confirm tracked files end with a newline; no api/db checks needed (web-only change).
- [ ] T019 [polish] apps/web/e2e/signin-return-to.spec.ts — run the mocked-session e2e (`cd apps/web && npm run test:e2e -- e2e/signin-return-to.spec.ts`, plus `profile-form.spec.ts` if its seeding changed) and confirm green with no marker seeding anywhere (`grep tf_has_session` clean in `apps/web/src` and `apps/web/e2e`).
