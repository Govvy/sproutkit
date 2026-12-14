# Feature Specification: Identities API for SSO account linking and unlinking

**Issue**: #1867  **Status**: Clarified  **Areas**: area:api-http, area:api-domain  **Milestone**: 02 - Auth & Account Security

## User Scenarios and Testing

### User Story 1 - Signed-in user links more provider accounts (Priority: P1)

A user who is already signed in starts a link flow for a provider, authorizes at that provider, and returns with that provider account attached to the existing signed-in account. The link flow does not create a second user, does not sign the user in as a different account, and does not issue new session tokens for the linked identity. A user can link two accounts of the same provider and one account of a second provider.

**Independent test**: Sign in, mint a link token, complete a provider authorization carrying that token, and confirm the identity is attached to the signed-in user, the user count is unchanged, and no new session tokens were issued. Repeat for a second account of the same provider and one of another provider.

**Acceptance scenarios**:

1. Given a signed-in user, When a link flow completes for a provider account not linked anywhere, Then that identity is linked to the signed-in user and no new user and no new session tokens are created.
2. Given a signed-in user, When link flows complete for two accounts of the same provider and one account of another provider, Then all three identities are linked to that one user.
3. Given an identity already linked to the same user, When a link flow completes for it again, Then the outcome is success with no duplicate link.
4. Given an identity already linked to a different user, When a link flow tries to attach it, Then the flow fails with a clear already-linked error and the existing link is unchanged.

### User Story 2 - Signed-in user lists linked identities (Priority: P1)

A signed-in user can list their own linked identities. Each entry shows its provider, the email the provider reported when the identity was linked, and when it was linked. Entries are returned in a stable order. Another user's identities are never shown.

**Independent test**: Link identities in a known order, request the list, and confirm only the caller's identities appear, in the same order on repeated requests, each with provider, email, and linked date.

**Acceptance scenarios**:

1. Given a user with linked identities, When the list is requested, Then each of that user's identities is returned with provider, reported email, and linked date, with no other user's identities.
2. Given identities linked at the same timestamp, When the list is requested repeatedly, Then the order is identical every time.
3. Given a user with no linked identities, When the list is requested, Then an empty list is returned.

### User Story 3 - User unlinks an identity but never the last sign-in method (Priority: P1)

A signed-in user can unlink one of their identities while another sign-in method remains. The system refuses to unlink when doing so would leave the user with no way to sign in. A password counts as a remaining sign-in method only when the user has a password and password sign-in is enabled for the deployment.

**Independent test**: With two identities linked and no password, unlink one and confirm success; then try to unlink the last and confirm refusal. Repeat the last-unlink refusal with password sign-in disabled even though a password exists, and confirm success when a password exists and password sign-in is enabled.

**Acceptance scenarios**:

1. Given a user with two linked identities and no password, When one identity is unlinked, Then it is removed and sign-in through the remaining identity still works.
2. Given a user whose only sign-in method is one linked identity (no password, or password sign-in disabled), When that identity is unlinked, Then the unlink is refused with a clear must-keep-a-sign-in-method error and the identity remains linked.
3. Given a user with a password and password sign-in enabled, When their only linked identity is unlinked, Then the unlink succeeds.
4. Given an identity belonging to a different user, When the caller tries to unlink it, Then the unlink fails as not found for that caller and the other user's link is unchanged.

### User Story 4 - Identity routes are session-only and link tokens are single-use (Priority: P1)

Every identity route requires an interactive signed-in session. An API key is refused on every identity route, and an unauthenticated caller is refused. A link token is a short-lived, single-use ticket: it is consumed when the link authorization starts, cannot be replayed, and stops working after a short expiry.

**Independent test**: Present an API key to each identity route and confirm refusal; present no credentials and confirm refusal. Mint a link token, complete the authorization start, and confirm a second use of the same token is refused; mint another and confirm it is refused after expiry.

**Acceptance scenarios**:

1. Given an API key, When any identity route (list, mint link token, unlink) is called, Then the call is refused with 401 or 403.
2. Given no credentials, When any identity route is called, Then the call is refused with 401 or 403.
3. Given a minted link token, When it is presented to start a link authorization a second time, Then the second presentation is refused as invalid or expired.
4. Given a minted link token past its expiry, When it is presented to start a link authorization, Then it is refused as invalid or expired and no identity is linked.

### User Story 5 - Link and unlink are audited, and account deletion removes identities (Priority: P1)

Linking and unlinking write audit events naming the provider. Deleting an account — by the user or by a superuser — removes all of that account's linked identities, including in the SQLite test database setup where foreign-key cascades are not enforced, so a freed identity can be linked again afterwards.

**Independent test**: Link and unlink an identity and confirm one audit event of each kind. Delete the account through both deletion paths and confirm no identity rows for that user remain in the test database.

**Acceptance scenarios**:

1. Given a completed link, Then an audit event records that the identity was linked, naming the provider.
2. Given a completed unlink, Then an audit event records that the identity was unlinked, naming the provider.
3. Given a user with linked identities, When the account is deleted (either deletion path), Then no linked identities for that user remain.
4. Given an identity freed by account deletion, When it is linked to a new account, Then the link succeeds instead of failing as already linked.

## Requirements

### Link flow

- **FR-001**: An authenticated session MUST be able to mint a link token. The token MUST be single-use and MUST expire after a short TTL; presenting a consumed, unknown, or expired token MUST be refused without linking anything.
- **FR-002**: Starting provider authorization with a valid link token MUST bind the link target server-side to the user who minted the token, and MUST consume the token at that point. The provider authorization flow stays browser-bound by the state cookie provided by #1864.
- **FR-003**: When a link authorization completes, the returned identity MUST be attached to the user recorded at authorization start. The link path MUST NOT use email-based account lookup or auto-linking, MUST NOT create a new user, and MUST NOT issue session tokens or sign anyone in. The link outcome is reported to the already-authenticated browser as a one-time-code exchange that returns the linked outcome and provider, carrying no tokens.
- **FR-004**: The email reported by the provider at link time MUST be stored on the link as a display snapshot. It MUST NOT be used as an identity key, MUST NOT change the user's own email, and rows linked before this change have no stored email (empty is shown).

### List and unlink

- **FR-005**: The list route MUST return only the caller's identities, each with its id, provider, stored email, and linked date, in a stable order (linked date with a unique tiebreaker). A user with no identities gets an empty list.
- **FR-006**: The unlink route MUST remove only an identity owned by the caller. An identity owned by another user MUST fail as not found for the caller, without changing that link.
- **FR-007**: Unlink MUST be refused when it would leave the user with no sign-in method. A password counts as a remaining sign-in method only when the user has a password hash AND password sign-in is enabled in settings. With at least one other identity remaining, unlink MUST succeed regardless of password state.
- **FR-008**: A malformed identity id MUST NOT produce a server error; it follows the repository's invalid-id status convention.

### Boundaries, audit, deletion

- **FR-009**: Every identity route (list, mint link token, unlink) MUST require an interactive session. API keys MUST be refused (403 by the session gate, 401 when unauthenticated), and no identity data or change may result.
- **FR-010**: Linking an identity already linked to a different user MUST fail with a clear already-linked error. The existing link MUST NOT be moved or stolen, and no audit link event is written for the failed attempt.
- **FR-011**: A completed link MUST write an audit event, and a completed unlink MUST write an audit event. Each event MUST name the user and the provider; it MUST NOT include the provider subject or the stored email.
- **FR-012**: Deleting an account through either the self-service path or the superuser path MUST explicitly remove the user's identity rows, without relying on database foreign-key cascades, so the behaviour holds in the SQLite test database setup.
- **FR-013**: Errors on identity routes MUST use the repository's standard error body with a stable snake_case code. New codes MUST be documented in the repository's error-code reference.

## Acceptance Criteria

- **AC-1**: A user can link two accounts of the same provider and one account of another provider; the link flow creates no second user and issues no new session tokens. (covers FR-001, FR-002, FR-003)
- **AC-2**: A user can unlink an identity while another sign-in method remains, and cannot unlink the last one — including when password sign-in is disabled, even if a password hash exists; unlinking the sole identity succeeds when a password exists and password sign-in is enabled. (covers FR-006, FR-007)
- **AC-3**: An API key gets 401/403 on every identity route (list, mint link token, unlink), and an unauthenticated caller is refused. (covers FR-009)
- **AC-4**: Linking an identity already linked to a different user fails with a clear already-linked error and leaves the existing link unchanged; re-linking one's own identity succeeds without a duplicate. (covers FR-003, FR-010)
- **AC-5**: Link and unlink each write an audit event naming the user and provider, without subject or email. (covers FR-011)
- **AC-6**: Deleting an account through either deletion path removes its identities in the test database setup, and a freed identity can be linked again. (covers FR-012)
- **AC-7**: The list shows only the caller's identities (provider, stored email, linked date) in a stable order, and an empty list when none are linked. (covers FR-004, FR-005)
- **AC-8**: A link token is single-use and short-lived: replay after use and use after expiry are both refused, and a refused token links nothing. (covers FR-001, FR-002)
- **AC-9**: Unlinking another user's identity fails as not found for the caller, and a malformed identity id never produces a 500. (covers FR-006, FR-008)

## Edge Cases

- Concurrent link completions for an identity already linked elsewhere: exactly one link wins; the loser gets the clear already-linked error, not a server error.
- The provider authorization is abandoned after the link token is consumed at authorization start: the token is gone and the user mints a new one; no identity is linked.
- A link flow completes after the target user was deleted or deactivated between authorization start and callback: no link is created and no new user appears.
- Identities linked before the stored-email change exist with no email: they still list, still sign in by subject, and can be unlinked.
- Password sign-in is disabled while the user has two identities: one unlink succeeds; unlinking the last is refused even though a password hash is stored.
- The same provider account is linked, unlinked, then linked again: the second link succeeds and writes a fresh link audit event.

## Out of Scope

- The "Connected accounts" profile card and all web UI (sibling #1871); this issue is the backend API only.
- The verified-email auto-link policy and pre-hijack closing (#1863) and the nonce/state-cookie hardening (#1864). This issue builds on their landed surfaces and does not restate or weaken them; in particular, the link path never falls back to email lookup.
- Per-provider org restrictions, allow-signup, and claim support (#1868).
- Changing the user's own email address from a provider-reported email, and backfilling stored email for identities linked before this change.
- SAML, SCIM, and workspace-level SSO enforcement (epic out of scope).

## Clarifications

- Q: What are the link token's lifetime and single-use semantics? -> A: Single-use, consumed when the link authorization starts (not at callback completion), with the same short 300-second server-side cache TTL as the existing OAuth state and one-time codes. An abandoned authorization burns the token; the user mints a new one. (chosen by agent)
- Q: What is the exact route surface? -> A: Under the existing OAuth prefix: mint `POST /api/v1/auth/oauth/identities/link-token`, list `GET /api/v1/auth/oauth/identities`, unlink `DELETE /api/v1/auth/oauth/identities/{id}`, and start a link with `GET /api/v1/auth/oauth/{provider}/authorize?link=<token>`. The issue's shorthand names omit the existing prefix. (chosen by agent)
- Q: What exactly counts as "the last sign-in method" for the unlink guard? -> A: After the unlink, a sign-in method remains only if another identity stays linked, or the user has a password hash AND password sign-in is enabled. A stored password hash alone does not count when password sign-in is disabled. (chosen by agent)
- Q: How does the completed link branch interact with #1863 (verified-email auto-link) and #1864 (state cookie)? -> A: #1863 and #1864 land before this builds. The link branch is decided solely by the server-side state entry recording the link target user; it is browser-bound by the #1864 state cookie; it never reaches email-based auto-link lookup. The stored email is a display snapshot only. (orchestrator decision, recorded by agent)
- Q: Is re-linking an identity already linked to the same user an error or a success? -> A: Success without a duplicate link (idempotent), matching PR #39; only a link to a different user is an error. (chosen by agent)
- Dependency holding: classification is complete (size:m, risk:high) but `blocked` stays until #1863 and #1864 merge; removing it is the orchestrator's step, not this spec's. (chosen by agent)

## Assumptions

- PR #39 is the reference implementation for the link-token, list, unlink, and audit behaviour. Its route prefix, audit action names, and idempotent re-link behaviour are carried over unless current conventions require a change (session-only gate instead of the older current-user dependency).
- The one-time-code exchange gains a non-token "linked" outcome so the already-authenticated browser can learn the link finished; the frontend that consumes it is #1871.
- Minting a link token is a cross-site-forgeable session action and keeps PR #39's CSRF check on the mint route; the unlink route follows the existing session-only DELETE pattern.
