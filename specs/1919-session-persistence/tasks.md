# Tasks: session persistence across reload (#1919)

Phases: Setup and tests first, Implementation, Polish. `[P]` marks tasks that
can run in parallel with neighbours (different files, no dependency). Every
AC appears in at least one task; every task names an AC or a polish purpose.

## Setup and tests first

Test placement (plan-check PC2-01): `node --test` cannot load
`dataProvider.ts` / `authProvider.ts` (`import.meta.env` plus runtime axios /
simple-rest imports). Behavioral coverage therefore lives in Playwright e2e
against `e2e/mock-api.ts` (route counting, delayed/stalling refresh routes);
`node --test` covers only the extracted plain-`.ts` expiry logic and source
wiring scans (the `sorters.test.ts` precedent).

- [x] T001 [P] [AC-4] apps/web/e2e/session-persistence.spec.ts — failing e2e: boot with local storage cleared (no marker) but a valid cookie sends exactly one refresh and authenticates on the same page; boot with no live cookie sends exactly one refresh, is rejected, and shows sign-in (marker gate in `ensureSession()`).
- [x] T002 [P] [AC-7] apps/web/e2e/session-persistence.spec.ts — failing e2e, pinned per PC2-02: `logout()` awaits `POST /auth/logout`; on failure it returns `{success: false}` and does NOT `clearForUser`/redirect (page and identity stay); on success it clears and redirects, and a subsequent boot does not restore the session (single rejected refresh, stays on sign-in).
- [x] T003 [P] [AC-3] apps/web/src/providers/tokenExpiry.ts (+ `tokenExpiry.test.ts`) — failing unit tests for the extracted pure `isAccessTokenExpired`: honors `exp` with skew (future-`exp` sent as-is, past-`exp` refreshed before use, unparseable sent without client-side logout), plus a source scan that `dataProvider.ts` refreshes before send on an expired token.
- [x] T004 [AC-1] apps/web/e2e/session-persistence.spec.ts — failing e2e: reload with still-valid session restores authenticated state on the same page with no credential prompt (`check()` boot ordering).
- [x] T005 [AC-2] apps/web/e2e/session-persistence.spec.ts — failing e2e: boot with no in-memory token but live cookie sends exactly one silent refresh and authenticates (`ensureSession()` / `tryRefresh()`), independent of any local marker.
- [x] T006 [AC-5] apps/web/e2e/session-persistence.spec.ts — failing e2e: concurrent boot-time callers against a delayed refresh route produce exactly one refresh POST (shared `refreshPromise` single-flight, counted via mock-api requests).
- [x] T007 [AC-6] apps/web/e2e/session-persistence.spec.ts — failing e2e: server-rejected cookie session redirects to sign-in exactly once with no further refresh attempts in that boot.
- [x] T008 [AC-8] apps/web/e2e/session-persistence.spec.ts — failing e2e: stalled refresh POST (delayed beyond the 15s axios timeout) settles boot to sign-in within the documented bound.

## Implementation

- [x] T009 [AC-4,AC-7] apps/web/src/utils/storage.ts + apps/web/src/providers/dataProvider.ts — remove the marker: delete `SESSION_KEY` (`tf_has_session`) and the `sessionHint` helpers and their calls in `tokenStore.setTokens`/`clear`/`clearForUser`; make `ensureSession()` always call `tryRefresh()` (drop the gate and import).
- [x] T010 [AC-1,AC-2,AC-7] apps/web/src/providers/authProvider.ts — fix boot restore via `check()` silent-refresh trigger (`getIdentity()` changes only if a failing e2e proves the boot-ordering gap); make `logout()` reliable per PC2-02: await `/auth/logout`, on failure return `{success: false}` with no `clearForUser`/redirect and no retry, on success clear and redirect — so a failed revocation cannot be silently undone by the next boot.
- [x] T011 [AC-2,AC-3,AC-5,AC-8] apps/web/src/providers/dataProvider.ts — fix `ensureSession()` / `tryRefresh()` single-flight, refresh-before-send on expired token, and bounded timeout; keep the `capturedAccess` sign-out-race guard.
- [x] T012 [AC-6] apps/web/src/providers/dataProvider.ts — fix dead-session path: single `forceLogout()` redirect with `returnToStore` replay, `session revoked` fast path, no retry loops.
- [x] T013 [P] [AC-5] apps/web/src/providers/refreshLock.ts — only if T006 proves cross-tab double refresh: adjust `withRefreshLock` usage so the losing tab does not issue a second rotation; otherwise leave untouched. (Evaluated: AC-5 e2e showed one POST with the existing lock; untouched.)
- [x] T014 [P] [AC-1,AC-2] apps/web/src/utils/credentialPost.ts — only if the session audit finds a credential path gap: keep `postCredentials` reset ordering covering session establishment; otherwise leave untouched. (Evaluated: no credential-path gap found; login/register/2FA/OAuth e2e pass; untouched.)
- [x] T018 [AC-4] apps/web/e2e/mock-api.ts + apps/web/e2e/signin-return-to.spec.ts (+ `signin-workspace-header.spec.ts`, `security-2fa-login.spec.ts` per PC2-03) — remove `tf_has_session` seeding from both mocks (and dead seeding in `profile-form.spec.ts`); make `mockApi`'s generic handler set the session on `POST /auth/login` (pinned to that handler only — `mockApiTwoFactor`'s `/auth/login` challenge route must NOT set the session) and flip the mock session off on `POST /auth/logout` like the real revocation; update tests that pre-flip via `api.signIn()` before submitting credentials (notably "a 401 mid-session …" in `signin-return-to.spec.ts` and the 2FA verify caller in `signin-workspace-header.spec.ts:85`, whose custom route must flip on its credential POST) so a re-check on `/login` cannot restore the session before the form is filled. `security-2fa-login.spec.ts:60` already flips inside its custom `/auth/2fa/login` handler on success only — keep that pattern.

## Polish

- [x] T015 [polish] apps/web/src/providers/authProvider.ts — re-run full AC test set plus `cd apps/web && npm test` (web-test) until green.
- [x] T016 [polish] apps/web/src/providers/dataProvider.ts — smoke test via `make dev` (api :8000, web :5173): sign in, reload seconds later stays authenticated; clear local storage only, reload stays authenticated via the cookie; expired-token reload restores silently; sign-out reload stays signed out (no resurrection); logged-out load shows sign-in after one accepted 401 refresh.
- [x] T017 [polish] specs/1919-session-persistence/plan.md — run quality gate `cd apps/web && npm run build` (web-build: `tsc --noEmit` + Vite) and confirm tracked files end with a newline; no api/db checks needed (web-only change).
- [x] T019 [polish] apps/web/e2e/signin-return-to.spec.ts — run the mocked-session e2e (`cd apps/web && npm run test:e2e -- e2e/signin-return-to.spec.ts e2e/profile-form.spec.ts e2e/signin-workspace-header.spec.ts e2e/security-2fa-login.spec.ts e2e/session-persistence.spec.ts` per PC2-03) and confirm green with no marker seeding anywhere (`grep tf_has_session` clean in `apps/web/src` and `apps/web/e2e`, except the storage-clearing init script in `session-persistence.spec.ts` that simulates evicted storage and the doesNotMatch scans in `tokenExpiry.test.ts`).
