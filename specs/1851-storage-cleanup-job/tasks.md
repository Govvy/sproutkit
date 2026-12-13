# Tasks — #1851 Orphan and abandoned-upload cleanup scheduled job

Spec: `specs/1851-storage-cleanup-job/spec.md` (AC-1..AC-9). Tests first, then implementation, then polish.

## Phase 1 — Setup and tests first

- [ ] T001 [P] [AC-3] apps/api/tests/test_storage_cleanup_job.py — settings tests: default `storage_abandoned_upload_retention_hours` is 24 and `Settings(storage_abandoned_upload_retention_hours=-1)` raises ValidationError
- [ ] T002 [AC-2] apps/api/tests/test_storage_cleanup_job.py — mixed-fixture sweep test on memory adapter (orphan, dangling, expired with/without object removed; live ready + young pending intact), plus the same fixture on `LocalStorageAdapter(tmp_path)` and a prefixed-adapter (`prefix="pre"`) key-shape variant
- [ ] T003 [AC-3] apps/api/tests/test_storage_cleanup_job.py — cutoff tests: exactly-at-cutoff kept, older removed, non-default window honoured, window 0 disables expired only while orphan+dangling still run
- [ ] T004 [AC-8] apps/api/tests/test_storage_cleanup_job.py — multi-page tests with sweep page constants monkeypatched to 2 (candidates across ready-record pages and listing pages all found); non-advancing `next_cursor` aborts determination
- [ ] T005 [AC-4] apps/api/tests/test_storage_cleanup_job.py — determination failure tests: adapter `list()` raising (first page and later page) and failing `list_pending_created_before` abort with zero deletions; scheduler variant asserts run status failed
- [ ] T006 [AC-5] apps/api/tests/test_storage_cleanup_job.py — per-item failure tests: `head` AccessDenied (dangling), orphan delete refused, expired object delete transient failure; items intact, healthy candidates removed, counts exact, handler raises
- [ ] T007 [AC-7] apps/api/tests/test_storage_cleanup_job.py — lapsed-precondition tests with racing doubles: orphan gains a record, dangling object reappears, pending completes between determination and deletion; each kept and uncounted, run succeeds
- [ ] T008 [P] [AC-6] apps/api/tests/test_storage_cleanup_job.py — caplog tests: INFO counts line on success and partial-failure runs; sentinel storage secret and signed-URL marker never appear in log text
- [ ] T009 [AC-9] apps/api/tests/test_storage_cleanup_job.py — idempotent second run logs zeroes and succeeds; empty storage/table sweep logs zeroes and succeeds
- [ ] T010 [AC-1] apps/api/tests/test_storage_cleanup_job.py — registry assertion (global, `0 6 * * *`, enabled by default) and scheduler dispatch test via `run_job_via_scheduler` (definition enabled/cron, recorded successful run, context-free)

## Phase 2 — Implementation

- [ ] T011 [P] [AC-3] apps/api/src/settings.py — add `storage_abandoned_upload_retention_hours: int = Field(default=24, ge=0)` in the storage block; apps/api/.env.example — add `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS=24` with comment (CONV-CFG-02)
- [ ] T012 [P] [AC-2] apps/api/src/services/stored_files.py — add `list_ready_page` (keyset `(created_at, id)` page over ready records) and `delete_record_if_current(file_id, status, created_before=None)` (conditional delete, per-item commit, rowcount bool)
- [ ] T013 [AC-2] apps/api/src/services/stored_files.py — implement `sweep_stale_files(now=..., retention_hours=...)`: streamed determination (expired via `list_pending_created_before`, dangling via ready pages + `head` with NotFound-only candidacy, orphans via paginated `list` + `get_file_by_key` with prefix strip), then expired → dangling → orphan deletion with fresh re-validation and per-category removed/skipped counts; page-size constants and progress guard included
- [ ] T014 [AC-1] apps/api/src/jobs/builtin.py — register `storage.cleanup` after `api_key_cleanup` (global, `0 6 * * *`, `default_enabled=True`, `missed_policy="single"`, `timeout_seconds=600`, `params_schema={}`); handler builds storage, opens `ctx.session()`, runs the sweep, logs INFO counts (plus print parity), logs zeroes and re-raises on determination failure, raises `RuntimeError` when total skipped > 0

## Phase 3 — Polish

- [ ] T015 [AC-6] docs/OPERATIONS.md — retention table row for `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS` and a `storage.cleanup` paragraph beside the apikeys one
- [ ] T016 [polish] repo root — run the quality gate: `make api-lint`, targeted `pytest tests/test_storage_cleanup_job.py`, full `make api-test`, `make db-check` (schema unchanged); confirm tracked files end with a newline
