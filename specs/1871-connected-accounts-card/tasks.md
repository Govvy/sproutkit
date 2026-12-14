# Tasks: Connected accounts card and identity cleanup (#1871)

## Phase 1 — Setup and tests first

- [ ] T001 [P] [AC-5, AC-6] apps/api/tests/test_oauth_linking.py — add redirect-destination tests: replayed link token at authorize and already-linked callback return 302 to the profile security path with the allowlisted error; extend the deleted-user generic-failure test with the same path assertion (red first)
- [ ] T002 [P] [AC-1, AC-2, AC-10] apps/web/src/pages/settings/profile/sections/connected-accounts.test.ts — unit tests for the pure helpers: email fallback, provider display-name fallback to raw id, linked/error param parsing including unknown-error-to-generic mapping (red first)
- [ ] T003 [P] [AC-4, AC-13] apps/web/src/components/oauth-callback.test.ts — extend with linked-outcome guard and linked profile href encoding tests (red first)
- [ ] T004 [AC-15] apps/api/tests/test_oauth_linking.py — run the two existing delete-account identity tests on the build base and record green; no code change expected (verification only)
- [ ] T005 [AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8, AC-9, AC-10, AC-11, AC-12, AC-14] apps/web/e2e/connected-accounts.spec.ts — e2e spec with spec-local mock routes (identities list/unlink, config override, link-token mint, authorize redirect, linked token exchange) covering list, empty, loading, error+retry, link round trip, returned-param toasts, unlink cancel/success/refusal, no-providers, and member-editor absence

## Phase 2 — Implementation

- [ ] T006 [AC-5, AC-6] apps/api/src/api/routes/oauth.py — add the link-mode error redirect helper (same allowlist masking, profile security destination) and use it only at the authorize invalid-link-token site and the callback link-failure site
- [ ] T007 [P] [AC-1] apps/web/src/types.ts — add the OAuthIdentity type matching the list endpoint items
- [ ] T008 [P] [AC-14] apps/web/src/i18n/locales/en/common.json — add the profile.connected_accounts.* keys (title, columns, empty, no-email, link/unlink, confirm dialog, toasts, link-error messages, load states)
- [ ] T009 [AC-1, AC-2, AC-10] apps/web/src/pages/settings/profile/sections/connected-accounts.ts — pure helpers: email fallback, provider label, linked/error outcome parsing
- [ ] T010 [AC-4, AC-13] apps/web/src/components/oauth-callback.ts — linked-outcome guard and linked profile href pure helpers
- [ ] T011 [AC-4, AC-13] apps/web/src/components/AuthConfig.tsx — exchangeOAuthCode branches on the linked outcome before any session teardown or token storage (non-linked paths reset session state before authenticated calls, preserving today's postconditions); OAuthCallbackPage navigates to the profile security href and re-stamps the consumed-code latch
- [ ] T012 [AC-1, AC-2, AC-3, AC-7, AC-8, AC-9, AC-10, AC-11, AC-14] apps/web/src/pages/settings/profile/sections/ConnectedAccountsCard.tsx — card with list loading/error+retry/empty states, per-provider link actions (CSRF-header mint then authorize navigation), unlink confirmation dialog with no optimistic removal, and one-time linked/error param toasts with param stripping
- [ ] T013 [AC-1, AC-12] apps/web/src/pages/settings/profile/sections/SecuritySection.tsx — mount the connected accounts card on the own-profile security page only (member-editor section untouched, no App.tsx or registry change)

## Phase 3 — Polish (docs, smoke test, quality gate)

- [ ] T014 [AC-13] apps/web/e2e/oauth-callback.spec.ts — regression: run the existing callback spec and unit tests unchanged and green
- [ ] T015 [polish] Makefile targets — run the quality gate: make api-lint, make api-test, make web-build, make web-test, plus the targeted Playwright smoke (connected-accounts + oauth-callback specs); confirm new files end with a newline
- [ ] T016 [polish] docs/API_ERRORS.md — verify no new error codes were introduced (none by design); confirm the diff touches no App.tsx, settings registry, authProvider, or accessControlProvider files
