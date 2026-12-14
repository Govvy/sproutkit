# Feature Specification: In-app set password for passwordless users

**Issue**: #1872  **Status**: Clarified  **Areas**: area:api-http, area:web-app, area:web-e2e  **Milestone**: 02 - Auth & Account Security

## User Scenarios and Testing

### User Story 1 - Passwordless signed-in user sets a first password (Priority: P1)

A user who signed in through a provider and has never had a password opens their own profile security page and sets a password without entering a current password (there is none to enter). Afterwards they can sign in with email and that password, like any other password user.

**Independent test**: Create a signed-in user with no password, set a password through the profile flow, then sign in with email and the new password and confirm success; confirm sign-in with any other password fails. Repeat the setup step through the API alone to confirm the same outcome without the UI.

**Acceptance scenarios**:

1. Given a signed-in user with no password, When they submit a new password (and its confirmation) from their profile security page, Then the password is set and they are signed out so they sign in again.
2. Given that user, When they sign in with the password they just set, Then sign-in succeeds.
3. Given a signed-in user with no password, When they submit a password that violates the existing password policy, Then it is refused and they still have no password.

### User Story 2 - User who already has a password keeps the change flow (Priority: P1)

A user who already has a password never sees the set-password form and cannot use it to bypass the current-password check. Their change-password flow, including its session revocation and two-factor requirement, is unchanged.

**Independent test**: With a password-holding user signed in, confirm the profile security page shows only the change-password form, and confirm a direct set-password attempt is refused with the existing password still working and the tried password rejected at sign-in. Run the existing change-password and password-reset suites unmodified.

**Acceptance scenarios**:

1. Given a signed-in user who already has a password, When the profile security page loads, Then it shows the change-password form and no set-password form.
2. Given a signed-in user who already has a password, When a set-password request reaches the server, Then it is refused, the existing password still works, and no session is revoked by the attempt.
3. Given a signed-in user who already has a password, When they change it with a wrong current password, Then the request fails, the session stays alive, and the password is unchanged (existing behaviour).

### User Story 3 - Only the account owner's live session may set a password (Priority: P1)

Setting a first password is a credential-setting operation on the signed-in account. It requires that account's live session, is refused to API keys and to callers without a session, is refused deployment-wide while password sign-in is disabled, is rate-limited like the other credential endpoints, revokes every existing session on success, and is recorded in the audit log under its own event.

**Independent test**: Attempt the operation with no credentials, with an API key, and with password sign-in disabled at deployment level; confirm each refusal and that no password was set. Exhaust the shared credential rate-limit budget and confirm the attempt is throttled before any password is written. Confirm a successful set revokes all prior sessions and writes the audit event.

**Acceptance scenarios**:

1. Given no valid session, When a set-password request arrives, Then it is refused as unauthenticated and no password is set.
2. Given an API key acting for the user, When a set-password request arrives, Then it is refused and no password is set.
3. Given password sign-in is disabled for the deployment, When a passwordless signed-in user tries to set a password, Then it is refused with the same disabled error the password-reset flow returns in that state, and the user still has no password.
4. Given the shared per-(IP, email) credential rate-limit budget is exhausted, When a set-password request arrives, Then it is throttled before anything is written.
5. Given a successful set, When the user tries to refresh any session that existed before the set (including the current one), Then it is refused and they must sign in again — with the new password, or with their provider.

## Requirements

- **FR-001**: The system MUST let a signed-in user who has no password set a first password authorized by that signed-in session alone, without a current password.
- **FR-002**: The system MUST refuse a set-password request from a user who already has a password, leaving the existing password and all sessions unchanged; that user keeps using change-password.
- **FR-003**: The system MUST require a live user session for set-password, enforced on the server: no session is refused as unauthenticated, and an API-key principal is refused. UI gating alone MUST NOT be the check.
- **FR-004**: While password sign-in is disabled deployment-wide (`AUTH_PASSWORD_ENABLED=false`), the system MUST refuse set-password with the same disabled error (403, "password login is disabled") that password reset returns in that state.
- **FR-005**: The new password MUST be validated by exactly the existing password policy (minimum 8, maximum 72 characters) and by no new policy.
- **FR-006**: A successful set MUST revoke every refresh session for the user, including the current one, exactly as change-password and password reset do, so the user signs in again afterwards.
- **FR-007**: A successful set MUST write an audit event of its own, `user.password_set`, with the user as actor; failed attempts MUST NOT write it.
- **FR-008**: Set-password MUST pass through the existing auth rate limiter on the same per-(IP, email) key change-password uses, checked before any write and cleared on success.
- **FR-009**: The signed-in user's identity response MUST carry an explicit boolean stating whether a password is set, added without changing any existing field, and the profile UI MUST decide between the set and change forms from that boolean alone.
- **FR-010**: On the own-profile security page, a user with no password MUST be shown the set-password form (new password and confirmation, no current-password field) and MUST NOT be shown a change-password form that demands a current password; a user with a password MUST be shown the unchanged change-password form and no set-password form. Another user's settings pages MUST show neither *self-service* form; the member editor's pre-existing admin delegated "Set password" card is not a self-service form and is unaffected.
- **FR-011**: When the account has two-factor authentication enabled, set-password MUST additionally require a valid second-factor code, exactly as change-password does when it is enabled.
- **FR-012**: Existing change-password behaviour and the email password-reset flow MUST be unchanged, including wrong-current-password keeping the session, success revoking all sessions, and reset being refused while password sign-in is disabled.
- **FR-013**: All new user-facing text for the set-password form MUST come from the localisation catalogue (English entries; the pseudo-locale is generated), following the connected-accounts card precedent; existing hardcoded strings elsewhere are not migrated by this issue.

## Acceptance Criteria

- **AC-1**: A signed-in user with no password sets a password from their profile without entering a current password, is signed out, and can then sign in with that password; sign-in with a different password fails. (covers FR-001, FR-006)
- **AC-2**: A signed-in user who already has a password is refused when they attempt set-password (no form shown, direct request refused); their existing password still signs them in, the attempted password does not, and no session is revoked by the attempt. (covers FR-002, FR-010)
- **AC-3**: A set-password request with no valid session is refused as unauthenticated, and one carrying an API key is refused; in both cases no password is set. (covers FR-003)
- **AC-4**: With `AUTH_PASSWORD_ENABLED=false`, a passwordless signed-in user's set-password attempt is refused with the password-disabled error, and the user still has no password and can still sign in with their provider. (covers FR-004)
- **AC-5**: A too-short or otherwise policy-violating new password is refused with no password set, under the same policy limits change-password and reset already enforce. (covers FR-005)
- **AC-6**: After a successful set, every pre-existing refresh session including the current one is dead, and the user continues only by signing in again. (covers FR-006)
- **AC-7**: A successful set writes exactly one audit event named `user.password_set` for the user as actor; refused attempts write none. (covers FR-007)
- **AC-8**: When the shared (IP, email) auth-limiter budget is already exhausted, a set-password attempt is throttled before any password is written. (covers FR-008)
- **AC-9**: The signed-in identity response reports the password-set boolean accurately before a set (false) and after it (true), with all pre-existing fields unchanged in shape and meaning. (covers FR-009)
- **AC-10**: The own-profile security page shows the set-password form (new + confirmation, no current-password field) only to a passwordless user and shows no change-password form to them; it shows the unchanged change-password form and no set-password form to a user who has a password. Server errors surface as the server's message, a mismatched confirmation blocks submission with an inline indication, and success lands on the sign-in page with the same password-changed indication the change flow uses. (covers FR-010, FR-013)
- **AC-11**: For a passwordless user with two-factor authentication enabled, set-password without a code or with an invalid code is refused and no password is set; with a valid code it succeeds. (covers FR-011)
- **AC-12**: The existing change-password tests (wrong current password keeps the session, success revokes all sessions and rotates the password, two-factor code required, API key refused) and the existing password-reset tests (completion when enabled, refusal when disabled) pass unmodified. (covers FR-012)
- **AC-13**: Another user's settings security view shows neither the *self-service* set-password form nor the self-service change-password form for the account owner; the member editor's pre-existing admin delegated "Set password" card (`#member-new-password`) is unchanged and is not a self-service form. (covers FR-010)
- **AC-14**: Every new string on the set-password form renders from the localisation catalogue and the e2e missing-key guard passes. (covers FR-013)

## Edge Cases

- Concurrent first-sets from two still-valid sessions of the same passwordless user: at most one password stands afterwards and the user can sign in with the surviving one; any later, sequential set attempt meets the already-has-a-password refusal.
- A retry of set-password with a still-valid access token after a successful set: refused as already-has-a-password, without revoking sessions again.
- An inactive (disabled) account: session resolution already refuses it before this flow; no new handling is added.
- A passwordless user who enables two-factor authentication first (possible today over a session alone): the set form then also requires the code (AC-11).
- The connected-accounts last-sign-in-method refusal already references setting a password as the remedy for a passwordless account; after a successful set (with password sign-in enabled) that account has a password sign-in method again.

## Out of Scope

- Passwordless account-deletion re-authentication (epic-optional #278).
- Any change to password reset by email, to change-password's current-password or two-factor checks, or to the password policy itself.
- Changing the last-sign-in-method unlink refusal, the two-factor setup flow, or the last-used sign-in badge (#1870).
- Migrating pre-existing hardcoded profile security strings into the localisation catalogue.
- Showing a set-password form anywhere except the account owner's own profile security page.

## Clarifications

- Q: When `AUTH_PASSWORD_ENABLED=false`, may a passwordless user still set a password (a credential for later re-enabling)? -> A: No. Set-password is refused with the same 403 password-disabled error password reset returns in that state. A password stored while password sign-in is disabled cannot be used to sign in and does not count as a sign-in method for the last-method unlink protection, so accepting one would mislead the user. (chosen by agent, flagged for plan-check)
- Q: How does the frontend know whether to show the set or the change form — infer it, or expose it? -> A: Expose an explicit additive boolean, `password_set`, on the signed-in user's identity response (true when a password hash exists, false when it does not). Inferring it from a change-password failure would spend a credential probe against an endpoint the user cannot satisfy. (chosen by agent, flagged for plan-check)
- Q: Separate set-password operation, or relax change-password to accept a missing current password when there is none? -> A: A separate operation. It forbids the already-has-a-password case outright (so a stolen session cannot bypass the current-password check on an account that has a password), writes its own audit event, and leaves change-password's contract untouched; only the underlying write (hash, revoke all sessions, audit, commit) is shared with change-password. (chosen by agent, flagged for plan-check)
- Q: What happens to existing sessions after a successful set? -> A: Mirror change-password and reset exactly: every refresh session is revoked including the current one, and the client lands on the sign-in page with the password-changed indication, so the user proves the new password (or re-signs-in with their provider) immediately. (chosen by agent, flagged for plan-check)
- Q: Does setting a first password on a two-factor account require a second-factor code? -> A: Yes, mirroring change-password: when two-factor is enabled a valid code is required, so the session alone is never the only factor for a credential-setting operation on such an account. (chosen by agent, flagged for plan-check)

## Assumptions

- The build starts only after dependency #1871 (connected accounts card, PR #2040) merges; the set-password form then mounts in the same own-profile security section alongside that card, with the exact insertion point fixed in the plan so the two changes do not conflict. Spec and plan are written against current `origin/dev` profile code.
- "Passwordless user" means the stored password hash is absent (the SSO-only state the data model already allows); it does not mean password sign-in is disabled deployment-wide, which is the separate FR-004 case.
- Admission: this is identity plumbing in a started milestone (Gate 0/1), and as a security-sensitive auth change it ships as its own change with no bundled refactor beyond the shared write described above (Gate 2).
