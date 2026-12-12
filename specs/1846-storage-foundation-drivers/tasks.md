# Tasks: Storage interface, env-selected factory, local + in-memory drivers with contract tests

## Phase 1 — Setup and tests first

- [x] T001 [AC-1] apps/api/tests/test_storage.py — shared contract fixture parametrized over local (`tmp_path`) and memory drivers; put from bytes and from chunk stream round-trips with correct key, size, content type (incl. default `application/octet-stream`), sha256, etag
- [x] T002 [AC-2] apps/api/tests/test_storage.py — contract cases: `get` exhausted without close, `open` releases on exit before exhaustion, `head`/`exists`, idempotent `delete`, `delete_prefix` (match and no-match), paginated `list` incl. past-last-page, `copy` incl. overwrite destination
- [x] T003 [AC-4] apps/api/tests/test_storage.py — contract cases: `..`, leading `/`, empty, and over-length keys rejected on both drivers; key at exactly 1024 accepted and 1025 rejected (incl. a >255-char single-component key on the local driver, plan-check F2); `NotFound` on read/inspect/copy/sign of absent key; local-only `AccessDenied` on permission refusal and `StorageUnavailable` on unusable directory (monkeypatched deterministic triggers, no chmod)
- [x] T004 [AC-5] apps/api/tests/test_storage.py — contract cases: configurable prefix applied to stored keys; `content_key` stable for same content, different for different content
- [x] T005 [AC-7] apps/api/tests/test_storage.py — local-only cases: persistence across a new handle on the same directory; signed URL downloads before expiry, fails after expiry and when tampered, honors download filename (route via conftest client); `public_url` composes configured base URL + key; both drivers' `signed_url`/`public_url` shapes in contract cases
- [x] T006 [AC-6] apps/api/tests/test_storage.py — factory cases (monkeypatched `settings`, `test_email.py` pattern): each supported value builds the matching driver, unset defaults to local, unsupported value raises `ValueError` naming supported options
- [x] T007 [AC-3] apps/api/tests/test_storage.py — event-loop heartbeat case: counter advances while a local-driver operation with injected sync delay runs through `asyncio.to_thread`
- [x] T008 [AC-8] apps/api/tests/test_storage.py — edge-case contract cases (empty object digest, complete overwrite, concurrent writes leave one complete value, copy from absent key) and context-free case: `build_storage()` put/get with no request/client/user/workspace fixture

## Phase 2 — Implementation

- [x] T009 [AC-1] apps/api/src/storage/base.py — `StorageAdapter` ABC (`put` bytes/stream, `get` async iterator released by exhaustion, `open` async context manager releasing on exit, `head`, `exists`, idempotent `delete`, `delete_prefix`, paginated `list`, `copy`, `signed_url`, `public_url`, `content_key`), errors `NotFound`/`AccessDenied`/`StorageUnavailable`, `StoredObject`/`ListPage`, key validation, `StorageDriver` StrEnum, numeric defaults (1024, 100, 900 s, 64 KiB, `application/octet-stream`), shared pyjwt signed-token mint/verify helpers
- [x] T010 [P] [AC-1] apps/api/src/storage/memory.py — `MemoryStorageAdapter` dict-backed driver implementing the full surface incl. same `signed_url`/`public_url` shapes, raising neither `AccessDenied` nor `StorageUnavailable` in normal operations
- [x] T011 [P] [AC-1] apps/api/src/storage/local.py — `LocalStorageAdapter` under configured directory: `asyncio.to_thread` file I/O, atomic temp-file + `os.replace` writes, `*.meta.json` sidecars (content type, sha256, etag, size) in disjoint top-level trees (`objects/` and `meta-plain/` for plain keys, `hashed/` and `meta-hashed/` for a hashed/sharded mapping when any component exceeds 200 UTF-8 bytes, plan-check F2) so no user key can address another entry's object or sidecar, FR-004 error mapping (permission → `AccessDenied`; uncreatable/inaccessible directory or other `OSError` → `StorageUnavailable`; missing → `NotFound`)
- [x] T012 [P] [AC-6] apps/api/src/settings.py, apps/api/.env.example — six `STORAGE_*` settings with defaults (`local`, dir, prefix, public base URL, max key length 1024, signed TTL 900) and commented `.env.example` block (CONV-CFG-02)
- [x] T013 [AC-6] apps/api/src/storage/factory.py, apps/api/src/storage/__init__.py — `build_storage()` env-selected factory; unsupported value fails immediately naming supported options (CONV-CFG-01)
- [x] T014 [AC-7] apps/api/src/api/routes/storage.py, apps/api/src/main.py — minimal app-served `GET /storage/download` route (verify token, stream via `build_storage().open`, `Content-Disposition` filename, CONV-API-04 error bodies) registered in the `main.py` `include_router` block alongside existing routers

## Phase 3 — Polish

- [x] T015 [AC-8] apps/api/tests/test_storage.py — smoke test: adapter import + `build_storage()` construction, then `make api` boot with `GET /healthz` (Makefile:192-193)
- [x] T016 [polish] docs/architecture/CONVENTIONS.md — add storage row to the CONV-CFG-01 backend table and `storage_driver` to its check grep list (plan-check F5); run quality gate (`make api-test`, `make api-lint` from Makefile:195-199 / ci.yml jobs `api-test`, `api-lint`) and the CONV-CFG-02 settings/env grep check
