# Plan: Adopter events on NATS (#1964)

Source: `spec.md` (Status: Clarified). Area: api-events (`.agents/areas/api-events.md`).
Conventions touched: CONV-EVT-03 (rewritten); CONV-EVT-04, -06, -07 read for the new tests.

## Approach

1. **Handler identity.** `WorkflowRegistry.register(subject, handler, *, fanout=False, name=None)` stores a list of entries per subject. `name` defaults to `handler.__name__`. It must match `^[A-Za-z_][A-Za-z0-9_]*$`; a lambda (`<lambda>`), a `functools.partial` (no `__name__`) or an invalid explicit name raises `ValueError` at `register` asking for an explicit name. A second entry with the same `(subject, name)` raises `ValueError` (FR-005). The template's `_with_webhooks` wrapper uses `functools.wraps` so each wrapped template handler keeps its function name. `wire()` passes `name` to `bus.subscribe`.
2. **Bus contract.** `EventBus.subscribe(subject, handler, *, fanout=False, name="default")`. The registry always passes a validated name; direct bus callers (tests, tools) keep working with the default. A repeated `(subject, name)` on a bus replaces the earlier handler, as the in-process bus does today. `name` is on the stable surface (`docs/UPGRADING.md` section 4); the addition is backward compatible and the section says so.
3. **In-process bus.** Queues and consumer tasks are keyed by `(subject, name)` instead of `subject`, so a second handler no longer replaces the first. A failing handler only logs; others are unaffected. `unsubscribe` and `wait_idle` follow the new key.
4. **NATS stream.** Name stays `SPROUTKIT`. Retention is `limits` with `max_age` of 7 days and no `max_msgs` or `max_bytes`: under limits retention a count bound also discards acked and unacked messages when reached, which would silently drop events a slow consumer has not acked (spec FR-006). Storage stays bounded by age. Ack wait, `max_deliver` (10) and `max_ack_pending` are unchanged.
5. **Subject set, reconciled on every start.** needed = template wildcards + every registered durable (non-fanout) subject. If the stream is missing it is created with the minimal non-overlapping set of needed (a subject that another needed subject covers is dropped; coverage uses `subject_matches` from `events/bus.py`). If it exists, the new set is minimal(existing union needed): a stored subject covered by a wildcard in the set is dropped (stored messages stay; only the filter list changes), and every other stored subject is kept, so replicas with different registered sets never remove each other's subjects. `update_stream` runs only when the set changed. If NATS rejects the update, `start()` raises an error that names the stream and the subjects and states the recovery from `docs/UPGRADING.md`. A subscription added after `start()` goes through the same reconcile. A subscription for a subject the stream cannot cover raises `SubscriptionError` naming the subject (FR-009).
6. **Consumers.** One durable consumer per handler: `st-<subject with non-alphanumerics replaced by "-">-<name>`, filter subject = the handler subject, same ack settings as today. Replicas share it by name (as today). Delivery start: `deliver_policy=all` when this `start()` created the stream, so a publish between stream creation and consumer creation is not missed (including from other replicas starting at the same time); `deliver_policy=new` for a consumer created on an existing stream (FR-007: a handler added later does not replay history). `_recover_stale_consumers` is removed: it exists only for work-queue streams, which allow one consumer per filter subject.
7. **Work-queue stream (deployed or dev).** `_ensure_stream` finds `retention=workqueue` and raises: "stream SPROUTKIT has work-queue retention; drain and delete it as described in docs/UPGRADING.md section 6". No automatic conversion: released deployments have `SAAS_TEMPLATE` (v0.1.0, v0.2.0), `SPROUTKIT` was never released, and section 6 already makes the operator drain and delete the old stream by hand before the next release. Dropped with it: the drain consumer, republish, de-duplication window and concurrent-conversion handling (plan-check F2 and F7 do not apply).
8. **Demo and tests.** `project/workflows.py` (`demo.ping`) is unchanged and is the AC-1 subject. A project handler on `workspaces.created` is added in tests only.
9. **Docs and convention.** CONV-EVT-03 becomes: every durable subject has at least one workflow; a handler is registered through `registry.register`; `(subject, name)` is unique; a handler without a usable `__name__` passes `name=`. Its check is `test_workflow_registry_wiring` extended to cover those. The CI-candidates row for CONV-EVT-03 is updated. `docs/UPGRADING.md` section 6, NATS row: the old stream `SAAS_TEMPLATE` (and a dev `SPROUTKIT` with work-queue retention) is drained, then deleted before the first start of the new build, which creates `SPROUTKIT` with limits retention and a 7-day age bound; what an operator sees if the step is skipped; recovery (delete the stream, restart); rollback; the new meaning of retention (events kept 7 days, acked or not).

Decisions taken in this plan: stream name stays `SPROUTKIT`; 7-day age bound, no count bound; name default is the function name with explicit-name rule; `deliver_policy=all` only for a stream created by this start. Decided by the lead: no automatic conversion (q-1964-conv, option A).

## Files to change

- `apps/api/src/events/factory.py`: registry entries per subject, `name` validation, duplicate check, `wire()` passes `name`.
- `apps/api/src/events/bus.py`: `subscribe(..., name="default")` on the ABC and its docstring.
- `apps/api/src/events/inprocess.py`: queues and tasks per `(subject, name)`.
- `apps/api/src/events/nats.py`: limits retention and age bound, subject set from registered subjects with reconcile, per-handler consumers, work-queue check, removal of `_recover_stale_consumers`, loud failures, class docstring.
- `apps/api/src/events/subjects.py`: contract docstring (the "exactly one workflow" statement).
- `apps/api/src/workflows/__init__.py`: `functools.wraps` in `_with_webhooks`; module docstring and the "one handler per subject" comment.
- `apps/api/tests/bus_doubles.py`, `test_conversation_message_durable.py`, `test_conversation_renamed.py`, `test_conversation_message_live.py`: test doubles accept `name`.
- `apps/api/tests/test_events.py`: registry, in-process and wiring tests.
- `apps/api/tests/test_nats_integration.py`: stream constants, `clean_stream` fixture, new tests.
- `docs/ARCHITECTURE.md` section 6; `docs/architecture/CONVENTIONS.md` (EVT-03, CI-candidates row); `docs/UPGRADING.md` (section 4 stable-surface lines, section 6 NATS row); `.agents/areas/api-events.md` (pitfall line about editing `workflows/__init__.py`).

## Data and contract changes

- NATS: stream `SPROUTKIT` changes from work-queue to limits retention (7-day age, no count bound). A stream with the old retention is not changed in place (NATS refuses it); it is deleted by the operator (UPGRADING section 6). Consumer names change to `st-<subject>-<handler>`.
- `WorkflowRegistry.register` and `EventBus.subscribe` gain an optional `name`. Backward compatible.
- Behaviour change: several handlers per subject; a lambda or partial now needs `name=` at registration.
- No database, API route, settings or dependency changes. No new environment variable.

## Test plan

Tests first, per AC:
- AC-1: NATS: registry with a handler on a project subject; publish; handler receives it.
- AC-2: in-process: wire template and project handlers on `workspaces.created`, create a workspace through the app, assert each ran once. NATS: the same with the bus under test.
- AC-3: NATS: project handler raises once, is redelivered; template handler ran once. In-process: failing handler does not affect the other.
- AC-4: registry unit tests (two names OK, duplicate raises, lambda and partial raise, valid explicit name OK).
- AC-5: NATS: a pre-created work-queue `SPROUTKIT` makes `start()` raise with the stream name and section 6 reference; a fresh server gets limits retention, `max_age` set, no `max_msgs`; a second start changes nothing; existing `demo.ping` plus a needed `demo.>` reconciles to `demo.>` without error; a rejected update raises with the subjects named.
- AC-6: NATS: a publish between stream creation and consumer creation is delivered (`deliver_policy=all` on a created stream); a handler added later on an existing stream gets no earlier events.
- AC-7: NATS: subscription on an uncoverable subject raises `SubscriptionError` naming it.
- AC-8: wiring test.
- AC-9: grep checks in `checklist.md`.

Smoke test: `make api-test-nats` (starts the documented NATS container and runs `tests/test_nats_integration.py`).

## Risks

- `risk:high`: retention change on deployed streams. Mitigation: no in-place change and no automatic conversion; a work-queue stream fails loudly with the documented step; the step is already part of the rename upgrade.
- Events are kept 7 days whether acked or not; storage grows with traffic for 7 days. Documented in ARCHITECTURE and UPGRADING.
- A handler failing longer than the age bound loses events when they expire (documented).
- `deliver_policy=all` after stream creation could replay to a consumer another replica already created and consumed: the consumer is shared by name and already has its own position, so there is no replay.
- Webhook fan-out is chained inside template handlers and is unchanged.

## Rollback

Revert the PR. A reverted build finds a limits-retention `SPROUTKIT` and tries to reconcile it as work-queue, which NATS refuses (start fails loudly). Recovery, written in UPGRADING section 6: delete the stream (events not yet processed are lost unless they are republished by hand), then start the reverted build.
