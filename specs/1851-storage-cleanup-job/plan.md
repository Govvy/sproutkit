# Plan — #1851 Orphan and abandoned-upload cleanup scheduled job

**Issue**: #1851 **Spec**: `specs/1851-storage-cleanup-job/spec.md` (Clarified, AC-1..AC-9, FR-001..FR-017)
**Areas**: api-events, api-domain, api-http (area files present in `.agents/areas/`; nothing missing)

## Approach

Register one global builtin job, `storage.cleanup`, daily at 06:00 UTC. The handler in
`apps/api/src/jobs/builtin.py` opens its own session through `ctx.session()`, builds the storage
adapter with `build_storage()`, reads the expiry window from settings, and delegates the sweep to a
new `StoredFileService.sweep_stale_files` method in `apps/api/src/services/stored_files.py`.
`StoredFileService` already holds the session and the injected adapter, and its two global queries
(`list_pending_created_before`, `get_file_by_key`) were added in #1848 for exactly this caller
(service docstring: "Callable with no request/user context when workspace (or, for the internal
queries, the instant/key) is supplied explicitly", `stored_files.py:127-133`). The sweep logic
therefore sits next to those queries instead of duplicating ORM work in the handler. The handler
keeps only job-level duties: logging the counts, the `print` parity line, and raising after a
partially failed run.

Job registration follows the two daily global cleanup precedents in `builtin.py`:
`system.retention_cleanup` (`builtin.py:200-217`, global, `0 4 * * *`, `default_enabled=True`,
`missed_policy="single"`, `timeout_seconds=600`) and `apikeys.cleanup` (`builtin.py:269-287`,
global, `0 5 * * *`, enabled, single, 300s). The new spec is inserted between the
`apikeys.cleanup` block and the `demo.global_daily_report` block (starts `builtin.py:398`):

- `key="storage.cleanup"` (no collision: `grep -rn "storage.cleanup" apps/api/src apps/api/tests`
  returns nothing; the `domain.action` shape mirrors `apikeys.cleanup`)
- `scope="global"`, `schedule="0 6 * * *"`, `params_schema={}`, `default_enabled=True`,
  `missed_policy="single"`, `timeout_seconds=600` (60s headroom over the apikeys job because
  determination inspects every ready record and lists the whole bucket; same value as retention).

`JobSpec` fields and defaults are defined in `apps/api/src/jobs/registry.py` (`JobSpec` dataclass:
key, name, description, handler bound by the decorator, scope, schedule, params_schema,
default_enabled, missed_policy, timeout_seconds). `validate_cron_schedule` rejects invalid cron at
registration. `register_builtin_jobs()` imports `src.jobs.builtin` for its registration side
effects, and `JobService.sync_definitions` (`apps/api/src/services/jobs.py:139-147`) provisions one
shared definition row for a global job and disables rows whose spec disappeared.

### Run and failure semantics (executor)

`execute_run` in `apps/api/src/jobs/executor.py` claims a run with one atomic
`pending → running` update (`executor.py:140-152`, rowcount must be 1) — this is the inherited
single-execution guarantee of FR-016. The handler runs under `asyncio.wait_for` with the
definition timeout (`executor.py:229`): returning normally records SUCCESS, raising any `Exception`
records FAILED with the traceback as `error` (`executor.py:241-242`), and exceeding the timeout
records TIMED_OUT. There is no result-object channel: a handler signals failure only by raising.
The new handler therefore follows the `apikeys.cleanup` precedent exactly (`builtin.py:375-396`):
log the counts first, then `raise RuntimeError(...)` with a counts-only message if any item was
skipped. `job_runs.error` is capped at 8000 chars by `_finish`, and the apikeys precedent already
caps the id list for the same reason; the sweep error message contains counts only, no ids or keys.

### Determination algorithm (no deletions)

The sweep takes an injectable run-start instant `now` and the configured `retention_hours`. The
cutoff is computed once: `cutoff = now - timedelta(hours=retention_hours)`, or `None` when the
window is 0 (FR-003: 0 disables only the expired category; without the guard, a cutoff of `now`
would expire every pending record, because `list_pending_created_before` matches `created_at <
before`).

Determination runs three steps and completes before any deletion (FR-007):

1. **Expired pending.** If a cutoff exists, `list_pending_created_before(before=cutoff)`
   (`stored_files.py:558-567`: status = pending, `created_at < ensure_utc(before)`, ordered by
   `created_at, id`) returns the expired candidates. The strict `<` keeps a record created exactly
   at the cutoff (FR-004, AC-3) and matches the existing #1848 test at
   `tests/test_stored_files.py:568-587`, which asserts a record backdated to exactly the instant is
   excluded. Retained state: `(id, key)` per candidate.
2. **Dangling.** Ready records are read in keyset pages by a new service method
   `list_ready_page(after, limit)` (status = ready, ordered by `created_at asc, id asc` — the same
   order as `list_files`, `stored_files.py:343` — with a `(created_at, id) > after` tuple filter
   and `LIMIT`). Each record is inspected once with `storage.head(record.key)`:
   - success → live, untouched (FR-017);
   - `NotFound` → candidate id retained (FR-005: the only definitive-absence signal);
   - any other `StorageError` (`AccessDenied`, `StorageUnavailable`, `base.py:41-51`) or other
     exception → the item is kept and counted as skipped for the dangling category at the end of
     the run (FR-011: ambiguity is never absence; AC-5). The page loop continues.
   The `ix_stored_files_status_created_at` index (`models/stored_file.py:39`) serves the status
   filter and the created_at ordering. Page state is one page of records; retained state is
   candidate ids plus skipped ids only.
3. **Orphans.** The adapter listing is streamed page by page through the `ListPage` contract
   (`base.py:63-65`: `items`, `next_cursor`; `base.py:226-233`: one page of keys under a prefix, in
   key order; `DEFAULT_PAGE_SIZE = 100`, `base.py:24`): `page = await storage.list(page_size=...,
   cursor=cursor)` starting at `cursor=None`, following `next_cursor` until it is `None`. For each
   listed object, existence in the DB is decided by one indexed lookup on the unique `key` column
   (`get_file_by_key`, `stored_files.py:569-571`) — no full key set is ever loaded (FR-015). Only
   orphan candidate keys are retained.

Key-space conversion (confirmed, load-bearing): `list()` returns **effective** keys. With a
configured adapter prefix, `put("a.txt", ...)` stores under effective key `pre/a.txt` and `list`
returns `"pre/a.txt"` (`tests/test_storage.py:420-431`, `test_prefix_applied_to_stored_keys`).
Database records store the logical key: the upload flow registers `{workspace_id}/{uuid}{suffix}`
(`stored_files.py:449`), and `register_file` validates and stores the key as supplied
(`stored_files.py:173-198`). Comparing listed keys to DB keys directly would misclassify every
prefixed deployment. The sweep therefore converts each listed effective key to its logical form by
stripping a leading `{adapter.prefix}/` when present (`adapter.prefix` is public, `base.py:110`;
empty prefix is the identity). Because a logical key that itself starts with the prefix maps to the
same effective key (`_effective` is idempotent for already-prefixed keys, `base.py:141-145`), the
fresh orphan check also looks up the unstripped effective key as a second chance: an object is an
orphan only when neither form has a record. Deletion passes the listed effective key to
`storage.delete`, which resolves to the same object in both conventions.

Termination and progress, per driver contract:

- Local (`local.py:407-428`): keys are scanned from the sidecar trees (`_scan_keys_sync`,
  `local.py:220-248`; hashed entries resolve through their sidecar, so list returns logical-order
  effective keys regardless of the on-disk hashed layout), sorted, filtered to `k > cursor`, and
  the page is the first `page_size`; `next_cursor` is the last returned key when more keys remain.
  The cursor strictly increases each page.
- Memory (`memory.py:103-122`): identical cursor semantics over the in-process dict.
- S3 (`s3.py:537-563`): `list_objects_v2` with `MaxKeys = page_size + 1` and
  `StartAfter = cursor`; `next_cursor` is the last key of the page only when a further object was
  seen. It also heads every listed object internally, so a per-object head failure inside S3
  listing propagates as a listing failure (determination abort), which is the FR-007 behaviour.

The sweep adds one defensive guard independent of driver behaviour: if a non-`None` `next_cursor`
does not strictly advance past the cursor just used, determination raises `RuntimeError` and the
run aborts with zero deletions instead of looping forever. Ready-record paging terminates the same
way: the `(created_at, id)` keyset strictly advances per page over a finite table, and the loop
stops on a short or empty page.

Any failure during determination — `build_storage()` raising (unknown driver `ValueError`,
`factory.py:53-57`; unusable local root `AccessDenied`/`StorageUnavailable`, `local.py:68-77`),
a DB query failing, or `list()` failing on any page — propagates before the deletion phases start,
so the run deletes nothing and is recorded FAILED (AC-4). `build_storage()` is called in the
handler before the sweep, so a storage misconfiguration fails the run before determination begins
(spec edge case). The handler catches a determination exception only to emit the INFO counts line
(zeroes: accounting never began) and re-raises it unchanged
(`except Exception: logger.info(...); raise`).

### Deletion phases and fresh re-validation

Deletion runs in the FR-008 order — expired pending, dangling, orphans — over the candidate sets
collected above. The three categories are disjoint by construction (pending-and-old,
ready-with-absent-object, object-with-no-record), so each removal increments exactly one counter.
Every item is re-validated against fresh state immediately before it is touched (FR-009), and each
record deletion is a conditional statement whose rowcount is the final guard (the conditional
UPDATE pattern of `complete_file`, `stored_files.py:228-248`, and the re-asserted predicate of the
apikeys handler, `builtin.py:326-340`). Categories were observed to happen between determination
and deletion are kept silently: not removed, not counted as skipped, and they do not fail the run
(AC-7; "skipped" counts failures only, per FR-013). A record that is already gone at delete time is
treated as handled (idempotent overlap, FR-016), also uncounted.

New service primitive `delete_record_if_current(*, file_id, status, created_before=None) -> bool`:
one `DELETE FROM stored_files WHERE id = :id AND status = :status [AND created_at < :cutoff]`,
committed per call, returning `rowcount == 1`. Per-item commit follows the
`delete_files_by_owner` precedent (`stored_files.py:357-386`: storage delete, session delete,
commit, per record).

- **Expired pending** (per candidate): fresh read by id. Missing → handled. Status no longer
  pending, or `created_at >= cutoff` → lapsed, keep (a completed upload is never touched; AC-7).
  Otherwise delete the object first (`storage.delete(record.key)`): deleting an absent key is a
  success on every driver (contract `base.py:218-220`; local ignores missing files in
  `_delete_sync`, memory pops with a default, S3 `delete_object` is idempotent), covering FR-010's
  never-arrived object. Any exception → skipped, record kept, continue (FR-010/AC-5). On success,
  `delete_record_if_current(status=pending, created_before=cutoff)` commits the record removal;
  rowcount 1 → removed count, 0 → lapsed (changed between the check and the delete; see Risks).
- **Dangling** (per candidate id; determination-time skips are not candidates): fresh read by id.
  Missing → handled. Status no longer ready → lapsed. Re-inspect with `storage.head(record.key)`:
  `NotFound` again → `delete_record_if_current(status=ready)`; rowcount 1 → removed, 0 → lapsed.
  Head success → the object reappeared, lapsed (AC-7). Any other exception → skipped dangling,
  record kept (FR-011).
- **Orphans** (per candidate effective key): fresh `get_file_by_key` on the logical form (and the
  effective form when different). A record now exists → lapsed (AC-7; an in-flight upload registers
  its record before storing its object — `upload_stream` registers at `stored_files.py:451` before
  `put` at `:508` — so a live upload can never pass this check, FR-009). Otherwise
  `storage.delete(effective_key)`; any exception → skipped orphan, object kept (FR-012); success →
  removed orphan. No DB row is committed in this category.

Determination-time dangling skips join the deletion-phase dangling skipped count, so the final
counts always reconcile: every candidate is removed, skipped, or lapsed/handles exactly once.

### Session and transaction structure

One session for the whole run: `async with ctx.session() as session:` (`JobContext.session()`,
`registry.py:63-68`, returns `SessionFactory()`), the same shape as `retention_cleanup`
(`builtin.py:224-264`) and `api_key_cleanup` (`builtin.py:294-362`). The handler constructs
`StoredFileService(session, storage=build_storage())` inside that block. `StoredFileService.__init__`
(`stored_files.py:134-148`) accepts the injected adapter and only builds one when none is given;
the handler passes `build_storage()` explicitly so adapter construction fails before the sweep.
Because the handler only reads settings and passes values in, determination and deletion share the
service's session and its per-item commits — no second session, no cross-session snapshot. There is
no snapshot-isolation claim: determination reads are ordinary selects, and concurrent writes
between determination and deletion (or between a fresh check and its conditional delete) are
absorbed by the fresh checks and the conditional predicates, exactly as the apikeys handler absorbs
a concurrent revoke. A timeout during determination deletes nothing; a timeout during deletion
leaves completed per-item commits in place and the next run finishes the rest (spec edge cases).

### Failure accounting and logging

- Determination failure (adapter build, listing, DB query, cursor non-progress): handler logs the
  INFO counts line with zeroes, re-raises, executor records FAILED, zero deletions (FR-007, AC-4).
- Per-item failure (refused/transient head or delete, FR-010..FR-013): the item is kept, its
  category skipped count increments, remaining candidates continue. At the end the handler logs the
  counts and raises `RuntimeError` when total skipped > 0 → run FAILED; with zero skipped it
  returns normally → run SUCCESS (FR-013, AC-5, AC-9).
- Logging format follows `retention_cleanup` (`builtin.py:258-264`) and `apikeys.cleanup`
  (`builtin.py:375-385`): one `logger.info("storage cleanup — %d expired pending upload(s) removed,
  %d dangling record(s) removed, %d orphan object(s) removed, %d skipped (%d expired, %d dangling,
  %d orphan)", ...)` line from the `src.jobs.builtin` logger (the captured run log), plus the
  matching `print` parity line the precedents emit. The line is emitted on every path that reaches
  accounting and, with zeroes, on the determination-abort path (FR-014, AC-6). No keys, ids, or
  signed URLs appear in any sweep log line; per-item failure warnings in the service log counts
  only. Storage exceptions carry the key in their message (`local.py:63-64`), which is why sweep
  log lines never interpolate exception text.
- Audit: sweep deletions publish no per-item audit entry or event. This is the spec's Out of Scope
  ("the counts-only run log (FR-014) is the required record"). It also matches the service
  mechanics: `StoredFileService._audit` returns immediately when `actor_user_id is None`
  (`stored_files.py:150-152`), so even the existing delete helpers are unaudited for a system
  caller; the sweep's conditional-delete primitive simply never calls `_audit`. Note
  `publish_audit` itself (`events/publisher.py:62-72`) does not suppress actor-less entries — the
  suppression lives in `_audit` — so the plan relies on not calling it, not on publisher behaviour.
  The existing `delete_file`/`delete_files_by_owner` are therefore not reused for the sweep: both
  are workspace-scoped with an actor parameter and an audit tail, while the sweep is global and
  conditional.

### Settings

New field in the storage block of `apps/api/src/settings.py` (block at `settings.py:91-110`, plain
fields) following the retention-day precedent (`settings.py:210-215`, `Field(default=..., ge=0)`):

```python
storage_abandoned_upload_retention_hours: int = Field(default=24, ge=0)
```

`Field(ge=0)` makes pydantic reject negative values at settings load (FR-003 "accepting only values
of 0 or more"; the negative-value test pattern is `tests/test_observability.py:100-107`). The env
var `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS` maps from the field name by `BaseSettings`
convention. The handler reads `settings.storage_abandoned_upload_retention_hours` once per run and
passes it to the sweep; the hours→`timedelta` conversion happens inside the sweep at cutoff
computation, next to the injectable `now`. Two configuration obligations follow from CONV-CFG-02
(`docs/architecture/CONVENTIONS.md:339-342`: every settings field gets a `.env.example` entry with a
comment; its check script greps each field name into `apps/api/.env.example`):

- `apps/api/.env.example`: add the variable in the storage block (lines 48-80, after
  `STORAGE_SIGNED_URL_TTL_SECONDS=900` at line 60) with a comment stating the 24-hour default and
  that 0 disables expired-pending removal.
- `docs/OPERATIONS.md` retention table (lines 106-112): add a row for the new setting next to
  `API_KEY_RETENTION_DAYS` and a short paragraph for the `storage.cleanup` job next to the
  apikeys paragraph (lines 121-131), in the same style.

CONV-CFG-01 is not engaged: its check greps only the four driver-selection settings
(`storage_driver` among them) outside their factories (`CONVENTIONS.md:326-338`). The new setting
selects no backend; reading it in the handler mirrors `api_key_retention_days` in `builtin.py:334`
and `storage_max_upload_bytes` already being read outside the factory (`factory.py:9-11`).

## Files to change

Confirmed with `ls`/`grep`/`read` on the `auto/1851` branch at `0057703`.

| Path | Change |
|---|---|
| `apps/api/src/settings.py` | Add `storage_abandoned_upload_retention_hours: int = Field(default=24, ge=0)` in the storage block (after line 96). |
| `apps/api/.env.example` | Add `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS=24` with comment in the storage block (lines 48-80). (CONV-CFG-02) |
| `apps/api/src/services/stored_files.py` | Add `list_ready_page` (keyset page over ready records), `delete_record_if_current` (conditional delete + commit + rowcount), page-size module constants, a counts result type, and `sweep_stale_files(*, now, retention_hours)` implementing determination + the three deletion phases. Reuse `list_pending_created_before` and `get_file_by_key` unchanged. |
| `apps/api/src/jobs/builtin.py` | Register `storage.cleanup` (global, `0 6 * * *`, enabled, single, 600s) after `api_key_cleanup` and before `demo.global_daily_report` (line 398); handler `storage_cleanup(ctx)` builds the adapter, opens the session, runs the sweep, logs counts, raises on skipped>0 or determination failure. |
| `apps/api/tests/test_storage_cleanup_job.py` (new) | Registry/scheduler wiring, settings, mixed-fixture (memory + local), cutoff edges, determination/per-item failures, lapsed preconditions, multi-page, idempotent rerun, log hygiene. |
| `docs/OPERATIONS.md` | Retention table row + `storage.cleanup` paragraph (lines 106-131). |

No changes to `apps/api/src/storage/**` (adapter contract already sufficient: paginated `list`,
definitive `NotFound`, absent-delete success — `base.py:210-233`), no model or migration changes,
no event subjects, no routes.

## Data and contract changes

- **Schema**: none. `stored_files` already has the status/created_at index and the unique key the
  sweep needs (`models/stored_file.py:39,46`). `make db-check` must still pass, unchanged.
- **Config**: one new env setting, `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS` (default 24, ≥ 0;
  0 disables the expired category only). Documented in `.env.example` and `docs/OPERATIONS.md`.
- **Job contract**: one new global `JobDefinition` provisioned at startup by the existing
  `sync_definitions` reconciliation; schedule/editing go through the existing job-administration
  conventions (FR-001). No new HTTP endpoint, no new error codes (the handler raises plain
  `RuntimeError` like `apikeys.cleanup`; settings validation errors are pydantic's), no new event
  subjects, no new dependencies.
- **Persisted data**: sweep deletions remove `stored_files` rows and storage objects only; no new
  tables or columns; the job's own run record is the existing `job_runs` row.

## Test plan

All tests in the new `apps/api/tests/test_storage_cleanup_job.py`. Fixture patterns are the
confirmed ones: service-level seeding through `StoredFileService` with an injected
`MemoryStorageAdapter` and `backdate` (`tests/test_stored_files.py:150-161`, ready files via
register → put → complete so check constraints and metadata are real), adapter doubles subclassing
the memory adapter (`FailingDeleteStorage`, `test_stored_files.py:55-69`), direct handler
invocation with a `_FakeCtx` session stand-in (`tests/test_api_key_expiry.py:240-248`), and the
real scheduler path `run_job_via_scheduler` (`tests/conftest.py:288-330`, used by
`test_observability.py:109-157` and `test_api_key_expiry.py:727-790`). Time control is by passing
`now` into the sweep and backdating rows — the repo has no freezegun and no injected clock is
introduced. Where a handler-level test needs a specific adapter instance, tests monkeypatch
`src.storage.factory.build_storage` (the handler imports it at call time, the builtin local-import
precedent) to return the fixture adapter; settings values are monkeypatched on
`src.settings.settings` (the `test_observability.py:127` pattern).

Per acceptance criterion:

- **AC-1** (registration, context-free run): assert the registry spec (`job_registry.get(
  "storage.cleanup")`: scope global, schedule `0 6 * * *`, `default_enabled` true); scheduler
  test asserts the provisioned definition row is enabled with cron `0 6 * * *` and
  `missed_policy` single, then `run_job_via_scheduler("storage.cleanup")` on empty storage returns
  a success run with trigger `scheduled` (the apikeys dispatch test shape,
  `test_api_key_expiry.py:727-758`).
- **AC-2** (mixed fixtures): seed orphan object, dangling ready record, expired pending with
  object, expired pending without object, live ready file, young pending upload. One sweep removes
  exactly the first four (expired objects deleted before their records) and leaves live + young
  fully intact (FR-017). Repeat the same fixture against `LocalStorageAdapter(tmp_path)` to prove
  the local driver's scan/head/delete path, including a long (>200-byte component) key hashed-tree
  entry if cheap to seed through `put`.
- **AC-3** (cutoff): record created exactly at `now - 24h` is kept, one second older is removed;
  a non-default window (2h) removes a 3h-old pending and keeps a 1h-old one; window 0 removes no
  pending record while orphan and dangling removal still happen. Settings tests: default is 24;
  `Settings(storage_abandoned_upload_retention_hours=-1)` raises `ValidationError`.
- **AC-4** (determination fails closed): an adapter whose `list()` raises `StorageUnavailable`
  (and a variant failing on the second page) and a monkeypatched failing
  `list_pending_created_before` each abort the sweep; assert every fixture record and object is
  intact and the handler raises; the scheduler-level variant asserts `run.status == "failed"`.
- **AC-5** (per-item failures): fixtures with a ready record whose `head` raises `AccessDenied`, an
  orphan whose `delete` raises `StorageUnavailable`, and an expired pending whose object `delete`
  raises (adapter doubles in the `FailingDeleteStorage` style), plus healthy candidates in each
  category. Assert the three items survive intact (record and, where present, object), the healthy
  candidates are removed, the logged counts match exactly, and the handler raises `RuntimeError`.
- **AC-6** (logging): `caplog` at INFO on `src.jobs.builtin` contains the counts line with the
  exact removed/skipped numbers for a mixed run, on both success and partially-failed runs; with
  `storage_s3_secret_access_key` monkeypatched to a sentinel value, assert the sentinel and any
  `token=` signed-URL marker never appear in the captured log text.
- **AC-7** (precondition lapsed): deterministic doubles flip state between determination and the
  delete-time check — an orphan that gains a record (a `get_file_by_key` double / racing session
  in the `_RacingCtx` style, `test_api_key_expiry.py:250-270`), a dangling record whose `head`
  returns `NotFound` first and success second (call-counting adapter), a pending record completed
  to ready between phases. Assert each is kept, nothing is counted removed or skipped for it, and
  the run otherwise succeeds.
- **AC-8** (multi-page): monkeypatch the sweep page constants (ready page and listing page) to 2;
  seed more records and objects than one page holds, with candidates spread across pages; assert
  every candidate is found and removed. Also assert a misbehaving adapter returning a
  non-advancing `next_cursor` aborts determination (progress guard).
- **AC-9** (idempotence): run the sweep (and once through the handler) twice; the second run
  removes nothing, logs zero counts, and does not raise. Empty storage + empty table sweep logs
  zeroes and succeeds.

Prefix coverage (supports FR-006/FR-009 correctness, seeds in AC-2/AC-7): with adapter
`prefix="pre"`, a live record under its logical key and its object under the effective key survive,
while a true orphan effective key is removed — the `test_storage.py:420-431` key shapes.

**Smoke test** (smallest real run the repo documents): the AC-1 scheduler test drives the
production path — scheduler tick → bus → executor claim → handler → `job_runs` row — via
`run_job_via_scheduler`, and asserts the recorded run status and captured count line. This is the
same smoke shape as the retention and apikeys dispatch tests; no dev server is started.

**Quality gate** (from `Makefile` targets and `.github/workflows/ci.yml` jobs `api-lint`,
`api-test`, `db-check`):

```bash
make api-lint        # cd apps/api && uv run --extra dev ruff check . && uv run --extra dev ruff format --check .
make api-test        # cd apps/api && uv run --extra dev pytest (targeted file first, then full suite)
make db-check        # schema unchanged; must stay green
```

## Risks

- **FR-015 candidate growth (accepted by spec).** Retained state is the candidate sets: expired
  `(id, key)` pairs, dangling ids, orphan effective keys. These grow linearly with the number of
  stale items, not with bucket/table size; live records and objects are processed per page/per item
  and discarded. Accepted as specified ("the retained state during a run is the candidate set and
  the counts", FR-015). The expired-pending candidate list comes from the existing
  `list_pending_created_before`, which loads all expired pending rows — those rows are candidates,
  so this stays inside FR-015.
- **Determination cost.** Dangling determination heads every ready record once per run, and the S3
  driver heads every listed object again inside `list` (`s3.py:562`). On a very large deployment
  the daily run is the biggest storage consumer added by this feature. The 600s timeout bounds it:
  a timeout during determination deletes nothing (spec edge case), and per-item commits during
  deletion make a deletion-phase timeout resumable next run. No batching knob is added now
  (YAGNI); `params_schema` stays empty like both precedent jobs.
- **Residual race in the expired path.** Fresh check → object delete → conditional record delete
  has a narrow window where a concurrent completion flips the record to ready after the object was
  deleted but before the conditional delete (which then matches 0 rows). The record survives
  without its object and is removed by the next run's dangling category. This cannot delete a live
  *ready* object's record, and the executor's single-execution claim keeps two sweep runs from
  racing each other; the window needs a same-instant upload completion. Accepted, matching the
  spec's FR-016 overlap argument.
- **Lapsed preconditions are uncounted.** An item kept because its precondition lapsed by delete
  time (AC-7) counts as neither removed nor skipped, and does not fail the run. FR-013 ties run
  failure to skipped (failed) items; AC-7 requires the item be kept but assigns it no count. If a
  reviewer reads AC-7 into the skipped count, the run-failure rule of FR-013 would need revisiting.
- **Determination-abort log line.** FR-014 asks every run to log counts. On a determination abort
  the handler logs the counts line with zeroes (accounting never began; any determination-phase
  dangling head skips are discarded with the aborted run) and re-raises, so the run is failed by
  the exception regardless of the zeroes.
- **Prefixed key ambiguity.** The logical/effective double lookup in the orphan check exists
  because `_effective` maps both `key` and `prefix/key` conventions to one object. The known
  upload flow only registers logical keys (`{workspace_id}/{uuid}...`), so the strip-then-check
  order is the operative path; the effective-form lookup is a safety net, and both are tested.
- **Fail-closed can stall cleanup.** A persistent listing/head permission problem fails the run
  (or skips those items) every day until fixed. This is the intended FR-007/FR-011 behaviour —
  visible failure over silent guessing — and the counts line makes a stalled category obvious.
- **No audit trail.** Per spec Out of Scope, sweep deletions are recorded only by the run's counts
  line; there is no per-file record of what was removed. Rollback after a bad run cannot restore
  from system data (see Rollback).
- **Overlapping manual runs can double-count an orphan removal (accepted, F3).** The scheduler
  claims each occurrence atomically, so the normal path is sequential. Two manually triggered
  overlapping runs could both pass the fresh no-record check for the same object and both count
  its absent-delete success as removed. No live file is at risk (the fresh check prevents
  deleting an object that gained a record). Documented here and in the PR instead of adding
  locking or a pre-delete head.

## Rollback

No schema or data migration is introduced, so rollback is code-only:

1. Disable the job operationally (existing job administration sets `enabled=false` on the
   `storage.cleanup` definition), or simply revert the commit: `JobService.sync_definitions`
   disables definition rows whose spec disappeared (`services/jobs.py:143-147`), so reverting the
   registration stops the schedule on the next startup reconciliation.
2. Revert the settings field and `.env.example` entry together. A leftover
   `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS` in a deployment env is harmless on its own:
   `BaseSettings` is configured `extra="ignore"` (`settings.py:14-18`).
3. Objects and records already deleted by completed runs are not restored by a revert; restore
   from the operator's storage/database backups if a run removed live files. Because determination
   fails closed and every delete re-validates, no rollback data repair is expected to be needed.
