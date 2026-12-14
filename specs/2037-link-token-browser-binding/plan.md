# Plan: Bind the identity link token to the minting browser (#2037)

**Issue**: #2037  **Spec**: `specs/2037-link-token-browser-binding/spec.md` (Status: Clarified)
**Areas**: api-http, api-domain  **Route on PR**: `Area: api`

Conventions touched: CONV-API-01 (no prefix change), CONV-API-03 (mint stays a
201 action route in `oauth.py`; status unchanged), CONV-API-04 (no new error
code — failures reuse `oauth_link_token_invalid` via the existing generic
redirect, so `docs/API_ERRORS.md` is unchanged), CONV-API-07 (no status code
or serialization change, so no recorded-correction entry; the release-note
line carries the notice), CONV-AUTH-01/02 (`oauth.py` keeps its own-guard
status: mint stays behind `require_session_user`, authorize stays the token
handshake), CONV-AUTH-03 (API-key rejection on mint unchanged, covered by the
existing session-route tests). No CONV-FE-* impact: no frontend file changes
(CONV-AUTH-06 unaffected — the card still only holds the returned token in a
local variable, as today).

Admission Gate 2 conditions carried into the build: security fix as its own
change (no refactors bundled), one PR (`Area: api`), server-side enforcement
only, no file renames/moves/deletions under `apps/`, no project-owned paths,
no migration, release-note line at squash time.

## Approach

Bind each link token to the minting browser with an independent random
browser secret set as a script-inaccessible cookie by the mint response,
mirroring the existing `oauth_state` cookie (#1864). The server stores only a
hash of the secret beside the token; at authorize, the supplied cookie is
hashed and compared in constant time **before** the token is consumed.
Missing/mismatching proof fails with today's generic
`invalid or expired link token` redirect and does **not** consume the token
(spec FR-003). Matching proof proceeds on today's exact path: consume once,
single-use, expiry unchanged.

### Design decision: independent secret (chosen) vs cookie echoing the token

| | Cookie = link token itself | Cookie = independent browser secret, hashed server-side (chosen) |
|---|---|---|
| Leaked URL in a victim's browser (R2 scenario) | Blocked: victim's browser has no such cookie | Blocked: same |
| Leaked URL presented by an attacker who controls their own browser/client | **Not blocked**: the cookie value is the token, which the attacker already knows from the URL; they can simply send it as a Cookie header | Blocked: the secret never appears in the URL; knowing the token does not reveal it |
| Exposure of the URL (history/logs/referrer) | Exposes the cookie value too — one secret protects both places | URL leak exposes only the token; the second secret stays unexposed |
| Server-side storage | Token is already the cache key | One extra field: SHA-256 hex digest of the secret (hashlib/secrets already imported in `services/oauth.py`); plaintext secret is never stored |
| Cost | Routes + cookies only | Also a small service change (storage shape + consume signature). Two call sites only, both confirmed by grep: the two routes in `oauth.py` and tests |

The echo design only stops the passive victim-click variant; the independent
secret also stops the active attacker presenting a leaked token, which is
the residual #2033 R2 / #2040 seam actually describes ("lets another browser
complete the link"). Cost is one service function pair, so the independent
secret wins.

Other choices, per spec clarifications: failed proof check does not consume
the token (retry from the minting browser within the same short TTL still
works; probing gains nothing and does not extend the TTL); one proof cookie
per browser, so the last mint wins there (earlier tokens fail the proof
check, fail without consume, and expire); no cookie-clearing helper is added
— a leftover proof is inert without a matching live token, expires with the
cookie max-age, and is overwritten by the next mint (YAGNI vs a clear path
that could drift from the set path).

## Files to change

Confirmed present by `ls`/`grep` at `origin/dev 91c5fec9`; only the two
callers of `mint_link_token`/`consume_link_token` exist in `apps/api/src`
(the routes below) plus tests.

- `apps/api/src/core/security/cookies.py` — add the link-browser cookie next
  to the `oauth_state` block: name `oauth_link_browser`, path
  `/api/v1/auth/oauth`, max-age 300 (matching the shared cache TTL the link
  token uses, same convention as `OAUTH_STATE_COOKIE_MAX_AGE`), and
  `set_oauth_link_browser_cookie(response, value, *, request)` mirroring
  `set_oauth_state_cookie` exactly: `httponly=True`,
  `secure=cookie_secure_for(request)`, `samesite="lax"`, no `domain`
  (host-only for the API origin — the origin the top-level navigation goes
  to). Reuses the single flag helper; plain-http dev still stores the cookie
  because `cookie_secure_for` returns False for http development/test.
- `apps/api/src/services/oauth.py` — `mint_link_token` also generates a
  `secrets.token_urlsafe(32)` browser secret, stores
  `{"user_id": ..., "browser_secret_hash": sha256-hex(secret)}` under the
  token, and returns `(token, browser_secret)`; new private hash helper.
  `consume_link_token(cache, token, supplied_browser_secret)` hashes the
  supplied secret and `secrets.compare_digest`s it against the stored hash
  **before** deleting the entry: missing supplied secret, missing stored
  hash (pre-deploy entries), or mismatch raise `OAuthError` with the same
  `oauth_link_token_invalid` code and leave the entry in place; on match it
  deletes (single-use, as today) and validates `user_id` as today.
- `apps/api/src/api/routes/oauth.py` — mint route gains a `response: Response`
  parameter (the pattern already used with `set_refresh_cookie` in
  `auth.py`), unpacks `(token, browser_secret)`, sets the link-browser
  cookie, and returns the unchanged `{"link_token": token}` 201 body (no
  secret in the body). Authorize route passes
  `request.cookies.get(<link cookie name>)` as the supplied secret; the
  existing `except OAuthError` still returns
  `_link_error_redirect("invalid or expired link token")`, so all failure
  modes are indistinguishable (AC-7). No callback change; no rate-limit
  change (authorize is check-only by design, as today).
- `apps/api/tests/test_oauth_linking.py` — tests listed below. The existing
  same-client happy test (`test_authorize_carries_link_user_id_and_replay_refused`)
  keeps passing because the test client's jar carries the cookie
  (`ENVIRONMENT=test` → not Secure → jar sends over `http://test`); the new
  assertions below make that non-accidental and cover the cross-browser
  cases explicitly.

No frontend change. Evidence, verified by reading the code:

- `apps/web/src/pages/settings/profile/sections/ConnectedAccountsCard.tsx`
  `startLink` mints via `httpClient.post(`${API_URL}/auth/oauth/identities/link-token`, ...)`
  with the CSRF header, then `window.location.assign(`${API_URL}/auth/oauth/${providerId}/authorize?link=${token}`)`.
- `httpClient` is created with `withCredentials: true`
  (`apps/web/src/providers/dataProvider.ts:24`), so the mint response's
  `Set-Cookie` is stored. `API_URL` is the same constant for both calls
  (default same-origin `/api/v1`; an absolute `VITE_API_URL` override still
  points both at the same API host), so the host-only cookie is sent on the
  following top-level GET navigation to authorize, whose path is under the
  cookie path; `SameSite=Lax` allows top-level GET navigations.
- The page never reads the cookie (HttpOnly) and needs no change. The e2e
  mock (`apps/web/e2e/connected-accounts.spec.ts`) intercepts the mint and
  returns no `Set-Cookie`; since frontend code is unchanged, that mock stays
  valid for frontend behaviour and proves nothing about the cookie either
  way — the honest cross-browser evidence is the backend tests with real
  cookie jars (two clients), so no e2e task is created. If plan-check
  requires one anyway, the seam would be: mock mint returns `Set-Cookie`,
  second browser context presents the authorize URL and gets the generic
  failure — but that tests the mock, not product code, so it is not planned.

## Data and contract changes

- HTTP body/status contract: **unchanged**. Mint still returns 201
  `{"link_token": ...}`; authorize failures still 302 to the same generic
  link-error redirect with the same error value. Additive only (CONV-API-01):
  the mint response gains a `Set-Cookie` header.
- Behaviour tightening (the fix): authorize with `?link=` and no/mismatching
  mint cookie now fails generically instead of consuming the token. Already
  valid clients (the shipped web card) are unaffected per the seam above.
- Persisted data: **none**. Cache-only entry gains a hash field; no model,
  migration, settings, env var, or dependency changes (`hashlib`/`secrets`
  already imported in `services/oauth.py`). Pre-deploy tokens lack the hash
  and fail the proof check until their ≤300s expiry (spec edge case).

## Test plan (tests first; each task in `tasks.md` Phase 1 precedes Phase 2)

All in `apps/api/tests/test_oauth_linking.py` unless stated; run red before
implementation.

- Service level (rewrite `test_link_token_service_single_use_and_expiry` for
  the new signatures): mint returns distinct token/secret and the stored
  entry holds the hash, never the plaintext secret; consume with the correct
  secret returns the user; consume with missing/wrong secret raises and the
  token is **still consumable** with the correct secret afterwards; replay
  after success fails; expired entry fails. (AC-2–AC-6 at service level)
- Route level, happy path (AC-1, AC-10): extend
  `test_authorize_carries_link_user_id_and_replay_refused` — assert the mint
  response `Set-Cookie` (name, `HttpOnly`, `SameSite=Lax`,
  `Path=/api/v1/auth/oauth`, `Max-Age=300`, no `Secure` on the http test
  transport) and that the same client's jar then carries it into a
  successful authorize (state entry has `link_user_id`). Assert a CSRF-failed
  mint sets no such cookie (add to
  `test_link_token_mint_requires_csrf_header`).
- Route level, cross-browser (AC-2, AC-3, AC-4, AC-7): mint with client A;
  present the token from a **second** `AsyncClient` (the `conftest.py`
  transport pattern — a fresh jar is the second browser; do not rely on
  clearing the first client's cookies mid-test) → 302 generic link-error
  redirect asserted with the existing `_assert_link_error_redirect`
  (`"invalid or expired link token"`, identical target/error). Repeat with
  an explicit wrong cookie on the second client → identical response
  (compare location). Then present from client A → proceeds (proves the
  failures did not consume it).
- Route level, last mint wins (AC-8): mint twice in client A; first token
  from A fails generically; second token from A proceeds.
- Regression, no frontend/schema touched: existing plain authorize tests in
  `apps/api/tests/test_oauth.py` (e.g. `test_authorize_redirects_with_state`)
  and the full `test_oauth_linking.py` suite pass unchanged (AC-9); existing
  mint guard tests (CSRF/origin/session) pass unchanged (AC-10).

Smoke test: start the documented dev stack on spare ports and check health:
`USE_SQLITE=1 make dev API_PORT=8017 WEB_PORT=5273` (foreground, with
`timeout`), then `curl http://localhost:8017/api/v1/healthz` expecting 200 and the
app importing cleanly; terminate the whole process group afterwards and
confirm the ports are free. (Commands from `AGENTS.md` dev-stack ports
section and the `Makefile` `dev` target.)

Quality gate (from the `Makefile` and `AGENTS.md`, mirroring CI): `make
api-lint`, targeted `pytest tests/test_oauth_linking.py tests/test_oauth.py`,
then full `make api-test`. No web build/test/e2e and no `db-check` run is
required by this plan (no frontend or schema files change); if the build
stage touches any, it adds `make web-build` / `npm test` / the connected
accounts e2e spec and `make db-check` respectively.

## Risks

- **Cross-site API deployments** (frontend and API on different registrable
  domains via absolute `VITE_API_URL`): a `Lax` cookie set by a credentialed
  XHR faces the same browser limits as the existing refresh cookie in such
  topologies; this plan adds no new topology constraint (same flags, same
  host-only scoping to the API origin the navigation targets), and the
  default same-origin proxy deployment is unaffected. Accepted, mirroring
  the `oauth_state` precedent.
- **Rolling deploy**: tokens minted by the old code lack the stored hash and
  fail the proof check until expiry (≤300s); the user mints a fresh token.
  Fail-closed and self-healing; no action needed.
- **Get-check-delete race** in consume: two concurrent matching
  presentations could both pass the hash check before either deletes —
  the same window the current consume already has (`consume_state` shares
  the pattern). Not widened in kind; single-use is still enforced
  sequentially, and the window is bounded by the cache's own behaviour.
- **Token remains in the URL** (accepted residual from #2040): mitigated,
  not removed — a leaked URL alone no longer suffices from any other
  browser or client, because the second secret is never in the URL.
- **Cookie blocked/cleared** in the minting browser: link fails generically
  (fail-closed); the user re-mints. Covered by AC-2 behaviour, no new UX.
- **Jar-accidental green tests**: the happy route test would pass on the
  strength of the test client's jar even if wiring were wrong; mitigated by
  explicitly asserting the `Set-Cookie` attributes and by the second-client
  cross-browser tests above.

## Rollback

Revert the single build commit/PR. No migration, no persisted data, and no
frontend change are involved, so rollback is code-only: entries written by
the new code carry an extra hash field that the old consume ignores (old
code reads only `user_id`), in-flight tokens therefore keep working across
a rollback until their ≤300s expiry, the leftover cookie is ignored by the
old code and expires on its own, and clients need no change. Reverting
removes the cookie requirement entirely, restoring today's bearer-token
behaviour — that is the known security trade-off of rolling back.
