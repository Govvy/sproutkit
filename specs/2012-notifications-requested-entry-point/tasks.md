# Tasks — #2012 notifications.requested entry point

## Phase 1 — Setup and tests (red)

- [x] T001 [AC-1] apps/api/tests/test_events.py — wiring test expects `notifications.requested`, asserts in `ALL`/not transient/stream-covered/exactly one handler
- [x] T002 [AC-2] apps/api/tests/test_notifications_requested.py — publisher tests: bus-None no-op, missing `source_event_id` publishes nothing, exact payload + correlation capture, failure propagates
- [x] T003 [AC-3,AC-4,AC-5,AC-6] apps/api/tests/test_notifications_requested.py — delivery through published event: top-level workspace authoritative, defaults, validation rejects, `off`/`in-app`/no-pref/`email` channels
- [x] T004 [AC-7,AC-8,AC-9,AC-10] apps/api/tests/test_notifications_requested.py — audit reasons with row kept, redelivery (row/fan-out/email/audit counts), concurrent `asyncio.gather` duplicates within one process (amended single-process AC-9 scope), multi-recipient duplicates/empties; AC-10 failure isolation between good recipients in two shapes: handled-path typed `EmailSendError` on recipient 2 (row kept, `send_failed` audit, recipient 3 delivered) vs session-aborting `SQLAlchemyError` at recipient 2 flush/commit (rollback, recipient 3 delivered on same session, session usable after)
- [x] T005 [AC-11,AC-12,AC-13,AC-14] apps/api/tests/test_notifications_requested.py — capture `notifications.requested` payloads per member handler: invited defaults+url, joined two variants + selection-before-publish probe (membership read raises `SQLAlchemyError` → zero publishes, handler propagates; replaces publish-failure stub, which captured nothing under either ordering), every role-changed branch, removed; PLUS rewrite the two direct-handler tests in apps/api/tests/test_member_event_workflows.py (`:292,:360`, `bus=None` at `:312,:379`): RecordingBus capture asserting subject/`user_ids`/top-level `workspace_id`/`type`/title/`source_event_id`/correlation/body/metadata per branch (all 7 + 2 existing body assertions mirrored), then feed each captured payload to the delivery handler and assert delivered-row bodies via `_latest_role_change`
- [x] T006 [AC-15] apps/api/tests/test_notifications_requested.py — import-guard test: no `_create_notification` references, delivery privates not accessed outside `services/notifications.py`, member handlers don't create/resolve/send
- [x] T007 [AC-15,AC-17] apps/api/tests/test_audit_workflow.py — retarget AST pin from `_create_notification` to `request_notification` (every call carries `source_event_id=`)
- [x] T008 [AC-17] apps/api/tests/test_notification_preferences.py — rewrite 6 `_create_notification` call sites to delivery/published-event path; failed-send test second call same `source_event_id` expects one row (AC-8)

## Phase 2 — Implementation

- [x] T009 [P] [AC-1] apps/api/src/events/subjects.py — add `NOTIFICATIONS_REQUESTED` constant and `ALL` entry, keep out of `TRANSIENT_SUBJECTS`
- [x] T010 [P] [AC-1] apps/api/src/events/nats.py — add `notifications.>` to `STREAM_SUBJECTS`
- [x] T011 [P] [AC-2] apps/api/src/events/publisher.py — add `request_notification` keyword helper (bus-None and missing-key no-ops, returns after publish, no session)
- [x] T012 [AC-3,AC-4,AC-5,AC-6,AC-7,AC-8,AC-9,AC-10] apps/api/src/services/notifications.py — `deliver_requested` after `create_many`: validation, dedupe collapse, stripe-locked per-recipient check/create/email (stripe via `async with`, released on exception/cancellation), per-recipient except rolls back the shared session before continuing (per-recipient commits at `:109,:426` — a flush/commit failure otherwise PendingRollbacks the next recipient), moved `_audit_email_failure`
- [x] T013 [AC-1,AC-3] apps/api/src/workflows/__init__.py — thin `on_notification_requested` handler (own session, calls service), plain registration at list end (no `_hooked`), docstring line
- [x] T014 [AC-11] apps/api/src/workflows/__init__.py — `on_member_invited` publishes via `request_notification`, drops session, content/metadata (incl. url) unchanged
- [x] T015 [AC-12] apps/api/src/workflows/__init__.py — `on_member_joined` reads recipients first, then publishes inviter-group and members-group requests
- [x] T016 [AC-13] apps/api/src/workflows/__init__.py — `on_member_role_changed` publishes via helper, all body branches unchanged, drops session
- [x] T017 [AC-14] apps/api/src/workflows/__init__.py — `on_member_removed` publishes via helper, content unchanged, drops session
- [x] T018 [AC-15] apps/api/src/workflows/__init__.py — delete `_create_notification` and `_audit_email_failure`, no wrapper left, imports cleaned

## Phase 3 — Polish

- [x] T019 [P] [AC-16] docs/ARCHITECTURE.md — §6: services notify only via `notifications.requested`; event contract lists it durable distinct from transient `notifications.created`; stream subjects + member rows updated
- [x] T020 [AC-17] Makefile gate — `make api-lint`, targeted pytest (`test_events`, `test_notifications_requested`, `test_member_event_workflows`, `test_notification_preferences`, `test_audit_workflow`), `make api-test`, `make db-check` (no migration), smoke via `test_workflow_registry_wiring`; optional `make api-test-nats` if docker available
