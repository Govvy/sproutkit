# Feature Specification: Session persistence across reload

**Issue**: #1919  **Status**: Draft  **Areas**: area:web-app

## User Scenarios and Testing

### User Story 1 - Stay signed in across browser reload (Priority: P1)

A user signs in, navigates the site, then reloads the page seconds later while
their access token is still valid. They remain signed in on the same page and
are never asked to sign in again.

**Independent test**: sign in, wait a few seconds, reload. The app shows the
authenticated page, not the sign-in page, with no credential prompt.

**Acceptance scenarios**:
1. Given a user signed in seconds ago with a still-valid access token, When
   they reload any authenticated page, Then they stay authenticated on that
   page with no sign-in prompt.
2. Given a signed-in user on a deep page (e.g. a settings page), When they
   reload, Then they remain on that page authenticated instead of landing on
   the sign-in page.

### User Story 2 - Silent restore when the access token expired (Priority: P1)

A user returns after their short-lived access token expired but their
longer-lived server cookie session is still alive. The app silently obtains a
fresh access token and keeps them signed in.

**Independent test**: sign in, let the access token expire while the cookie
session stays alive, reload. The app becomes authenticated without a sign-in
prompt and issues exactly one silent refresh request.

**Acceptance scenarios**:
1. Given the in-memory access token is expired but the cookie session is
   alive, When the app boots, Then it performs a silent refresh and the user
   is authenticated.
2. Given several data requests boot at once with an expired token, When the
   app restores the session, Then only one refresh exchange is sent for all
   of them.

### User Story 3 - Clean sign-out when the session is truly dead (Priority: P2)

A visitor with no session, or a user whose cookie session expired or was
revoked, is taken to the sign-in page exactly once without refresh loops or
repeated network attempts within that boot.

**Independent test**: boot with no prior sign-in, and boot with a dead cookie
session. Both attempt exactly one silent refresh, receive a rejection, and
show sign-in once with no further refresh attempts in that boot. A boot whose
local storage was cleared while the cookie session is still valid also
attempts exactly one silent refresh and restores the session (see
Clarifications).

**Acceptance scenarios**:
1. Given a visitor who never signed in on this browser, When they load the
   app, Then they see the sign-in page after exactly one failed refresh
   attempt and no further refresh attempts in that boot.
2. Given a cookie session that the server rejects (expired or revoked), When
   the app boots, Then it redirects to the sign-in page once and makes no
   further refresh attempts in that boot.
3. Given a still-valid cookie session but no local signed-in marker (local
   storage cleared or evicted), When the app boots, Then it attempts exactly
   one silent refresh and the user is authenticated without a credential
   prompt.

## Requirements

- **FR-001**: The app MUST keep a user authenticated across a page reload
  while their session is still valid, without asking for credentials again.
- **FR-002**: The app MUST attempt a single silent refresh on boot when there
  is no in-memory access token, before declaring the user signed out. The
  attempt MUST NOT depend on any local storage marker.
- **FR-003**: The app MUST honor the access token expiry claim when deciding
  whether the token is expired, allowing a small clock-skew tolerance; a
  still-valid token MUST NOT be treated as expired and an expired token MUST
  be refreshed before use.
- **FR-004**: The app MUST attempt exactly one silent refresh on boot when
  there is no in-memory access token, regardless of local storage state. The
  absence of a local signed-in marker MUST NOT skip the refresh: the HttpOnly
  cookie is invisible to the page, so only the server can say whether a
  session is live. A boot with no live cookie session therefore sends one
  refresh request, receives a rejection, and shows sign-in.
- **FR-005**: The app MUST send at most one refresh exchange for concurrent
  boot-time callers (authentication check plus in-flight data retries),
  sharing the result among them.
- **FR-006**: The app MUST transition to signed-out exactly once when the
  silent refresh fails, redirecting to the sign-in page without retry loops.
- **FR-007**: Sign-out MUST be reliable (pinned per plan-check PC2-02): the
  logout action MUST await the `POST /auth/logout` server revocation. On
  failure it MUST return `{success: false}` and MUST NOT clear the local
  session state (`clearForUser`) or redirect to sign-in (no retry in the
  logout action). On success it clears the local state and redirects as
  before. After a completed sign-out, a later boot MUST NOT restore the
  ended session; its single refresh attempt is rejected by the server and
  the user stays on the sign-in page.
- **FR-008**: The silent refresh MUST resolve within a bounded time so boot
  always settles to either authenticated or sign-in, never an indefinite
  loading state.

## Acceptance Criteria

- **AC-1**: Sign in, reload within seconds with a still-valid access token:
  the user stays authenticated on the same page with no sign-in prompt
  (covers FR-001).
- **AC-2**: Reload with no in-memory token but a live cookie session: the
  app sends exactly one silent refresh and the user is authenticated (covers
  FR-002, FR-005).
- **AC-3**: A token whose expiry claim is in the future (beyond the skew
  tolerance) is treated as valid and sent as-is; a token whose expiry claim
  has passed is refreshed before use (covers FR-003).
- **AC-4**: Boot with no local signed-in marker (e.g. local storage cleared)
  but a still-valid refresh cookie sends exactly one silent refresh and
  authenticates without a credential prompt; boot with no live cookie
  session sends exactly one refresh, is rejected, and shows the sign-in page
  (covers FR-004).
- **AC-5**: Three or more simultaneous authenticated requests during boot
  with an expired token produce exactly one refresh network request
  (covers FR-005).
- **AC-6**: Boot with a server-rejected cookie session redirects to the
  sign-in page exactly once, with no repeated refresh requests afterward
  in that boot (covers FR-006).
- **AC-7**: After explicit sign-out completes (server revocation done), a
  subsequent boot does not restore the ended session: its single refresh
  attempt is rejected and the user stays on the sign-in page. If the
  revocation POST fails, sign-out returns `{success: false}` without
  clearing local session state or redirecting (covers FR-007).
- **AC-8**: A stalled refresh network request still settles boot to either
  authenticated or sign-in within the documented bound (covers FR-008).

## Edge Cases

- Token expiry arrives mid-session: an in-flight request that fails with
  unauthorized retries once after a refresh; a server reply stating the
  session is revoked signs out immediately with no refresh attempt.
- Unparseable access token: expiry cannot be determined, so the token is
  sent and the server decides (no client-side logout on parse failure).
- Clock skew between client and server: a small tolerance avoids treating a
  just-issued token as expired.
- Storage blocked, partitioned, cleared, or evicted (e.g. sandboxed iframe,
  private mode, clearing local storage alone): no local marker gates the
  boot, so a still-valid cookie restores the session; if storage itself
  throws, the app must not crash or loop.
- Logged-out boot: every such load sends one `POST /auth/refresh` and the
  browser logs a 401 console error. This is accepted (see FR-004); when no
  cookie is sent the request does not charge the auth rate limiter.
- Cookie not sent (third-party blocking, Secure flag over plain http,
  cross-origin without credentials, proxy stripping): the silent refresh
  fails and the app follows the dead-session path once.
- Sign-out races a refresh already in flight: the in-flight success must not
  resurrect the ended session.
- Sign-out request fails: without a local marker to hide it, a failed server
  revocation leaves a live cookie that the next boot would restore, silently
  undoing the sign-out. Sign-out therefore awaits the revocation and, on
  failure, returns `{success: false}` without clearing local state or
  redirecting (FR-007).
- Multiple tabs refreshing at once: only one exchange wins; losing tabs must
  not be misread as a token-theft attack by this fix (grace-period behavior
  for sibling tabs stays out of scope).

## Out of Scope

- Changing access or refresh token lifetimes or rotation policy on the
  server.
- Changing where tokens are stored (memory vs persistent storage, cookie
  vs header transport).
- Sibling-tab sign-in continuity after rotation (grace period).
- Stale-logout and revoked-session messaging details beyond the single
  redirect covered here.
- Cookie opt-in transport variants and header-based session flows.
- Token-replay compromise detection and revocation messaging.
- End-to-end test helpers for session routes (updating the existing mocked
  session so it follows the no-marker boot is in scope as a test fix).
- Suppressing the logged-out boot's 401 console error, or changing the
  backend refresh endpoint / rate-limiter behavior.

## Clarifications

- Decision (owner, kinged007, 2026-12-08 comment on this issue): AC-4 and
  FR-004 as first written conflicted with a tested reference fix and are
  superseded by FR-004/FR-002 above. Evidence in that comment: with a valid
  refresh cookie but local storage cleared, boot sent no refresh and landed
  on sign-in; always attempting the refresh in `ensureSession()` and
  removing the `tf_has_session` marker and its helpers kept the session,
  with web typecheck, unit tests, and build passing. Accepted consequences:
  every logged-out load sends one `POST /auth/refresh` returning 401 (a
  console error that does not charge the auth rate limiter when no cookie is
  sent), and sign-out must be reliable before the marker is removed so a
  failed revocation cannot be silently undone by the next boot (FR-007).
  The rest of the original scope stands: reload seconds after sign-in must
  not drop the session, expiry handling must honor the token expiry claim,
  and the related narrower issues above stay out of scope.
