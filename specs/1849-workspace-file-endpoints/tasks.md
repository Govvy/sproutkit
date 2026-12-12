# Tasks: Workspace-scoped file upload/download endpoints with limits and expiring URLs (#1849)

## Phase 1 — Setup and tests first
- [ ] T001 [P] [AC-6] apps/api/tests/test_roles.py — catalog lists `file:create`/`file:read` assignable; `permissions_for_role` editor/viewer/admin include both, custom role unchanged after `sync_system_role_permissions` on a pre-existing workspace
- [ ] T002 [P] [AC-1] apps/api/tests/test_stored_files.py — `sniff_content_type` table: PNG/JPEG/GIF/PDF/ZIP (all variants) signatures, UTF-8 text, empty, truncated-signature prefix, random binary → `None`
- [ ] T003 [P] [AC-3] apps/api/tests/test_stored_files.py — `upload_stream` policy matrix: allowed type+sufficient max accepted; disallowed type and smaller max rejected; invalid policies (empty allowlist, `max_bytes<=0`, type outside sniffable set) store nothing
- [ ] T004 [P] [AC-4, AC-5] apps/api/tests/test_stored_files.py — boundary: exactly effective max accepted, max+1 rejected with zero records/objects; empty/truncated/random files rejected with zero residue
- [ ] T005 [P] [AC-13] apps/api/tests/test_stored_files.py — multi-chunk stream stores concatenation with correct size/SHA-256/sniffed type; recording generator proves incremental consumption and stop past the limit; owner pair round-trips
- [ ] T006 [P] [AC-1, AC-2, AC-5] apps/api/tests/test_storage_files.py — HTTP upload: PNG 201 with exact FR-007 fields and no URL/filename, exact bytes in storage; declared `image/png`, `application/octet-stream`, misleading filename accepted; PDF declared `image/png` → 415 `file_type_not_allowed`; empty file part → 415; missing `file` field → 422
- [ ] T007 [P] [AC-6] apps/api/tests/test_storage_files.py — auth matrix: unauthenticated 401 (upload+mint), non-member and suspended member 403 `not_a_member`, custom role without each permission 403 `permission_missing`, editor+viewer allowed, API key judged by own list (with/without permission, wrong workspace)
- [ ] T008 [P] [AC-3] apps/api/tests/test_storage_files.py — extra form fields/headers purporting allowlist/limit/workspace/owner have no effect on the generic route (still 415/413)
- [ ] T009 [P] [AC-4] apps/api/tests/test_storage_files.py — monkeypatched small ceiling: file over ceiling (under 10 MiB generic max) → 413 `file_too_large` no residue; exactly-ceiling file accepted; patch-allowance Content-Length guard → 413 before parsing
- [ ] T010 [P] [AC-7] apps/api/tests/test_storage_files.py — mint absent/other-workspace/pending → 404 `stored_file_not_found` with other workspace untouched; ready record with object removed → 404 `storage_not_found`
- [ ] T011 [P] [AC-8] apps/api/tests/test_storage_files.py — mint TTL: default from `storage_signed_url_ttl_seconds` (900; patched value honored), 1 and 3600 honored, 0 and 3601 → 422 no address, `expires_at` matches effective TTL
- [ ] T012 [P] [AC-9] apps/api/tests/test_storage_files.py — local minted URL fetched bare before expiry → exact bytes + stored content type; expired → 403 `storage_url_invalid`; pre-existing adapter-minted token still downloads (AC-11)
- [ ] T013 [P] [AC-9] apps/api/tests/test_storage_files.py — S3-driver mint via `FakeS3Client` adapter injected at the route's `build_storage` seam: presigned URL (not app path), sanitized disposition in presign params; Garage contract case stays gated by `s3_contract_env`
- [ ] T014 [P] [AC-10] apps/api/tests/test_storage_files.py — `download_name` with separators/backslash/quotes/CRLF/control chars sanitizes identically on both drivers; absent name falls back to key final segment; >255 chars → 422
- [ ] T015 [P] [AC-12] apps/api/tests/test_storage_files.py — `readyz`: reachable local → 200 `ok` + `storage_ready:true` + existing fields; unbuildable driver → 503 `not_ready` + `storage_ready:false` with fields, no exception text; hanging `ready()` with patched timeout → bounded 503; `healthz` 200 throughout
- [ ] T016 [P] [AC-14] apps/api/tests/test_storage_files.py — every new-operation error body carries `{detail, code}`; forced storage failure during upload/mint → 503 `storage_unavailable`, no ready record

## Phase 2 — Implementation
- [ ] T017 [P] [AC-6] apps/api/src/core/permissions.py — `FILE_CREATE`/`FILE_READ` constants + `PERMISSION_DEFINITIONS` entries (literal, not `register_permission`); append both to editor/viewer defaults in `permissions_for_role`
- [ ] T018 [P] [AC-4] apps/api/src/settings.py — `storage_max_upload_bytes: int = 104857600` beside the storage block; apps/api/.env.example — `STORAGE_MAX_UPLOAD_BYTES=104857600` with comment (CONV-CFG-02); apps/api/src/storage/factory.py — narrow the "only place settings.storage_* is read" docstring
- [ ] T019 [AC-3] apps/api/src/services/stored_files.py — `UploadPolicy`, `SNIFFABLE_CONTENT_TYPES`, `GENERIC_UPLOAD_MAX_BYTES`, `sniff_content_type`, `sanitize_download_name`, exceptions (`file_too_large`/`file_type_not_allowed`/`stored_file_policy_invalid`), ceiling constructor param, `upload_stream` (prefix sniff → register → truncate-flag limited put → complete, discard-on-failure), `mint_download_url`
- [ ] T020 [P] [AC-1] apps/api/src/services/serializers.py — `stored_file_to_dict` (FR-007 fields via `iso_or_none`)
- [ ] T021 [P] [AC-8] apps/api/src/schemas/api.py — `MintDownloadUrlRequest` (`expires_in_seconds` ge=1/le=3600, `download_name` max_length=255)
- [ ] T022 [AC-1] apps/api/src/api/routes/storage.py — `POST /storage/files` (201, `require_permission(FILE_CREATE)`, size shortcut, spool-chunk generator) and `POST /storage/files/{file_id}/download-url` (`require_permission(FILE_READ)`, error mapping); `_download_name` delegates to `sanitize_download_name`
- [ ] T023 [AC-12] apps/api/src/api/routes/meta.py — `readyz` gains `storage_ready` (build per request, bounded `ready()` probe, injected `Response` status 503 on failure)
- [ ] T024 [AC-4] apps/api/src/main.py — `UploadBodyLimitMiddleware` (POST `/api/v1/storage/files` Content-Length guard vs `min(generic, ceiling) + allowance`), registered before `RequestIdMiddleware`
- [ ] T025 [P] [AC-14] docs/API_ERRORS.md — rows for `file_too_large`, `file_type_not_allowed`, `stored_file_policy_invalid`

## Phase 3 — Polish
- [ ] T026 [polish] gate — `apps/api/tests/test_storage_files.py` + `test_stored_files.py` + `test_roles.py` targeted run, then `make api-lint`, `make api-test`, `make db-check` (no-migration proof); app import smoke via the AC-12 meta tests
- [ ] T027 [polish] conventions sweep — CONV-AUTH-01 check (no inline permission strings), CONV-API-04 check (no `JSONResponse` in `routes/`), CONV-CFG-02 settings/.env.example name check all still pass
