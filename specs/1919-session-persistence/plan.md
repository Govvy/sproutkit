# Plan: session persistence across reload (#1919)

Spec: `specs/1919-session-persistence/spec.md` (Draft, area:web-app).
Amended after plan-check approve round 1: the owner's 2026-12-08 comment
reports a tested reference fix that conflicts with AC-4 as first written
(see spec Clarifications). This amendment follows that direction — boot
always attempts one silent refresh, the `tf_has_session` marker is removed,
sign-out revocation is made reliable, and the mocked e2e session is updated
to match. Diagnosis order and conditional T013/T014 logic are kept.

## Approach

The access token lives in module memory only (`tokenStore` in
`apps/web/src/utils/storage.ts`), so every reload starts with no token and
depends on one silent refresh (`check()` → `ensureSession()` → `tryRefresh()`
POST `/auth/refresh` with the HttpOnly cookie). The reported symptom — reload
seconds after sign-in drops the session — means that restore path fails or
never runs, and the app then treats a live session as signed out.

The fix stays in the web session layer. Backend token lifetimes, rotation
policy, and token storage medium are out of scope (spec Out of Scope); backend
files (`apps/api/src/api/routes/auth.py`,
`apps/api/src/core/security/cookies.py`,
`apps/api/src/core/security/tokens.py`) are read-only context for cookie
delivery (Secure/SameSite/path/domain) and refresh-endpoint behavior.

Diagnosis order (cheapest, most likely first — implementer confirms with code
reading and failing tests before changing behavior):

1. Boot ordering: `check()` does the silent refresh, but `getIdentity()`
   returns `null` immediately when there is no in-memory token, without
   ensuring the session first. Confirm whether refine resolves the
   `Authenticated` guard / identity query from that `null` before `check()`'s
   refresh settles, which would bounce a live session to `/login`.
2. Marker gate (confirmed bug for the cleared-storage case): `sessionHint`
   gates the boot refresh (`ensureSession()` returns `false` without a POST
   when the marker is absent), so a valid HttpOnly cookie is never tried
   once local storage is cleared/evicted. Planned fix per the 2026-12-08
   reference: `ensureSession()` always calls `tryRefresh()`, and the
   `tf_has_session` marker plus its helpers are removed. Audit every caller
   before deleting (`tokenStore.setTokens` sets it; `tokenStore.clear`,
   `tokenStore.clearForUser` clear it; `ensureSession()` reads it; e2e
   seeding in `mock-api.ts` / `profile-form.spec.ts`), and confirm no other
   path relied on the marker to suppress a refresh. Keep this step in the
   diagnosis order: the remaining boot/expiry/cookie causes below are still
   ruled in or out by tests before behavior changes land.
3. Cookie delivery: confirm the refresh POST actually carries the cookie —
   same-origin `API_URL` (`/api/v1` via the Vite `"/api/"` proxy) with
   `withCredentials`, versus a `VITE_API_URL` cross-origin override; cookie
   `Secure` over plain http, `SameSite`, path/domain, and proxy stripping.
   Read `cookies.py` + `auth.py`, reproduce with dev-server network log.
4. Expiry evaluation: `isAccessTokenExpired` (`atob` payload parse, `exp`
   seconds vs ms, 10s skew buffer, unparseable → send and let the server
   decide). A just-issued token evaluated as expired causes a needless refresh
   on every boot (rotation churn, double-refresh risk); an expired token
   evaluated as valid causes a 401-then-retry instead of refresh-before-use.
5. Single-flight: `refreshPromise` shares one exchange across concurrent
   in-tab callers, but `withRefreshLock` serializes cross-tab callers by
   queueing (exclusive lock) rather than sharing the result — confirm the
   losing tab does not issue a second rotation with an already-rotated cookie
   (read as replay → revoke). Keep the in-tab promise-sharing; change lock
   usage only if the failing test proves a double POST.
6. Death/race handling: `forceLogout` acts only when a token is present and
   records `returnToStore` before the full-page bounce; `onError` clears the
   session so the next `check()` fails its single refresh and stops. Confirm
   a dead session settles exactly once with no retry loop within that boot, a
   stalled refresh settles within its bound (current 15s timeout), and an
   in-flight refresh success cannot resurrect a session the user just ended
   (the `capturedAccess` guard). Also confirm sign-out reliability (FR-007):
   `logout()` currently fires `post("/auth/logout")` without awaiting it, so
   once the marker is gone a failed revocation would let the next boot
   restore the cookie session — pin one observable (PC2-02): await the
   revocation; on failure return `{success: false}` with no
   `clearForUser`/redirect and no retry, with a failing test for the
   failed-revocation case.

Why this design: it keeps the smallest complete change — one restore path,
one shared refresh promise, no local marker — and fixes the root cause in
shared code (`dataProvider.ts` / `authProvider.ts` / `storage.ts`) instead
of adding options, config, new storage, or backend changes nobody asked
for.

## Files to change

- `apps/web/src/providers/authProvider.ts` — `check()` silent-restore trigger
  and `getIdentity()` boot behavior (ensure session before returning `null`);
  `logout()` reliability (PC2-02 pinned): await the `/auth/logout`
  revocation; on failure return `{success: false}` without `clearForUser`
  or redirect, on success clear and redirect, instead of the current
  fire-and-forget post; `onError()` cache clearing stays consistent.
- `apps/web/src/providers/dataProvider.ts` — `ensureSession()` always calls
  `tryRefresh()` (remove the `sessionHint` gate and import); request
  interceptor (`isAccessTokenExpired` refresh-before-send), `tryRefresh()`
  single-flight + timeout, response-interceptor 401 retry vs `forceLogout()`
  (single redirect, `returnToStore` replay, `session revoked` fast path).
- `apps/web/src/utils/storage.ts` — remove `SESSION_KEY` (`tf_has_session`)
  and the `sessionHint` helpers, plus their calls in `tokenStore.setTokens`,
  `tokenStore.clear`, and `tokenStore.clearForUser`; other stores and
  `resetSessionState` ordering stay intact.
- `apps/web/src/providers/refreshLock.ts` — `withRefreshLock` /
  `hasRefreshLock` only if the failing test proves cross-tab double refresh;
  otherwise untouched.
- `apps/web/src/utils/credentialPost.ts` — `postCredentials` reset ordering
  only if the session audit finds a gap on a credential path; otherwise
  untouched.
- `apps/web/e2e/mock-api.ts` — remove `tf_has_session` seeding from both
  `mockApi` and `mockApiTwoFactor` (the seed-once init script goes with it
  if nothing else needs it); in `mockApi`, set the mocked session on
  `POST /auth/login` (like the existing OAuth-token and 2FA-login handlers)
  so the form submit, not a pre-submit `signIn()` flip, establishes it.
- `apps/web/e2e/signin-return-to.spec.ts` — update the tests that flip the
  mock via `api.signIn()` before submitting the form (notably the
  2026-12-08-flagged "a 401 mid-session records the current page and replays
  it after sign-in" test) to rely on the login-established session; a
  re-check on `/login` must not restore the session before the form is
  filled. Remove any now-dead `tf_has_session` seeding in
  `apps/web/e2e/profile-form.spec.ts` found by the same grep sweep.
- Existing colocated unit tests (`apps/web/src/utils/storage.test.ts`,
  `apps/web/src/providers/refreshLock.test.ts`, plus interceptor/refresh
  coverage colocated with the provider under test per the repo `*.test.ts`
  pattern using plain `.ts` modules, relative `./x.ts` imports, no `@/`
  alias) — extended first, per AC, before behavior changes.

Backend files are context only (no change):
`apps/api/src/api/routes/auth.py`, `apps/api/src/core/security/cookies.py`,
`apps/api/src/core/security/tokens.py`.

## Data and contract changes

None to the backend or wire contract. No public interfaces, config, or
dependencies change. No new env vars. The `/auth/refresh` and
`/auth/logout` request/response shapes, the HttpOnly cookie transport, and
the in-memory access token stay as-is. The only persisted-state change is
removal of the `tf_has_session` local-storage key. Logged-out boots now send
one refresh request that returns 401 (accepted; with no cookie sent it does
not charge the auth rate limiter — `auth.py` returns 401 for a missing
refresh token before the limiter check). The refresh timeout value
(currently 15s in `tryRefresh()`) is documented as the AC-8 bound if kept;
any change to it is a one-line constant change, not a contract change.

## Test plan

Tests first (before behavior changes), one failing test per AC, run with the
documented web commands (`cd apps/web && npm test` — `node --test`,
stdlib only; `cd apps/web && npm run build` runs `tsc --noEmit` + Vite):

- AC-1 (valid token survives reload): boot with a still-valid token + live
  cookie restores authenticated state on the same page with no credential
  prompt and (per FR-001/FR-002 intent) no unnecessary refresh.
- AC-2 (expired token + live cookie): boot with no in-memory token performs
  exactly one silent refresh and authenticates.
- AC-3 (expiry honored): future-`exp` token (beyond skew) is sent as-is with
  no pre-refresh; past-`exp` token is refreshed before use; unparseable token
  is sent and the server decides.
- AC-4 (no marker): boot with local storage cleared (no marker) but a valid
  cookie sends exactly one refresh and authenticates; boot with no live
  cookie sends exactly one refresh, is rejected, and shows sign-in.
- AC-5 (concurrency): 3+ simultaneous boot-time callers with an expired token
  produce exactly one refresh network request (mock the POST, count calls).
- AC-6 (dead session): server-rejected cookie → single redirect to sign-in,
  no further refresh attempts in that boot.
- AC-7 (signed out): after sign-out completes (revocation done), boot does
  not restore the session — its single refresh is rejected and sign-in
  stays; a failed revocation returns `{success: false}` with no local
  clear or redirect (PC2-02).
- AC-8 (stalled refresh): blocked refresh POST still settles boot to
  authenticated-or-sign-in within the documented bound (fake timers).
- E2E (mocked session): `e2e/signin-return-to.spec.ts` passes with no marker
  seeding and the session established on `POST /auth/login`, including the
  "a 401 mid-session records the current page and replays it after sign-in"
  test; run via `cd apps/web && npm run test:e2e -- e2e/signin-return-to.spec.ts`
  (plus `profile-form.spec.ts` if its seeding was removed).

Smoke test (smallest real run of the built artifact, per repo docs): `cd
apps/web && npm run build`, then `make dev` (api :8000, web :5173 per
`AGENTS.md`; override with `API_PORT=`/`WEB_PORT=` if taken) and manually
sign in → reload seconds later → stays authenticated on the same page;
clear local storage only → reload → still authenticated via the cookie;
reload with expired access token → silent restore; sign out → reload stays
on sign-in and does not resurrect; logged-out load → sign-in after one
accepted 401 refresh in the console.

Quality gate (from `AGENTS.md` + `.agents/areas/web-app.md` + CI): `cd
apps/web && npm run build` (web-build: typecheck + build) and `cd apps/web
&& npm test` (web-test). Web has no lint script. API lint/tests and `make
db-check` are unaffected (no api/db changes). Every tracked file ends with a
newline.

## Risks

- Touching the auth hot path can log users out or loop redirects; mitigated
  by failing-tests-first, single-flight preservation, and the smoke test.
- Removing the marker makes sign-out reliability load-bearing: if the
  `/auth/logout` revocation fails fire-and-forget, the next boot restores the
  session. Mitigated by the FR-007/AC-7 reliability requirement and its
  failing test landing with (or before) marker removal.
- Every logged-out boot now sends one refresh that 401s (console error);
  accepted per spec. Confirm the no-cookie path stays pre-limiter on the
  backend (read-only check, no backend change).
- Over-fixing rotation/replay (sibling-tab grace, #924) or storage-medium
  changes (#137) expands scope; both are explicitly out of scope — stop at
  the single-exchange + single-redirect behavior the ACs pin.
- Cookie `Secure`/SameSite behavior differs between dev (http) and prod
  (https/nginx); verify against the dev proxy setup, not an absolute-URL
  override, and keep the fix transport-agnostic.
- Fake-timer and `navigator.locks` mocking can make AC-5/AC-8 tests
  environment-sensitive; follow the existing `refreshLock.test.ts` mock
  pattern (save/restore `navigator`) and keep time-bound assertions loose.

## Rollback

Revert the single PR (web-only change, no migrations, no persisted-schema
change). No data migration to undo; users re-authenticate on next load. If
the refresh-timeout constant changed, reverting restores the prior bound.
