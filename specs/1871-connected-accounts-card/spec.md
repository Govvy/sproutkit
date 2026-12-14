# Feature Specification: Connected accounts card and identity cleanup

**Issue**: #1871  **Status**: Clarified  **Areas**: area:web-app, area:web-e2e, area:api-http  **Milestone**: 02 - Auth & Account Security

## User Scenarios and Testing

### User Story 1 - Signed-in user views connected accounts (Priority: P1)

A signed-in user who has linked provider accounts opens their own profile security page and sees each linked identity with its provider, the email the provider reported when it was linked, and the date it was linked. A user with no linked accounts sees a clear empty state and can still start linking.

**Independent test**: Seed the identities list with two entries (one with a reported email, one without) and confirm both rows render with provider, email-or-fallback, and linked date in server order. Then seed an empty list and confirm the empty state renders.

**Acceptance scenarios**:

1. Given a signed-in user with linked identities, When the profile security page loads, Then each identity is listed with provider, email, and linked date.
2. Given a signed-in user with no linked identities, When the page loads, Then an empty state is shown instead of an empty table.
3. Given the identities request is pending or failing, When the page loads, Then a loading indication is shown while pending and an error state with a retry action is shown on failure.

### User Story 2 - Signed-in user links a new provider account (Priority: P1)

A signed-in user chooses a configured provider on the connected accounts card, is sent to that provider to authorize, and returns to the profile security page with the new identity listed and a clear success indication. If the provider account is already linked to a different account, or the single-use link step has expired, the user returns to the same page with a clear failure message and their existing links unchanged.

**Independent test**: Drive the full browser round trip against mocked endpoints: mint, authorize redirect, provider callback, return, and confirm the user lands on the profile security page signed in as the same user with the new identity listed. Repeat with the already-linked outcome and confirm the failure message and unchanged list.

**Acceptance scenarios**:

1. Given a configured provider, When the user starts linking, Then a single-use link ticket is minted through a CSRF-protected request and the browser navigates to that provider's authorize address carrying the ticket.
2. Given a completed provider authorization, When the user returns, Then they land on the profile security page with a success indication naming the provider and the refreshed list includes the new identity.
3. Given the provider account is already linked to another account, When the user returns, Then the already-linked message is shown on the profile security page and the list is unchanged.
4. Given an expired or replayed link ticket, When authorization starts, Then the user returns to the profile security page with an invalid-or-expired message instead of being sent through the sign-in page.

### User Story 3 - Signed-in user unlinks a provider account (Priority: P1)

A signed-in user unlinks a connected account only after confirming the action. On success the row disappears. Unlinking the last remaining sign-in method is refused by the server with a clear message, the row stays, and no other failure removes the row optimistically either.

**Independent test**: With two identities listed, confirm unlink, observe the confirmed request and the row's removal. Then mock the last-method refusal and confirm the message is shown and the row remains.

**Acceptance scenarios**:

1. Given a listed identity, When the user chooses unlink, Then a confirmation dialog is shown and cancelling sends no request.
2. Given a confirmed unlink the server accepts, When the request completes, Then the row is removed and a success indication is shown.
3. Given unlinking the only sign-in method for a passwordless account, When the server refuses, Then the refusal message is shown and the row remains.
4. Given any other unlink failure, When the request fails, Then the server's message is shown and the row remains until a successful refresh says otherwise.

## Requirements

- **FR-001**: The profile security page MUST list the signed-in user's own linked identities, showing provider, reported email, and linked date for each, in the server's stable order, and MUST NOT show any other user's identities.
- **FR-002**: Where no email was reported for an identity, the card MUST show a localized "no email" fallback instead of a blank cell; where a provider is no longer in the deployment configuration, the card MUST show the raw provider identifier.
- **FR-003**: For each provider in the deployment configuration, the card MUST offer a link action that mints a single-use ticket via a CSRF-protected request and then navigates the browser to that provider's authorize address carrying the ticket.
- **FR-004**: After a successful link round trip, the user MUST land back on the profile security page with a success indication and a refreshed list including the new identity, still signed in as the same user with no session replacement.
- **FR-005**: Link failures (already linked to another account, invalid or expired ticket, other failures) MUST return the signed-in user to the profile security page showing the allowlisted failure message, with their existing links unchanged; sign-in failures for users who are not linking MUST keep returning to the sign-in page.
- **FR-006**: Unlinking MUST require explicit confirmation, MUST send the request only after confirmation, and MUST NOT remove the row before the server confirms success.
- **FR-007**: A refused unlink (last sign-in method) and any other unlink failure MUST surface the server's message and leave the row in place.
- **FR-008**: The card MUST show a loading indication while the list loads, an error state with retry when loading fails, and an empty state when no identities are linked.
- **FR-009**: When no providers are configured or the configuration cannot be loaded, the card MUST offer no link actions while list, empty, and error states keep working.
- **FR-010**: The card MUST appear only on the signed-in user's own profile security page and MUST NOT appear in another user's settings pages.
- **FR-011**: The pre-existing sign-in callback outcomes (token sign-in and two-factor challenge) MUST behave exactly as before.
- **FR-012**: All new user-visible text MUST go through the localisation catalogue with English entries.
- **FR-013**: Deleting an account MUST remove its identities; this behaviour already exists from the dependency and MUST be verified by its existing database tests, with new implementation work only if those tests fail on the current base.
- **FR-014**: The minted link ticket MUST be used only for the immediate navigation and MUST NOT be displayed or durably stored.

## Acceptance Criteria

- **AC-1**: Given a signed-in user with linked identities including one with no reported email, When the profile security page loads, Then each row shows provider (display name when configured, otherwise the raw identifier), the reported email or the localized no-email fallback, and the linked date, in server order. (covers FR-001, FR-002)
- **AC-2**: Given a signed-in user with no linked identities, When the page loads, Then an empty state is shown and link actions remain available for configured providers. (covers FR-008)
- **AC-3**: Given a configured provider, When the user starts linking, Then the mint request carries the CSRF header, the browser navigates to the provider authorize address with the single-use ticket, and the ticket is not displayed anywhere. (covers FR-003, FR-014)
- **AC-4**: Given a completed provider authorization, When the user returns, Then they land on the profile security page with a success indication naming the provider, the list includes the new identity, and the session is unchanged. (covers FR-004)
- **AC-5**: Given a provider account already linked to another account, When the user returns, Then the already-linked message is shown on the profile security page and the list is unchanged. (covers FR-005)
- **AC-6**: Given an expired or replayed link ticket, When authorization starts, Then the user returns to the profile security page with the invalid-or-expired message. (covers FR-005)
- **AC-7**: Given a listed identity, When the user chooses unlink and cancels the confirmation, Then no request is sent and the row remains. (covers FR-006)
- **AC-8**: Given a confirmed unlink the server accepts, When the request completes, Then the row is removed and a success indication is shown. (covers FR-006)
- **AC-9**: Given unlinking the last sign-in method, When the server refuses, Then the refusal message is shown and the row remains. (covers FR-007)
- **AC-10**: Given a failing unlink (non-refusal) or a failing list request, When the failure occurs, Then the server's message or an error state with retry is shown respectively, the row remains for unlink failures, and a retry after recovery succeeds. (covers FR-007, FR-008)
- **AC-11**: Given no providers are configured, When the page loads, Then no link actions are offered and list/empty states still render. (covers FR-009)
- **AC-12**: Given another user's settings security view, When it loads, Then no connected accounts card is shown and no identities are listed for that user. (covers FR-010)
- **AC-13**: Given a normal sign-in callback returning tokens or a two-factor challenge, When it completes, Then behaviour is unchanged from before this work. (covers FR-011)
- **AC-14**: Given the new card and dialogs render in English and in the pseudo-locale, When the e2e suite's missing-key guard runs, Then no missing-key errors are reported for the new text. (covers FR-012)
- **AC-15**: Given an account with linked identities is deleted (self-service and superuser paths), When deletion completes, Then its identities are gone and the identity can be linked again by a new account, as already proven by the dependency's database tests. (covers FR-013)

## Edge Cases

- Link button double-clicked: the mint action is disabled while pending, and a replayed ticket surfaces the invalid-or-expired message (AC-6).
- Session expires during the provider round trip: the single-use outcome is still consumed on return; the route guard sends the user to sign in, and the linked identity is visible in the list after signing back in.
- Two accounts of the same provider linked: both rows are listed independently (one row per identity, not per provider).
- Provider deconfigured after linking: the row remains, showing the raw provider identifier (AC-1).
- Configuration request fails: no link actions are offered, but the list still loads (AC-11).
- Unlink confirmed for a row already removed elsewhere: the server's not-found message is shown and the row remains until refresh (AC-10).
- Callback page remounts mid-exchange (dev double-mount, identity settling): the existing single-exchange latch must also cover the linked outcome so the code is not exchanged twice.

## Out of Scope

- Setting a password for passwordless accounts (the remediation the refusal message points to) — separate issue #1872.
- Binding the link ticket to the minting browser — separate hardening issue #2037; this design only requires the ticket not be displayed or durably stored, and isolates ticket handling so a later binding change stays local.
- A new settings tab or any navigation restructuring; the card lives on the existing security page.
- Showing the card in another user's (member editor) settings.
- Managing which providers are configured (deployment configuration, unchanged).
- Backend identity semantics (list order, link idempotency, unlink guard) beyond the link-failure return destination in FR-005.
- Review screenshots.

## Clarifications

- Q: Where does the card live — new settings tab or existing security page? -> A: A card on the signed-in user's existing profile security page, alongside sessions and two-factor settings. Identities are sign-in methods, and the self-service security page is where the request's own data belongs; the member editor for other users must not show it. (chosen by agent, settled by existing page structure)
- Q: Where do link failures return the user? -> A: To the profile security page with the allowlisted message. Signed-in users bounced through the sign-in page lose the message (the guard redirects them home), so the failure destination for the linking flow specifically must be the profile page; non-linking sign-in failures stay on the sign-in page. (chosen by agent)
- Q: What shows when an identity has no reported email or its provider is deconfigured? -> A: A localized no-email fallback text, and the raw provider identifier respectively. (chosen by agent)
- Q: Which providers get link actions? -> A: Exactly the providers in the deployment configuration used on the sign-in page; when none are configured or the configuration fails to load, no link actions are offered. (chosen by agent, settled by the sign-in page's existing source)
- Q: What implementation work remains for account-deletion cleanup? -> A: None expected. The dependency already deletes identities on both deletion paths and proves it with database tests; this issue verifies those tests still pass on the current base and adds code only if they fail. (chosen by agent, based on the dependency's landed tests)
