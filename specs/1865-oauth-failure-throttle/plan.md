# Plan: Rate-limit failed OAuth callbacks (#1865)

Source: `specs/1865-oauth-failure-throttle/spec.md` (reconstructed Dec 2026; see Reconstruction note).
Parent epic: #1845. Issue labels: `track:full`, `type:bug`, `size:s`, `risk:high`. No `area:*` label on the issue.

## Reconstruction note and drift vs the Nov 2026 plan

The Nov 2026 spec/plan/plan-check ran on the issue (plan-check round 1 verdict `approve` by kinged007) but the `specs/1865-oauth-failure-throttle/` files were never pushed to any branch. This plan is reconstructed from the issue body, all comments on #1865, and a fresh read of current code on `origin/dev` at `8208ef9d` (branch `auto/1865`). Every file/function/line claim below was re-verified with grep/read on that HEAD; Nov line numbers were not trusted.

Material drift found, all corrected in this plan:

1. **Line drift +1 in the callback.** Nov plan-check cited `oauth_callback` at line 108, failure returns at 120/124/126/160/177/188/204, and the stale comment at 113–114. Current code: `oauth_callback` at `apps/api/src/api/routes/oauth.py:109`, the same 7 `_error_redirect` failure returns at **121, 125, 127, 161, 178, 189, 205**, and the stale comment at **114–115**. Count and branches are unchanged; only the numbers moved.
2. **Area context now exists.** Nov documents said `.agents/areas/` was missing (`ls .agents/areas/` fails). On current `origin/dev` it exists: `.agents/areas/README.md:7` assigns `apps/api/src/api/**` and `apps/api/src/core/**` to `area:api-http`, and `.agents/areas/api-http.md:3` lists `src/api/**` and `src/core/**` (including `security/`). The touched routes/limiter files fall under api-http; `src/services/oauth.py` falls under api-domain (`.agents/areas/api-domain.md:11`) but is not touched. `.agents/areas/README.md:17`: a test file belongs to the area of the code it exercises, so `tests/test_oauth.py` is api-http here.
3. **Nothing else material.** The limiter API, the callback branch shape, the account-gone lock-in test, the test helpers, and the Makefile gate are as the Nov comments describe (details under Files to change). No new failure exit and no new success return has appeared: a fresh grep still finds exactly 7 `_error_redirect` returns inside `oauth_callback` and 2 success `RedirectResponse` returns.

Open reconstruction point for plan-check round 2: the Nov comments name T001–T009 by role (see Tasks) but never name T010/T011 individually; this plan assigns the two remaining polish slots to the smoke run and the quality gate, which is the only reading consistent with "Phase 3 polish 3" plus the named smoke command and gate in the Nov plan comment.

## Approach

In `oauth_callback` (`apps/api/src/api/routes/oauth.py:109-211`), bind the limiter key once at the existing check (line 116), keep `check(key)` exactly as is, and add `fail(key)` immediately before each of the 7 `_error_redirect` failure returns. The 2 success returns stay uncharged and untouched: the second-factor park at line 198 and the completed sign-in at line 211. No reset on success (FR-002: unchanged means neither charged nor cleared). The propagated non-401 exception from the workspace-join helper (lines 184–188 raise for non-401) keeps its current behaviour and is not charged, because it is not a login-failure redirect (spec Edge Cases).

Why this shape: `check` already raises 429 with `Retry-After` on both its locked and window-exhausted paths (`apps/api/src/core/security/ratelimit.py:72-105`, headers at lines 89 and 104), and `fail(key)` (`ratelimit.py:107-117`) only appends a timestamp. With a budget of 1 the sequence is therefore: first failure passes `check`, records one `fail`, redirects; second attempt fails `check` with 429. Binding the key once removes any chance of the `check` and `fail` strings drifting apart. The authorize route (`oauth.py:92`) and token route (`oauth.py:221`) keep their existing check-only calls (out of scope).

Conventions touched: **CONV-AUTH-01** — `oauth.py` is listed among files with their own guard instead of `require_permission` (`docs/architecture/CONVENTIONS.md:163-166`); this change adds no permission dependency and the callback stays public, so the convention holds unchanged. **CONV-AUTH-02/03** do not apply (no deployment-wide route, no API-key authorization). **CONV-API-04** — errors keep the `{"detail", "code"}` shape: the 429 comes from the existing `ApiError(..., code="rate_limited", headers={"Retry-After": ...})` in `check`, and failure redirects are unchanged. **CONV-API-07** is not triggered: no route status code or response format definition changes; the 429 is the already-existing exhausted-budget response becoming reachable on this callback. There is no rate-limit-specific CONV id (verified against the full CONV id list in `docs/architecture/CONVENTIONS.md`).

## Files to change

All paths and lines verified on `origin/dev` at `8208ef9d`.

- `apps/api/src/api/routes/oauth.py` — `oauth_callback` (line 109). Replace the inline key at the `check` call (line 116) with a bound local key; add `fail(key)` before each failure return: missing code/state (121), invalid/expired state from `consume_state` (125), provider mismatch (127), upstream exchange/identity failure (161), registration disabled (178), vanished account via the join guard's 401 (189), token-issue failure (205). Leave both success returns (198 second-factor park, 211 completed sign-in) and the non-401 propagation (187–188) untouched. Replace the stale comment at lines 114–115 ("Checks a bucket this module never charges") with the new rule. No change to `oauth_authorize` (line 89, check only at 92) or `oauth_token` (line 215, check only at 221).
- `apps/api/src/core/security/ratelimit.py` — module docstring only (lines 16–17 currently end: "Every OAuth route likewise calls `check` and no `fail`."). Rewrite that sentence so the rule states: the OAuth callback charges failed callbacks with `fail` and does not charge successful ones (including the second-factor park); the authorize and token routes remain check-only. No code change in this file: `SlidingWindowLimiter.check` (line 72), `fail` (line 107), and `reset` (line 119) keep their signatures and behaviour; `get_auth_limiter` (line 134) is unchanged.
- `apps/api/tests/test_oauth.py` — update `test_oauth_callback_account_gone_redirects` (line 446; comment at 448–450 still says "deliberately uncharged … neither attempt may trip a 429", body sets budget 1 at line 453 and asserts two 302 redirects at 462–465) so the first attempt redirects and is charged and the second attempt is 429, keeping the redirect assertion for the first attempt and the vanished-account setup (`break_single_workspace_join`, `AuthService.get_user` stub) intact. Add the charging tests from the Test plan, reusing `_mock_oauth` (line 195) and `_callback` (line 263) and the budget-1 pattern (`monkeypatch.setattr(settings, "auth_rate_limit_max_attempts", 1)`, as at line 453). Per-test limiter isolation already exists: `apps/api/tests/conftest.py:166-169` clears `get_auth_limiter()` in the autouse `_clean_db` fixture.
- No change: `apps/api/src/services/oauth.py`, `apps/api/src/services/auth.py`, `apps/api/src/settings.py` (budget settings at lines 149–150, 166 unchanged), `apps/api/tests/test_oauth_provider.py`, `apps/api/tests/test_login_rate_limit.py` (its limiter patterns at lines 28–57 and 90–102 are the model, not a target), web, migrations, docs.

## Data and contract changes

None. No schema, migration, persisted data, configuration, dependency, or public interface change. Observable behaviour change only: after the per-address, per-provider failure budget is exhausted by failed callbacks, `GET /auth/oauth/{provider}/callback` returns the existing 429 `rate_limited` error with `Retry-After` instead of another login-failure redirect. Limiter state stays in-memory and single-process, as today.

## Test plan

Tests first (Phase 1), following the existing patterns: `_mock_oauth`/`_callback` in `test_oauth.py`, budget of 1 via `settings.auth_rate_limit_max_attempts`, and the `SlidingWindowLimiter` behaviour already pinned in `test_login_rate_limit.py` (429 plus `Retry-After`).

- **AC-1** (repeated failures → 429): budget 1; two failing callbacks from the same address/provider (cheapest deterministic failure: invalid/missing state through `_callback` without seeding valid state, or the account-gone path in T001). Assert first response is the 302 login redirect and the second is 429.
- **AC-2** (retry hint): same test asserts the 429 response carries a `Retry-After` header (the `check` paths at `ratelimit.py:89,104` always set it).
- **AC-3** (success unchanged): budget 1; A) completed sign-in via `_mock_oauth`+`_callback` (existing success flows at `test_oauth.py:285` and the 2FA flow at `test_oauth.py:409-443`), then one failing callback still redirects (302, not 429) and the next is 429; B) the second-factor park case likewise leaves the budget whole. This pins "neither charged nor cleared": if success cleared the budget, a failure before the success would be forgotten — either assert that stronger form or record in the test comment why the weaker form suffices (builder picks one, plan-check round 2 may weigh in).
- **AC-4** (isolation): exhaust one provider's budget, then assert a callback for a different provider from the same address is not 429, and a callback from a different address to the exhausted provider is not 429. Address variation follows the transport-client pattern already in `test_login_rate_limit.py:105-115` (`ASGITransport(app=app, client=(...))`) because `_client_ip` reads `request.client.host` (`apps/api/src/api/routes/auth.py:81-82`); provider variation uses a second configured provider or a directly pre-charged limiter key for the other provider. Builder confirms the default test-client address before relying on it.
- **AC-5** (rule text): T007/T008 edits; verified by reading the docstring and the callback comment in the diff (no test reads prose).
- **AC-6** (fail without the charge): T005 runs the new/updated tests before T006 and records them failing; T009 temporarily removes the `fail` calls (or checks out the pre-change route file), confirms the charging tests fail, then restores. The updated account-gone test (T001) is part of both directions.
- **All-7-sites audit**: AC-1's integration test covers the failure category it drives; coverage of the remaining sites is by the T011 grep audit (every `_error_redirect` return in `oauth_callback` is immediately preceded by `fail(key)`, and no success return is) plus the existing per-branch tests (registration-disabled at `test_oauth.py:485`, bad state at `test_oauth.py:509`, vanished account at `test_oauth.py:446`). If the builder finds a cheap parametrized way to drive each site, prefer it; do not build elaborate mocks solely for site coverage.

Smoke test (smallest real run, from the Nov plan comment): `cd apps/api && uv run --extra dev pytest tests/test_oauth.py -q` — exercises the real ASGI app through the existing fixtures, no server or network.

## Tasks

See `tasks.md` (11 tasks: Phase 1 tests-first T001–T005, Phase 2 implementation T006–T008, Phase 3 polish T009–T011; every AC-1..AC-6 has at least one task, matching the Nov mapping in the plan-check round 1 comment, with T010/T011 assigned as smoke/gate per the Reconstruction note).

## Risks

- Charging a success path by mistake would throttle legitimate SSO users after one sign-in. Mitigation: diff limited to the 7 `_error_redirect` returns, success returns untouched, AC-3 tests for both success shapes.
- Missing one failure exit leaves a free retry path. Mitigation: sites enumerated by grep above; T011 re-greps and requires a 1:1 `fail` before every `_error_redirect` in the callback.
- The current 900-second lockout (`settings.py:166` default) means one exhausted budget locks that address/provider for 15 minutes, and a shared address (NAT, office egress) locks its other users too. Accepted existing-limiter tradeoff (spec Edge Cases); budget sizes are out of scope.
- Tests that monkeypatch `auth_rate_limit_max_attempts` rely on `get_auth_limiter` rebuilding on a settings mismatch (`ratelimit.py:154-157`), which drops prior limiter state. Follow the established pattern (set the budget before the first limiter call in the test, as `test_oauth.py:453` does); the autouse clear in `conftest.py:168` keeps tests independent.
- `risk:high` is auth sensitivity; the change itself is `size:s` (one route function, one docstring, tests).

## Rollback

Revert the single PR/commit. No migration, no persisted state, no config to undo: limiter state is in-memory, so a revert immediately restores check-only callback behaviour, the old docstring/comment, and the old account-gone test. `git revert` has no data risk.

## Quality gate

From `Makefile` (lines 195–199), as in the Nov plan:

- `make api-test` — `cd apps/api && uv run --extra dev pytest`
- `make api-lint` — `cd apps/api && uv run --extra dev ruff check . && uv run --extra dev ruff format --check .`

CI mirrors these in `.github/workflows/ci.yml` (`api-lint` job line 30 without `--extra dev`; `api-test` job line 90 as `uv run pytest -q --tb=short -p no:cacheprovider`), and `.agents/areas/api-http.md:23-26` names the same two commands. The area file's checks are the gate for this change; `make db-check` (Makefile:145-146) and the web jobs are not required because no model, migration, or web file changes.

Area context: `.agents/areas/api-http.md` read in full (26 lines); conventions section is silent on rate limiting, so the plan follows the limiter's own docstring rule and the CONV ids above. api-domain was read only to confirm `services/oauth.py` is not touched.
