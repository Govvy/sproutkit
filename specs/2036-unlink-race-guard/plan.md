# Plan: Serialized identity unlink guard (#2036)

**Spec**: `specs/2036-unlink-race-guard/spec.md` (Clarified, AC-1..AC-8, FR-001..FR-008; no open clarification markers)
**Areas**: `area:api-domain` (`.agents/areas/README.md` globs: `apps/api/src/{models,db,services,secrets}/**`). `area:api-http` file read; no route change is planned, so no api-http label (triage).
**Conventions touched**: CONV-DATA-05 (service commits its own unit of work — the lock lives inside the service transaction; the route still never commits), CONV-AUTH-01/02 (oauth routes are in the known own-guard set, `require_session_user` at `routes/oauth.py:203` is unchanged), CONV-DATA-06 (password-enabled flag still read via `settings`), CONV-DATA-02/03 not triggered (no model change, no migration), CONV-DATA-07 (importers of `services/auth.py` checked: `seed.py`, `services/workspaces.py`, `api/deps.py`, `api/routes/{oauth,auth,profiles}.py`; the touched method signature does not change, only caller is `routes/oauth.py:208`).
**Milestone/Admission**: issue is in milestone "02 - Auth & Account Security". Gate 0 passes as a security fix and as a started-milestone change; it ships as its own change, not bundled with refactors (ADMISSION Gate 2 checklist).

## Approach

### The defect, in current code

`AuthService.unlink_oauth_identity` (`apps/api/src/services/auth.py:361-389`) runs, in order: `session.get(OAuthAccount, link_id)` (line 365), remaining-list read via `list_oauth_identities` (line 368; plain `select` at lines 290-298), `session.get(User, user_id)` (line 369), password-method check `bool(user.password_hash) and settings.auth_password_enabled` (lines 370-372), last-method guard (lines 373-377), then `session.delete(link)` + `session.commit()` (lines 379-380), then audit publish after commit (lines 381-389). Two concurrent requests can both read "one remaining" before either deletes, both pass the guard, and both commit different row deletions. Nothing prevents zero identities: `models/oauth.py:33-34` has only the `(provider, subject)` unique constraint (PR #2033 R1 trace; current lines shifted to 361-389).

### Transaction model the fix must fit

- The route injects one request-scoped `AsyncSession` (`routes/oauth.py:198-208`, `Depends(get_db)`); `db/session.py:21-26` is a plain `async_sessionmaker(expire_on_commit=False)` with no `autocommit` override, so the session autobegins on first execute and the service commits its own unit (CONV-DATA-05). Unlink currently has no commit between its reads and its delete — the whole method is already one transaction. The fix only has to make the first statement of that transaction take the lock.
- Production is Postgres with 2 replicas (`infra/helm/sproutkit/values.yaml:17` replicas, `:50` `postgresql+asyncpg://` URL; `settings.py:23-24` embedded/managed Postgres, SQLite is dev-only `USE_SQLITE=1`). Default isolation is READ COMMITTED (asserted at `tests/test_api_key_expiry.py:564-568`), so each new statement after a blocking lock acquisition sees the winner's committed delete. That is the property the fix relies on.
- Error mapping already exists and does not change: `routes/oauth.py:209-215` maps `oauth_last_sign_in_method` to 409 and every other `AuthError` to 404; success is 204.

### Mechanism decision: lock the user row first

**Chosen**: as the first database statement in `unlink_oauth_identity`, execute `select(User).where(User.id == user_id).with_for_update()` and use that locked row for the password check. Only after the lock is acquired, read the target link and the remaining identities (existing code, unchanged order after this point), then delete + commit + audit exactly as today.

Why this, against the alternatives in the issue:

1. **User-row lock (chosen).** One stable, always-existing row per account; the lock is taken in a fixed order (user row only) so concurrent unlinks of different identities cannot deadlock each other. The password state lives on the same row (`models/workspace.py:26` `password_hash`), so the locked row is also the authoritative password read. Precedents for `with_for_update()` inside a service transaction: `_consume_token` (`services/auth.py:678-693`, select-with-lock then mutate, caller commits), `two_factor.py:170-184`, `api_keys.py:290-300` ("takes the row lock for the rest of the transaction"). The loser blocks on the lock select, then its subsequent plain selects (new statements under READ COMMITTED) see the winner's committed deletion: different-identity loser recomputes `remaining == []` and is refused last-method; same-identity loser finds the link gone and gets `oauth_identity_not_found` (404). Critical detail: the target-link read must move after the lock — a `session.get` before locking would populate the identity map with a stale row the loser would then trust.
2. **Identities-set lock (rejected).** `SELECT ... FOR UPDATE` over all of the user's `OAuthAccount` rows, ordered by id, would also serialize unlinks, but: the set is phantom-prone (a concurrent link insert is not in the locked set); a deleted-under-lock row is skipped by EvalPlanQual, which makes "target is in the locked set" reasoning subtler than the user-row version; and bulk identity deletes in account deletion (`services/profiles.py:386,459`) give no canonical identity lock order to mirror. It is the fallback if plan-check prefers it — the observable contract is identical.
3. **Atomic conditional DELETE (rejected as sole mechanism).** A single-statement delete with an `EXISTS(remaining)` / password condition is statement-atomic, which is why the same-row claim patterns work (`rotate_refresh` claim UPDATE `services/auth.py:474-489`; quota increment `api_keys.py:308-314`). Here the guard spans *other* rows: under READ COMMITTED a concurrent delete of a different identity row is invisible at statement-snapshot time and does not trigger re-evaluation of the subquery, so two concurrent conditional deletes can still both pass. The lock-then-read order above is what makes the recheck happen after the winner commits.
4. **Advisory lock / SERIALIZABLE + retry (rejected).** No precedent in the codebase (grep: no `pg_advisory*`, no `SERIALIZABLE` isolation setting); advisory locks are Postgres-only and would need a SQLite story anyway; serializable would add retry loops and serialization-failure surfacing for one guard. More machinery than the row lock for the same contract.

### SQLite: what tests can and cannot prove

`with_for_update()` is a no-op on SQLite — stated in-repo at `services/auth.py:457-458`, `api_keys.py:311-312`, and `tests/test_auth_sessions.py:184-185`; `test_api_key_expiry.py:390-395` records the same limitation and proves its lock-recheck on Postgres instead. The test suite runs on a scratch SQLite file (`tests/conftest.py:12,146-172`, busy timeout 30s from `db/session.py:12`), where writers serialize per statement but the lock statement itself does nothing. Therefore:

- **Primary proof (Postgres, deterministic)**: two-session holder tests modeled on `test_api_key_expiry.py:429-483` (throwaway Postgres via `TEST_POSTGRES_URL` or embedded pgserver, `pg_session_factory`) and `:540-635` (holder transaction + blocked-pid polling via `pg_blocking_pids`). A holder session locks the user row and deletes identity A without committing; a real service unlink of identity B on a second session must block (poll `pg_blocking_pids` for the second session's backend pid), then, after the holder commits, be refused last-method with B intact and no audit. Variants: same-identity target (not-found after holder commit) and password-enabled account (unlink succeeds after holder commit, proving no over-refusal). The holder mimics "winner transaction in flight" with raw statements and the contended call is the real service method, so the test pins the observable contract rather than which row is locked: any correct serialization blocks and rechecks; locking only the target row does not (the holder's uncommitted delete of A stays visible-counted, the contended unlink proceeds and strands the account).
- **Secondary proof (SQLite, outcome regression)**: HTTP-level `asyncio.gather` tests modeled on `test_auth_sessions.py:193-196` and `tests/test_api_key_quota_window.py:231`, with the quota test's own caveat copied (`:220-223`: SQLite reproduces the interleaving only partially). These assert observable outcomes (statuses, one identity left, no 500) on the default suite; they are not claimed as proof of the lock mechanism.
- The Postgres fixture skips when no Postgres is reachable (`test_api_key_expiry.py:439-453`); the embedded-postgres path is what CI's `api-test` job runs (`:434-435`). Implementation must verify with `-rs` that the Postgres tests actually ran, not skipped, wherever they are executed.

## Files to change

| File | Change |
|---|---|
| `apps/api/src/services/auth.py` | `unlink_oauth_identity` (361-389) only: lock the user row with `with_for_update()` as the first statement; reuse that row for the password check instead of the later `session.get(User, ...)`; keep link read, remaining read, guard, delete, commit, audit order and codes unchanged. No signature change. |
| `apps/api/tests/test_oauth_linking.py` | New tests: Postgres holder tests (fixture modeled on `test_api_key_expiry.py:429-483`, helper for holder+blocked-poll modeled on `:540-635`) for AC-1/AC-4/AC-6; SQLite HTTP gather tests for AC-1/AC-3/AC-4/AC-6 using existing helpers `_sign_up` (:55), `_insert_identity` (:132), `_set_password_hash` (:143), `_links_for` (:121); audit-count assertion for AC-7 (successful unlink emits exactly one `user.oauth_unlinked` — count occurrences, the existing dict-based assert at :712-719 cannot see duplicates). |

No change expected in `apps/api/src/api/routes/oauth.py` (error mapping at :209-215 already produces 409/404/204), `apps/api/src/models/oauth.py`, settings, or migrations. If implementation finds the route must change, that is a plan deviation to flag at review, not a silent extension.

## Data and contract changes

None. No schema, model, migration, config, dependency, route, response-shape, or error-code change. `make db-check` is expected to pass unchanged (CONV-DATA-02/03 not triggered). Persisted data is untouched except the identity row deletions the endpoint already performs.

## Test plan

Tests first, per AC (existing tests cited where they already cover an AC):

- **AC-1** (concurrent two identities, passwordless → one success + one last-method refusal, one remains): new Postgres holder test (blocked-then-refused, the mechanism proof) + new SQLite HTTP gather test asserting sorted statuses `[204, 409]`, loser code `oauth_last_sign_in_method`, one link remains.
- **AC-2** (sequential sole identity refused): existing `test_unlink_last_identity_refused_no_password` (`test_oauth_linking.py:642-650`) — regression only.
- **AC-3** (remaining method unaffected): existing `test_unlink_with_remaining_identity_succeeds` (:631-639) sequential; new SQLite gather test unlinking two of three concurrently → both 204, one remains.
- **AC-4** (same identity twice concurrently → one success + one not-found): new Postgres holder test (holder deletes the target; contended unlink gets `oauth_identity_not_found`) + new SQLite HTTP gather test asserting `[204, 404]`, no 500.
- **AC-5** (password edge): existing `test_unlink_last_succeeds_with_password_enabled` (:666-672), `test_unlink_last_refused_when_password_disabled` (:653-663), and AC-2's no-hash case — regression only.
- **AC-6** (effective password + two identities concurrent → both succeed): new SQLite gather test with a set password hash → `[204, 204]`, zero identities; plus the Postgres holder password variant (unlink succeeds after holder commits) so the recheck-under-lock branch is proven on the production engine.
- **AC-7** (audit exactly once per success, none per refusal): Postgres holder tests assert the contended session's `RecordingBus` has no `user.oauth_unlinked` on refusal and exactly one on the password-variant success; strengthen the audit assertion for the sequential success path to count occurrences.
- **AC-8** (sequential outcomes unchanged): existing unlink tests (:631-719, including other-user 404 and malformed-id 404) — regression only.

**Smoke test**: targeted unlink subset — `cd apps/api && uv run --extra dev pytest tests/test_oauth_linking.py -q --tb=short -p no:cacheprovider -k unlink` (command shape from `Makefile:196` `api-test` and the api-http area file). This runs both the SQLite tests and, via the embedded-postgres fixture, the Postgres holder tests; confirm with `-rs` that none skipped.

## Risks

- **SQLite cannot prove the lock** (no-op `FOR UPDATE`, in-repo comments cited above). Mitigation: Postgres holder tests are the authoritative proof and run in CI via embedded pgserver; SQLite gather tests are outcome regressions only. If a gather test proves flaky on SQLite (busy/lock errors under the file DB) while the Postgres tests pass, delete the gather test rather than relaxing its assertions — the decision rule is fixed here, not at implementation discretion.
- **Postgres tests silently skipping** where pgserver is unavailable (`test_api_key_expiry.py:451-453` skip). Mitigation: `-rs` check in the smoke/gate step; CI's `api-test` uses the embedded path (`:434-435`).
- **Lock ordering vs link path**: `link_oauth_identity` (`services/auth.py:300-359`) takes no user-row lock; its insert takes a KEY SHARE lock on the parent user row (FK), which conflicts with unlink's FOR UPDATE, so a link insert waits for an in-flight unlink to commit and then proceeds — no cycle, because link holds no locks before the insert. Conversely an unlink may refuse while a link is in flight (uncommitted identity invisible to its reads); that is a safe false refusal, retry succeeds, and stranding is impossible.
- **Lock ordering vs account deletion**: profile deletion deletes identity rows first (`services/profiles.py:386,459`) and the user row later, opposite to unlink's user-first order. A same-user concurrent account-delete + unlink could deadlock; Postgres aborts one transaction (no stranded state, the aborted request errors). This requires racing one's own account deletion against an unlink and is out of scope; noted for plan-check.
- **Lock hold time**: the transaction holds the user-row lock only until `commit()` (line 380); the audit publish already happens after commit (lines 381-389) and stays there. No external calls are added inside the lock.
- **Stale identity-map reads**: if the link read stays before the lock, the loser trusts a cached row. The plan's ordering (lock first, all reads after) is the fix; the Postgres same-identity test pins it.

## Rollback

Revert the single implementation commit (service change + tests). No migration, schema, config, or data change to undo; identity deletions already performed by successful unlinks are ordinary endpoint operations and are not restored (same as reverting any bug fix of this kind). Rolling back reopens the race but restores prior sequential behaviour exactly, since no other behaviour changed.

## Quality gate

Commands from `Makefile:145-146,195-199` and `.agents/areas/api-http.md` / `api-domain.md` checks:

- `make api-lint` — ruff check + format check.
- `cd apps/api && uv run --extra dev pytest tests/test_oauth_linking.py -q --tb=short -p no:cacheprovider -k unlink` — smoke/targeted (includes Postgres holder tests; verify none skipped with `-rs`).
- `make db-check` — expected unchanged PASS (no model/migration change).
- Full `make api-test` before PR (CI also runs it as `api-test`).
