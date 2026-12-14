# Plan — #2014 route conversation messages through `notifications.requested` with per-type rule

Spec: `specs/2014-conversation-message-routing/spec.md` (Clarified, AC-1..AC-11, FR-001..FR-009).
Base: `9450fd7` on `auto/2014` (spec commit, based on `origin/dev` `dbd60e1`).
Area: `area:api-events` (`.agents/areas/api-events.md` read; area context present, not missing).

## Approach

### Decisions

1. **Per-type rule: one delivery-side frozenset, literal type match (AC-5, AC-6, FR-005).**
   Add `NO_IMMEDIATE_EMAIL_TYPES: frozenset[str] = frozenset({"conversation_message"})`
   in `apps/api/src/services/notifications.py` beside `DIGEST_EXCLUDED_TYPES = ("conversation_message",)`
   (`:23`) and the `NOTIFICATION_TYPES` registry block (`:30-47`). Delivery consults this
   set by the payload type string (`n_type`); it does not consult `NOTIFICATION_TYPES`
   (registry values stay label strings only, `:30-47`, listing shape unchanged) and does
   not need the type to be registered (delivery of an unregistered type already succeeds,
   `test_notifications_requested.py:818`). `DIGEST_EXCLUDED_TYPES` is unchanged (FR-007).
2. **Rule insertion points: both email branches in `_deliver_one`, inside the stripe (AC-5, AC-8, FR-006).**
   `deliver_requested` (`services/notifications.py:257-312`) stripe-locks per
   `(source_event_id, user, workspace, type)` (`:286-288`) and calls `_deliver_one`
   (`:314-409`) inside the lock, so a check inside `_deliver_one` is inside the stripe
   with no new locking. Compute one gate in `_deliver_one` after the unchanged
   `off` return (`:328-330`, `resolve_channel` at `:565-573`): immediate email is
   attempted only when `channel == "email"` and `n_type not in NO_IMMEDIATE_EMAIL_TYPES`.
   Apply that gate at both existing sites:
   - Existing-row branch (`:339-355`): today `if channel == "email":` looks up the
     recipient and audits `no_recipient`/`no_email` (`:343-354`), then returns.
     For a listed type the lookup and audit are skipped entirely; the return is unchanged.
   - Fresh branch (`:366-367`): today `if channel != "email": return` sits after
     `create()` (`:356-365`, commits at `:143`, transient fan-out at `:148-153`).
     For a listed type on the `email` channel the row is still created and fanned out,
     then the method returns before the recipient lookup (`:372`), `send_email`
     (`:385-394`), and both audits (`no_recipient`/`no_email` at `:373-383`,
     `send_failed` at `:401-409`) — so no email-failure audit can be recorded for this
     type in any branch (FR-006). Behaviour for all other types is unchanged.
3. **Handler rewrite: keep selection/derivation verbatim, delete preference read and
   direct write, publish once with no session open (AC-1..AC-4, FR-001..FR-004).**
   In `on_conversation_message` (`apps/api/src/workflows/__init__.py:410-478`):
   - Keep: payload extraction (`:418-421`, `sender_type` default `"user"`); the
     `_participant_user_ids` call (`:422-424`, sanitizer at `:59-88`: absent/malformed
     → `None`, `[]` → `[]`, dedupe first-seen order); the guard
     `if not workspace_id or not conversation_id or not participant_ids: return`
     (`:426-427`); sender exclusion `[uid for uid in participant_ids if uid != sender_id or sender_type != "user"]`
     (`:429`) and the empty-recipients return (`:430-431`); the derivation expressions
     `title = payload.get("title") or payload.get("workspace_name") or "New message"` (`:454`),
     `workspace_name = payload.get("workspace_name", "workspace")` (`:455`),
     `body = payload.get("body_preview", "")` (today `:464`), and the metadata dict
     (`workspace_id`, `workspace_name`, `conversation_id`, `message_id`, `sender_id`,
     `sender_name` via `payload.get("sender_name", "Someone")`, today `:465-472`).
   - Delete: the policy comment and local import (`:432-435`), the preference session
     (`:437-449`), the `off` set/filter (`:450-451`), the post-filter empty return
     (`:452-453`), and the `create_many` session block (`:456-478`).
   - Add: one `await request_notification(bus, workspace_id=workspace_id, user_ids=recipients, type="conversation_message", title=title, body=..., metadata={...}, correlation_id=metadata.correlation_id, source_event_id=metadata.event_id)`.
     `bus` is the `build_workflows` closure parameter (`:91-96`); `request_notification`
     is already imported (`:47`) and used by every migrated member handler (`:101`, `:152`, `:211`, `:236`).
   - Publish placement: today the handler's only sessions are the preference read and
     the `create_many` write — there is no participant/conversation/workspace DB fetch;
     selection and derivation are entirely payload-derived. After the deletions the
     handler opens no session at all, so the publish satisfies FR-004 structurally
     (stronger than the `on_member_joined` pattern, session closed at `:134-146` before
     publishing at `:152+`). `request_notification` takes no session and no-ops without
     a bus or `source_event_id` (`events/publisher.py:77-108`, no-op at `:95-96`);
     publish failures propagate, as with the member handlers. Registration
     (`Subjects.CONVERSATION_MESSAGE_CREATED` at `:601`, wrapped by `_hooked` at
     `:572-585`) and the handler name are unchanged (consumer identity).
   - Derive in the handler, publish the derived values: derivation code stays where it
     is (moved only ahead of the publish call); only the preference read and the direct
     write are removed. Update the handler docstring (`:411`) and the module docstring
     line (`:19`, "persist notification pointers (bulk)") to match.
4. **Defaults nuance to preserve and pin in tests (AC-4).** The `title` chain reads
   `payload.get("workspace_name")` (no default), while metadata uses
   `payload.get("workspace_name", "workspace")` (default only when the key is absent).
   So with both `title` and `workspace_name` absent: title is `"New message"` and
   metadata `workspace_name` is `"workspace"`. Likewise `sender_name` defaults to
   `"Someone"` only when absent, and a missing `message_id` stays `None`. Keep these
   expressions byte-for-byte; do not "fix" them to `or` chains.
5. **Out-of-scope surface stays put.** `create_many` (`services/notifications.py:156-227`)
   loses its only production caller (`workflows/__init__.py:457`) but is retained
   unchanged — it is a tested service method (`test_audit_workflow.py:782`) and the spec
   does not authorize deleting it; only its stale docstring line ("Used by the
   conversation-message workflow", `:167-168`) is corrected. Registry, preference
   validation, digest job (`jobs/builtin.py:148-197`, exclusion at `:180`), producer
   (`services/conversations.py:588,1190` publish sites; payload at `:79-101`), live
   fan-out handler (`on_conversation_message_live`, `:480-495`), and the
   `on_notification_requested` consumer (`:252-256`) are untouched.
6. **Redelivery reuses the existing key (AC-9, FR-008).** `source_event_id` is the
   inbound event id (`metadata.event_id`, today `:477`), so a redelivered conversation
   event republishes the same `source_event_id`; delivery dedupes per recipient via
   `_find_by_source_event` on the stored payload key (`services/notifications.py:723-736`,
   `SOURCE_EVENT_KEY` in `events/bus.py:15`), checked at `:339` before any create.
   Channel resolution stays delivery-time per attempt: `off` at first attempt → no row,
   a later attempt after opting in creates the row (still no email for this type via
   decision 2); an existing row is never removed by a later `off` (the `off` return at
   `:329-330` precedes creation and deletes nothing).

## Files confirmed

All confirmed with `ls`/`grep`/read at `9450fd7`:

- `apps/api/src/workflows/__init__.py` — `_participant_user_ids` (`:59-88`),
  `build_workflows` bus closure (`:91-96`), member publish pattern (`:101-120`,
  `:134-174`), consumer `on_notification_requested` (`:252-256`),
  `on_conversation_message` full body (`:410-478`), live handler (`:480-495`),
  `_hooked` (`:572-585`), registration (`:601`).
- `apps/api/src/services/notifications.py` — constants/registry (`:22-47`),
  `create` (`:101-154`, commit `:143`, transient publish `:148-153`),
  `create_many` (`:156-227`, sole production caller `workflows/__init__.py:457`),
  `_audit_email_failure` (`:229-255`), `deliver_requested` (`:257-312`, stripe `:286-298`),
  `_deliver_one` (`:314-409`, existing-row branch `:339-355`, fresh email branch `:366-409`),
  `resolve_channel` (`:565-573`), `_find_by_source_event` (`:723-736`).
- `apps/api/src/events/publisher.py` — `request_notification` (`:77-108`): payload
  shape (`:97-105`), no-session contract, bus/`source_event_id` no-ops (`:95-96`).
- `apps/api/src/events/bus.py` — `EventMetadata` (`:22-26`: `subject`, `event_id`,
  `correlation_id`); `apps/api/src/events/subjects.py` — `NOTIFICATIONS_REQUESTED`
  (`:29`), `CONVERSATION_MESSAGE_CREATED` (`:32`).
- `apps/api/src/services/conversations.py` — producer payload (`:79-101`:
  `workspace_name or "workspace"`, `sender_type="user"`, `title`, `body_preview`,
  `participant_user_ids`); publish sites (`:588`, `:1190`). Untouched.
- `apps/api/src/jobs/builtin.py` — daily digest imports `DIGEST_EXCLUDED_TYPES`
  (`:152`), excludes via `Notification.type.not_in(...)` (`:180`). Untouched.
- Tests: `test_conversation_message_durable.py` (8 tests; `_NoopBus` at `:27-41`,
  `_wired` direct handler call at `:44-49`, row asserts at `:58-97`);
  `test_notifications_requested.py` (827 lines: `RecordingBus` capture `_capture`
  `:558-566`, delivery helpers `_payload/_deliver/_set_channel/_rows` `:44-86`,
  channel tests `:232-296`, audit tests `:298-349`, redelivery `:352-406`,
  guard test `:799-815`); `bus_doubles.py` (`RecordingBus` `:23-66`, `ReplayBus`
  inline delivery + same-envelope `redeliver` `:69-131`);
  `test_audit_workflow.py` (ReplayBus-wired e2e conversation tests `:711-780`,
  direct `create_many` test `:782-848`); `test_notification_preferences.py`
  (digest exclusion test `test_digest_sends_unread_summary_when_enabled` `:215`,
  conversation row at `:263`; registry list `:506`).
  No existing test asserts handler-level `off`-drop for conversation messages
  (grep over `test_conversation_message_durable.py`, `test_conversations.py`,
  `test_audit_workflow.py`).

## Files to change

| Path | Change |
|---|---|
| `apps/api/src/services/notifications.py` | Add `NO_IMMEDIATE_EMAIL_TYPES` frozenset beside `DIGEST_EXCLUDED_TYPES` (`:23`); gate both email branches in `_deliver_one` (decision 2); fix stale `create_many` docstring line (`:167-168`). |
| `apps/api/src/workflows/__init__.py` | Rewrite `on_conversation_message` per decision 3 (keep sanitizer/guard/sender filter/derivation, delete preference session + `off` filter + `create_many` block, publish once via `request_notification`); update handler and module docstrings. Registration unchanged. |
| `apps/api/tests/test_conversation_message_durable.py` | Migrate `_wired` from `_NoopBus` to `RecordingBus`; rewrite the two row-asserting tests to publish-capture asserts; add selection/title/default cases (see Test plan). Warning/normalizer tests unchanged. |
| `apps/api/tests/test_notifications_requested.py` | Add delivery-rule tests for type `conversation_message` (fresh + existing-row branches, audits); extend the AST guard test to `on_conversation_message`. |
| `apps/api/tests/test_audit_workflow.py` | No edit expected: the two ReplayBus e2e tests (`:711`, `:750`) run the published path inline (handler publish → `on_notification_requested` → delivery) and keep their row-count asserts; verified by running. The direct `create_many` test (`:782`) is unchanged. |

## Data and contract changes

None. No schema, migration, API, config, or dependency change; no new error codes.
The only contract used is the existing one: `request_notification` publishes the
fixed payload (`workspace_id`, `user_ids`, `type`, `title`, `body`, `metadata`,
`source_event_id`) on `Subjects.NOTIFICATIONS_REQUESTED` (`events/publisher.py:97-105`)
for type `conversation_message`, which is already registered (`services/notifications.py:47`).
Idempotency reuses the stored-payload `source_event_id` key. If implementation finds a
schema change necessary, stop and escalate instead of adding one.

## Test plan

New/changed tests first (red), then implementation. Patterns reused from
`test_notifications_requested.py`: `RecordingBus` capture (`bus.by_subject`,
`bus.audit()/actions()`), `_deliver`/`_set_channel(user, channel, type=...)`/`_rows`
helpers, `factory.send_email` monkeypatch (`:204` precedent), and the `_capture`
handler pattern (`:558-566`). The durable-file tests keep the direct handler call
shape (`_wired` at `test_conversation_message_durable.py:44-49`) with `RecordingBus`
swapped for `_NoopBus`.

- **AC-1** (handler publishes once, no preference read/direct rows): migrated
  `test_durable_message_creates_pointer_per_non_sender_recipient` asserts exactly one
  `notifications.requested` event with the deduped, sender-filtered `user_ids`, and no
  `Notification` rows from the handler call itself. The extended AST guard
  (`test_guard_member_handlers_do_not_create_resolve_or_send`, `:799`) forbids
  `create`/`create_many`/`resolve_channel`/`send_email` calls in `on_conversation_message`.
- **AC-2** (sender selection): capture tests — user sender excluded (`:58` case:
  `[b, sender, a, sender]` → `[b, a]` in order); `sender_type="agent"` sender included;
  absent `sender_type` defaults to user → excluded.
- **AC-3** (publish-nothing cases): migrated malformed test asserts zero publishes for
  each malformed shape (`test_conversation_message_durable.py:76-97` inputs); new cases:
  missing `workspace_id`, missing `conversation_id`, absent/`[]` participants, and
  participants containing only the user sender → zero publishes. Existing
  malformed-warning and `_participant_user_ids` direct tests pass unchanged.
- **AC-4** (derivation): capture asserts per case — title present; title absent →
  workspace name; title and workspace name absent → `"New message"` with metadata
  `workspace_name == "workspace"` (decision 4); `body_preview` absent → `body == ""`;
  correlation and `source_event_id` equal the inbound `EventMetadata` values; metadata
  dict exactly `{workspace_id, workspace_name, conversation_id, message_id, sender_id, sender_name}`
  with `sender_name` default `"Someone"` and absent `message_id` → `None`.
- **AC-5/AC-6/AC-7** (fresh delivery per channel, type `conversation_message`):
  `off` → no row, no email; `in-app` and no preference row → exactly one row, no email;
  `email` → exactly one row, `sent == []`, `bus.audit() == []`. Email-channel variants
  with a missing user row (ghost id) and with a registered user whose `email == ""`
  assert row kept and no audit (today's fresh-branch `no_recipient`/`no_email` audits
  at `services/notifications.py:373-383` must not fire for this type).
- **AC-7 handler side**: a recipient with an `off` preference row for
  `conversation_message` is still named in the published `user_ids` (handler does not
  read preferences); the delivery test above proves the drop happens at delivery.
- **AC-8** (existing-row branch): deliver twice with channel `email` → one row, no
  email, no audit; missing-user and no-address recipients → no audit on either attempt
  (today's existing-branch audit at `:343-354` suppressed); channel changed
  `in-app` → `email` between attempts → still no email/audit/second row; first attempt
  `off` → no row, second attempt after changing to `email` → row created, no email/audit.
- **AC-9** (redelivery at both levels): request-level dedup is covered by the AC-8
  double-deliver tests; conversation-event redelivery is covered unchanged by
  `test_audit_workflow.py:711` (`test_redelivered_conversation_event_writes_one_pointer_per_recipient`)
  and `:750` (repeated participant), now flowing publish → delivery inline on
  `ReplayBus`; the AC-4 capture asserts `source_event_id` stability explicitly.
- **AC-10** (digest): existing `test_digest_sends_unread_summary_when_enabled`
  (`test_notification_preferences.py:215`) passes unchanged — the digest body contains
  the member rows and not the conversation row (`"chat" not in sent[0].text_body`).
- **AC-11**: the above through the published request, plus the full existing suites:
  `test_conversation_message_live.py`, `test_conversation_renamed.py` (sanitizer
  consumers untouched), `test_events.py` registry wiring (`:196`), `test_conversations.py`
  e2e regression, `test_notification_preferences.py` registry/digest tests.

Smoke test (smallest real run): import check of the touched modules —
`cd apps/api && uv run python -c "import src.workflows, src.services.notifications"`.

Gate commands and sources: `make api-lint` and `make api-test` (`Makefile:195-199`);
targeted runs `cd apps/api && uv run pytest -q --tb=short -p no:cacheprovider`
(`.agents/areas/api-events.md` Checks; CI api-test job `ci.yml:90`, api-lint job `ci.yml:30`).
`make api-test-nats` is not required (no bus-driver or subject change). No `db-check`
needed (no migration).

## Risks

- **Cross-replica duplicate rows (inherited residual, spec-accepted).** Stripe locks are
  in-process only (`services/notifications.py:76-93`); two replicas delivering the same
  request concurrently can both pass the existence check (`:339`) and create duplicate
  rows. Duplicate *email* is impossible for this type because no email branch is
  reachable (decision 2). This is the pre-existing single-process scope from #2012;
  the spec edge cases accept it.
- **Delivery-time `off` timing shift (intended).** Preferences are now read at delivery,
  not at handler time: a recipient who opts out between publish and delivery gets no
  row; one who opted out at message time but back in before delivery gets a row (FR-008).
  Net recipient set is unchanged when preferences are static.
- **Stale `create_many` surface.** The method remains as a tested service API with no
  production caller after this change; only its docstring is corrected here. Deleting
  it is a separate cleanup, out of scope.
- **ReplayBus e2e assumption.** `test_audit_workflow.py:711,750` rely on `ReplayBus`
  delivering `notifications.requested` inline during the handler's publish. If a timing
  assertion fails, adapt those two tests with the file's existing `_wait_for` helper
  (`:40-56`) rather than changing production code.
- **Crash windows.** A crash after publish but before delivery is recovered by durable
  redelivery of `notifications.requested` and deduped by `source_event_id`; since no
  email is intended for this type, dedupe loses nothing (spec edge cases).

## Rollback

Revert the implementation commit(s) on `auto/2014`. The change is code-only: no schema,
no config, no subject/registration change, so reverting restores the direct
`create_many` handler atomically with its consumer. In-flight `notifications.requested`
messages for `conversation_message` published by the new code would, after a revert,
have no producer path but still have their consumer (`on_notification_requested`,
`:252-256`, untouched) — and with the delivery rule also reverted they would email on
the `email` channel; drain or discard queued requests before reverting delivery if
that matters. Rows already created stay valid pointers; the digest exclusion is
unchanged either way.
