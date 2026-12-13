# Tasks: Rate-limit failed OAuth callbacks (#1865)

Spec: `specs/1865-oauth-failure-throttle/spec.md`. Plan: `specs/1865-oauth-failure-throttle/plan.md`.
Line numbers are current at `origin/dev` `8208ef9d` (re-verified Dec 2026; callback failure returns at oauth.py 121/125/127/161/178/189/205). Task roles T001–T009 match the Nov 2026 plan/plan-check comments; T010/T011 are the reconstructed polish slots (smoke test, quality gate).

## Phase 1 — Setup and tests first

- [x] T001 [AC-6, AC-1] apps/api/tests/test_oauth.py — update `test_oauth_callback_account_gone_redirects` (line 446): keep the vanished-account setup and first-attempt redirect assertion, assert the second attempt at budget 1 is 429, and replace the "deliberately uncharged" comment (lines 448–450) with the charged behaviour.
- [x] T002 [AC-1, AC-2] apps/api/tests/test_oauth.py — add a repeated-failures test at budget 1 (first failure 302 to login, second 429 with a `Retry-After` header), using `_callback` (line 263) and the budget-1 pattern from line 453.
- [x] T003 [AC-3] apps/api/tests/test_oauth.py — add success-unchanged tests for both shapes (strong form per plan-check PCHK-1, budget 2: fail -> success -> fail (302, not charged) -> fail (429, not cleared)): a completed sign-in (via `_mock_oauth`, line 195) and a second-factor park each leave the budget unchanged.
- [x] T004 [AC-4] apps/api/tests/test_oauth.py — add per-provider and per-address isolation tests: exhausting one provider/address combination does not throttle a different provider or a different address (transport-client pattern from test_login_rate_limit.py:105-115 for the address axis).
- [x] T005 [AC-1, AC-6] apps/api/tests/test_oauth.py — fail-first verification: run the T001–T004 tests against the unchanged route and confirm the charging assertions fail (429 never arrives) while the success/isolation assertions hold; record the result in the PR/run notes before implementing.

## Phase 2 — Implementation

- [x] T006 [AC-1, AC-2, AC-3, AC-4] apps/api/src/api/routes/oauth.py — in `oauth_callback` (line 109): bind the limiter key once at the line-116 `check`, and add `fail(key)` immediately before each of the 7 `_error_redirect` returns (lines 121, 125, 127, 161, 178, 189, 205); leave the second-factor park (198), the completed sign-in (211), and the non-401 propagation (187–188) untouched; no reset on success.
- [x] T007 [P] [AC-5] apps/api/src/core/security/ratelimit.py — rewrite the module-docstring OAuth sentence (lines 16–17) so the rule states failed callbacks are charged and successful callbacks (including the second-factor park) are not, while authorize/token stay check-only; no code change in this file.
- [x] T008 [AC-5] apps/api/src/api/routes/oauth.py — replace the stale callback comment (lines 114–115, "Checks a bucket this module never charges") with the new charging rule.

## Phase 3 — Polish

- [x] T009 [AC-6] apps/api/src/api/routes/oauth.py, apps/api/tests/test_oauth.py — removal check: temporarily remove the `fail(key)` calls, confirm the T001/T002 charging tests fail, then restore the implementation exactly.
- [x] T010 [polish] apps/api/tests/test_oauth.py — smoke test: `cd apps/api && uv run --extra dev pytest tests/test_oauth.py -q` passes.
- [x] T011 [polish] apps/api/src/api/routes/oauth.py — grep audit (every `_error_redirect` return in `oauth_callback` preceded by `fail(key)`; neither success return charged), then the quality gate: `make api-lint` and `make api-test` (Makefile:195-199).
