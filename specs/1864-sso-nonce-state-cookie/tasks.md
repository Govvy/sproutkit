# Tasks: #1864 — nonce and browser-bound state cookie for SSO flow

Spec: `specs/1864-sso-nonce-state-cookie/spec.md`. Plan: `specs/1864-sso-nonce-state-cookie/plan.md`. Tests first; each phase gates the next.

## Phase 1 — Tests first

- [x] T001 [AC-2, AC-3, AC-8] apps/api/tests/test_oauth_provider.py — nonce unit cases on `claims_from_id_token` via `_StubIdP.mint` (matching passes; missing, mismatched, and non-string `nonce` return `None`) and authorize-URL assertions (tuple unpack at :910, `nonce` param, entry carries `nonce` + `browser_token`); plus a route-level case in apps/api/tests/test_oauth.py mirroring the refused-token precedent (:303) where a claims stub captures `expected_nonce` and returns `None`, landing on the login error with user count unchanged
- [x] T002 [AC-4, AC-5, AC-7, AC-8] apps/api/tests/test_oauth.py — migrate `_callback` (:263) to seed `nonce` + `browser_token` and present a configurable `oauth_state` cookie; new tests: missing cookie and wrong cookie land on `login?error=invalid or expired state` with user count unchanged and exchange not called; replayed callback rejected; deletion header asserted on success and mismatch exits
- [x] T003 [AC-1, AC-8] apps/api/tests/test_oauth.py — extend `test_authorize_redirects_with_state` (:180): `nonce=` in `Location`, `Set-Cookie` carries `oauth_state=`, `HttpOnly`, `SameSite=lax`, `Path=/api/v1/auth/oauth`, `Max-Age=300`
- [x] T004 [AC-6, AC-8] apps/api/tests/test_oauth.py — migrate the remaining hand-seeded entries: control-free-log seed (:542) gains `nonce` + `browser_token` and presents the cookie so it still reaches the asserted provider-failure path; confirm `test_oauth_new_user_allowed` (:285), `test_oauth_2fa_user_is_joined` (:409), and GitHub tests via `_github_sign_in` (:767) pass through the migrated helper

## Phase 2 — Implementation

- [x] T005 [AC-1] apps/api/src/services/oauth.py — `build_authorize_url` (:199): mint `nonce` and `browser_token`, store all five entry keys, add the `nonce` authorize parameter, return `(url, browser_token)`
- [x] T006 [AC-2, AC-3] apps/api/src/services/oauth.py — `consume_state` (:228): require `nonce` + `browser_token` alongside provider + verifier; `claims_from_id_token` (:402): keyword-only `expected_nonce`, mismatch (incl. missing/non-string claim) returns `None` with a provider-only warning, never logging expected/supplied values
- [x] T007 [AC-1, AC-4, AC-5] apps/api/src/core/security/cookies.py — `OAUTH_STATE_COOKIE_NAME/PATH/MAX_AGE` constants plus `set_oauth_state_cookie` / `clear_oauth_state_cookie` beside the refresh helpers, flags via `cookie_secure_for(request)`
- [x] T008 [AC-4, AC-5, AC-6, AC-7] apps/api/src/api/routes/oauth.py — `oauth_authorize` (:89) sets the cookie on the 302; `oauth_callback` (:109) compares the cookie with `secrets.compare_digest` after `consume_state` + provider check and before `_discovery`/`exchange_code`, passes `expected_nonce=saved["nonce"]` in the ID-token branch only, and clears the cookie on every callback exit
- [x] T009 [AC-6, AC-8] apps/api/tests/test_auth_cookie.py — seed at :304 gains `nonce` + `browser_token` and the client presents the cookie before the callback at :312 (drift vs November: this file was not in the original four)

## Phase 3 — Polish (smoke test, quality gate)

- [x] T010 [AC-8] repo root — coverage re-check: `grep -rn "STATE_TTL_HINT +" apps/api/tests apps/api/src` shows only intentional invariant-test seeds lacking the new keys; targeted run `cd apps/api && uv run --extra dev pytest tests/test_oauth.py tests/test_oauth_provider.py tests/test_auth_cookie.py -q` green
- [x] T011 [smoke] apps/api/tests/test_oauth.py — smoke: the extended authorize test exercises the live authorize 302 carrying `nonce=` and the `oauth_state` cookie end to end
- [x] T012 [quality gate] repo root — `make api-lint` and `make api-test` green (Makefile :195/:198, mirrored in CI)
