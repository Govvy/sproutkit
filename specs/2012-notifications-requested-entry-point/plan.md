# Plan — #2012 `notifications.requested` entry point + member handler migration

Spec: `specs/2012-notifications-requested-entry-point/spec.md` (Clarified, AC-1..AC-17).
Plan-check round 1 revision (PC-01..PC-04): AC-9/FR-013 scoped to a single
process by maintainer decision 2026-12-13 (spec Clarifications); no other
spec requirement changed.
Conventions touched: CONV-EVT-01 (side effect via event), CONV-EVT-02 (`Subjects.*`
constant, added to `ALL`), CONV-EVT-03 (durable subject has a registered workflow),
CONV-EVT-04 (durable = not transient/fanout), CONV-EVT-06 (consumers via
`WorkflowRegistry`), CONV-EVT-07 (own session per event, redelivery-tolerant,
`SOURCE_EVENT_KEY`), CONV-EVT-08 (correlation propagated from inbound event).

## Approach

### Decisions

1. **Subject + stream (AC-1).** Add `Subjects.NOTIFICATIONS_REQUESTED =
   "notifications.requested"` next to `NOTIFICATIONS_CREATED`
   (`events/subjects.py:28`), add it to `ALL` (`subjects.py:66`), keep it out of
   `TRANSIENT_SUBJECTS` (`subjects.py:58-62`). Add `f"{Subjects.NOTIFICATIONS}.>"`
   to `STREAM_SUBJECTS` (`events/nats.py:29-35`, same form as `workspaces.>` etc.).
   The stream reconciler already unions in registered durable subjects at start
   (`nats.py:180-184,274-284`), so the explicit entry is what makes a
   stream-created-at-start deploy cover the subject and what AC-1/tests assert.
   Core-publish routing for `notifications.created` is unaffected: `publish()`
   checks `TRANSIENT_SUBJECTS` before JetStream (`nats.py:140-143`).
2. **Publisher (AC-2).** In `events/publisher.py` after `publish_audit` (`:62-74`),
   add `request_notification(bus, *, workspace_id, user_ids, type, title,
   body=None, metadata=None, source_event_id=None, correlation_id=None)`. It
   mirrors `publish_event` (`:14-25`): no-op when `bus is None`; no-op when
   `source_event_id` is falsy (never publishes a non-idempotent request);
   otherwise builds the payload dict and `await publish_event(bus,
   Subjects.NOTIFICATIONS_REQUESTED, payload, correlation_id=correlation_id)` and
   returns. It takes no session, so it cannot commit the caller's transaction —
   the after-commit precedent is `services/workspaces.py:571` (commit) then
   `:574` (`publish_event`). The bus mints the envelope `event_id`
   (`events/bus.py:22-26` `EventMetadata`); the payload's `source_event_id` is the
   originating event's id and is the idempotency key.
3. **Delivery placement (AC-3..AC-10): a `NotificationService` method, not a new
   module.** Add `deliver_requested(payload, *, correlation_id=None)` to
   `services/notifications.py` in a new section directly after `create_many`
   (ends `:193`), before `list_for_user` (`:195`). Why here: the moved body needs
   this class's private `_find_by_source_event` (`:507-526`), `_payload`
   (`:500-505`), `create` (insert commits at `:109`, transient fan-out after
   commit `:110-119`), `resolve_channel` (`:349-357`), and `token_for`
   (`:413-427`) — a dedicated module would have to expose new public surface for
   the lookup. Sibling #2013 touches `KNOWN_TYPES` (`:27-33`) and
   `upsert_channels` (`:359-386`); the new section is disjoint from both, so the
   two changes do not collide. `_audit_email_failure` moves into the service as a
   private method (it already calls `publish_audit`, imported at `:13`). The
   email send keeps the lazy `from src.email.factory import send_email` inside
   the method (precedent `workflows/__init__.py:159-163`, `jobs/builtin.py:149`
   — it is also the tests' monkeypatch point, `src/email/factory.py:47`).
   Per-recipient flow (FR-009/FR-010/FR-013), each recipient isolated in
   try/except — on exception, `await session.rollback()` first, then log and
   continue (PC-03). Rollback is required, not optional: the handler opens
   one session for the whole request (decision 4) while `create` commits per
   recipient (`services/notifications.py:109`) and `token_for` commits per
   recipient (`:426`); a flush/commit failure leaves that shared
   AsyncSession in a failed state, so without rollback the next recipient's
   first query raises `PendingRollbackError` and isolation fails for exactly
   the unexpected-error case FR-011 covers. Per-recipient commits bound the
   blast radius: rollback discards only the failing recipient's uncommitted
   work, already-delivered recipients stay committed. Handled email failures
   do not raise out of the per-recipient body (row kept, failure audited
   inside the flow), so they never reach the rollback path:
   validate payload up front (FR-004: missing `workspace_id`/`type`/`title`/
   `source_event_id` or empty `user_ids` → warn, return, create nothing);
   collapse duplicate ids preserving order (`dict.fromkeys`, precedent
   `workflows/__init__.py:87`), skip empty entries; then per recipient, under
   its stripe lock taken with `async with` (decision 5 — released on
   exception or cancellation as well as normal exit): resolve channel
   (`off` → return; missing pref
   row → `in-app`); look up existing row via `_find_by_source_event` for
   `(source_event_id, user_id, workspace_id, type)` — if one exists, no new row,
   no fan-out, no email attempt, except the FR-013 audit repeat: when channel is
   `email` and the recipient user row is missing or has no address, re-publish
   the failure audit for the existing row (audit store dedupe leaves one row,
   decision 6); otherwise `create(...)` with the top-level `workspace_id`
   (authoritative, FR-003), `body`/`metadata` defaults as today, and the
   reserved `source_event_id` key set by `_payload`; on `email`, send exactly as
   `_create_notification` does today (`workflows:165-199`: recipient lookup,
   `notification_email` template `email/templates.py:51`, unsubscribe URL,
   `send_failed` audit on failure, row kept).
   Behaviour change mandated by spec vs today: today a redelivery with a
   pre-existing row re-attempts the email because `create()` returns the existing
   row indistinguishably (`workflows:154-188`); AC-8 forbids the second attempt,
   so the pre-check inside the lock — not `create`'s return — decides.
4. **Handler + registration (AC-1, AC-15).** Thin `on_notification_requested`
   inside `build_workflows`: open `SessionFactory()` per event (CONV-EVT-07
   precedent: every handler at `workflows:208-370`), call
   `NotificationService(session, bus).deliver_requested(payload,
   correlation_id=metadata.correlation_id)`. Register plain at the end of the
   registration list (`workflows:701-716`):
   `registry.register(Subjects.NOTIFICATIONS_REQUESTED, on_notification_requested)`
   — name defaults to the function name (`events/factory.py:50-59`), which
   becomes the stable NATS durable consumer identity (`st-notifications-requested--on_notification_requested`,
   `nats.py:42-56`). Not `_hooked(...)`: `notifications.requested` is not in the
   webhook registry (`events/webhook_events.py:43-53`), so `fan_out_event`
   returns 0 (`services/webhooks.py:335-337`); it is an internal subject like
   `jobs.execute` (`workflows:712`). Add one line to the module docstring subject
   table (`workflows:6-19`).
5. **Concurrency / AC-9 mechanism: striped in-process locks — the
   single-process guarantee (PC-01).** Module-level fixed array of 128
   `asyncio.Lock`s in `services/notifications.py`; stripe =
   `hash((source_event_id, user_id, workspace_id, type)) % 128` (same key →
   same stripe; fixed array = bounded memory, false sharing only serialises
   unrelated keys). The lock is held across existence-check → `create` → email
   attempt per recipient, taken with `async with` (decision 3). Scope, per
   the amended spec (maintainer decision recorded in spec Clarifications,
   2026-12-13): FR-013/AC-9 guarantee exactly-one-row/at-most-one-email only
   for concurrent duplicate deliveries within a single process, and the
   striped locks are the mechanism for that guarantee — retained as-is,
   now as the specified mechanism rather than a partial one. FR-008's
   no-schema-change constraint is retained, so no cross-process mechanism
   (unique index) is introduced. Cross-replica simultaneous duplicate
   delivery (republication delivered to another replica, or ack-wait 30s
   redelivery overlapping a still-running delivery, `nats.py:36-37,252-257`)
   can rarely duplicate a row/email; per the amended spec that residual is
   accepted (spec Edge Cases + Clarifications; plan Risks) — it is not a
   deviation from AC-9 as amended. Sequential redelivery/republication
   dedupe (AC-8) is unaffected and holds across replicas, because the
   existing-row check reads the committed row. Evidence for the in-process
   case: the in-process bus runs one sequential consumer task per
   `(subject, name)` queue (`events/inprocess.py:138-154`), and the NATS
   durable consumer is a named queue group with manual ack after the handler
   and nak on error (`nats.py:243-262`, `_deliver_js`) — normally one
   in-flight delivery per consumer within a process, with the stripe lock
   closing the same-process race deterministically (the `asyncio.gather`
   test, T004).
6. **Audit dedupe (AC-8).** The repeated `no_recipient`/`no_email` audit publish
   on redelivery is deduped by `AuditService.record` on `(workspace_id,
   resource_type="notification", resource_id=<row id>, action,
   source_event_id)` (`services/audit.py:70-80,98-118`), because the reused row
   keeps the same id and the payload `source_event_id` is stable across
   republication. Existing DB-level redelivery test shape:
   `tests/test_audit_workflow.py:649-705` (`_wired_replay_bus` at `:620-628`).
7. **Member handler migration (AC-11..AC-14).** Each handler keeps its recipient
   computation and content verbatim, drops its `SessionFactory` session (except
   joined's read), and publishes via `request_notification(..., 
   source_event_id=metadata.event_id, correlation_id=metadata.correlation_id)`
   after its own work (FR-007/FR-016). Publish failures propagate → NATS nak →
   redelivery republishes with the same key (in-process bus logs and drops,
   `inprocess.py:148-150` — same as every handler today).
   - `on_member_invited` (`workflows:208-234`): no session reads exist; publish
     once, `user_ids=[user_id]`, title/body defaults
     (`payload.get("title", "You were invited to a workspace")`,
     `payload.get("body", "")`), metadata unchanged incl. `"url":
     INVITATIONS_ROUTE` (`core/routes.py:12`). Nothing when no `user_id`
     (unchanged guard `:210-211`).
   - `on_member_joined` (`workflows:236-290`): today the inviter is notified
     *before* the active-members read (`:246-264` then `:266-271`). Spec
     FR-014 requires selection before any publication: run the
     `ACTIVE_MEMBERSHIP_STATUSES` select first, collect member ids excluding the
     joiner and the inviter, exit the session, then publish two requests —
     inviter group (`user_ids=[invited_by]`, inviter-worded body `:254-256`,
     only when recorded and ≠ joiner) and members group (one multi-recipient
     request, `user_ids=<collected ids>`, member-worded body `:282`; skip the
     call when the list is empty). Same type/title/metadata for both.
   - `on_member_role_changed` (`workflows:292-345`): body-branch logic is pure
     payload computation and stays byte-identical (self-change, ownership
     transfer via `OWNERSHIP_TRANSFER_REASON`, absent role names `:305-326`);
     drop the session, publish `user_ids=[user_id]`.
   - `on_member_removed` (`workflows:347-370`): drop the session, publish
     `user_ids=[user_id]`, content unchanged.
8. **AC-15 interpretation — no conflict; helper is fully removable in this
   child.** The presumed tension (conversation handler still needs the helper
   until #2014) does not exist in the confirmed code: `on_conversation_message`
   never called `_create_notification` — it queries preferences itself
   (`workflows:551-565`) and calls `NotificationService.create_many` directly
   (`workflows:571-592`). `grep _create_notification` over `apps/` shows the
   only callers are the five member call sites (`:213,247,275,328,355`) plus
   tests. So `_create_notification` (`:128-199`) and `_audit_email_failure`
   (`:90-125`) are deleted outright with no wrapper, and the repo-wide
   preference/email guard completion remains #2015's scope per FR-017's
   parenthesis. `publish_audit` import stays (used at `:421`); `NotificationService`
   import stays (used at `:571`).

### Files confirmed (ls/grep/read at 2115898)

- `apps/api/src/events/subjects.py` — `Subjects` constants `:12-52`,
  `TRANSIENT_SUBJECTS :58-62`, `ALL :65-81`; `NOTIFICATIONS_CREATED :28` transient.
- `apps/api/src/events/nats.py` — `STREAM_SUBJECTS :29-35`, stream reconcile
  `:180-184,274-284`, durable subscribe/queue/ack `:243-262`, transient publish
  routing `:140-143`.
- `apps/api/src/events/publisher.py` — `publish_event :14-25` (bus-None no-op),
  `audit_payload :28-59`, `publish_audit :62-74`.
- `apps/api/src/events/factory.py` — `WorkflowRegistry.register :42-59`
  (subject, handler, `fanout=False`, `name=None`→function name), `wire :68-72`.
- `apps/api/src/events/bus.py` — `SOURCE_EVENT_KEY :15`, `EventMetadata :21-34`
  (bus-minted `event_id`/`occurred_at`), `EventEnvelope :37-40`.
- `apps/api/src/events/inprocess.py` — sequential `_consume :138-154`, handler
  exceptions logged not retried `:148-150`.
- `apps/api/src/workflows/__init__.py` — `_audit_email_failure :90-125`,
  `_create_notification :128-199`, member handlers `:208-370`, conversation
  handler `:524-592` (`create_many`, no `_create_notification`), registration
  list `:701-716`, `_hooked` wrapper `:686-699`.
- `apps/api/src/services/notifications.py` — `create :67-120` (dedupe return
  `:96-99`, commit `:109`, fan-out `:110-119`), `create_many :122-193`,
  `resolve_channel :349-357`, `upsert_channels :359-386`, `token_for :413-427`,
  `_payload :500-505`, `_find_by_source_event :507-526` (JSON `as_string()`
  predicate at `:520`, works on sqlite+postgres via SQLAlchemy JSON),
  `unsubscribe_url_for :36-38`, `KNOWN_TYPES :27-33` (#2013 adjacency).
- `apps/api/src/services/audit.py` — `record :33-96`, dedupe lookup `:98-118`,
  documented check-then-insert race `:58-69`.
- `apps/api/src/services/workspaces.py:571-586` — commit-then-publish precedent.
- `apps/api/src/events/webhook_events.py:43-53` — no `notifications.requested`.
- `apps/api/src/main.py:73-79` — `build_workflows` + `register_extension_workflows`
  wiring (unchanged; loader itself untouched).
- Tests: `tests/test_events.py:173-203` (parity; expected-subject set must gain
  `notifications.requested`), `tests/test_notification_preferences.py` (6 direct
  `_create_notification` calls at `:86,96,146,361,428,471`; `test_failed_notification_email_is_audited :332-407`
  pins two-rows-from-two-calls without `source_event_id` — expectations change
  per AC-8), `tests/test_audit_workflow.py:649-705` (redelivery end-to-end),
  `:943-964` (AST pin — retarget from `_create_notification` to
  `request_notification`), `tests/test_member_event_workflows.py` (end-to-end via
  `app_client` + in-process bus, polling `:32-54` — those pass unchanged; the
  two direct-handler tests at `:292,:360` are built with `bus=None`
  (`:312,:379`) and assert stored-row bodies (`:330,:395`) — they MUST be
  rewritten (PC-02, T005): post-migration the handler only publishes, the
  bus-None publish is a no-op (AC-2), no row is created, and both fail
  unchanged),
  `tests/bus_doubles.py` (`RecordingBus :23-66`, `ReplayBus :69-131` with
  `redeliver`), `tests/test_nats_integration.py:94,163` (uses `STREAM_SUBJECTS`
  symbolically — passes unchanged). No test reads `docs/ARCHITECTURE.md`.

## Files to change

| Path | Change |
|---|---|
| `apps/api/src/events/subjects.py` | `NOTIFICATIONS_REQUESTED` constant + `ALL` entry (AC-1) |
| `apps/api/src/events/nats.py` | `notifications.>` in `STREAM_SUBJECTS` (AC-1) |
| `apps/api/src/events/publisher.py` | `request_notification` helper (AC-2) |
| `apps/api/src/services/notifications.py` | `deliver_requested` (per-recipient rollback on exception, stripe lock via `async with`) + moved `_audit_email_failure` + stripe-lock table, new section after `create_many` (AC-3..AC-10) |
| `apps/api/src/workflows/__init__.py` | delete `_create_notification`/`_audit_email_failure`; migrate 4 member handlers to publish; add `on_notification_requested` + registration; docstring line (AC-11..AC-15) |
| `docs/ARCHITECTURE.md` | §6 statement + event-contract row + stream-subject list + member-row wording (AC-16) |
| `apps/api/tests/test_notifications_requested.py` | new: publisher, delivery, redelivery, concurrency, multi-recipient, handler-capture, guard tests (AC-2..AC-15, AC-17) |
| `apps/api/tests/test_events.py` | wiring-test expected set + stream-coverage/exactly-one-handler assertions (AC-1, AC-17) |
| `apps/api/tests/test_notification_preferences.py` | 6 helper call sites → published-event/delivery path; failed-send test expectations per AC-8 (AC-17) |
| `apps/api/tests/test_audit_workflow.py` | AST pin retarget `_create_notification` → `request_notification` (AC-15, AC-17) |
| `apps/api/tests/test_member_event_workflows.py` | rewrite the two direct-handler role-branch tests (`:292,:360`): RecordingBus capture assertions + feed captured payload to delivery handler, delivered-row bodies (PC-02; AC-13, AC-17) |

## Data and contract changes

- **New durable subject** `notifications.requested` (JetStream-persisted;
  `SPROUTKIT` stream subject set grows by `notifications.>` — reconciled on
  start, no operator action; 7-day limits retention unchanged).
- **Payload contract** (FR-003): `workspace_id` (required, authoritative
  top-level), `user_ids` (required list, duplicates collapse, empty entries
  ignored), `type` (required; unknown types delivered, not rejected),
  `title` (required), `body` (optional, default `None` → stored absent, today's
  `create` default), `metadata` (optional, default `{}`; reserved
  `source_event_id` key inside stored metadata is system-set by `_payload`),
  `source_event_id` (required idempotency key = originating event id).
  Correlation propagates: member handlers pass `metadata.correlation_id` to the
  helper; delivery passes it to the `notifications.created` fan-out (inside
  `create`) and to failure audits (FR-005).
- **No schema change, no migration** (FR-008): idempotency reuses
  `payload["source_event_id"]` lookup (`services/notifications.py:520` JSON
  predicate); stripe locks are in-process only, matching the amended
  single-process scope of AC-9. `make db-check` must still pass
  unchanged. If implementation finds a DB mechanism necessary, that contradicts
  FR-008 — stop and escalate rather than add a migration.
- **Behaviour change (specified):** redelivery of an email-channel request no
  longer re-attempts the email for an already-stored row (AC-8), including the
  accepted crash-window cost (spec Edge Cases).

## Test plan

New file `apps/api/tests/test_notifications_requested.py`, using
`tests/bus_doubles.py` (`RecordingBus` for publisher capture, `ReplayBus` +
wired registry for delivery/redelivery — pattern `_wired_replay_bus`,
`test_audit_workflow.py:620-628`, with a recording connection-manager stand-in
so `notifications.created` fan-out is assertable) and the
`monkeypatch.setattr(factory, "send_email", ...)` pattern from
`test_notification_preferences.py:61-67`.

- **AC-1**: `test_events.py::test_workflow_registry_wiring` expected set gains
  `notifications.requested`; assert it is in `ALL`, not in `TRANSIENT_SUBJECTS`,
  covered by some `STREAM_SUBJECTS` entry (`subject_matches`), exactly one
  handler name registered.
- **AC-2**: publisher tests — `bus=None` no-op no-raise; `source_event_id=None`
  publishes nothing; captured payload equals the keyword arguments verbatim
  (incl. `user_ids` list copy) with correlation passed through; helper has no
  session parameter (inspect signature) and a publish-failure raises to the
  caller (member-handler redelivery path).
- **AC-3**: delivered request stores row with top-level `workspace_id` even when
  `metadata["workspace_id"]` differs; omitted `body`/`metadata` default as
  today; fan-out and audit carry originating correlation.
- **AC-4**: parametrized missing `workspace_id`/`type`/`title`/`source_event_id`,
  empty `user_ids` → zero rows, zero emails.
- **AC-5**: `off` → no row/email; `in-app` and no-preference-row → row only.
- **AC-6**: `email` + usable address → row, one email with today's content
  (title/body/workspace name/unsubscribe link asserted on captured message),
  one transient `notifications.created`, no audit.
- **AC-7**: `email` + missing user / empty address / failing send → row kept,
  one `notification.email_failed` audit with reasons
  `no_recipient`/`no_email`/`send_failed` and today's `details` shape.
- **AC-8**: `ReplayBus.redeliver(notifications.requested)` (and redelivering the
  originating member event, `test_audit_workflow.py:703` shape) → still one row,
  one fan-out, one email, one audit row in DB — including the
  `no_recipient` case where the audit publish repeats but `AuditLogEntry` rows
  stay 1; undelivered recipients in the same request still deliver.
- **AC-9** (single-process scope, amended spec): `asyncio.gather` of two
  concurrent `deliver_requested` calls with the same payload within one
  process (separate `SessionFactory` sessions, email channel, send stub
  that yields control) → exactly one row, at most one email, one fan-out.
  Deterministic under the stripe lock. No cross-replica case is promised:
  without a schema change it cannot be met deterministically, and amended
  AC-9 does not require it.
- **AC-10**: one request with duplicate ids and an empty-string/`None`
  entry → each distinct recipient delivered once. Failure isolation is
  tested in two distinguishable shapes (PC-03), with the failing recipient
  between two good ones in both:
  - handled-path failure: the send adapter raises the typed
    `EmailSendError` (`apps/api/src/email/base.py:22`) for recipient 2 →
    recipient 2's row is kept with a `send_failed` audit, recipients 1 and
    3 are delivered, and the session was never aborted (no rollback
    needed).
  - session-aborting failure: recipient 2's flush/commit raises
    `SQLAlchemyError` (stubbed flush/commit raising for that recipient
    only, leaving the shared session in a failed state) → recipient 2 is
    skipped, `deliver_requested` rolls the session back in its
    per-recipient except path, and recipient 3 is still delivered on the
    same session. Assert the session is usable afterwards (a fresh select
    succeeds; recipient 3's row exists). Without the rollback this case
    fails with `PendingRollbackError` on recipient 3 — the test must be
    able to fail that way.
- **AC-11..AC-14**: originating-event publishes through the wired `ReplayBus`
  with a second capture handler registered on `notifications.requested`
  (distinct `name=`): assert published payloads — invited defaults + `url`
  metadata and nothing-without-user; joined inviter vs members wording and
  exclusions; role-changed every body branch (reuse the branch cases in
  `test_member_event_workflows.py:292,360` shapes); removed single recipient.
  The `app_client` end-to-end tests in `test_member_event_workflows.py` pass
  unchanged; its two direct-handler tests do not (PC-02, next bullet).
  - **AC-12 selection-before-publish probe (PC-04)** — replaces the earlier
    publish-failure stub, which could not prove the ordering: if the first
    (inviter) publish raises, nothing is captured under either ordering,
    and the capture order (inviter, then members) is identical whether the
    active-members read ran before the first publish or between the two
    publishes, so that probe cannot fail. New probe: invoke
    `on_member_joined` directly with a `RecordingBus` and `SessionFactory`
    stubbed in the workflows module so the active-members select raises
    `SQLAlchemyError` → the handler propagates and the bus shows zero
    `notifications.requested` publishes. This discriminates: under a
    publish-first ordering the inviter publish would be captured before
    the read failed (bus non-empty), so zero publishes proves the read
    gates every publish. Deterministic, no timing involved. The grouped
    recipient snapshot itself is asserted by the AC-12 payload recipient
    sets above (both groups published from the one collected list).
  - **PC-02 rewrite of the two existing direct-handler tests**
    (`test_role_changed_body_never_names_an_unknown_role` `:292` and
    `test_role_changed_transfer_comes_from_the_reason_not_the_role_name`
    `:360` in `test_member_event_workflows.py`): build workflows with a
    `RecordingBus` instead of `bus=None` (`:312,:379`), pass an explicit
    `EventMetadata` (known `event_id`/`correlation_id`), and read the
    captured `notifications.requested` payload (`RecordingBus.by_subject`)
    per emit. Assert on the payload, for every branch: subject,
    `user_ids == [user_id]`, top-level `workspace_id`, `type ==
    "member_role_changed"`, `title == "Your role changed in Acme Corp"`,
    `source_event_id == metadata.event_id`, correlation, body, and
    metadata `from_role`/`to_role`/`changed_by`. Mirror every existing
    body assertion exactly — all seven emits in the first test
    (null `from_role`, null `to_role`, both null, self-change, self
    ownership-transfer, self ownership-transfer with null `to_role`,
    self-change with null `to_role`; `:333-357`) and both emits in the
    second (transfer by reason with owner named `Owner`; ordinary
    self-change for a role named `owner` without the reason; `:399-403`).
    Then feed each captured payload into the delivery handler (the
    `on_notification_requested` handler captured from the same registry,
    decision 4) and assert the delivered row via the existing
    `_latest_role_change(user_id)` helper — same body expected — so the
    rewritten tests keep the original stored-row assertions on delivered
    rows and cover the full chain (member event → publish capture →
    delivery → row) with no coverage loss. Delivery behaviour itself
    (channels, redelivery, audit) remains covered by T003/T004.
- **AC-15**: guard test (AST walk like `test_audit_workflow.py:954-962`):
  no `src/` file references `_create_notification`; nothing outside
  `services/notifications.py` accesses `._find_by_source_event`, `._payload`,
  or `._audit_email_failure`; the four member-handler function bodies contain
  no `.create(`/`resolve_channel`/`send_email` call. Plus retargeted AST pin in
  `test_audit_workflow.py`.
- **AC-16**: no docs-parity test exists; verification is the `docs/ARCHITECTURE.md`
  edit itself, checked in review against FR-018 wording.
- **AC-17**: `test_notification_preferences.py` helper call sites rewritten to
  the delivery/published-event path through the wired bus or
  `deliver_requested` directly; failed-send test's second call now carries the
  same `source_event_id` and expects one row/one audit (AC-8). Full
  `test_member_event_workflows.py` (including the PC-02-rewritten
  direct-handler tests), `test_events.py`, `test_audit_workflow.py`
  suites pass.

**Smoke test:** registry wiring + app lifespan is the smallest real run:
`test_workflow_registry_wiring` (wire/start/stop, `test_events.py:201-203`) and
the `app_client` member tests (full app + in-process bus, rows polled).
Optional, docker-gated: `make nats-up && make api-test-nats`.

**Quality gate** (from `Makefile` + `.github/workflows/ci.yml` `api-lint`/
`api-test`/`db-check` jobs; area file `.agents/areas/api-events.md` checks):
`make api-lint`, `make api-test`, `make db-check`.

## Risks

- **AC-9 cross-replica residual — accepted under the amended spec (PC-01).**
  Amended FR-013/AC-9 scope the concurrent-duplicate guarantee to a single
  process (maintainer decision 2026-12-13, recorded in spec Clarifications),
  and the striped locks (decision 5) implement exactly that scope; FR-008's
  no-schema-change constraint is retained. Outside the guarantee:
  a republication delivered to another replica concurrently, or the 30s
  ack-wait redelivery (`nats.py:36-37,252-257`) overlapping a still-running
  multi-recipient delivery (sequential email sends, each allowing a 10s
  SMTP timeout, `apps/api/src/settings.py:85`), can rarely duplicate a row
  or an email. Accepted tradeoff of retaining the no-schema-change
  constraint — closing it would need a unique index on
  `(payload source_event_id, user, workspace, type)`, a schema change.
  Sequential redelivery/republication (AC-8) is unaffected: the
  existing-row check reads the committed row, so it holds across replicas.
  This is not a plan deviation: AC-9 as amended is met in-process, and the
  residual is named consistently in spec (FR-013, AC-9, Edge Cases,
  Clarifications) and here.
- **Shared-session rollback (PC-03).** One session per request with
  per-recipient commits (`services/notifications.py:109,426`): a
  flush/commit failure poisons the shared AsyncSession, and without
  rollback the next recipient fails with `PendingRollbackError` — isolation
  would fail for exactly the unexpected-error case FR-011 covers.
  Mitigated by design (decision 3: rollback in the per-recipient except
  path before continuing; stripe via `async with`) and by the
  session-aborting AC-10 test shape (T004), which fails without the
  rollback. Residual: an exception raised outside the per-recipient try
  (payload validation runs before the loop and returns instead) would
  still abort the request — by design, since there is no recipient work
  to isolate yet.
- **AC-12 ordering probe (PC-04).** The earlier publish-failure stub could
  not prove selection-before-publication: a raised first publish captures
  nothing under either ordering, and inviter-then-members capture order is
  the same in both. Mitigated by the read-failure probe (test plan above,
  T005): the membership read raising must yield zero publishes, which
  fails if the inviter publish precedes the read. Residual: the probe
  proves the read gates the first publish; that both groups are published
  from the one collected recipient list is asserted by the AC-12 capture
  tests' payload recipient sets.
- **Publish-failure on the in-process bus is swallowed** (`inprocess.py:148-150`):
  a failed `request_notification` in dev loses that notification silently where
  NATS would redeliver. Pre-existing bus semantics for all handlers; FR-007's
  redelivery guarantee holds on the production (NATS) driver.
- **Joined-handler reordering:** moving the active-members read before the
  inviter publish changes interleaving vs today (inviter notified first). Spec
  FR-014 mandates selection-before-publication; content and recipients are
  unchanged, only timing within the handler.
- **Same-file adjacency with #2013:** delivery lands in
  `services/notifications.py` after `create_many` (`:193`); #2013 edits
  `KNOWN_TYPES`/`upsert_channels`. Disjoint sections, but textual merge
  conflicts are possible if both land concurrently — coordinate landing order.
- **Stream subjects widening:** adding `notifications.>` also covers
  `notifications.created` in the stream's subject list; publish routing still
  sends it transient (`nats.py:140-141`), and the reconciler keeps stored
  subjects (`nats.py:274-284`), so no behavioural change beyond AC-1 coverage.

## Rollback

Revert the implementation commit: member handlers return to calling
`_create_notification` synchronously and delivery code disappears — rows already
created stay (no data migration to undo). Subject deregistration must remove
all four registrations together — `Subjects.NOTIFICATIONS_REQUESTED`, its `ALL`
entry, the `notifications.>` stream subject, and the workflow registration —
or the parity test (`test_events.py:198-200`) and the stream reconciler
disagree. In-flight `notifications.requested` messages left in the stream
(7-day retention) would accumulate unhandled after a rollback that removes the
handler; drain them via the handler for one deploy or let them expire —
messages are idempotent requests, expiry only loses those notifications.
Redeploying the change republishes nothing automatically: originating member
events are not replayed, so notifications missed during a rollback window are
not reconstructed.
