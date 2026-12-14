# Feature Specification: Nonce and browser-bound state cookie for SSO flow

**Issue**: #1864  **Parent**: #1845  **Status**: Clarified  **Areas**: api-http, api-domain

## User Scenarios and Testing

### User Story 1 - SSO sign-in cannot be forged from another browser (Priority: P1)

A person signs in through an external identity provider. The authorization request carries a fresh per-attempt binding value, and the browser that started the sign-in receives a matching browser-bound cookie. The callback is accepted only when the same browser presents that cookie, so a sign-in link started in one browser cannot be completed by forcing another browser to visit the callback.

**Independent test**: Start a sign-in, observe the authorization redirect and the browser cookie, then visit the callback (a) with the issuing browser's cookie, (b) with no cookie, and (c) with a different cookie value. Observe which visits complete a login.

**Acceptance scenarios**:

1. Given a sign-in started in a browser, When the callback is visited with the cookie issued for that attempt, Then the callback proceeds as it does today.
2. Given a sign-in started in a browser, When the callback is visited with no browser-bound cookie, Then the callback is rejected with the standard invalid-state login error and no sign-in occurs.
3. Given a sign-in started in a browser, When the callback is visited with a non-matching browser-bound cookie, Then the callback is rejected with the standard invalid-state login error and no sign-in occurs.

### User Story 2 - A captured ID token cannot be replayed into another login (Priority: P1)

A person signs in through an identity provider that returns an ID token. The authorization request carries a fresh nonce for that attempt, and the callback accepts the ID token only when the nonce inside it matches the nonce issued for the attempt. A token issued for a different attempt, or one carrying no nonce, is refused.

**Independent test**: Start a sign-in, capture the issued nonce, then complete the callback with an ID token whose nonce matches, omits, or differs from the issued nonce. Observe which tokens complete a login.

**Acceptance scenarios**:

1. Given an ID token whose nonce matches the issued nonce, When the callback completes, Then the sign-in proceeds as it does today.
2. Given an ID token with no nonce, When the callback presents it, Then it is refused and no sign-in occurs.
3. Given an ID token with a different nonce, When the callback presents it, Then it is refused and no sign-in occurs.

### User Story 3 - Providers without an ID token sign in as before (Priority: P1)

A person signs in through a provider that returns no ID token (a pure OAuth2 provider). That flow keeps working: the nonce check does not apply because there is no ID token to check, while the browser-bound cookie check, the existing state check, and the existing proof-of-possession check on the authorization code all still apply.

**Independent test**: Complete a sign-in through a no-ID-token provider with the matching browser cookie, and confirm the login completes. Repeat with a missing cookie and confirm rejection.

**Acceptance scenarios**:

1. Given a no-ID-token provider and a matching browser cookie, When the callback completes, Then the sign-in completes.
2. Given a no-ID-token provider and no browser cookie, When the callback is visited, Then it is rejected with the standard invalid-state login error.

## Requirements

- **FR-001**: The authorization redirect MUST carry a fresh, unguessable nonce value generated per sign-in attempt.
- **FR-002**: When the provider returns an ID token, the callback MUST verify the token's nonce against the nonce issued for that attempt. A missing, mismatched, or non-string nonce claim MUST refuse the token.
- **FR-003**: The nonce check MUST apply only when an ID token is present in the token response. A provider returning no ID token MUST NOT be rejected for a missing nonce.
- **FR-004**: Starting a sign-in MUST set a browser-bound cookie for that attempt. The cookie MUST be HttpOnly (unreadable by page scripts), SameSite=Lax, Secure whenever the existing per-request secure-cookie derivation returns true for the request, scoped to the OAuth callback area rather than site-wide, and short-lived, expiring with the sign-in attempt.
- **FR-005**: The callback MUST require the browser-bound cookie and MUST compare it against the value issued for that attempt before any token exchange, account creation, or session issuance.
- **FR-006**: A missing or non-matching cookie MUST be rejected through the same login-error outcome already used for an invalid or expired sign-in state, with no new error page, status, or error code.
- **FR-007**: A nonce failure MUST be rejected through the existing refused-ID-token login-error outcome, with no sign-in, account creation, or token issuance.
- **FR-008**: The issued nonce and cookie value MUST each be single-use: after the first callback for an attempt, success or failure alike, replaying the same callback, code, state, or cookie MUST NOT complete another sign-in.
- **FR-009**: The browser-bound cookie MUST be cleared by the callback response so a completed or rejected attempt does not leave a reusable cookie in the browser.
- **FR-010**: A fully matching attempt MUST complete exactly as today, including the existing two-factor branch for enrolled users and the existing single-workspace join behaviour.
- **FR-011**: Expected and supplied nonce and cookie values MUST NOT be written to logs.
- **FR-012**: The automated sign-in test suite MUST contain a test for each rejection in FR-006 and FR-007, a test for the matching happy path, and a test proving the cookie is set at authorization with FR-004 attributes.

## Acceptance Criteria

- **AC-1**: The authorization response is a redirect whose URL carries a `nonce` parameter, and the same response sets the `oauth_state` cookie with HttpOnly, SameSite=Lax, the per-request Secure derivation, a path scoped to the OAuth callback area, and a short lifetime aligned with the sign-in attempt.
- **AC-2**: A callback whose ID token carries no nonce is rejected: no session, account, link, or token is created, and the browser lands on the standard login error for a refused ID token.
- **AC-3**: A callback whose ID token carries a nonce different from the issued nonce (including a non-string value) is rejected as in AC-2.
- **AC-4**: A callback with no `oauth_state` cookie is rejected with the standard invalid-or-expired-state login error, before any token exchange or account creation.
- **AC-5**: A callback with an `oauth_state` cookie value different from the value issued for the attempt is rejected as in AC-4.
- **AC-6**: A fully matching attempt completes sign-in unchanged, on both the standard branch and the two-factor branch; a no-ID-token provider completes on a matching attempt and is rejected on a missing cookie as in AC-4.
- **AC-7**: Replaying a consumed callback (same code, state, and cookie) is rejected, and the first callback response clears the `oauth_state` cookie.
- **AC-8**: The automated suite contains one named test per rejection AC-2 through AC-5, the AC-1 authorization attributes, and the AC-6 happy paths, and the suite is green.

## Edge Cases

- **Provider returns an ID token but omits the nonce**: rejected per AC-2 (fail closed).
- **Provider ignores the nonce parameter and returns a token minted for another attempt**: rejected per AC-3.
- **Two sign-in attempts started in the same browser (for example, two tabs)**: the second authorization overwrites the first attempt's cookie, so the first attempt's callback is rejected per AC-5 and the person restarts sign-in. One in-flight attempt per browser is the accepted v1 behaviour.
- **Plain-HTTP local development**: the Secure attribute follows the existing per-request derivation, so the cookie still stores over plain HTTP locally and is Secure on HTTPS requests.
- **Expired attempt**: after the attempt lifetime, both the server-side attempt record and the cookie are gone, and the callback fails as an invalid or expired state as it does today.
- **Callback that fails after the checks pass** (provider exchange failure, registration disabled, account gone): the attempt is still consumed and the cookie still cleared, per FR-008 and FR-009.
- **Non-browser clients**: a client that never starts the browser authorization leg cannot complete the browser callback leg; this flow is a browser redirect flow only, and token-side behaviour is unchanged.

## Out of Scope

- Frontend changes of any kind; the existing callback page and login error page are reused unchanged.
- Database schema, migrations, new settings, and new dependencies.
- Account linking and unlinking, provider configuration validation, callback rate limiting, and organization restrictions (siblings #1863, #1865, #1866, #1867, #1868 under parent #1845).
- Supporting multiple simultaneous in-flight attempts in one browser beyond the Edge Cases behaviour above.
- Trusting the reference named in the issue text; this is a fresh implementation on the existing sign-in patterns.

## Clarifications

- Q: How is a nonce or cookie failure presented to the person?
  A: No new error surface. Cookie and state failures reuse the existing invalid-or-expired-state login error; nonce failures reuse the existing refused-ID-token login error. (Carried from the November spec stage.)
- Q: Where is the nonce kept between authorization and callback?
  A: With the existing per-attempt server-side record for the attempt, alongside the values already kept there. The plan stage owns the exact shape. (Carried from the November spec stage.)
- Q: Which cookie attributes?
  A: The same conventions as the existing session cookie: HttpOnly, per-request Secure derivation, SameSite=Lax, short-lived, and cleared at the callback. (Carried from the November spec stage.)
- Q: What about providers returning no ID token?
  A: The nonce check applies only when an ID token is returned; the cookie check always applies. (Carried from the November spec stage.)

## Assumptions

- Failure UX reuses the existing allowlisted login-error redirects; no new error code is introduced.
- A conformant provider echoes the issued nonce in the ID token it returns for the attempt.
- A provider may ignore unknown authorization parameters; sending the nonce unconditionally follows the existing unconditional proof-of-possession parameter precedent.
- The later account-linking work (#1867) reuses the same per-attempt server-side record, so this attempt binding composes with it without a second mechanism.
