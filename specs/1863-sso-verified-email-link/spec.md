# Feature Specification: Require verified email for SSO auto-link

**Issue**: #1863  **Status**: Clarified  **Areas**: api (no area label on the issue; the api-http area context applies to the HTTP and settings surface)

## User Scenarios and Testing

### User Story 1 - Verified SSO links to an existing account (Priority: P1)

A person who already has an account signs in with an external identity provider that asserts the same email address and states that the address is verified. The sign-in succeeds and the external identity is linked to the existing account, so later sign-ins with that provider reach the same account.

**Independent test**: Create an account with a verified email, then complete a provider sign-in asserting that email as verified, and confirm the person is signed in to the pre-existing account and the provider identity is recorded against it.

**Acceptance scenarios**:

1. Given an existing account with a locally verified email, When a provider sign-in asserts the same email as verified, Then the person is signed in to that account and the provider identity is linked.
2. Given an existing account created only through a provider (no password, no locally verified email), When a provider sign-in asserts the same email as verified, Then the sign-in succeeds and links, because the account was not created as an unverified password account.
3. Given an already-linked provider identity, When the person signs in again with that provider, Then the sign-in reaches the linked account as before.

### User Story 2 - Unverified SSO cannot sign in, link, or provision (Priority: P1)

A provider response that does not affirmatively assert a verified email must not be used to reach an existing account, to link a provider identity to an existing account, or to create a new account. This includes a provider that sends no verification signal at all. The failure shown to the person is the standard generic sign-in failure, with no session, token, or hint about whether an account exists.

**Independent test**: With the default policy in force, attempt provider sign-ins with an explicitly unverified assertion and with no verification signal, once against an existing account email and once against an email with no account. Confirm generic failure, no new account, no link, and no session in every case.

**Acceptance scenarios**:

1. Given an existing account, When a provider sign-in asserts the same email with verification explicitly not affirmed, Then the sign-in fails generically and no provider identity is linked.
2. Given no account holds the asserted email, When a provider sign-in asserts that email without an affirmative verified signal, Then no account is created and the sign-in fails generically.
3. Given an existing account, When a provider sign-in asserts the same email with no verification signal, Then the sign-in fails generically and no provider identity is linked.
4. Given the configured superadmin email address, When a provider sign-in asserts that email without an affirmative verified signal, Then no account is created and no superuser is created.

### User Story 3 - An unverified password account cannot be claimed by SSO (Priority: P1)

A password account registered with an email that was never locally verified must not be claimable by a later provider sign-in using the same email, even when the provider asserts the email is verified. Until the account owner verifies the email locally, the email address is not proof that the provider account and the password account belong to the same person.

**Independent test**: Register a password account without verifying its email, then complete a provider sign-in asserting that email as verified. Confirm generic failure, no link, and that the password account is unchanged and still requires its own sign-in.

**Acceptance scenarios**:

1. Given a password account whose email is not locally verified, When a provider sign-in asserts the same email as verified, Then the sign-in fails generically and no provider identity is linked.
2. Given a password account whose email is locally verified, When a provider sign-in asserts the same email as verified, Then the sign-in succeeds and links (Story 1, scenario 1).

### User Story 4 - Operator controls the auto-link policy (Priority: P2)

An operator can select the auto-link policy. The default, when the option is not set, is verified-email-only. The permissive position restores the previous behaviour of linking on any asserted email, and the example environment file names the option, states the default, and describes the gate so an operator enabling the permissive position does so knowingly.

**Independent test**: Read the example environment file entry for the option. Then run the unverified sign-in and pre-hijack scenarios under the permissive position and confirm the previous linking behaviour returns.

**Acceptance scenarios**:

1. Given the option is unset, When the Story 2 and Story 3 scenarios run, Then the refusals hold.
2. Given the permissive position is selected, When a provider sign-in asserts an existing account email without a verified signal, Then the previous linking behaviour is restored.
3. Given the permissive position is selected, When a provider sign-in asserts the email of an unverified password account, Then the previous claiming behaviour is restored.

## Requirements

- **FR-001**: In the default policy, the system MUST link a provider identity to an existing account by email, and MUST create a new account from a provider assertion, only when the provider affirmatively asserts that the email address is verified.
- **FR-002**: A refusal under FR-001 or FR-003 MUST be observable only as the existing generic sign-in failure. It MUST NOT issue a session or token, MUST NOT create an account or a link, and MUST NOT reveal whether an account exists for the asserted email or whether registration is available.
- **FR-003**: In the default policy, the system MUST NOT link a provider identity by email to an existing password account whose email is not locally verified, even when the provider assertion states the email is verified.
- **FR-004**: The auto-link policy MUST be configurable through one boolean-style option. Unset MUST mean verified-email-only. The permissive value MUST restore the previous link-on-any-asserted-email behaviour.
- **FR-005**: The example environment file MUST name the option, state its default, and describe the verified-email gate, including that providers sending no verification signal fail closed under the default.
- **FR-006**: A missing verification signal MUST be treated as an explicit negative under the default policy. Only an affirmative verified assertion passes; every other value, including an absent claim, fails.
- **FR-007**: Tests MUST cover each rejection in FR-001 to FR-003 and FR-006, and MUST fail without this change.
- **FR-008**: Under the default policy, an unverified provider assertion MUST NOT create an account through the superadmin email bootstrap and MUST NOT create a superuser. An affirmative verified assertion retains the existing bootstrap behaviour.
- **FR-009**: Sign-in through an already-linked provider identity MUST remain unaffected by this change. The pre-hijack refusal in FR-003 MUST apply only to existing password accounts, not to accounts created only through a provider.

## Acceptance Criteria

- **AC-1**: A provider response with `email_verified=false` (or an equivalent non-affirmative value) neither signs in to nor links to an existing account; the sign-in fails generically and no link is recorded (covers FR-001, FR-002).
- **AC-2**: A password account whose email is not locally verified cannot be claimed by a later provider sign-in with the same email, even when the provider asserts the email is verified; no link is recorded and the password account is unchanged (covers FR-003).
- **AC-3**: The refusals in AC-1 and AC-2 hold with the policy option unset: verified-email-only is the default (covers FR-001, FR-003, FR-004).
- **AC-4**: Both policy positions are exercised: verified-email-only enforces the refusals, and the permissive value restores the previous linking behaviour for an unverified assertion and for an unverified password account (covers FR-004).
- **AC-5**: The example environment file names the option, states the default, and describes the gate, including the fail-closed treatment of providers that send no verification signal (covers FR-005).
- **AC-6**: A missing verification signal is handled as unverified under the default: an email asserted with no affirmative verified claim neither links to an existing account nor creates a new one (covers FR-006, FR-001).
- **AC-7**: Tests cover AC-1, AC-2, AC-3/AC-4, and AC-6, and fail without this change (covers FR-007).
- **AC-8**: Under the default policy, a provider assertion for the configured superadmin email without an affirmative verified signal creates no account and no superuser; with an affirmative verified signal, a new account for that email is created as superuser as before (covers FR-008).
- **AC-9**: Under the default policy, an unverified or signal-less provider assertion refuses brand-new account provisioning as well as linking, and every refusal in AC-1, AC-2, AC-6, and AC-8 is observable only as the existing generic sign-in failure, with no session, token, or account-existence signal (covers FR-001, FR-002, FR-006).
- **AC-10**: Allowed paths do not regress: a returning sign-in on an already-linked provider identity succeeds as before; an affirmative verified assertion links to an existing provider-only account (no password) and to a locally verified password account (covers FR-009, FR-003).

## Edge Cases

- A provider sends the verification flag as a string or number rather than a boolean. Only affirmative representations pass; a textual negative such as `false` must not be read as verified by truthiness.
- The signed provider token and the provider userinfo response disagree about the email or its verification. The authoritative signed source for the asserted email decides verification; a verification claim attached to a different email does not carry over.
- A provider returns the email only through its separate email-list response, where each entry states its own verification. An entry counted as verified there is an affirmative assertion for that address; an address taken from a profile response with no verification statement is not.
- A provider never sends a verification signal. Under the default every sign-in through that provider fails closed; the operator remedy is the permissive policy value, taken knowingly (AC-4, AC-5).
- The asserted email belongs to an inactive existing account. The sign-in fails generically under either policy position, as before.
- Registration is disabled and the provider assertion is unverified. The refusal observable to the person is the same generic sign-in failure; no registration-state signal distinguishes the cases (FR-002).

## Out of Scope

- A confirmation-mail or email-verification flow for provider sign-ins, and any writing of local verified state from provider claims.
- Per-provider policy overrides.
- Changing password registration, including when a password account's email becomes locally verified.
- Changing the already-linked returning sign-in path (FR-009).
- Removing or weakening the Permissive policy value; it exists as the operator-controlled rollback to previous behaviour.

## Clarifications

Each answer below was chosen by the agent under the instruction recorded with the original specification draft: absent an answer, proceed with the suggested answer. Each choice is flagged for plan-check and maintainer scrutiny. None is left as an open blocking question.

- Q: What is the exact shape and name of the auto-link policy option — a boolean flag or a named policy value? -> A: One boolean-style option defaulting to verified-email-only; the permissive value restores the previous link-on-any-email behaviour. The exact environment name is fixed in the plan (chosen by agent).
- Q: Does an unverified provider assertion also refuse brand-new account provisioning, or only linking to an existing account? -> A: Refuse both. No account is created, no link is recorded, and no superuser is created through the superadmin email bootstrap on an unverified assertion (chosen by agent).
- Q: Is a missing verification signal treated the same as an explicit unverified response? -> A: Yes. Absent means unverified and is refused under the default; only an affirmative verified assertion passes. Operators on affected providers use the permissive value knowingly (chosen by agent).
- Q: What exactly is the observable generic error for these refusals? -> A: The existing generic sign-in failure on the callback path: same redirect and error string as other failed sign-ins, no account-existence signal, no session or token issued, and not the registration-disabled surface (chosen by agent).
- Q: Is the pre-hijack refusal keyed on the local account's unverified state, on the provider assertion, or on both? -> A: Both, scoped by path. An unverified provider assertion never links or provisions under the default. Independently, even a verified provider assertion does not claim by email a locally unverified password account. The local check applies only where the existing account has a password; provider-only accounts legitimately have no local verification, and already-linked returning sign-ins are unaffected (chosen by agent).
