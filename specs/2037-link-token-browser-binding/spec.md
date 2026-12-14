# Feature Specification: Bind the identity link token to the minting browser

**Issue**: #2037  **Status**: Clarified  **Areas**: api-http, api-domain

## User Scenarios and Testing

### User Story 1 - Account owner links a new identity in the same browser (Priority: P1)

A signed-in user starts linking a new external identity from the connected
accounts settings. The minting step binds the link token to that browser, and
the user continues in the same browser to approve at the provider. The
identity is linked to the signed-in user's account exactly as today.

**Independent test**: Mint a link token in one browser session and complete
the link step from that same browser within the token lifetime; the identity
ends up linked to the minting user and no session or sign-in tokens are
issued by the link flow.

**Acceptance scenarios**:

1. Given a signed-in user in browser A, When the user mints a link token and
   presents it to the link step from browser A within its lifetime, Then the
   flow proceeds to the provider as a link flow for that user.

### User Story 2 - A leaked link URL cannot be used from another browser (Priority: P1)

A link URL shown or copied to another person, another browser, or another
device must not let that other browser attach its own external identity to
the minting user's account — neither when a victim is tricked into opening
the crafted link, nor when an attacker directly presents the leaked token
from a browser they control.

**Independent test**: Mint a token in browser A. Present the same token to
the link step from browser B twice: once with no browser proof at all, and
once with browser proof belonging to a different mint. Both attempts fail
with the generic link failure, nothing is linked, and no code or session is
issued. Then present the token from browser A: it still succeeds.

**Acceptance scenarios**:

1. Given a token minted in browser A, When it is presented from browser B
   with no minting-browser proof, Then the generic link failure is shown,
   no identity is linked, and the token is not consumed by the failed
   attempt.
2. Given a token minted in browser A, When it is presented from browser B
   with proof from a different mint, Then the result is identical to
   scenario 1.
3. Given the failed attempts in scenarios 1-2, When the same token is then
   presented from browser A within its lifetime, Then the link flow proceeds
   (the failures did not burn the token).

### User Story 3 - Retry and refresh in the minting browser still works (Priority: P2)

The minting user refreshing the link step URL in the same browser, or simply
retrying after a failed cross-browser attempt, can still complete the link
within the token lifetime. Minting a second token in the same browser
supersedes the first for that browser.

**Independent test**: Mint two tokens in browser A. Presenting the first
fails with the generic link failure; presenting the second proceeds.

**Acceptance scenarios**:

1. Given two tokens minted in sequence in browser A, When the first is
   presented from browser A, Then it fails with the generic link failure
   (the browser proof now belongs to the second mint), and presenting the
   second token proceeds.

## Requirements

- **FR-001**: The minting step MUST bind each link token to the minting
  browser with a browser proof that page scripts cannot read, that is scoped
  so it is sent to the link step on the same API origin, and whose lifetime
  matches the link token lifetime.
- **FR-002**: The link step MUST require the browser proof matching the
  presented token. A missing or mismatching proof MUST fail the link
  attempt, link no identity, and issue no code or session.
- **FR-003**: A failed browser-proof check MUST NOT consume the token, so
  the minting browser can still use it within its lifetime. (The token is
  still single-use once a matching presentation succeeds.)
- **FR-004**: A successful browser-proof check MUST preserve the existing
  behaviour: the token is consumed exactly once at the link step, a replay
  of the same token fails, and the existing short token lifetime and expiry
  behaviour are unchanged.
- **FR-005**: Every failure at the minting-browser check MUST be
  indistinguishable from an unknown, expired, or already-used token: the
  same generic link failure presentation, with no signal revealing which
  check failed.
- **FR-006**: When several tokens are minted in the same browser, only the
  most recently minted token MUST be usable from that browser; earlier
  tokens fail the browser-proof check from that browser.
- **FR-007**: The ordinary sign-in flow (no link token presented) MUST be
  unaffected; the browser proof is required only when a link token is
  presented.
- **FR-008**: Minting MUST keep its existing preconditions (an authenticated
  caller and the existing cross-site request protections); this change adds
  browser binding, it does not widen who can mint.

## Acceptance Criteria

- **AC-1**: Minting in browser A and presenting the token to the link step
  from browser A within its lifetime proceeds to the provider as a link
  flow for the minting user, with the same outcome as today (covers
  FR-001, FR-004).
- **AC-2**: Presenting a token minted in browser A from browser B with no
  browser proof fails with the generic link failure; no identity is linked
  and no code or session is issued (covers FR-002, FR-005).
- **AC-3**: Presenting a token minted in browser A from browser B with
  browser proof from a different mint fails identically to AC-2 (covers
  FR-002, FR-005).
- **AC-4**: After an AC-2 or AC-3 failure, presenting the same token from
  browser A within its lifetime still proceeds; the failed attempts did not
  consume it (covers FR-003).
- **AC-5**: After a successful link-step start, presenting the same token
  again from browser A fails with the generic link failure (single-use
  preserved) (covers FR-004).
- **AC-6**: An expired token presented from its minting browser fails with
  the generic link failure (lifetime and expiry unchanged) (covers FR-004).
- **AC-7**: Missing proof, mismatching proof, and unknown/expired token
  failures are indistinguishable: same failure presentation (same redirect
  target and error value as today's invalid-link-token failure) (covers
  FR-005).
- **AC-8**: Two tokens minted in sequence in browser A: the first fails
  from browser A with the generic link failure, the second proceeds
  (covers FR-006).
- **AC-9**: A link step with no link token (ordinary sign-in) behaves as
  today and requires no browser proof (covers FR-007).
- **AC-10**: Minting without an authenticated session, or without the
  existing cross-site protections, still fails as today and sets no browser
  proof (covers FR-008).

## Edge Cases

- The minting browser blocks or clears the browser proof between minting
  and the link step: the link attempt fails generically; the user mints a
  fresh token to retry. No retry can succeed without a matching proof.
- The user opens the leaked link URL on another device: it fails by design
  (AC-2); the user must start the link flow from that device while signed
  in there.
- Rapid minting in one browser: each mint replaces the proof for that
  browser, so only the latest token remains usable there (AC-8). Tokens
  minted in other browsers are unaffected.
- An attacker repeatedly probing a leaked token from another browser: every
  attempt fails the proof check without consuming the token; the token
  still expires at its existing lifetime. Probing does not extend it.
- Tokens minted just before deployment do not carry the new binding and
  fail the proof check until they expire (bounded by the existing short
  lifetime); users simply mint a fresh token.
- A leftover proof after a successful or failed attempt has no effect on
  its own: without a matching live token it grants nothing, and it expires
  with the token lifetime or is replaced by the next mint.

## Out of Scope

- Requiring re-authentication (password or second factor) at link time:
  browser binding via a proof set at minting is the chosen hardening, per
  the issue's first option.
- Changing how the token itself travels (it remains in the link URL,
  single-use at the link step, short-lived) — that exposure was accepted
  for the current flow; the residual addressed here is cross-browser use.
- Changing the callback/state browser binding, identity listing, unlinking,
  or any user-visible flow or wording beyond the existing generic link
  failure.
- Any database schema change: binding is short-lived server-side state with
  the same lifetime as the token itself.

## Clarifications

- Q: Does a failed cross-browser attempt consume (burn) the victim's token?
  -> A: No. The token is not consumed by a missing/mismatching-proof
  failure, so the minting browser can still complete the link within its
  lifetime; an attacker without the proof gains nothing by retrying, and
  expiry still bounds the window. (chosen by agent)
- Q: What happens with several pending tokens minted in the same browser?
  -> A: Last mint wins for that browser: the proof is replaced, earlier
  tokens fail the proof check from that browser, the latest token proceeds.
  (chosen by agent)
- Q: Cookie-at-mint or re-authentication at authorize time?
  -> A: Cookie-at-mint: a script-inaccessible browser proof, scoped to the
  API origin and matched server-side against the token's bound proof. The
  user-visible flow is unchanged. (chosen by agent)
- Q: How is the failure presented when the proof is missing or wrong?
  -> A: Identical to today's invalid/expired link token failure (generic
  link failure redirect); no distinct error reveals the cause. (chosen by
  agent)
