# Tasks: #1863 — Require verified email for SSO auto-link

Spec: `specs/1863-sso-verified-email-link/spec.md`. Plan: `specs/1863-sso-verified-email-link/plan.md`.

## Phase 1 — Setup and tests first

- [ ] T001 [AC-6, AC-10] apps/api/tests/test_oauth.py — fixtures/mocks setup: `oauth_on`/`github_on` set `oauth_auto_link_verified_email_only=True` and restore it on teardown; `_mock_oauth` userinfo gains a verified parameter defaulting to affirmative true; other success-path fake payloads state the affirmative flag
- [ ] T002 [AC-6] apps/api/tests/test_oauth.py — failing-first unit tests: `normalize_identity` affirmative true/string-true vs false/string-false/missing, claims-authoritative pairing, and `fetch_userinfo` email-list propagation with the existing GitHub helpers
- [ ] T003 [AC-1, AC-9] apps/api/tests/test_oauth.py — failing-first route tests: explicit unverified against an existing account and missing-signal provisioning both redirect to the generic sign-in failure with no link, no new user, no token code
- [ ] T004 [AC-2] apps/api/tests/test_oauth.py — failing-first pre-hijack test: password account registered unverified, verified provider callback with the same email refused generically, no link, password login still works
- [ ] T005 [AC-3, AC-4] apps/api/tests/test_oauth.py — default-position assert (option unset means strict) plus permissive-position tests restoring unverified linking and unverified-password-account claiming
- [ ] T006 [AC-8] apps/api/tests/test_oauth.py — superadmin tests: unverified assertion for the configured superadmin email creates no user/superuser; verified assertion creates the superuser account as before
- [ ] T007 [AC-10] apps/api/tests/test_auth.py — preservation matrix at service level: already-linked returning sign-in unaffected, verified link to provider-only account allowed, verified link to locally verified password account allowed (do not duplicate route-level scenarios)
- [ ] T008 [AC-7] apps/api/tests/test_oauth.py — confirm T002-T007 fail without the product change (stash product diff, run the new tests, record the result for the PR)

## Phase 2 — Implementation

- [ ] T009 [AC-6] apps/api/src/services/oauth.py — `fetch_userinfo` email-list branch marks a supplied verified email as verified; `normalize_identity` returns affirmative-only `email_verified` from the authoritative email source
- [ ] T010 [P] [AC-1, AC-2, AC-3, AC-8, AC-9, AC-10] apps/api/src/services/auth.py — `upsert_oauth_user` gains `email_verified` keyword; after the subject-link return, strict gates refuse unverified assertions before any lookup/creation and refuse email-claims on unverified password accounts, raising `OAuthError`; permissive skips both
- [ ] T011 [P] [AC-1, AC-2, AC-9] apps/api/src/api/routes/oauth.py — pass `email_verified` from the identity into `upsert_oauth_user`; catch `OAuthError` around the call and return the existing generic sign-in-failed redirect, leaving the registration-disabled `AuthError` handler unchanged
- [ ] T012 [P] [AC-3, AC-4] apps/api/src/settings.py — add `oauth_auto_link_verified_email_only: bool = True` beside `oauth_providers` with the strict-default comment
- [ ] T013 [P] [AC-5] apps/api/.env.example — add commented `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY=true` entry in the SSO block describing the gate, the permissive risk, and fail-closed claim-less/GitHub-profile-email cases

## Phase 3 — Polish (docs, smoke test, quality gate)

- [ ] T014 [smoke] apps/api/tests/test_oauth.py — smoke: `cd apps/api && uv run --extra dev pytest tests/test_oauth.py tests/test_auth.py -q` green, plus the `normalize_identity` import one-liner from the plan prints `email_verified: True`
- [ ] T015 [quality gate] repo root — `make api-lint`, `make api-test`, and `make db-check` green (commands from Makefile; `make db-check` proves migration is None)
- [ ] T016 [AC-5] apps/api/.env.example — verify `grep -n OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY apps/api/.env.example` shows name, default, and gate comment; check `git diff` for stray files and trailing newlines
