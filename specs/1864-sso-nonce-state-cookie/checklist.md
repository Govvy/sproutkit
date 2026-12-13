# Checklist: #1864 — plan quality

- [x] CHK001 Is AC-1 measurable? Yes — authorize 302 carries `nonce=` and a `Set-Cookie` with named attributes (T003, T011).
- [x] CHK002 Is AC-2 measurable? Yes — missing nonce returns `None` from claims verification and no user is created at route level (T001, T002 route precedent at test_oauth.py:303).
- [x] CHK003 Is AC-3 measurable? Yes — mismatched and non-string nonce claims return `None` against a minted token (T001).
- [x] CHK004 Is AC-4 measurable? Yes — no cookie lands on `invalid or expired state`, user count unchanged, exchange-not-called asserted (T002).
- [x] CHK005 Is AC-5 measurable? Yes — wrong cookie value, same assertions as CHK004 (T002).
- [x] CHK006 Is AC-6 covered without new behaviour? Yes — existing standard (:285), 2FA (:409), and GitHub/no-ID-token (:767) flows pass through the migrated helper (T004).
- [x] CHK007 Is AC-7 covered? Yes — replay after success rejected and deletion header asserted on exits (T002); single-use comes from `consume_state` deleting before validation.
- [x] CHK008 Is AC-8 covered? Yes — one named test per rejection plus gate (T001–T004, T010, T012).
- [x] CHK009 Are all named files/functions confirmed to exist at the cited lines? Yes — verified by read/grep on `auto/1864`: `_pkce_pair` services/oauth.py:189, `build_authorize_url` :199, `consume_state` :228, `claims_from_id_token` :402, `oauth_authorize` routes/oauth.py:89, `oauth_callback` :109, `cookie_secure_for` cookies.py:50, `_callback` test_oauth.py:263, `_StubIdP.mint` test_oauth_provider.py:139.
- [x] CHK010 Are drift items vs the November plan recorded? Yes — `tests/test_oauth_provider.py` (claims/authorize unit tests now live there) and `tests/test_auth_cookie.py:304` hand-seeded entry (T009); area context now exists (api-http, api-domain) where November recorded it missing.
- [x] CHK011 Is the cookie design decided, not left open? Yes — name `oauth_state`, independent server-stored `browser_token` value, path `/api/v1/auth/oauth`, `Max-Age=300` matching the 300s state TTL, cleared on every callback exit (plan Approach steps 4–7).
- [x] CHK012 Are quality-gate commands from repo docs, not invented? Yes — `make api-lint` / `make api-test` (Makefile:195/198) and the targeted pytest run over the three touched test files (T010, T012).
