# Tasks: Bind the identity link token to the minting browser (#2037)

Phase 1 (tests first, red), Phase 2 (implementation), Phase 3 (polish/gate).
`[P]` = different file, no dependency on its neighbours.

## Phase 1 — Setup and tests first

- [x] T001 [AC-4] apps/api/tests/test_oauth_linking.py — rewrite `test_link_token_service_single_use_and_expiry` for the new mint/consume signatures: returned token and browser secret are distinct, stored entry holds only the secret hash (never the plaintext), consume with missing/wrong secret raises and leaves the token consumable, consume with the correct secret succeeds once, replay fails, expired entry fails (also covers AC-2, AC-3, AC-5, AC-6 at service level)
- [x] T002 [AC-1] apps/api/tests/test_oauth_linking.py — extend `test_authorize_carries_link_user_id_and_replay_refused`: assert mint `Set-Cookie` attributes (name, HttpOnly, SameSite=Lax, Path=/api/v1/auth/oauth, Max-Age=300, no Secure on http test transport) and same-client authorize proceeds with `link_user_id` in state; add no-cookie assertion to `test_link_token_mint_requires_csrf_header` (also covers AC-10)
- [x] T003 [AC-2] apps/api/tests/test_oauth_linking.py — cross-browser route test: mint with client A, present token from a second fresh `AsyncClient` with no cookie → generic link-error redirect via `_assert_link_error_redirect`; repeat with a wrong cookie → identical location; then present from client A → proceeds, proving failures did not consume the token (also covers AC-3, AC-4, AC-7)
- [x] T004 [AC-8] apps/api/tests/test_oauth_linking.py — last-mint-wins route test: mint twice in one client, first token fails generically from that client, second token proceeds
- [x] T005 [AC-9] apps/api/tests/test_oauth.py — regression only, no new test: confirm existing plain authorize tests (e.g. `test_authorize_redirects_with_state`) pass unchanged with no link cookie involved

## Phase 2 — Implementation

- [x] T006 [P] [AC-1] apps/api/src/core/security/cookies.py — add link-browser cookie constants and `set_oauth_link_browser_cookie` mirroring `set_oauth_state_cookie` (HttpOnly, `cookie_secure_for(request)`, SameSite=Lax, Path=/api/v1/auth/oauth, Max-Age=300, no Domain)
- [x] T007 [P] [AC-2] apps/api/src/services/oauth.py — `mint_link_token` returns `(token, browser_secret)` and stores only the SHA-256 hex digest beside `user_id`; `consume_link_token(cache, token, supplied)` compares digests with `secrets.compare_digest` before deleting, and missing/mismatching proof raises the existing invalid-link-token error without consuming (also covers AC-3, AC-4, AC-5, AC-6)
- [x] T008 [AC-1] apps/api/src/api/routes/oauth.py — mint route sets the link-browser cookie from the returned secret (body/status unchanged); authorize route passes the request cookie as the supplied secret into consume, keeping the existing generic link-error redirect on any failure (also covers AC-7, AC-8)

## Phase 3 — Polish (docs, smoke test, quality gate)

- [x] T009 [polish] — quality gate: `make api-lint`, targeted `pytest tests/test_oauth_linking.py tests/test_oauth.py -q` (179 passed), and `make db-check` (commands from `Makefile`/`AGENTS.md`, mirroring CI `api-lint`/`api-test`/`db-check`); full `make api-test` not run locally, CI covers it
- [x] T010 [polish] — smoke test: app-import/ASGI smoke instead of a full dev boot (parent build instruction allows it): `GET /api/v1/healthz` via ASGI transport returned 200; no dev processes left running
- [x] T011 [polish] — review the diff (`git diff --stat`): only the four planned files changed, no frontend/schema/config files, no secrets; record the suggested release-note line for the PR (`Area: api` required in the PR body by the fleet merge gate)
