# Feature Specification: Route conversation messages through notifications.requested with per-type rule

**Issue**: #2014  **Status**: Clarified  **Areas**: api-events

## User Scenarios and Testing

### User Story 1 - Conversation recipients get an in-app pointer and never an immediate email (Priority: P1)

A participant in a conversation receives an in-app notification pointer for a new message, according to their channel preference for this notification type. No recipient of a conversation message receives an immediate email for that message, whatever their channel, because conversation activity is surfaced in the app instead.

**Independent test**: Publish a conversation-message delivery request for recipients with each channel preference (`off`, `in-app`, `email`, and no preference row) and confirm the rows created and emails sent for each.

**Acceptance scenarios**:

1. Given a recipient whose channel for this type is `off`, When the published request is delivered, Then no row is created and no email is sent.
2. Given a recipient whose channel is `in-app` or who has no preference row for this type, When the published request is delivered, Then exactly one row is created and no email is sent.
3. Given a recipient whose channel is `email`, When the published request is delivered, Then exactly one row is created, no immediate email is sent, and no email-failure audit is recorded for this type.

### User Story 2 - The same recipients are selected as today (Priority: P1)

When a conversation message arrives, the same participants are notified as before the migration: the sender is excluded only when the sender is a user, and malformed or missing participant data publishes nothing. Whether a selected recipient ultimately receives a row is decided by delivery-time channel resolution, not by the conversation handler.

**Independent test**: Drive the conversation-message handler with user-sender, non-user-sender, malformed-participant, and empty-participant payloads and confirm which recipients the single published request names.

**Acceptance scenarios**:

1. Given a message from a user sender who is also a participant, When the handler runs, Then the published request names every selected participant except the sender.
2. Given a message from a non-user sender who is also a participant, When the handler runs, Then the published request names every selected participant including the sender.
3. Given a missing, malformed, or empty participant list, or a missing workspace or conversation, When the handler runs, Then nothing is published.

### User Story 3 - Redelivery never duplicates a row or sends an email (Priority: P2)

Redelivering the conversation event republishes the same delivery request and is deduped per recipient. Redelivering the delivery request itself creates no duplicate row and never sends an email for this type.

**Independent test**: Deliver the same request twice, and handle the same conversation event twice, for recipients on each channel, and confirm one row per recipient and no email.

**Acceptance scenarios**:

1. Given a delivered request, When the same request is redelivered, Then no second row is created for any recipient and no email is sent.
2. Given a conversation event handled successfully, When the same event is redelivered, Then the republished request carries the same idempotency key and creates no duplicate row.

## Requirements

- **FR-001**: The conversation-message handler MUST be migrated onto the single published delivery request: it MUST publish exactly one `notifications.requested` request per handled message event, naming the selected recipients, with type `conversation_message` and the workspace as the top-level workspace. It MUST NOT read per-type notification preferences, MUST NOT drop recipients by preference itself, and MUST NOT create notification rows directly.
- **FR-002**: Recipient selection MUST be preserved exactly as today: the participant list is accepted only when present and well-formed (a list of non-empty, unpadded string ids, deduplicated in order); a missing, malformed, or empty list, or a missing workspace or conversation id, publishes nothing. The sender is excluded only when the sender type is `user` (the default when absent); a non-user sender who is a participant remains selected. If no recipient remains after sender exclusion, nothing is published. Preference-based exclusion MUST NOT happen in the handler: recipients whose channel is `off` are still named in the published request and are dropped at delivery time.
- **FR-003**: The published request MUST preserve today's derivation: title from the payload title, falling back to the workspace name, falling back to `New message`; body from the payload body preview, defaulting to empty text; correlation carried from the inbound event; and `source_event_id` set to the inbound event id. Metadata MUST carry exactly workspace id, workspace name (defaulting to `workspace`), conversation id, message id, sender id, and sender name (defaulting to `Someone`), as today.
- **FR-004**: The single request MUST be published only after recipient selection and title/body/metadata derivation for that event are complete, with no database session for that selection still open. Publication MUST NOT depend on, or commit, any caller's transaction.
- **FR-005**: The no-immediate-email rule for `conversation_message` MUST be an explicit per-type rule in the delivery code: a named delivery-side set of types that never receive immediate email, held with the other delivery type exclusions and separate from the type registry. The registry's shape and the types listing (key-and-label entries only) MUST NOT change to carry this rule, and delivery MUST NOT consult the registry listing for it. The rule MUST apply to the published request itself, so any producer of this type gets the same policy. Channel resolution at delivery time is otherwise unchanged: `off` delivers nothing, and `in-app` or no preference row delivers the row only. For this type, the `email` channel delivers the row only.
- **FR-006**: For `conversation_message`, no immediate email MUST be attempted in any delivery branch — neither on first delivery nor on the existing-row redelivery path — regardless of the recipient's channel at delivery time. Because no email is attempted for this type, no email-failure audit MUST be recorded for it in any branch, including recipients with a missing user row or no stored address. Delivery behaviour for all other types MUST NOT change.
- **FR-007**: Digest behaviour MUST be preserved: `DIGEST_EXCLUDED_TYPES` is unchanged, `conversation_message` stays out of the daily digest, and this change does not route the digest through delivery.
- **FR-008**: Redelivery MUST be safe at both levels, reusing the existing per-recipient idempotency keyed by source event, recipient, workspace, and type. Redelivering the conversation event MUST republish with the same `source_event_id` as the inbound event, so delivery dedupes with no duplicate row. Redelivering the published request MUST create no second row, no repeated fan-out, and no email for this type. Channel resolution remains delivery-time per attempt: a recipient first attempted while `off` (no row) may receive the row on a later attempt after changing channel, still with no email; a recipient whose row already exists gains no new row or email on redelivery whatever their later channel, and a later `off` does not remove the existing row.
- **FR-009**: Tests MUST cover the per-type rule through the published request — `off` → no row and no email, `in-app` and no preference row → row and no email, `email` → row and no email and no email-failure audit, the existing-row redelivery branch, and redelivery dedup per recipient — and MUST cover recipient selection (user vs non-user sender, malformed participants) and the title fallback chain. Existing conversation notification tests MUST still pass, updated to the published-request path.

## Acceptance Criteria

- **AC-1**: Handling a conversation message publishes exactly one `notifications.requested` request for the selected recipients with type `conversation_message`; the handler no longer reads preferences or creates rows directly. (covers FR-001, FR-004)
- **AC-2**: A user sender who is a participant is excluded from the published recipients; a non-user sender who is a participant is included, as are all other selected participants. (covers FR-002)
- **AC-3**: A missing, malformed, or empty participant list, a missing workspace or conversation id, or an empty recipient set after sender exclusion publishes nothing. (covers FR-002)
- **AC-4**: The published request carries the workspace, the title fallback chain (payload title, then workspace name, then `New message`), the body preview defaulting to empty text, the inbound correlation, `source_event_id` equal to the inbound event id, and metadata with workspace id/name, conversation id, message id, sender id, and sender name (defaults `workspace` and `Someone` as today). (covers FR-003)
- **AC-5**: An `email`-channel recipient of `conversation_message` gets exactly one in-app row, no immediate email, and no email-failure audit. (covers FR-005, FR-006)
- **AC-6**: An `in-app` recipient, and a recipient with no preference row, gets exactly one row and no email. (covers FR-005)
- **AC-7**: An `off` recipient gets neither a row nor an email, with the exclusion decided at delivery time rather than in the handler. (covers FR-002, FR-005)
- **AC-8**: On redelivery of the published request where a row already exists, including for an `email`-channel recipient and including recipients with a missing user row or no stored address, there is no second row, no email, and no email-failure audit for this type; a recipient who changes channel to `email` between attempts still receives no email. (covers FR-006, FR-008)
- **AC-9**: Redelivering the conversation event republishes with the same `source_event_id` and creates no duplicate row for any recipient; redelivering the published request likewise creates no duplicate row. (covers FR-008)
- **AC-10**: The daily digest still excludes `conversation_message` and contains no conversation-message entries after this change. (covers FR-007)
- **AC-11**: Tests through the published request cover each channel outcome, the existing-row branch, redelivery dedup, recipient selection, and the title fallback; existing conversation notification tests pass on the published-request path. (covers FR-009)

## Edge Cases

- Participant list malformed (non-list, any non-string, empty, whitespace-only, or whitespace-padded item): nothing is published, as today; no coercion of bad ids.
- Title missing: the workspace name is used; workspace name also missing: `New message`. Body preview missing: empty body text.
- Message id absent from the payload: metadata carries it as absent/null, preserved as today.
- Preference changed between publication and first delivery attempt: the delivery-time channel applies, per the existing delivery contract.
- First attempt while `off`, later attempt after the recipient opts in: the row is created on the later attempt, with no email for this type.
- Row already exists, then the recipient changes to `off`: the existing row remains; no new row, email, or audit is produced.
- Crash after the row is stored: redelivery dedupes against the existing row; since no email is ever intended for this type, no email is lost by the dedupe.
- Simultaneous duplicate deliveries across replicas: the pre-existing accepted residual from the delivery contract applies to rows; email duplication is impossible for this type because no email is ever attempted.

## Out of Scope

- Routing the daily digest through delivery, or adding conversation messages to the digest (a follow-up change).
- Changing the type registry shape, the types listing, or preference validation.
- Any schema change or migration; idempotency reuses the existing stored-payload key.
- Changing the conversation producer payload, the live realtime fan-out for conversation messages, or any other message handler's recipient selection.
- Changing delivery behaviour for any notification type other than the no-immediate-email outcome for `conversation_message`.

## Clarifications

- Q: Where does the no-immediate-email rule for `conversation_message` live — in the type registry or in delivery code? -> A: In delivery code, as a named delivery-side set of types that never receive immediate email, held with the other delivery type exclusions. The registry holds label strings only and its types listing returns key-and-label entries only; extending that shape would change the listing contract shipped separately and force delivery to consult the registry, which it must not do. A delivery-side set is the minimal change with the same effect for every producer of this type. (chosen by agent)
- Q: Does the rule suppress email only on first delivery, or also on redelivery, and what happens to email-failure audits for this type? -> A: Both. No email is attempted for this type on first delivery or on the existing-row redelivery path, regardless of channel, so no email-failure audit is ever recorded for `conversation_message`. Channel resolution itself is unchanged: `off` still gets neither row nor email, `in-app` and no-preference still get the row. (chosen by agent)
- Q: Is recipient selection preserved exactly, and where does the `off` drop happen after migration? -> A: Selection is preserved exactly: the same participant sanitizer, the same missing/malformed/empty handling, and the sender excluded only for user senders (non-user senders notify all selected user participants including themselves when listed). Preference reads move out of the handler entirely: the handler publishes to the pre-preference recipient list, and delivery resolves channels including the `off` drop. (chosen by agent)
- Q: Where is the request published from, and what title/body/metadata/source values does it carry? -> A: One request per message event, published after selection and derivation complete with no selection session still open. Title falls back payload title → workspace name → `New message`; body is the body preview defaulting to empty; metadata carries workspace id/name (default `workspace`), conversation id, message id, sender id, and sender name (default `Someone`); `source_event_id` is the inbound event id and correlation is carried from the inbound event. (chosen by agent)
- Q: How do redelivery and the digest behave after migration? -> A: A redelivered conversation event republishes the same `source_event_id`, so delivery dedupes with no duplicate rows; a redelivered request likewise dedupes and never emails this type, even if the recipient's channel changed to `email` between attempts, because the type rule suppresses email regardless of channel. The digest exclusion set is unchanged and the digest is not routed through delivery in this change. (chosen by agent)
