# Tasks: Message attachments (#1850)

## Phase 1 — Setup and tests first

- [x] T001 [AC-7] apps/api/tests/test_stored_files.py — `bind_file` service matrix: ready+unowned+creator binds with `stored_file.bound` audit when actor supplied (none without); same-owner rebind no-op (no audit/change); different-owner → `StoredFileConflict`; pending / foreign-workspace / other-user / malformed id → `StoredFileNotFound`, ownership unchanged
- [x] T002 [AC-4] apps/api/tests/test_stored_files.py — bind policy (owner_type="message" only): ZIP ready file → `StoredFileTypeNotAllowed`; oversize ready record → `StoredFileTooLarge`; exactly 10 MiB / each allowed type (PNG/JPEG/GIF/PDF/text) binds; ZIP binds to a non-message owner
- [x] T003 [AC-3] apps/api/tests/test_stored_files.py — `ConversationService.delete_message` service tests with direct-seeded conversation/message rows and injected adapter: deletes exactly the target message's files (second message's file + unbound file intact); storage failure on 2nd file propagates, message gone, remaining record bound/unmintable, retry via `delete_files_by_owner` cleans up; no-attachment message deletes cleanly
- [x] T004 [P] [AC-1, AC-11] apps/api/tests/test_storage_files.py — HTTP happy path: generic PNG upload → send with `attachment_file_ids` → 201 `attachments` exactly `{id,size,content_type,sha256}`, owner names new message, no new StoredFile record; participant with `file:read` mints → download returns exact bytes/`image/png`
- [x] T005 [AC-5, AC-6] apps/api/tests/test_storage_files.py — HTTP atomicity: nonexistent / malformed / foreign-workspace / pending / other-user's references each fail 404 `stored_file_not_found`, already-bound 409 `stored_file_conflict`, ZIP 415, 11 distinct refs 422; PC-02 collapse case (11 submitted refs with duplicates collapsing to <=10 distinct -> 422, no message stored) — after each, no message, preview/timestamp/participants (incl. mentioned user in same send) unchanged, ownerships unchanged; duplicate id twice → exactly one attachment/binding
- [x] T006 [AC-2, AC-8] apps/api/tests/test_storage_files.py — mint auth matrix (plan D3 table): non-sender participant mints+downloads; custom-role participant without `file:read` → 403 `permission_missing` but list/metadata 200; same-workspace non-participant with `file:read` → 404 `stored_file_not_found`; foreign-workspace member → 404; sender removed via participants PATCH → 404 with pre-removal URL still downloading; mentioned-in user mints; PC-01 intersection (same-workspace non-participant without file:read -> 403 permission_missing, with file:read -> 404 stored_file_not_found)
- [x] T007 [AC-9, AC-10] apps/api/tests/test_storage_files.py — read model: entries carry exactly 4 keys (no key/URL/filename), stable order by `(created_at,id)` with seeded stamps and reversed reference order, text-only `attachments: []`; unreferenced ready file stays unowned/generically mintable and appears nowhere; pending record never appears/mints
- [x] T008 [P] [AC-11] apps/api/tests/test_conversations.py — text-only send/list/create-initial shapes unchanged apart from additive `attachments: []`

## Phase 2 — Implementation

- [x] T009 [AC-7, AC-4] apps/api/src/services/stored_files.py — `MESSAGE_ATTACHMENT_CONTENT_TYPES`/`MESSAGE_ATTACHMENT_MAX_BYTES` constants; `bind_file` per plan D1 (check order, creator rule, conditional UPDATE, `commit` flag, `stored_file.bound` audit)
- [x] T010 [AC-1, AC-5, AC-6, AC-9] apps/api/src/services/conversations.py — `__init__` storage param; `send_message(attachment_file_ids=...)` count guard + dedupe + bind loop with rollback + post-commit bind audits; `list_messages` one-query batch attachments (`ready` only, `(created_at,id)` order); `_message_to_dict` attachments param; `message_attachments_too_many` error class
- [x] T011 [AC-3] apps/api/src/services/conversations.py — `delete_message` (message row+commit, then `delete_files_by_owner(owner_type="message")`, storage errors propagate) and `require_message_participant` public gate
- [x] T012 [AC-1, AC-6] apps/api/src/schemas/api.py — `MessageCreate.attachment_file_ids: list[str] = Field(default_factory=list, max_length=10)` (plain `str`, not `UUID`, per plan D6)
- [x] T013 [AC-5] apps/api/src/api/routes/conversations.py — send handler passes `attachment_file_ids`; maps `StoredFileNotFound`→404, `StoredFileConflict`→409, `StoredFileTypeNotAllowed`→415, `StoredFileTooLarge`→413, count error→422 before generic `ConversationError`→400
- [x] T014 [AC-2, AC-8] apps/api/src/api/routes/storage.py — mint handler: `principal` dep, UUID guard, message-bound → `ConversationService.require_message_participant` else fall through to existing `mint_download_url`

## Phase 3 — Polish

- [x] T015 [docs] docs/API_ERRORS.md — add `message_attachments_too_many` row; broaden `stored_file_conflict` row (already-registered key or already-bound file)
- [x] T016 [docs] quality gate + smoke — targeted pytest (`test_stored_files.py`, `test_storage_files.py`, `test_conversations.py`, `test_error_codes.py`), then `make api-lint`, `make api-test`, `make db-check` (no-migration proof); review diff for stray files
