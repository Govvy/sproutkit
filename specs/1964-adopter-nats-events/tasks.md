# Tasks: #1964

## Phase 1 - Setup and tests first
- [x] T001 [AC-4] apps/api/tests/test_events.py — registry tests: several names on one subject, duplicate `(subject, name)` raises, lambda and partial raise without `name=`, valid explicit name accepted
- [x] T002 [P] [AC-3] apps/api/tests/test_events.py — in-process: two handlers on one subject each run once; a failing handler does not affect the other
- [x] T003 [P] [AC-2] apps/api/tests/test_events.py — in-process: template and project handler wired on `workspaces.created`, creating a workspace runs each exactly once
- [x] T004 [AC-8] apps/api/tests/test_events.py — extend `test_workflow_registry_wiring`: every durable subject in `Subjects.ALL` has at least one handler; a fan-out subject can have several
- [x] T005 [P] [AC-1] apps/api/tests/test_nats_integration.py — adopter subject delivered to its project handler (`demo.ping` shape)
- [x] T006 [P] [AC-2] apps/api/tests/test_nats_integration.py — template and project handler on `workspaces.created` over NATS, each once
- [x] T007 [P] [AC-3] apps/api/tests/test_nats_integration.py — failing project handler is redelivered, template handler not re-run
- [x] T008 [P] [AC-5] apps/api/tests/test_nats_integration.py — work-queue `SPROUTKIT` makes `start()` raise naming the stream and UPGRADING section 6; fresh stream is limits with `max_age` and no `max_msgs`; second start changes nothing
- [x] T009 [P] [AC-5] apps/api/tests/test_nats_integration.py — stored `demo.ping` plus needed `demo.>` reconciles to `demo.>`; a rejected update raises naming the subjects
- [x] T010 [P] [AC-6] apps/api/tests/test_nats_integration.py — publish between stream creation and consumer creation is delivered; a handler added later on an existing stream gets no earlier events
- [x] T011 [P] [AC-7] apps/api/tests/test_nats_integration.py — uncoverable subject raises `SubscriptionError` naming it
- [x] T012 [AC-5] apps/api/tests/test_nats_integration.py — update stream constants and the `clean_stream` fixture for limits retention

## Phase 2 - Implementation
- [x] T013 [AC-4] apps/api/src/events/factory.py — registry entries per subject with validated `name`; duplicate check; `wire()` passes `name`
- [x] T014 [AC-4] apps/api/src/events/bus.py — `subscribe(..., name="default")` on the ABC and docstring
- [x] T015 [P] [AC-3] apps/api/src/events/inprocess.py — queues and tasks per `(subject, name)`
- [x] T016 [P] [AC-3] apps/api/src/workflows/__init__.py — `functools.wraps` in `_with_webhooks`; docstring and comment updates
- [x] T017 [P] [AC-3] apps/api/tests/bus_doubles.py, apps/api/tests/test_conversation_message_durable.py, apps/api/tests/test_conversation_renamed.py, apps/api/tests/test_conversation_message_live.py — doubles accept `name`
- [x] T018 [AC-1] apps/api/src/events/nats.py — limits retention with `max_age` only; subject set from registered durable subjects; minimal-set reconcile on every start
- [x] T019 [AC-2] apps/api/src/events/nats.py — per-handler durable consumers; `deliver_policy=all` on a stream created by this start, `new` otherwise; remove `_recover_stale_consumers`
- [x] T020 [AC-5] apps/api/src/events/nats.py — raise on a work-queue stream with the stream name and UPGRADING section 6 reference
- [x] T021 [AC-7] apps/api/src/events/nats.py — `SubscriptionError` naming the subject; reconcile failure names the subjects and the recovery
- [x] T022 [AC-8] apps/api/src/events/subjects.py — update the contract docstring

## Phase 3 - Polish
- [x] T023 [AC-9] docs/ARCHITECTURE.md — section 6 (stream, retention and age bound, per-handler consumers, several handlers, subject contract text)
- [x] T024 [AC-8] docs/architecture/CONVENTIONS.md — rewrite CONV-EVT-03 and its check; update the CI-candidates row
- [x] T025 [AC-5] docs/UPGRADING.md — section 6 NATS row: drain and delete `SAAS_TEMPLATE` (and a dev work-queue `SPROUTKIT`), new stream and retention, skipped-step error, recovery, rollback
- [x] T026 [AC-9] docs/UPGRADING.md — section 4 stable-surface lines for `register` and `EventBus.subscribe` (optional `name`)
- [x] T027 [AC-9] .agents/areas/api-events.md — remove or correct the pitfall about editing `workflows/__init__.py`
- [x] T028 [AC-9] PR body — `Area: api` and a `Release-note:` line naming the manual stream step
- [x] T029 [AC-5] smoke test and quality gate — `make api-test-nats`, `make api-lint`, `make api-test`
