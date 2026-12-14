# Tasks: Serialized identity unlink guard (#2036)

Spec: `specs/2036-unlink-race-guard/spec.md` (AC-1..AC-8, FR-001..FR-008). Plan: `specs/2036-unlink-race-guard/plan.md`.
Test tasks edit one shared test file, so they are sequential (no `[P]`); the implementation task depends on the test tasks.

## Phase A — Setup and tests first

- [ ] T001 [AC-1] apps/api/tests/test_oauth_linking.py — Postgres holder fixture + helper modeled on `tests/test_api_key_expiry.py:429-483` (throwaway Postgres via `TEST_POSTGRES_URL` or embedded pgserver, `pg_session_factory`, all tables via `create_all`) and blocked-pid polling modeled on `:540-635`; seed a passwordless user (minimal `User` row, `password_hash=None`) with two identities; holder session locks the user row, deletes identity A uncommitted; real `AuthService.unlink_oauth_identity` for identity B on a second session must block (asserted via `pg_blocking_pids` + task not done), then after holder commit raises `oauth_last_sign_in_method`, B remains, bus has no `user.oauth_unlinked`
- [ ] T002 [AC-4] apps/api/tests/test_oauth_linking.py — Postgres holder same-identity variant: holder locks user row and deletes identity A uncommitted; contended unlink of A on a second session blocks, then after holder commit raises `oauth_identity_not_found`; identity A gone, no audit from the contended session
- [ ] T003 [AC-6] apps/api/tests/test_oauth_linking.py — Postgres holder password variant: passwordless becomes password-set (hash present, password sign-in enabled); holder locks user row and deletes identity A uncommitted; contended unlink of identity B blocks, then after holder commit succeeds, zero identities remain, exactly one `user.oauth_unlinked` on the contended bus
- [ ] T004 [AC-1] apps/api/tests/test_oauth_linking.py — SQLite HTTP gather test: passwordless user with two identities (`_sign_up` :55, `_insert_identity` :132, `_set_password_hash` :143), `asyncio.gather` of both DELETEs, assert sorted statuses `[204, 409]`, loser code `oauth_last_sign_in_method`, one link remains via `_links_for` (:121); comment records the SQLite limitation (precedent `tests/test_api_key_quota_window.py:220-223`)
- [ ] T005 [AC-4] apps/api/tests/test_oauth_linking.py — SQLite HTTP gather test: same identity deleted twice concurrently, assert sorted statuses `[204, 404]`, no 500, identity gone
- [ ] T006 [AC-3] apps/api/tests/test_oauth_linking.py — SQLite HTTP gather test: three identities, two unlinked concurrently, assert both 204 and one remains
- [ ] T007 [AC-6] apps/api/tests/test_oauth_linking.py — SQLite HTTP gather test: two identities with a set password hash, both unlinked concurrently, assert `[204, 204]` and zero identities remain
- [ ] T008 [AC-7] apps/api/tests/test_oauth_linking.py — audit-count assertion: in or beside `test_link_unlink_audit_events` (:699-719), count occurrences of the `user.oauth_unlinked` audit action (not just dict keys) and assert exactly one for a successful service-level unlink

## Phase B — Implementation

- [ ] T009 [AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8] apps/api/src/services/auth.py — `unlink_oauth_identity` (:361-389): first statement locks the user row (`select(User).where(User.id == user_id).with_for_update()`, `scalar_one_or_none()`); keep the missing-user path mapping to the existing `oauth_identity_not_found` outcome via the unchanged link check; reuse the locked row for the password-method check (delete the later `session.get(User, ...)`); link read, remaining read, guard, delete, `commit()`, and post-commit audit publish unchanged in order, codes, and details; no signature change; update the stale line references in comments only if they name the touched block

## Phase C — Polish

- [ ] T010 [Polish] Run the smoke subset `cd apps/api && uv run --extra dev pytest tests/test_oauth_linking.py -q --tb=short -p no:cacheprovider -k unlink -rs` and confirm the Postgres holder tests ran (not skipped) and passed; if a SQLite gather test (T004-T007) is unstable while Postgres tests pass, remove that gather test per the plan's decision rule and note it in the PR — do not relax assertions
- [ ] T011 [Polish] Quality gate: `make api-lint`, full `tests/test_oauth_linking.py` file run, `make db-check` (unchanged PASS expected), then full `make api-test` before opening the PR; confirm `git diff` touches only `apps/api/src/services/auth.py` and `apps/api/tests/test_oauth_linking.py`
