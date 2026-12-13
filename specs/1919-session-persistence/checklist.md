# Checklist: session persistence across reload (#1919)

- [x] CHK001 Is AC-1 measurable — sign in, reload within seconds with a still-valid token, stays authenticated on the same page with no prompt?
- [x] CHK002 Is AC-2 measurable — reload with no in-memory token but live cookie sends exactly one silent refresh (countable POSTs) and authenticates?
- [x] CHK003 Is AC-3 measurable — future-`exp` sent as-is vs past-`exp` refreshed before use, with the skew tolerance stated in the test?
- [x] CHK004 Is AC-4 measurable — boot with no marker / cleared local storage but a valid cookie sends exactly one refresh (network count) and authenticates; boot with no live cookie sends exactly one refresh, rejected, and shows sign-in?
- [x] CHK005 Is AC-5 measurable — 3+ simultaneous boot callers produce exactly one refresh network request?
- [x] CHK006 Is AC-6 measurable — dead cookie session redirects to sign-in exactly once (single navigation) with no further refresh attempts in that boot?
- [x] CHK007 Is AC-7 measurable — after sign-out completes revocation, boot does not restore the session (single rejected refresh, stays on sign-in), and a failed revocation is not silently treated as completed sign-out?
- [x] CHK008 Is AC-8 measurable — stalled refresh settles boot within the documented bound (timeout value named in code/test)?
- [x] CHK009 Does every FR (FR-001..FR-008) map to at least one AC and one task (no orphan requirement)?
- [x] CHK010 Does every task name an AC or a polish purpose (no task without a reason)?
- [x] CHK011 Is the fix scoped to the web session layer with backend files read-only (no token-lifetime, rotation, or storage-medium changes per Out of Scope)?
- [x] CHK012 Are all named files/functions confirmed — `authProvider.ts` (`check`, `getIdentity`, `logout`, `onError`), `dataProvider.ts` (`ensureSession`, `tryRefresh`, `isAccessTokenExpired`, `forceLogout`), `storage.ts` (`tokenStore`, `sessionHint` to be removed), `refreshLock.ts` (`withRefreshLock`), `credentialPost.ts` (`postCredentials`), `e2e/mock-api.ts` (`mockApi`, `mockApiTwoFactor`), `e2e/signin-return-to.spec.ts` — with no invented paths?
- [x] CHK013 Do T013/T014 stay conditional (untouched unless failing tests prove the gap) to keep the diff minimal?
- [x] CHK014 Does the test plan run tests first per AC using the repo's documented commands (`cd apps/web && npm test`, `cd apps/web && npm run build`) with colocated plain-`.ts` tests (relative `./x.ts` imports, no `@/` alias)?
- [x] CHK015 Is the smoke test the smallest real run the repo documents (`npm run build` + `make dev` sign-in/reload check) rather than a static page load?
- [x] CHK016 Does the plan cover the 2026-12-08 consequences — marker removal sweep (storage helpers, `ensureSession` gate, e2e seeding), session-on-`POST /auth/login` mock fix for `signin-return-to.spec.ts`, logout-reliability test, and the accepted logged-out 401 (no rate-limiter charge with no cookie)?
