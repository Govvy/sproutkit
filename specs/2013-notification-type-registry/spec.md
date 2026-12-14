# Feature Specification: Register notification types once and list them from the API

**Issue**: #2013  **Status**: Clarified  **Areas**: api-events, api-http

## User Scenarios and Testing

### User Story 1 - A service declares a notification type once (Priority: P1)

A service adds a notification type by declaring its key and label once at import time of the module that declares it. The declared type is then listed by the API and can be stored in a member's notification preferences without editing any other list of types.

**Independent test**: Register a new type in-process, then confirm it appears in the types listing and that a preference write for it succeeds, with no other type list edited.

**Acceptance scenarios**:

1. Given a key and label that are not yet registered, When the type is registered, Then the key and label are added to the registry in declaration order.
2. Given a key and label that are already registered with the same label, When the same key and label are registered again, Then registration succeeds, the type is not duplicated, and its position does not change.
3. Given a key that is already registered with a different label, When the key is registered with a different label, Then registration raises an error of the `ValueError` family at registration time and the existing registration is unchanged.

### User Story 2 - A member's preferences list the registered types (Priority: P1)

An authenticated member can obtain the registered notification types as key-and-label entries in registration order, and can read and write preferences for the types that are registered.

**Independent test**: Request the types listing as an authenticated member and confirm the five current types are returned with their exact labels in order; then write a preference for a registered type and confirm it is stored.

**Acceptance scenarios**:

1. Given the five current types are registered, When an authenticated member requests the types listing, Then the response contains exactly those five entries, in registration order, each with only a key and a label.
2. Given a type that is not registered, When a member writes a channel preference for that type, Then the write is rejected as it is today.
3. Given a valid channel that is not allowed, When a member writes it for a registered type, Then the write is rejected as it is today.
4. Given an unauthenticated request, When the types listing is requested, Then it is refused and returns no types.
5. Given the current preferences, When they are read or written, Then the response keeps the existing shape with the per-type channel map and the digest setting.

### User Story 3 - Delivery of a notification is not changed by registration (Priority: P2)

Delivering a notification does not depend on whether its type is registered. A notification with an unregistered type is delivered as it is today; only preference writes check registration.

**Independent test**: Deliver a notification whose type is not registered and confirm it is delivered, while a preference write for the same type is rejected.

**Acceptance scenarios**:

1. Given a notification type that is not registered, When a notification of that type is delivered, Then delivery proceeds as it does today and is not refused for that reason.
2. Given a notification type that is not registered, When a preference write names that type, Then the write is rejected.

## Requirements

- **FR-001**: The system MUST provide a registration operation named `register_notification_type(key, label)` that adds a notification type to a single live registry held with the existing notification type constants and preference validation.
- **FR-002**: The registry MUST be consulted at call time by the types listing and by preference validation. It MUST NOT be a snapshot copied at import time, so a type registered later in the same process is listed and writable without any other change.
- **FR-003**: Registering the same key with the same label MUST succeed as a no-op: no duplicate entry is created and the entry keeps its position. Registering the same key with a different label MUST raise an error of the `ValueError` family at registration time.
- **FR-004**: Registration order MUST be declaration order and MUST remain stable. Re-registering an existing key and label MUST NOT move the entry.
- **FR-005**: A future service MUST register its types at import time in the module that declares them. No thread-safety or concurrency guarantee is required beyond this module-level declaration pattern.
- **FR-006**: The five current types MUST be declared through the registry exactly once, in this order, with these exact labels: `workspace_invitation` — "Workspace invitations"; `member_joined` — "New members"; `member_role_changed` — "Role changes"; `member_removed` — "Removed members"; `conversation_message` — "Conversation message". The first four labels MUST match the labels currently hard-coded in the web preferences UI exactly, so switching that UI to the API does not change displayed text. The label for `conversation_message` MUST be "Conversation message", the text the web UI currently produces for that type as a fallback.
- **FR-007**: Preference writes MUST validate the type against the registry. An unregistered type MUST be rejected with the same error behaviour as today, and an invalid channel MUST be rejected with the same error behaviour as today. A newly registered type MUST become writable by preference writes without editing a separate list of types.
- **FR-008**: Every preference-write route MUST apply the same registry validation through the single shared preference-write operation, including the route that writes preferences for another member. There MUST be one consultation point for type validation on preference writes.
- **FR-009**: Notification delivery MUST NOT consult the registry. Delivery of a notification whose type is not registered MUST proceed as it does today. This requirement applies to the whole delivery path; only preference writes are gated by the registry.
- **FR-010**: The `*` digest sentinel MUST NOT be registered, MUST NOT appear in the types listing, and MUST NOT be writable as a per-type channel. Digest handling MUST stay limited to the existing digest setting.
- **FR-011**: The system MUST provide `GET /notifications/types` on the existing notifications router. It MUST use the same authentication as the existing `GET /notifications/preferences` route: an authenticated session user, or an API-key principal that satisfies the same notification-read permission rule that route applies to API keys. An unauthenticated request MUST be refused.
- **FR-012**: `GET /notifications/types` MUST return a bare JSON array, following the existing response convention of that router, whose entries contain only `key` and `label`, in registration order.
- **FR-013**: `GET /notifications/types` MUST NOT be paginated and MUST NOT be scoped to a workspace. Registered types are global, and the listing result MUST NOT depend on a workspace. The existing API-key permission rule for that route family is unchanged; the handler itself takes no workspace input and does not filter by workspace.
- **FR-014**: The existing `GET` and `PUT /notifications/preferences` request and response shape MUST be unchanged: a `channels` map from type to channel and a `digest_enabled` setting.

## Acceptance Criteria

- **AC-1**: Registering the same key and label twice succeeds with no duplicate and no change of position, and registering the same key with a different label raises a `ValueError`-family error at registration time, leaving the original entry unchanged. (covers FR-001, FR-003, FR-004)
- **AC-2**: The registry contains exactly the five current types at startup, declared once each, in the order `workspace_invitation`, `member_joined`, `member_role_changed`, `member_removed`, `conversation_message`, with the exact labels required by FR-006. The `*` sentinel is absent from the registry and from the listing. (covers FR-006, FR-010)
- **AC-3**: A preference write for an unregistered type is rejected, a preference write with an invalid channel is rejected, and a preference write for a registered type succeeds. The same outcomes hold for the route that writes preferences for another member. (covers FR-007, FR-008)
- **AC-4**: An authenticated request to `GET /notifications/types` returns a bare JSON array of entries with only `key` and `label`, in registration order, matching AC-2. An unauthenticated request is refused. No pagination parameters are required or applied. (covers FR-011, FR-012, FR-013)
- **AC-5**: Delivering a notification whose type is not registered succeeds as it does today, while a preference write for the same unregistered type is rejected. (covers FR-009)
- **AC-6**: In a running process, registering a new throwaway type makes it appear in `GET /notifications/types` and makes it writable by preference writes, with no other list edited; registering the same key with a different label raises. (covers FR-001, FR-002, FR-003, FR-007)
- **AC-7**: A type registered by a future service at import time of its declaring module is listed and writable as in AC-6, without editing the five current declarations or any separate type list. (covers FR-005, FR-006)
- **AC-8**: Existing preference read and write responses keep the `channels` and `digest_enabled` shape, the digest setting continues to work, and the `*` sentinel is neither listed nor writable as a channel type. (covers FR-010, FR-014)

## Edge Cases

- Re-registering an existing key with the same label does not duplicate the entry, change its label, or move its position.
- A conflicting registration fails at registration (import) time and does not replace the existing label or add a second entry for the key.
- An empty types listing cannot occur at startup because the five current types are always declared; no special empty-listing behaviour is required.
- A preference write naming the `*` sentinel as a channel type is rejected as an unregistered type; digest changes go through the digest setting only.
- A registered type with no stored preference row uses the existing default channel behaviour, unchanged by this feature. Storing a preference for a newly registered type creates the row in the same way as for the current types.
- Concurrent registration is not required to be safe beyond the module-level declaration pattern stated in FR-005.

## Out of Scope

- Switching the web preferences UI to the API listing. That is a follow-up web change; this feature only requires the registered labels to match the text the web UI shows today.
- Changing the `GET` or `PUT /notifications/preferences` wire shape, channel names, digest behaviour, or default channel.
- Gating notification delivery on registration, or refusing delivery of unregistered types.
- Registering the `*` digest sentinel as a type, or listing it.
- Adding a workspace scope, pagination, filtering, or sorting to the types listing.
- Changing the permission model, the notification-read or notification-update permissions, or preference-write authorisation for another member.
- Any database migration. Registered types are declaration-time data; stored preferences already use free-form type strings.
- Registering types for future services beyond the registration operation and its stated import-time pattern. No future service is added by this feature.

## Clarifications

- Q: Is the registry a live list consulted by the listing and preference validation, or a snapshot taken at import time? -> A: Live registry. Registration adds to the list consulted at call time, so a type registered later in the process is listed and writable. No snapshot is taken. (chosen by agent)
- Q: What are the exact registered labels for the five current types, and is the `*` sentinel one of them? -> A: `workspace_invitation` is "Workspace invitations", `member_joined` is "New members", `member_role_changed` is "Role changes", `member_removed` is "Removed members", and `conversation_message` is "Conversation message". The first four match the current web hard-coded labels exactly; the fifth matches the current web fallback text for that type. The `*` sentinel is not registered or listed. (chosen by agent)
- Q: Where is the registry consulted — preference writes only, or also delivery? -> A: Preference writes only. Preference validation rejects unregistered types and invalid channels as today, through the one shared preference-write operation used by both the own-preferences route and the other-member route. Delivery does not consult the registry, and an unregistered type is still delivered as today. (chosen by agent)
- Q: What are the path, authentication, and response shape of the listing endpoint? -> A: `GET /notifications/types`, with the same authentication as `GET /notifications/preferences` (authenticated session user, or API-key principal satisfying the same notification-read rule). The response is a bare JSON array of entries containing only `key` and `label`, in registration order, with no pagination and no workspace scoping of the result. (chosen by agent)
- Q: Do existing preference shapes and the digest sentinel change? -> A: No. `GET` and `PUT /notifications/preferences` keep the `channels` map and `digest_enabled` setting. The `*` sentinel stays out of the registry and the listing, and is not writable as a channel type. (chosen by agent)
