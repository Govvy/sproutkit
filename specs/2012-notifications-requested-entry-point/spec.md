# Feature Specification: notifications.requested entry point and member handler migration

**Issue**: #2012  **Status**: Clarified  **Areas**: area:api-events, area:docs-agents

## User Scenarios and Testing

### User Story 1 - Members keep receiving the same notifications through one entry point (Priority: P1)

As a workspace member, when I am invited, join, have my role changed, or am
removed, I receive the same notification I receive today — same type, title,
body, and metadata — but it is produced by publishing a durable notification
request instead of by delivery code running inside the member handler.

**Independent test**: Publish each of the four originating member events and
verify the resulting notification rows, recipient sets, and content match the
pre-change behaviour for every handler.

**Acceptance scenarios**:

1. Given an invited user, When the invited event is handled, Then exactly one
   notification request is published for that user, whose payload preserves
   today's type, title and body (including their defaults), and metadata
   (including the invitations link).
2. Given a user who just joined, When the joined event is handled, Then the
   inviter (when present and not the joiner) receives the inviter-worded
   notification and every other active member except the joiner and the
   inviter receives the member-worded notification, and nobody else is
   notified.
3. Given a role change (including a self-change, an ownership transfer, and
   a change where the old or new role name is absent), When the role-changed
   event is handled, Then the affected member receives today's notification
   with today's wording for that branch.
4. Given a removed member, When the removed event is handled, Then that
   member — and no one else — receives today's removal notification.

### User Story 2 - One durable handler delivers by each recipient's channel, safely on redelivery (Priority: P1)

As a recipient, my notification is delivered according to my channel
preference for that notification type: `off` delivers nothing, `in-app`
stores the row only, and `email` stores the row and sends the immediate
email. If the email cannot be sent, the row is kept and the failure is
audited. If the delivery event is redelivered — sequentially, or concurrently
within one process — I still get exactly one row and at most one email.

**Independent test**: Publish a notification request for recipients with
each channel preference (and one with no preference row), then redeliver it,
and verify rows, emails, and audit entries per recipient.

**Acceptance scenarios**:

1. Given a recipient whose channel is `off`, When a request naming them is
   delivered, Then no row is created and no email is sent.
2. Given a recipient with channel `email` and a usable address, When a
   request is delivered, Then one row is stored, the realtime fan-out is
   published for that new row, one email is sent, and no failure audit is
   recorded.
3. Given a recipient with channel `email` whose user row is missing, whose
   stored address is empty, or whose send fails, When a request is delivered,
   Then the row is kept and exactly one failure audit is recorded with the
   matching reason (`no_recipient`, `no_email`, or `send_failed`).
4. Given a request already delivered to a recipient, When the same request
   is redelivered, Then no second row, no second email, and no second
   failure audit is produced for that recipient, while other recipients in
   the same request who have not been delivered yet are delivered normally.

### User Story 3 - Producers publish through a helper after their own work (Priority: P2)

As a producer of a notification (today: the four member handlers), I publish
a notification request through a single helper with keyword arguments, after
my own work has completed, without building the payload or subject name by
hand and without the helper committing my transaction for me.

**Independent test**: Call the helper without a bus, with a missing
idempotency key, and from a handler whose publish is made to fail, and verify
no-op behaviour, rejection, and safe republication on redelivery.

**Acceptance scenarios**:

1. Given no bus is wired, When the helper is called, Then nothing is
   published and no error is raised.
2. Given a helper call without the idempotency key, When it is made, Then
   the request is not published.
3. Given a member handler whose publish fails, When the originating event is
   redelivered and handled again, Then the same request (same idempotency
   key) is published again and still creates no duplicate row or email
   (sequential redelivery; concurrent duplicates are scoped in
   FR-013/AC-9).

## Requirements

### Durable entry point

- **FR-001**: There MUST be a durable subject named `notifications.requested`:
  it is declared with the other subjects, included in the full subject list,
  is not classified as transient, and is covered by the durable stream
  subjects, so the existing durable-subject parity check passes with exactly
  one handler registered on it.
- **FR-002**: The transient realtime subject `notifications.created` MUST
  remain transient and distinct, and MUST still be published for each newly
  created notification row (after the row is stored), exactly as today.

### Request payload contract

- **FR-003**: A `notifications.requested` payload MUST carry these fields:
  - `workspace_id` — required, non-empty. It is the workspace the stored
    notification belongs to; delivery MUST take it from this top-level field,
    not derive it from `metadata`. (Today every member call site passes it
    explicitly, and also repeats it inside metadata; the metadata copy is
    preserved per FR-014–FR-017, but the top-level field is authoritative.)
  - `user_ids` — required list of recipient user ids. An empty list makes
    the request deliver nothing. Duplicate ids within one payload collapse
    to a single delivery per recipient. Empty entries are ignored without
    affecting the other recipients.
  - `type` — required, non-empty notification type key. The recipient's
    channel is resolved for this type at delivery time; a missing preference
    row means `in-app`. Delivery MUST NOT reject a type merely because it is
    not yet in any type registry (registry work is out of scope).
  - `title` — required, non-empty.
  - `body` — optional; when absent it is stored as empty/absent, matching
    today's insert default.
  - `metadata` — optional object, defaulting to empty; its contents are
    stored on the notification row as today. The reserved idempotency key
    inside the stored metadata is set by the system, not by the producer.
  - `source_event_id` — required idempotency key: the id of the originating
    event that caused this notification. It is required so that a producer
    retry or a redelivery of the originating event republishes the *same*
    request rather than a new, non-idempotent one.
- **FR-004**: A request missing `workspace_id`, `type`, or `title`, or with
  empty `user_ids` or missing `source_event_id`, MUST create no rows and send
  no emails.
- **FR-005**: The originating event's correlation MUST propagate through the
  request to the row fan-out and to any failure audit, as it does today.

### Publisher helper

- **FR-006**: A publisher helper MUST exist for notification requests. Its
  arguments mirror the payload fields of FR-003 as keyword arguments (plus
  the bus and correlation plumbing), so callers never build payloads or
  subject names by hand. It MUST require `source_event_id`, MUST return only
  after publication completes, and MUST be a no-op when no bus is wired.
- **FR-007**: The helper MUST NOT commit, flush, or otherwise complete the
  caller's transaction. Publication is the caller's step, taken after the
  caller's own work has committed (for the member handlers: after their
  reads — in the joined handler, after recipient selection — are complete).
  A failed publication surfaces to the caller so the originating event is
  redelivered and republishes with the same `source_event_id`.

### Delivery handler

- **FR-008**: Exactly one durable handler MUST consume `notifications.requested`.
  The delivery behaviour (channel resolution, row creation, email send,
  failure audit) MUST live in notification delivery code outside the workflow
  subscriber module; the exact home (notification service or a dedicated
  delivery module) is a planning choice, but it MUST NOT remain a private
  helper of the workflows. No schema change is introduced: idempotency reuses
  the existing stored payload key.
- **FR-009**: For each recipient, independently, the handler MUST resolve the
  channel from that recipient's preference for the payload `type` at delivery
  time (a preference changed after publication therefore applies), then:
  - `off` — create no row, send no email, record no audit;
  - `in-app` (including no preference row) — create the row only;
  - `email` — create the row, then attempt the immediate email with today's
    email content (title, body, workspace name from metadata, unsubscribe
    link).
- **FR-010**: When the email channel cannot deliver, the row MUST be kept and
  a `notification.email_failed` audit MUST be recorded with today's details
  (recipient id, type, address or its absence, and reason), where the reason
  is `no_recipient` when the user row is missing, `no_email` when the user
  has no stored address, and `send_failed` when the send itself fails. A
  successful send records no such audit. These handled email failures MUST
  NOT by themselves cause redelivery or block other recipients.
- **FR-011**: The delivery MUST be per-recipient isolated: a failure for one
  recipient (including an invalid entry or an unexpected error) MUST NOT
  prevent delivery attempts for the remaining recipients in the same request,
  and MUST NOT cause already-delivered recipients to be delivered again.

### Idempotency and redelivery

- **FR-012**: Idempotency is keyed per recipient by the combination of
  `source_event_id`, recipient user id, `workspace_id`, and `type` — the same
  scope the current stored-payload key lookup already uses. The same
  `source_event_id` for two different recipients therefore delivers to both;
  the same key for the same recipient, workspace, and type delivers once
  (sequential redelivery; concurrent duplicates are scoped in FR-013).
- **FR-013**: On redelivery or republication of the same request, a recipient
  whose row for that key already exists MUST get no second row, no repeated
  realtime fan-out, and no second email attempt. The one exception: for
  `no_recipient` / `no_email` recipients the failure-audit step may be
  repeated on redelivery, and the audit store's existing dedupe MUST still
  leave exactly one audit row per source event and notification. Simultaneous
  (concurrent) duplicate deliveries of the same request within a single
  process MUST also produce exactly one row and at most one email for that
  key; the mechanism is a planning choice within the no-schema-change
  constraint of FR-008. Concurrent duplicate deliveries in different
  processes (replicas) are outside this guarantee: simultaneous cross-replica
  duplicate delivery can rarely produce a duplicate row or email — an
  accepted tradeoff of retaining the no-schema-change constraint (see
  Clarifications, maintainer decision 2026-12-13).

### Member handler migration

- **FR-014**: The private workflow-local delivery helper MUST be removed and
  MUST NOT be replaced by a wrapper left in the workflows. None of the four
  member handlers may create rows, resolve channel preferences, or send
  email directly any more; each publishes through the helper of FR-006
  instead. Each handler's recipient computation MUST be preserved exactly:
  - invited: only the invited user; if the payload has no user, nothing is
    published;
  - joined: the inviter (only when an inviter is recorded and is not the
    joiner) plus every member whose membership is currently active, excluding
    the joiner and excluding the inviter from the second group; if workspace
    or joiner is missing, nothing is published. Recipient selection completes
    before any publication, and the inviter group MUST receive the
    inviter-worded body while the other members receive the member-worded
    body (whether each group is one multi-recipient request or several
    single-recipient requests is a planning choice);
  - role changed: only the member whose role changed; if user or workspace
    is missing, nothing is published;
  - removed: only the removed member; if user or workspace is missing,
    nothing is published.
- **FR-015**: For every migrated call site, the notification `type`, `title`,
  `body`, and `metadata` MUST be unchanged from today, including: the invited
  notification's defaults when title/body are absent and its metadata entries
  (workspace id and name, invitation id, invited-by, and the invitations
  link); the joined notifications' metadata; every branch of the
  role-changed body wording (another member changed the role, the member
  changed their own role, an ownership transfer, and absent old/new role
  names); and the removed notification's metadata.
- **FR-016**: Each migrated handler MUST set the request's `source_event_id`
  and correlation from the inbound event it is handling (today every call
  site passes the inbound event id), and MUST publish only after its own
  work for that event is complete, per FR-007.
- **FR-017**: A guard test MUST fail if code outside the workflows imports
  the removed workflow-local helper, or if code outside the delivery home
  of FR-008 imports the delivery code's internals. (Completing the repo-wide
  preference/email guard for the remaining producers belongs to the
  follow-up migrations and is out of scope here.)

### Documentation

- **FR-018**: The architecture documentation MUST state that domain services
  notify users only through `notifications.requested`, and its event contract
  MUST list `notifications.requested` as durable, distinct from the transient
  `notifications.created` fan-out.

## Acceptance Criteria

- **AC-1**: `notifications.requested` is declared, listed in the full subject
  set, not transient, covered by the durable stream subjects, and has
  exactly one registered durable handler; the durable-subject parity check
  passes. (covers FR-001)
- **AC-2**: A producer publishes a request using keyword arguments mirroring
  the payload; with no bus wired nothing is published and nothing fails;
  without `source_event_id` nothing is published; the helper returns after
  publication and does not commit the caller's transaction. (covers
  FR-003, FR-006, FR-007)
- **AC-3**: A delivered request stores rows whose workspace comes from the
  top-level `workspace_id`, whose body/metadata default as in FR-003 when
  omitted, and whose realtime fan-out and failure audit carry the originating
  correlation. (covers FR-002, FR-003, FR-005)
- **AC-4**: A request missing workspace, type, title, or `source_event_id`,
  or with no recipients, creates no rows and sends no emails. (covers FR-003,
  FR-004)
- **AC-5**: A recipient with channel `off` gets no row and no email; a
  recipient with channel `in-app` or no preference row gets the row only.
  (covers FR-009)
- **AC-6**: A recipient with channel `email` and a usable address gets the
  row, one email with today's content, the realtime fan-out for the new
  row, and no failure audit. (covers FR-002, FR-009, FR-010)
- **AC-7**: A recipient with channel `email` and a missing user row, an empty
  address, or a failing send keeps the row and gets exactly one
  `notification.email_failed` audit with reason `no_recipient`, `no_email`,
  or `send_failed` respectively and today's audit details. (covers FR-010)
- **AC-8**: Redelivering the same request creates no second row, no repeated
  fan-out, no second email, and no second failure audit for an
  already-delivered recipient; a `no_recipient`/`no_email` redelivery still
  leaves exactly one audit row. (covers FR-012, FR-013)
- **AC-9**: Two deliveries of the same request racing concurrently within
  one process produce exactly one row and at most one email per idempotency
  key. (covers FR-013) Simultaneous duplicate delivery across replicas is
  outside this guarantee (accepted residual; see Clarifications).
- **AC-10**: In one multi-recipient request, distinct recipients each get
  their own delivery; duplicate recipient ids collapse to one delivery;
  empty entries and a failing recipient do not block the others. (covers
  FR-003, FR-011, FR-012)
- **AC-11**: The invited handler publishes one request for the invited user
  only (nothing when the user is absent), preserving today's type, title
  and body defaults, and metadata including the invitations link. (covers
  FR-014, FR-015, FR-016)
- **AC-12**: The joined handler notifies the inviter (when recorded and not
  the joiner) with the inviter-worded body and all other currently active
  members except the joiner and the inviter with the member-worded body;
  selection happens before publication; nothing is published when workspace
  or joiner is missing. (covers FR-014, FR-015, FR-016)
- **AC-13**: The role-changed handler preserves today's type, title, metadata,
  and every body-wording branch (other-initiated, self-change, ownership
  transfer, absent role names). (covers FR-014, FR-015, FR-016)
- **AC-14**: The removed handler preserves today's type, title, body, and
  metadata for the removed member only. (covers FR-014, FR-015, FR-016)
- **AC-15**: The workflow-local delivery helper is gone with no wrapper left
  in the workflows, the four member handlers neither create rows nor resolve
  preferences nor send email directly, and the guard test of FR-017 fails on
  the forbidden imports. (covers FR-008, FR-014, FR-017)
- **AC-16**: The architecture documentation states services notify users only
  through `notifications.requested` and lists it as durable, distinct from
  transient `notifications.created`. (covers FR-018)
- **AC-17**: The existing notification preference, event, member, and audit
  tests still pass (updated only where they exercised the removed helper
  directly), and new tests cover each channel through the published event,
  redelivery, concurrent duplicate delivery within one process,
  email-failure audit with the
  row kept, and the migrated member handlers. (covers FR-001–FR-017)

## Edge Cases

- Crash after the row is stored but before the email attempt, for an
  `email`-channel recipient: redelivery treats the recipient as already
  delivered (no second email attempt), so that event's email is not retried;
  the in-app row remains. This is the accepted cost of the single-process
  no-duplicate-email guarantee in AC-9 without a schema change.
- Simultaneous duplicate deliveries across replicas (a republication
  delivered to another replica, or ack-wait redelivery overlapping a
  still-running delivery): outside the single-process AC-9 guarantee; a
  duplicate row or email is possible in that rare window — accepted
  tradeoff (see Clarifications).
- Preference changed between publication and delivery: the delivery-time
  preference applies (FR-009).
- Recipient deleted between row creation and the email step: the
  `no_recipient` audit path applies, with the row kept.
- Unknown notification `type` with no preference row: delivered in-app; type
  registration is a follow-up, not a delivery-time rejection.
- Originating member event redelivered after a successful publish: the
  republished request carries the same `source_event_id` and is deduped per
  FR-012/FR-013.
- Very large recipient lists: delivery correctness (per-recipient isolation
  and dedupe) must not depend on recipient count.

## Out of Scope

- Migrating the conversation-message handler or its per-type no-immediate-email
  rule (follow-up child).
- Migrating the daily digest job off its direct email send (follow-up child).
- Registering notification types once, listing them from an API, and the web
  preferences page consuming that list (follow-up children).
- The raw invitation email sent to unregistered invitees with their invite
  link: untouched. The invited *user's* notification email (channel-gated,
  as today) is in scope via FR-009/FR-014.
- The failed-send policy for senders outside the notification path.
- Any schema change: no new column and no migration; idempotency reuses the
  existing stored payload key.
- Completing the repo-wide guard against reading preferences or sending
  notification email outside the delivery code (follow-up migrations).

## Clarifications
- Q: What are the payload fields, which are required or optional, and is the idempotency key required? -> A: Required: `workspace_id` (authoritative, not derived from metadata), `user_ids` (non-empty list; duplicates collapse), `type`, `title`, and `source_event_id`. Optional: `body` and `metadata`, defaulting as today. The publisher helper requires `source_event_id` and publishes nothing without it. (chosen by agent)
- Q: What is the exact idempotency scope and redelivery behaviour for rows, emails, and audits, including concurrent duplicates? -> A: Keyed per recipient by (`source_event_id`, user id, `workspace_id`, `type`), reusing the existing stored payload key with no schema change. A pre-existing row means no new row, no repeated fan-out, and no second email attempt; `no_recipient`/`no_email` audit steps may repeat but audit dedupe leaves one row. Concurrent duplicates within one process still yield one row and at most one email; concurrent duplicates across replicas are outside the guarantee (see the next Clarifications entry). (chosen by agent)
- Q: What must the publisher helper guarantee about signature and commit ordering? -> A: Keyword arguments mirroring the payload, bus/correlation plumbing, required `source_event_id`, returns after publish, no-op without a bus, and never commits the caller's transaction. Member handlers publish after their own work (joined: recipient selection) is complete, so a publish failure redelivers the originating event and republishes with the same key. (chosen by agent)
- Q: How does the delivery handler isolate per-recipient failures and treat email failures? -> A: Channel is resolved per recipient at delivery time; `off` skips silently, `in-app` stores only, `email` stores and sends, with today's `no_recipient`/`no_email`/`send_failed` audits and the row kept. A failing recipient never blocks the others, and handled email failures do not by themselves trigger redelivery. (chosen by agent)
- Q: Where must the moved delivery code live, and how are joined recipients published? -> A: Outside the workflow subscriber module (service or dedicated delivery module is a planning choice); the workflow-local helper is removed with no wrapper. Joined preserves today's partition and wording variants — inviter separately worded from other active members, joiner and inviter excluded from the members group — with selection before publication; batching per group is a planning choice. (chosen by agent)
- Q: Is the concurrent-duplicate guarantee (FR-013/AC-9) scoped to one process or to all replicas? -> A: One process. Maintainer decision (chosen by person, via orchestrator question 2026-12-13): FR-008's no-schema-change constraint is retained, and the guarantee is scoped to concurrent duplicate deliveries within a single process. Cross-replica simultaneous duplicate delivery (republication delivered to another replica, or ack-wait redelivery overlapping a still-running delivery) can rarely duplicate a row or email; that residual is accepted. Sequential redelivery/republication dedupe (FR-012/FR-013, AC-8) is unaffected and holds across replicas because the first delivery's row already exists.
