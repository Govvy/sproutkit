# Feature Specification: Route daily digest through notification delivery code

**Issue**: #2015  **Status**: Clarified  **Areas**: api-events

## User Scenarios and Testing

### User Story 1 - Opted-in users receive the same daily digest (Priority: P1)

As a user who has daily digest enabled, I receive one aggregate email per
daily run listing my unread notifications — the same recipients, items,
exclusions, limit, content, unsubscribe link, and sent-count reporting as
before the migration — but produced by notification delivery code instead of
by the scheduled job itself.

**Independent test**: Seed users with digest opted in and out, unread items
of included and excluded types (including more items than the per-user
limit), and run the daily digest job; inspect the emails sent, their
content and unsubscribe link, and the run's sent-count log line.

**Acceptance scenarios**:

1. Given a user with digest enabled, an active account and an email
   address, and unread included notifications, When the daily digest runs,
   Then that user receives exactly one aggregate digest email listing each
   included item's title and body, carrying a working unsubscribe link.
2. Given a user with more unread included notifications than the per-user
   limit, When the daily digest runs, Then the email lists only the newest
   items up to the existing limit, in newest-first order.
3. Given a user whose unread notifications are all of excluded types, or
   who has no unread notifications, When the daily digest runs, Then no
   digest email is sent to that user.

### User Story 2 - The job delegates to delivery code and creates no new row (Priority: P1)

As a maintainer, the daily digest job contains no preference lookup, no
email sending, and no opt-in, channel, selection, exclusion, or limit logic
of its own. Notification delivery code performs selection, unsubscribe-link
resolution, and sending, and the digest email itself creates no new
notification row and triggers no per-item immediate email.

**Independent test**: Run the digest for an opted-in user with unread
items and confirm one aggregate email is sent, the notification row count
is unchanged by the run, and the job path holds no direct preference read
or email send (covered by the repo-wide guard).

**Acceptance scenarios**:

1. Given an opted-in user with unread included notifications, When the
   daily digest runs through delivery code, Then exactly one aggregate
   digest email is sent and no new notification row is created for the
   digest itself.
2. Given a digest run, When the job handler executes, Then it performs no
   preference-record query (including no unsubscribe-url lookup), no email
   send, and no channel, opt-in, selection, exclusion, or limit logic
   itself; it only invokes delivery code and reports the count it returns.

### User Story 3 - Skips and failures behave as today (Priority: P2)

As a user, opted-out, missing, inactive, and no-email accounts are skipped
exactly as today. As an operator, a failed digest send is not counted as
sent and does not stop the run for other users, while an unexpected error
outside the send still fails the run visibly instead of being silently
skipped.

**Independent test**: Run the digest with a mix of opted-out, inactive,
no-email, and send-failing recipients plus one succeeding recipient, and
confirm who is emailed, the reported sent count, and that an injected
unexpected error aborts the run.

**Acceptance scenarios**:

1. Given a user with digest disabled, a missing user record, an inactive
   account, or no email address, When the daily digest runs, Then that
   user is skipped and receives no email.
2. Given one recipient whose digest send fails and another whose send
   succeeds, When the daily digest runs, Then the successful recipient
   still receives the digest, the failed send is not counted as sent, and
   both recipients are attempted.
3. Given an unexpected error outside the email send during a run, When the
   daily digest runs, Then the run aborts with that error, as today, and
   digests already sent in that run remain sent.

### User Story 4 - A repo-wide guard keeps notification sending in delivery code (Priority: P2)

As a maintainer, a repo-wide guard fails when any module outside the
notification delivery code (and the explicitly allowed non-notification
senders) reads notification preference records or sends email for a user
notification, so the single-policy rule from the parent epic stays true as
new code is added.

**Independent test**: Run the guard on the migrated source (it passes) and
with a temporary offender outside the allowlist reading preference records
or sending a user-notification email (it fails).

**Acceptance scenarios**:

1. Given the migrated source, When the guard runs, Then it passes with
   only the allowed categories present.
2. Given a new module outside the allowlist that reads notification
   preference records or sends email for a user notification, When the
   guard runs, Then it fails and names the offending module.

## Requirements

- **FR-001**: The daily digest MUST be delivered by invoking notification
  delivery code directly, with the job's existing session passed to it. The
  job MUST NOT publish a `notifications.requested` request per recipient,
  per user, or per unread item. Delivery code MUST expose a digest
  delivery operation that encapsulates recipient selection, eligibility,
  unread-item selection, exclusion, limit, item content, unsubscribe-url
  resolution, sending, and the successful-send count, and MUST return that
  count to the job.
- **FR-002**: The digest job handler MUST contain no direct email send, no
  notification-preference query or access (including the digest
  unsubscribe-url / token lookup), and no channel, opt-in, selection,
  exclusion, or limit logic of its own. Its responsibilities MUST be
  limited to opening its session as today, invoking the delivery-code
  digest operation with that session, and emitting the preserved start and
  completion log lines with the returned count. The job registration
  contract MUST be unchanged: the same job key, the daily 07:00 schedule,
  global scope, and the same default-enabled, missed-run, and timeout
  settings as today.
- **FR-003**: Recipient selection MUST be preserved exactly: only users
  whose digest sentinel preference row has digest enabled are selected;
  a selected user who is missing, inactive, or has no email address is
  skipped, exactly as today. Per-type channel preferences MUST NOT gate
  digest delivery; the sentinel digest opt-in alone decides eligibility,
  as today.
- **FR-004**: Item selection MUST be preserved exactly: a recipient's
  unread notifications are taken newest-first up to the existing per-user
  limit of 50, excluding the existing digest exclusion set, which still
  includes `conversation_message`. A recipient with no unread included
  notifications receives no email and causes no unsubscribe-token lookup or
  creation for that run.
- **FR-005**: Digest email content MUST be preserved: exactly one
  aggregate email per eligible recipient per run, listing each included
  unread item's title and body (body when present) with the existing digest
  subject and body shape, and carrying a working unsubscribe link — the
  existing all-types unsubscribe link for that user, whose use continues to
  disable the digest and email channels through the existing unsubscribe
  handling, unchanged by this change.
- **FR-006**: A digest run MUST create no new notification row for the
  digest email itself, MUST NOT fan out a new-notification realtime event
  for the digest, and MUST NOT send a per-item immediate notification email
  for any included item. Delivery behaviour for all other notification
  types MUST NOT change, including the existing per-type rule that
  `conversation_message` never receives an immediate email and stays out of
  the digest.
- **FR-007**: Sent-count reporting MUST be preserved: only successful
  sends are counted; the run-start and run-completion log lines, with the
  same wording and the same successful-send count, are still emitted, with
  the count now supplied by delivery code. The job MUST keep its current
  session handling (its context session passed into delivery code), and
  the unsubscribe-token get-or-create that delivery code performs for a
  recipient being attempted MUST keep its current commit-on-that-session
  behaviour.
- **FR-008**: Failure handling MUST preserve today's split and MUST NOT
  expand into the general failed-send policy owned elsewhere: a failed
  digest send (the send operation reports failure) is not counted as sent
  and does not abort the run — remaining recipients are still attempted.
  An unexpected exception outside the send itself (for example in
  selection, item, or unsubscribe-url resolution) MUST propagate and abort
  the run, as today, rather than being swallowed as a per-user skip;
  recipients already sent in that run stay sent and are not re-sent within
  the run. No new failure audit or failed-send policy is introduced for
  digest failures by this change.
- **FR-009**: A repo-wide guard MUST assert the parent single-policy rule
  over the API source: no module outside notification delivery code reads
  notification preference records or sends email for a user notification.
  The allowlist MUST be exactly these categories: (a) notification delivery
  code, which owns preference reads, channel resolution, and user
  notification email sending, including the digest delivery operation;
  (b) the email sender implementation itself, which defines the send
  operation; (c) the invitation email to an unregistered invitee, which is
  not a user notification; and (d) the account-email senders — email
  verification and password reset — which are non-notification senders
  whose failed-send policy is owned by the separate general-policy work.
  The preference-record definition itself MUST NOT be flagged. The guard
  MUST fail when a new offender appears outside this allowlist, MUST cover
  the scheduled-job code (the former digest offender), and MUST NOT flag
  preference-management code that goes through delivery code or
  preference-update request schemas, which are not preference-record reads.
  The guard mechanism MUST follow the existing source-scanning guard
  precedent (a test scanning source), so it runs with the normal test
  suite.
- **FR-010**: Tests MUST cover the migrated digest through the job:
  an opted-in user with unread items receives exactly one email with the
  expected item content and a working unsubscribe link; an opted-out user
  receives none; a user with no unread included items receives none;
  `conversation_message` items remain excluded; a failed send is not
  counted and does not stop other recipients; and no new notification row
  is created by the run. Existing digest and preference tests MUST still
  pass, updated only to exercise the delivery-code path.
- **FR-011**: The architecture documentation MUST state the digest
  exception accurately: domain services notify users through
  `notifications.requested`, while the scheduled daily digest is delivered
  by notification delivery code invoked directly by the job, creating no
  notification row; the documentation MUST NOT claim the digest publishes
  a `notifications.requested` request.

## Acceptance Criteria

- **AC-1**: The daily-digest job path contains no direct email send and no
  notification-preference query, including no unsubscribe-url lookup;
  preference selection, unsubscribe resolution, and sending are performed
  by notification delivery code invoked directly with the job's session.
  (covers FR-001, FR-002)
- **AC-2**: An opted-in, active user with an email address and unread
  included notifications receives exactly one aggregate digest email
  listing each included item's title and body, with a working unsubscribe
  link. (covers FR-003, FR-005)
- **AC-3**: Excluded types, including `conversation_message`, stay out of
  the digest; items are newest-first, capped at the existing limit of 50;
  a user with no unread included notifications receives no email and no
  unsubscribe-token lookup occurs for that user. (covers FR-004)
- **AC-4**: Digest-opted-out users and missing, inactive, or no-email
  users are skipped exactly as today, and per-type channel preferences do
  not gate digest delivery. (covers FR-003)
- **AC-5**: A failed digest send is not counted as sent and does not abort
  the run for other users; an unexpected exception outside the send
  propagates and aborts the run, with already-sent digests in that run
  remaining sent. (covers FR-007, FR-008)
- **AC-6**: A digest run creates no new notification row for the digest
  itself, sends no per-item immediate notification email, and emits no
  new-notification fan-out for the digest. (covers FR-001, FR-006)
- **AC-7**: The job key, daily 07:00 schedule, global scope, and other
  registration settings are unchanged; the preserved start and completion
  log lines report the successful-send count returned by delivery code;
  the job still passes its context session to delivery code. (covers
  FR-002, FR-007)
- **AC-8**: Tests through the job cover: opted-in user with unread items
  receives one email with expected content and unsubscribe link; opted-out
  user receives none; user with no unread included items receives none;
  `conversation_message` items remain excluded. (covers FR-010)
- **AC-9**: Tests also cover a failed send not being counted while other
  recipients are still attempted, and that the run creates no new
  notification row. (covers FR-008, FR-010)
- **AC-10**: The repo-wide guard passes on the migrated source with only
  the FR-009 allowlist categories present, and fails when a module outside
  the allowlist reads notification preference records or sends email for a
  user notification. (covers FR-009)
- **AC-11**: Existing digest and notification-preference tests pass
  (updated only for the delivery-code path), and delivery behaviour for
  other notification types, including the `conversation_message`
  no-immediate-email rule, is unchanged. (covers FR-006, FR-010)
- **AC-12**: The architecture documentation records the digest as a
  direct delivery-code invocation by the job that creates no notification
  row, without claiming the digest publishes `notifications.requested`.
  (covers FR-011)

## Edge Cases

- More unread included notifications than the limit: only the newest 50
  are listed, as today; the remainder stay unread for a later run.
- A recipient whose only unread notifications are excluded types: no
  email is sent and no unsubscribe token is created or looked up for that
  recipient in that run, as today.
- Unread item with no body: the item is still listed by title, as today.
- Send operation reports failure for one recipient: that recipient is not
  counted, the run continues with the remaining recipients, and no new
  audit or policy handling is added in this change.
- Unexpected error mid-run (selection, item, or unsubscribe resolution):
  the run aborts as today; digests already sent remain sent and are not
  re-sent within the run.
- No opted-in users, or no eligible recipients: the run completes with a
  sent count of zero, logged as today.
- Digest preference changed after a run starts: selection uses the
  opted-in set read at run start, exactly as today.
- A new module reading preference records or sending a user-notification
  email outside the allowlist: the guard fails, naming that module.

## Out of Scope

- The general failed-send policy for non-notification email senders, owned
  by separate work: account emails (verification, password reset) and the
  invitation email to an unregistered invitee keep their current sending
  and failure handling and are allowlisted by the guard, not migrated.
- Publishing a `notifications.requested` request for the digest, creating
  a notification row for the digest email, or sending per-item immediate
  emails for digest items.
- Changing digest recipient selection, the exclusion set, the item limit,
  the digest email template or content shape, the unsubscribe handling, or
  the job registration contract.
- Changing delivery behaviour for any other notification type, including
  the per-type no-immediate-email rule for `conversation_message`.
- Any schema change or migration.

## Clarifications
- Q: Entry point — does the job publish a `notifications.requested` request per digest recipient, or call notification delivery code directly, and what happens to notification rows either way? -> A: Direct invocation of a delivery-code digest operation with the job's session (chosen by agent). Publishing per recipient was rejected: the published-request delivery path creates one in-app notification row per recipient and sends a single-notification immediate email with that notification's content, whereas the digest sends no row today and sends one aggregate email listing all included items with an all-types unsubscribe link; it also resolves per-type channels, while digest eligibility is the sentinel digest opt-in, and it requires a single workspace while the digest is global with items across workspaces. Routing through publication would therefore change behaviour on every axis. The chosen direct call creates no new row (explicitly satisfying the no-new-row condition), sends no per-item immediate email, and centralises selection, exclusion, limit, unsubscribe-url resolution, sending, and counting in delivery code; the rejected alternative and its row consequence are recorded here and in FR-001/FR-006.
- Q: Which current digest behaviours are preserved, and does the job keep any of them itself? -> A: All of them, moved into delivery code: selection by digest-enabled sentinel rows for active users with an email address; unread items newest-first capped at 50 with the existing exclusion set (including `conversation_message`); skip when no unread included items, with no unsubscribe lookup for skipped recipients; one aggregate email carrying each item's title and body plus the existing working all-types unsubscribe link; the preserved start/completion sent-count log lines; the job's session passed into delivery code, with the unsubscribe-token get-or-create committing on that session as today; and the unchanged job contract (same key, daily 07:00 schedule, global scope, registration settings). The job keeps none of the selection, exclusion, limit, unsubscribe, channel/opt-in, or send logic itself. (chosen by agent)
- Q: How are failures handled — is every per-user failure isolated, or does an unexpected error still abort the run? -> A: Only a failed send is isolated: when the send operation reports failure, that recipient is not counted and the run continues with the others, and no new audit or general failed-send policy is added here. An unexpected exception outside the send (selection, item, or unsubscribe resolution) propagates and aborts the run exactly as today, so programming errors stay visible as a failed run instead of being silently skipped per user; digests already sent in that run remain sent. (chosen by agent)
- Q: What exactly does the repo-wide guard allow, and how must it work? -> A: After this migration the only preference-record readers in the API source are delivery code and the preference-record definition itself (verified by inventory: preference routes already go through delivery code, and the remaining direct readers are the digest job being migrated). Email sending for user notifications likewise lives only in delivery code plus the email sender implementation itself. The guard therefore allowlists exactly: delivery code; the email sender implementation; the invitation email to an unregistered invitee (not a user notification, verified at its call site); and the account-email senders — verification and password reset (verified non-notification senders, whose failed-send policy belongs to the separate general-policy work). It must be a source-scanning test in the normal suite, in the style of the existing guards, must fail on any new offender outside the allowlist (including in scheduled-job code), and must not flag the preference-record definition, preference-update request schemas, or service-mediated preference management. (chosen by agent)
- Q: Do per-type channel preferences gate the digest, and does anything else change for other notification types? -> A: No. Digest eligibility remains the sentinel digest opt-in alone, exactly as today; a recipient's per-type channels neither enable nor suppress the digest, and no per-type channel resolution is added to the digest path. Delivery for all other types is unchanged, including the `conversation_message` per-type rule (row per channel resolution, no immediate email, no email-failure audit) and its exclusion from the digest. (chosen by agent)
