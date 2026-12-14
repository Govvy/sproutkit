# Tasks: In-app set password for passwordless users (#1872)

**Spec**: `specs/1872-set-password/spec.md` (AC-1..AC-14) · **Plan**: `specs/1872-set-password/plan.md`
Precondition for every task: #1871 (PR #2040) merged and this branch rebased on `origin/dev`; re-verify the plan's precondition surfaces before T001.

## Phase 1 — Setup and tests first

- [x] T001 [AC-1] apps/api/tests/test_auth_set_password.py — passwordless user sets a password via POST /auth/set-password → 204, then password login with it succeeds and with a wrong password fails
- [x] T002 [AC-6] apps/api/tests/test_auth_set_password.py — successful set revokes both pre-existing refresh sessions including the current one (refresh → 401)
- [x] T003 [AC-2] apps/api/tests/test_auth_set_password.py — user who already has a password → 409 password_already_set; original password still works, attempted one does not, session untouched
- [x] T004 [AC-3] apps/api/tests/test_auth_set_password.py — no credentials → 401 and API-key principal → 403, mirroring test_api_key_cannot_change_password setup
- [x] T005 [AC-4] apps/api/tests/test_auth_set_password.py — AUTH_PASSWORD_ENABLED=false (monkeypatched) → 403 password_login_disabled and user still passwordless after re-enabling
- [x] T006 [AC-5] apps/api/tests/test_auth_set_password.py — 7-char and 73-char new passwords → 422, user still passwordless
- [x] T007 [AC-7] apps/api/tests/test_auth_set_password.py — audit row user.password_set with actor=self on success; none on refusal (AuditLogEntry query pattern)
- [x] T008 [AC-8] apps/api/tests/test_auth_set_password.py — exhausted (IP, email) auth-limiter budget → set attempt 429 before any write
- [x] T009 [AC-9] apps/api/tests/test_auth_set_password.py — GET /auth/me reports password_set false before the set and true after
- [x] T010 [AC-11] apps/api/tests/test_auth_set_password.py — passwordless two-factor user: no code → 400, wrong code → 400, backup code → 204
- [x] T011 [AC-10] apps/web/src/pages/settings/profile/sections/set-password.test.ts — unit tests for passwordlessFromIdentity and setPasswordValid (short, mismatch, code gating)
- [x] T012 [AC-10] apps/web/e2e/set-password.spec.ts — passwordless flow: set form only (no current-password field), mismatch blocks submit, matching submit POSTs {new_password} and lands on /login?password_changed=1 with the badge; password-holding identity shows change form only; mocked 403 surfaces as toast; two-factor-on shows the code field
- [x] T013 [AC-14] apps/web/e2e/set-password.spec.ts — the spec runs under the shared fixtures missing-key guard so every new string must come from the catalogue

## Phase 2 — Implementation

- [x] T014 [AC-1] apps/api/src/services/auth.py — extract change_password's shared write into an action-parameterised private helper; add set_password with the password_already_set guard (change_password signature/behaviour unchanged)
- [x] T015 [AC-5] apps/api/src/schemas/api.py — SetPasswordRequest next to ChangePasswordRequest: new_password 8..72, optional code 6..10
- [x] T016 [AC-1] apps/api/src/api/routes/auth.py — POST /auth/set-password (204) after change_password: require_session_user, limiter check, AUTH_PASSWORD_ENABLED gate (403), fresh load, two-factor mirror, limiter reset, service call with AuthError → 409
- [x] T017 [AC-9] apps/api/src/api/routes/auth.py — password_set boolean on GET /me next to the is_superuser override (not in user_to_dict)
- [x] T018 [AC-2] docs/API_ERRORS.md — document the password_already_set code among the password_* rows
- [x] T019 [AC-10] apps/web/src/types.ts — password_set?: boolean on Identity
- [x] T020 [AC-14] apps/web/src/i18n/locales/en/common.json — profile.set_password keys (title, description, new_password, confirm_password, two_factor_code, submit, mismatch, failed)
- [x] T021 [AC-10] apps/web/src/pages/settings/profile/sections/set-password.ts — passwordlessFromIdentity and setPasswordValid pure helpers
- [x] T022 [AC-10] apps/web/src/pages/settings/profile/sections/SetPasswordCard.tsx — card mirroring the change card: own useCustomMutation (errorNotification false), new+confirm (+code when two-factor on), success → /login?password_changed=1, failure → toast with server detail
- [x] T023 [AC-10] apps/web/src/pages/settings/profile/sections/SecuritySection.tsx — useGetIdentity read; first card becomes passwordless ? SetPasswordCard : existing change card; import immediately after the ConnectedAccountsCard import; connected-accounts mount untouched
- [x] T024 [AC-12] apps/web/e2e/mock-api.ts — password_set: true on the shared IDENTITY so existing specs keep the change form
- [x] T025 [AC-13] apps/web/src/pages/settings/user/sections/SecuritySection.tsx — verification only: member-editor section unchanged; scoped assertion in e2e/set-password.spec.ts — another user's security tab shows no *self-service* set/change form (`#set-new`/`#change-new` absent) while the pre-existing admin delegated "Set password" card (`#member-new-password`) stays (plan-check F1)

## Phase 3 — Polish (smoke, regression, quality gate)

- [x] T026 [AC-12] apps/api/tests/test_auth_change_password.py — unmodified regression run of change-password, password-recovery, profile-update and error-codes suites (targeted pytest command in plan)
- [x] T027 [AC-10] apps/web/e2e/set-password.spec.ts — targeted Playwright smoke: set-password spec plus security-2fa-copy and security-2fa-login specs
- [x] T028 [Polish] Makefile — full gate as CI runs it: make api-lint, make api-test, make web-build, make web-test; trailing-newline check on touched files; git diff reviewed for scope (no project paths, no renames)
