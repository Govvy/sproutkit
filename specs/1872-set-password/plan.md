# Plan: In-app set password for passwordless users (#1872)

**Spec**: `specs/1872-set-password/spec.md` (Clarified, AC-1..AC-14, FR-001..FR-013, 5 agent-chosen clarifications flagged for plan-check)
**Areas**: `area:api-http`, `area:web-app`, `area:web-e2e` (`.agents/areas/README.md` globs; all three area files read)
**Conventions touched**: CONV-AUTH-01/02 (no workspace-scoped route and no new route file; `auth.py` is self-guarded, and the new route's guard is `require_session_user` from `deps.py`), CONV-AUTH-03 (API-key principals refused by that existing dependency, unchanged), CONV-AUTH-05 (no new Refine resource and no `PERMISSION_MAP` entry; the server session gate is the authority, the form gating is cosmetic), CONV-AUTH-06 (the card reads identity via `useGetIdentity`, never `tokenStore`), CONV-API-03 (`POST` action returns 204, mirroring change-password), CONV-API-04 (new code `password_already_set` added to `docs/API_ERRORS.md`; `tests/test_error_codes.py` enforces the listing), CONV-API-07 (additive only — a new route and an additive `/me` field, no existing status code or value format corrected, so no `docs/API_VERSIONING.md` entry), CONV-FE-05 (`useCustomMutation` on the relative `auth/set-password` URL), CONV-FE-06 (`errorNotification: false`; the card toasts the server `detail` itself), CONV-FE-07 (`password_set` on `Identity` in `types.ts`; gating/validation logic in a plain `.ts` module with relative `.ts` imports, tested by `node --test`), CONV-FE-08 (new strings via `t("common.profile.set_password.*")` with `en` entries; existing hardcoded `SecuritySection.tsx` strings are not migrated, the #1871 precedent). Admission Gate 2: own security-sensitive change, no renames/moves/deletions, no migration, no project-owned paths; it spans api+web because the endpoint and the UI signal are only useful together (the #1871 single-PR shape), and authorisation is enforced server-side.

## Build-time precondition (re-verify before coding) — BLOCKED ON #1871

**Do not start the build until #1871 has merged** (PR #2040, open at plan time). This branch is rebased/merged onto the then-current `origin/dev` first, and the builder re-verifies with `grep` (at plan time, base `c14e7fab`):

- `apps/web/src/pages/settings/profile/sections/SecuritySection.tsx` post-#1871: the `ConnectedAccountsCard` import near the top import block (added after the `errorMessage` import) and its `<ConnectedAccountsCard />` mount after the Active sessions card, before the disable-2FA `Dialog`. **Exact #1872 insertion points:** the `SetPasswordCard` import goes immediately after the `ConnectedAccountsCard` import line; the JSX change is confined to the first (Change password) card — the connected-accounts mount is not touched. If #1871's mount shape differs from this, stop and revise this plan.
- `apps/api/src/services/auth.py`: `change_password` (hash + revoke-all + commit + `user.password_changed` audit), `reset_password` (same write pair, `user.password_reset_completed`), and the `auth_password_enabled` gate inside `login_password`.
- `apps/api/src/api/routes/auth.py`: `change_password` route (limiter key `_limit_key(request, user.email)`, `check` → verify → `reset`, TOTP code block, fresh-load via `db.get`, 204), `reset_password` route (explicit disabled gate → 403 `password_login_disabled`), and the `/me` handler (`data["is_superuser"]` override point).
- `apps/api/src/schemas/api.py`: `ChangePasswordRequest` (`new_password` min 8 / max 72, optional `code` 6..10).
- `apps/api/src/services/serializers.py`: `user_to_dict` (deliberately **not** extended — see Approach §3).
- Test precedents: `apps/api/tests/test_auth_change_password.py` (session/API-key patterns), `apps/api/tests/test_oauth_linking.py:143` (`_set_password_hash` pattern for making a registered user passwordless), `apps/api/tests/test_profile_update.py:632` (audit-row query with `_wait_for`), `apps/api/tests/test_oauth.py:1425` (disabled-password reset refusal), `apps/web/e2e/mock-api.ts` (`IDENTITY`, the `identity` option, empty-list default replies), `apps/web/e2e/security-2fa-copy.spec.ts` (spec-local route registered after `mockApi` wins), `apps/web/src/pages/LoginPage.tsx` (`password_changed=1` badge).

## Approach

### 1. Backend service: `set_password` sharing change-password's write

In `apps/api/src/services/auth.py`, extract the shared write pair from `change_password` into a private helper on `AuthService` (hash the new password, revoke every unrevoked `RefreshToken` with reason `"password"`, commit, `publish_audit`) parameterised by audit action, and have `change_password` call it with `user.password_changed` — its signature and behaviour are unchanged (the admin caller in `routes/profiles.py` passes `actor_user_id`/`workspace_id`; the helper keeps both). Add:

```python
async def set_password(self, user, new_password, *, ip_address=None, actor_user_id=None) -> User:
    if user.password_hash is not None:
        raise AuthError("password already set", code="password_already_set")
    ...shared write with action="user.password_set", workspace_id=None...
```

The guard lives in the service (single source; the route fresh-loads the user first, below). No change to `login_password`, `reset_password`, or `request_password_reset`.

### 2. Backend route and schema: `POST /auth/set-password`

- `apps/api/src/schemas/api.py`: add `SetPasswordRequest` next to `ChangePasswordRequest` — `new_password: str = Field(min_length=8, max_length=72)` (the exact existing policy) and `code: str | None = Field(default=None, min_length=6, max_length=10)` for the two-factor case.
- `apps/api/src/api/routes/auth.py`: add the route immediately after `change_password`, mirroring its shape minus the current-password proof:
  1. `user=Depends(require_session_user)` — no session → 401 from principal resolution; API key → 403 `api_key_not_allowed` (existing dependency, FR-003).
  2. `key = _limit_key(request, user.email)`; `get_auth_limiter().check(key)` — the same (IP, email) bucket as change-password (FR-008).
  3. Disabled gate: `if not settings.auth_password_enabled:` raise `ApiError(403, "password login is disabled", code="password_login_disabled")` — the reset route's explicit precedent, not change-password's incidental 400 mapping through `login_password` (flagged for plan-check).
  4. Fresh-load (`fresh = await db.get(type(user), user.id)`), then if `fresh.totp_enabled`: missing code → 400 `two_factor_code_required`, `TwoFactorService.verify_login_code` failure → 400 (the change-password block verbatim, FR-011).
  5. `get_auth_limiter().reset(key)`, then `service.set_password(...)`; map its `AuthError` (`password_already_set`) to **409** via `api_error` (the `totp_setup` 409 precedent in the same file).
  6. Returns 204 with no body; every session including current is revoked server-side, so the client must re-login.

### 3. Identity field: additive `password_set` on `/me` only

In the `/me` handler (`routes/auth.py`), after the `data["is_superuser"]` override, add `data["password_set"] = user.password_hash is not None`. Deliberately **not** in `user_to_dict`: that serializer also feeds member lists, admin rows and data export, where another user's password presence must not leak; `/me` is the caller's own identity. An API-key principal reading `/me` sees its creator's boolean, as it already sees the creator's email — harmless, and the set endpoint itself still refuses keys.

### 4. Web types and i18n

- `apps/web/src/types.ts`: add `password_set?: boolean` to `Identity` (next to `is_superuser`), documented as true when the account has a password.
- `apps/web/src/i18n/locales/en/common.json`: add `profile.set_password` — `title`, `description` (names the session revocation), `new_password`, `confirm_password`, `two_factor_code`, `submit`, `mismatch`, `failed`. Keys only in `en`; the pseudo-locale is generated (the #1871 precedent). No web `errors.*` catalogue entries are needed: the card toasts the server `detail` (CONV-FE-06), as the existing change form does.

### 5. Web card and the conditional swap in `SecuritySection.tsx`

New `apps/web/src/pages/settings/profile/sections/SetPasswordCard.tsx`, structurally mirroring the Change password card (same `Card`/`Label`/`Input` layout, own `useCustomMutation` with `errorNotification: false`):

- Props: `{ twoFactorEnabled: boolean }` (the section's existing 2FA-status value).
- Fields: new password (`id="set-new"`, `autoComplete="new-password"`), confirmation (`id="set-confirm"`), and a code field (`id="set-code"`) only when two-factor is enabled. Inline mismatch text when confirmation differs.
- Submit: `POST auth/set-password` with `{ new_password, ...(twoFactorEnabled && code ? { code } : {}) }`; on success `window.location.assign("/login?password_changed=1")` — byte-identical to the change-password handler, so the existing login-page badge confirms it; on failure `toast.error(server detail ?? t(failed))`.
- Pure logic in the sibling `set-password.ts`: `passwordlessFromIdentity(identity)` (`identity?.password_set === false` — `undefined` while loading keeps today's form until `/me` answers) and `setPasswordValid(newPassword, confirmPassword, code, twoFactorEnabled)` (both ≥ 8, equal, and code ≥ 6 when enabled — the change form's `changeValid` minus the current password).

In `SecuritySection.tsx` (post-#1871 base): import `useGetIdentity` (extending the existing `@refinedev/core` import) and `type { Identity }`, read the identity, and render `{passwordless ? <SetPasswordCard twoFactorEnabled={enabled} /> : <existing Change password Card>}` in place of today's first card — the existing card markup and all change/2FA/session handlers stay byte-untouched in the else branch, and the `<ConnectedAccountsCard />` mount at the end is untouched. The section's source-scan test (`SecuritySection.test.ts`) keeps passing by construction: no mutation is added to the parent component (the set mutation lives in `SetPasswordCard`), and every asserted name remains. The member-editor section (`pages/settings/user/sections/SecuritySection.tsx`) is not touched (AC-13 by construction).

### 6. Tests (written first, per AC — see Test plan)

Backend: new `apps/api/tests/test_auth_set_password.py` (helpers mirror `test_auth_change_password.py`; passwordless users by registering then nulling `password_hash` via the `test_oauth_linking.py:143` pattern; audit asserted via the `AuditLogEntry` query pattern of `test_profile_update.py:632`). Web unit: `set-password.test.ts` beside the helper. E2E: new `apps/web/e2e/set-password.spec.ts` using `mockApi(page, { signedIn: true, identity: { ...IDENTITY, password_set: false } })` plus spec-local routes registered after `mockApi` (the `security-2fa-copy.spec.ts` pattern), and `password_set: true` added to the shared `IDENTITY` in `mock-api.ts` so every existing spec keeps seeing the change form.

## Files to change

| File | Change |
|---|---|
| `apps/api/src/services/auth.py` | Extract change-password's shared write into a private helper (action-parameterised); add `set_password` with the already-set guard (AC-1, AC-2, AC-6, AC-7) |
| `apps/api/src/api/routes/auth.py` | `POST /auth/set-password` (204) after change-password: session dependency, limiter check, disabled gate, TOTP mirror, 409 mapping; `password_set` in `/me` (AC-1..AC-5, AC-8, AC-9, AC-11) |
| `apps/api/src/schemas/api.py` | `SetPasswordRequest` with the existing 8..72 policy and optional code (AC-5) |
| `docs/API_ERRORS.md` | Row for the new `password_already_set` code among the `password_*` rows (CONV-API-04) |
| `apps/api/tests/test_auth_set_password.py` | New backend suite, one test per AC-1..AC-9, AC-11 (below) |
| `apps/web/src/types.ts` | `password_set?: boolean` on `Identity` (AC-9, AC-10) |
| `apps/web/src/i18n/locales/en/common.json` | `profile.set_password` keys (AC-10, AC-14) |
| `apps/web/src/pages/settings/profile/sections/SetPasswordCard.tsx` | New card mirroring the change card; own mutation; success redirect identical to change-password (AC-10, AC-11) |
| `apps/web/src/pages/settings/profile/sections/set-password.ts` | Pure helpers `passwordlessFromIdentity`, `setPasswordValid` (AC-10) |
| `apps/web/src/pages/settings/profile/sections/set-password.test.ts` | `node --test` unit tests for both helpers (AC-10) |
| `apps/web/src/pages/settings/profile/sections/SecuritySection.tsx` | Identity read + conditional first card; import next to the `ConnectedAccountsCard` import (AC-10, AC-13) |
| `apps/web/e2e/mock-api.ts` | `password_set: true` on the shared `IDENTITY` fixture (keeps existing specs on the change form) |
| `apps/web/e2e/set-password.spec.ts` | New Playwright spec (AC-10, AC-11, AC-14) |

Nothing else: no migration, no settings or env change, no `LoginPage` edit, no member-editor edit, no `App.tsx`/registry/resource change (CONV-AUTH-04/05 untouched).

## Data and contract changes

- **New endpoint**: `POST /api/v1/auth/set-password` → 204. Session-only (401 without a session, 403 `api_key_not_allowed` for keys). Errors: 403 `password_login_disabled` while disabled; 409 `password_already_set` when a password exists; 400 `two_factor_code_required` / `two_factor_code_invalid` when two-factor is on; 422 on policy-violating input; 429 from the shared auth limiter.
- **New schema**: `SetPasswordRequest { new_password (8..72), code? (6..10) }`.
- **Additive response field**: `password_set: boolean` on `GET /auth/me` only. No existing field, status code or value format changes (hence no CONV-API-07 versioning entry).
- **New audit action**: `user.password_set` (additive for consumers).
- **New error code**: `password_already_set`, documented in `docs/API_ERRORS.md`.
- **New i18n keys**: `common.profile.set_password.*` in `en` only.
- Persisted data: only `users.password_hash` going from `NULL` to a hash, and refresh-token revocations with the existing `"password"` reason. No schema migration. No new dependencies, settings, or env vars.

## Test plan

Backend (`apps/api/tests/test_auth_set_password.py`, written first):

| AC | Test |
|---|---|
| AC-1, AC-6 | successful set → 204; both pre-existing refresh tokens now 401; login with the new password 200, with another password 401 |
| AC-2 | user with a password → 409 `password_already_set`; original password still logs in, attempted one does not; session refresh still works |
| AC-3 | no credentials → 401; API key → 403 (setup mirrors `test_api_key_cannot_change_password`) |
| AC-4 | `monkeypatch` `auth_password_enabled=False` (the `test_oauth.py:1425` pattern) → 403 `password_login_disabled`; still passwordless after re-enabling |
| AC-5 | 7-char and 73-char passwords → 422; still passwordless |
| AC-7 | audit row `user.password_set` with actor = the user (query pattern above); refused attempts write none |
| AC-8 | exhaust the (IP, email) bucket with failed logins (the `test_password_recovery.py` limiter pattern) → set attempt 429, no password written |
| AC-9 | `GET /auth/me` shows `password_set: false` before, `true` after (in the AC-1 test flow) |
| AC-11 | passwordless + two-factor enabled (session setup/enable as in `test_2fa_user_needs_code`): no code → 400, wrong code → 400, backup code → 204 |

Regression (AC-12): `tests/test_auth_change_password.py` and `tests/test_password_recovery.py` run unmodified, plus `tests/test_profile_update.py` (the admin change-password caller of the refactored helper) and `tests/test_error_codes.py` (new code documented).

Web unit (`set-password.test.ts`): `passwordlessFromIdentity` (false→true, true→false, null/undefined→false); `setPasswordValid` matrix (short, mismatch, match, code required only when enabled) — AC-10 logic.

Web e2e (`apps/web/e2e/set-password.spec.ts`):

1. Passwordless identity: set form visible with new+confirm, no Current password field, no Change-password submit; mismatch blocks submit with the inline message; matching values POST exactly `{new_password}` (captured body) to `auth/set-password` and the browser lands on `/login?password_changed=1` showing the "Password changed" badge (the spec makes mocked refresh fail after the set so the login page is not bounced home).
2. Password-holding identity (`password_set: true`): change form visible, set form absent.
3. Server refusal (403 `password_login_disabled` mocked): the server detail appears as a toast and the form stays.
4. Two-factor on (spec-local `/auth/2fa/status` → `{enabled: true}`): code field appears and submit stays disabled until a 6+ char code is entered.

**Smoke test**: the e2e spec above IS the smoke run (built SPA, mocked API, full form → request → redirect flow, per the repo's Playwright setup). Backend smoke: the targeted pytest files below against the test app.

**Gate commands** (from the root `Makefile` targets and the area files): `make api-lint`, `make api-test`, `make web-build`, `make web-test`, plus targeted `cd apps/api && uv run pytest tests/test_auth_set_password.py tests/test_auth_change_password.py tests/test_password_recovery.py tests/test_error_codes.py -q`, `cd apps/web && npm run build && npm test`, and `cd apps/web && npx playwright test e2e/set-password.spec.ts e2e/security-2fa-copy.spec.ts e2e/security-2fa-login.spec.ts`. Note `web-e2e` area file: CI runs e2e only on pushes to `main`/manual dispatch, so the e2e run is a builder gate, not a PR gate.

## Risks

- **#1871 mount ordering** (the plan's main risk): the build must wait for PR #2040. After the merge, the SecuritySection edits are confined to the import block (one added line beside #1871's) and the first card's conditional wrapper — both far from #1871's end-of-section mount — so the merge/rebase itself is trivial; the precondition section above tells the builder to stop and revise if the merged shape differs.
- **Helper extraction touches `change_password`**, which the admin target-password route also calls: mitigated by keeping its signature/behaviour identical and running its three suites (change, recovery, profile-update) unmodified (AC-12).
- **Stateless access tokens** stay valid until expiry after a set — the same residual posture as change-password and reset today; refresh revocation is the control, and a retry inside that window meets the already-set refusal.
- **Disabled-gate status**: 403 mirrors reset/login; change-password surfaces the same condition as 400 incidentally via its `login_password` mapping. Flagged for plan-check; the spec (FR-004) already fixes 403.
- **Identity-loading flash**: while `/me` is pending, `password_set` is `undefined` and the change form shows briefly for a passwordless user. Self-corrects on the identity response; the e2e asserts the settled state.
- **Two-factor requirement** (FR-011) is not in the issue text; it mirrors change-password so a session alone never sets a credential on a two-factor account. Flagged for plan-check.

## Rollback

Single-PR revert. No migration to undo: removing the route, schema, service method, `/me` field, card and catalogue keys restores today's behaviour exactly. Passwords set during the window stay set (their hashes remain valid and usable through the normal change/reset flows — rollback must not and does not unset them); `user.password_set` audit rows remain in the log harmlessly. The additive `/me` field has no other consumer in the same PR's web build, so no client breaks.
