# Feature Specification: Per-provider sign-in restrictions, allow_signup, and claim support

**Issue**: #1868  **Status**: Clarified  **Areas**: area:api-http, area:api-domain, area:infra-ci  **Milestone**: 3 (02 - Auth & Account Security)  **Parent**: #1845 (slice 3)  **Depends on**: #1866 (merged, PR #2020)

Admission note: Gate 0 is met as a milestone change — this issue sits in milestone 3, and the sibling slice-3/slice-1 changes in the same milestone (#1865, #1866) have already merged. Gate 1: identity plumbing. No new capability outside auth configuration is introduced.

## User Scenarios and Testing

### User Story 1 - Operator restricts who may sign in, per provider (Priority: P1)

An operator deploying the service configures, for one sign-in provider, which accounts may sign in: email domains allowed for any provider, a hosted domain for Google, a tenant for Microsoft Entra, or organization membership for GitHub. A person whose account falls outside the configured restriction signs in through that provider and is refused. The refusal tells the person only that sign-in failed; it never reveals which values are allowlisted. A person inside every configured restriction signs in as before, and a provider with no restrictions configured behaves exactly as it does today.

**Independent test**: Configure one restriction at a time (domain, hosted domain, tenant, organization), then attempt sign-in with an account inside and an account outside it. Inside succeeds; outside is refused with the generic failure, no session or token, and no account or link created or used.

**Acceptance scenarios**:

1. Given an allowed-domain restriction, When a person signs in with an email domain outside it, Then sign-in is refused with the generic failure and no account is created, linked, or signed in.
2. Given an allowed-domain restriction, When a person signs in with an email domain inside it, Then sign-in proceeds as it does today.
3. Given a hosted-domain restriction and a person whose account carries a different or no hosted-domain claim, When they sign in, Then sign-in is refused generically.
4. Given a tenant restriction and a person from a different tenant (or with no tenant claim), When they sign in, Then sign-in is refused generically.
5. Given an organization restriction and a person who is not a member, When they sign in, Then sign-in is refused generically; a member signs in.
6. Given a returning, already-linked user who is now outside a configured restriction, When they sign in again, Then they are refused generically — restrictions apply to every sign-in, not only to first sign-in.

### User Story 2 - One provider creates accounts, another only signs in existing ones (Priority: P1)

An operator can turn new-account creation off for one provider while leaving it on for another. The global registration setting remains the default for providers that do not set their own value. With creation off for a provider, a first-time person on that provider is refused, but a person who already has an account still signs in through that provider, and a first-time person on a provider with creation on still gets an account.

**Independent test**: With one provider set to refuse new accounts and another set to allow them, attempt first-time sign-in on each: the first is refused with no account created, the second creates an account. Then sign in an already-existing account through the refusing provider: it succeeds.

**Acceptance scenarios**:

1. Given `allow_signup` off for a provider and a first-time person, When they sign in, Then no account is created and sign-in is refused; the refusal uses the existing registration-disabled outcome.
2. Given `allow_signup` off for a provider and an existing account, When that person signs in, Then sign-in succeeds.
3. Given `allow_signup` on for a provider while the global registration setting is off, When a first-time person signs in through that provider, Then an account is created.
4. Given `allow_signup` absent for a provider, When a first-time person signs in, Then the global registration setting decides, in both its on and its off position.

### User Story 3 - Entra single-tenant sign-in without an email claim (Priority: P1)

A person signing in through a single-tenant Entra provider whose response carries no email address claim still signs in. The system falls back to the username claim (`preferred_username`), then to the user-principal-name claim (`upn`), using the first that is present and email-shaped as the account email.

**Independent test**: Sign in through an Entra-shaped response with no email claim but with `preferred_username`, and confirm an account is created or found under that address and a session is issued. Repeat with only `upn`. Repeat with neither, and with a username that is not email-shaped, and confirm generic refusal.

**Acceptance scenarios**:

1. Given no email claim and a `preferred_username` present, When the person signs in, Then sign-in succeeds under that address.
2. Given no email claim and no `preferred_username` but a `upn` present, When the person signs in, Then sign-in succeeds under that address.
3. Given no email claim and neither fallback present, or a fallback that is not email-shaped, When the person signs in, Then sign-in is refused generically.

### User Story 4 - Rejected and failed sign-ins leave an audit trail without leaking the allowlist (Priority: P1)

An operator investigating sign-in failures finds an audit event for each rejected or failed external sign-in attempt that reached identity verification, recording the provider and an internal reason category. The person attempting sign-in sees no reason and no allowlisted value in any user-facing outcome.

**Independent test**: Trigger one restriction rejection, one new-account refusal, and one upstream failure. Confirm an audit event exists for each with the right provider and reason category, and that the user-facing outcome of the restriction rejection contains no allowlisted value. Confirm a successful sign-in writes no rejection event.

**Acceptance scenarios**:

1. Given a restriction rejection, When the attempt ends, Then exactly one rejection audit event records the provider and a domain/hosted-domain/tenant/organization reason category.
2. Given a new-account refusal, When the attempt ends, Then a rejection audit event records the provider and a signup reason category.
3. Given an upstream or invalid-response failure after verification began, When the attempt ends, Then a failure audit event records the provider and a failure reason category.
4. Given a successful sign-in, When it completes, Then no rejection or failure audit event is written for that attempt.

### User Story 5 - A mistyped restriction fails closed at startup, never silently open (Priority: P2)

An operator who writes a restriction value of the wrong shape (for example a bare string where a list belongs, or text where a yes/no value belongs) sees that provider entry rejected at startup with a log reason that carries no secret, and the provider is not offered for sign-in. A provider with a correctly shaped restriction is offered normally, and removing the restriction keys restores unrestricted sign-in for that provider.

**Independent test**: Configure each malformed shape and confirm the entry is rejected and not advertised while other valid providers still are. Remove the keys and confirm sign-in is unrestricted again.

**Acceptance scenarios**:

1. Given a restriction value of the wrong shape, When the service starts, Then that provider is rejected with a secret-free log reason and is not offered.
2. Given restriction keys removed from a previously restricted provider, When a person signs in, Then they are treated exactly as a provider with no restrictions treats them.

## Requirements

### Restrictions

- **FR-001**: The system MUST support, per provider, an allowed-email-domains restriction applying to every provider. Matching MUST be on the exact domain part of the normalized sign-in email address, case-insensitively. A subdomain MUST NOT match unless it is itself listed.
- **FR-002**: The system MUST support, per provider, an allowed hosted-domain (`hd`) restriction for Google-shaped responses. The hosted domain MUST be read preferring the signed identity-token claim, falling back to the profile claim. An absent hosted-domain claim MUST NOT match a configured restriction.
- **FR-003**: The system MUST support, per provider, an allowed-tenant (`tid`) restriction for Entra-shaped responses. The tenant MUST be read from the signed identity-token claim only; a profile response MUST NOT substitute for it. An absent tenant claim MUST NOT match a configured restriction.
- **FR-004**: The system MUST support, per provider, an allowed-organizations restriction for GitHub-shaped responses. Membership MUST be established by fetching the account's organization list from an operator-configured organizations endpoint using the sign-in access token, following pagination, and matching organization logins case-insensitively. The endpoint MUST be subject to the same origin guard as the existing provider email-list endpoint (https, on a host the provider configuration names). Any failure to establish membership — no access token, an untrusted endpoint, a transport or HTTP error, or a response that is not a list — MUST fail closed as a rejection.
- **FR-005**: When several restrictions are configured on one provider, the system MUST require all of them to pass. Evaluation order MUST be allowed email domains, then hosted domain, then tenant, then organization membership, so the organization fetch happens only after the cheaper local checks pass; the first failing check determines the internal reason category.
- **FR-006**: Restriction checks MUST run after the provider identity is verified and normalized, and before any account provisioning, account linking, or session issuance — including before shortcuts for already-linked returning users. A restriction rejection MUST create no account, no link, and no session, and MUST NOT be reachable as a successful sign-in through any other branch.
- **FR-007**: Every restriction rejection MUST present the existing generic sign-in-failed outcome to the person. No user-facing outcome (redirect, message, or body) MUST contain an allowlisted value, a configured restriction value, or text distinguishing which restriction failed.

### allow_signup

- **FR-008**: The system MUST support a per-provider `allow_signup` value. When present, it decides whether that provider may create a new account; when absent, the global registration setting decides. A present value MUST win over the global setting in both directions.
- **FR-009**: With `allow_signup` off (effectively, per FR-008), a first-time sign-in MUST be refused and MUST create no account or link, using the existing registration-disabled outcome. An existing account MUST still be able to sign in through that provider. Account-existence handling beyond creation (linking by linked identity or by verified email) MUST remain governed by the existing provisioning path, including the verified-email gate when it lands (see Out of Scope).

### Claim support

- **FR-010**: When a sign-in response carries no email address in either the signed identity-token claims or the profile response, the system MUST fall back to `preferred_username`, then to `upn`, accepting the first value that is a non-empty string containing `@` after trimming, lower-cased as the account email. This fallback MUST NOT override an email address that is present.
- **FR-011**: The hosted-domain and tenant claims needed by FR-002 and FR-003 MUST be carried through identity normalization in normalized form (trimmed, lower-cased; strings only) so restriction checks and tests share one reading of them. Non-string claim values MUST be treated as absent.

### Auditing and failure charging

- **FR-012**: A restriction rejection, a new-account refusal through the provider path, and a failed attempt in the identity-verification stage MUST each write one audit event recording at least the provider identifier and an internal reason category (domain, hosted-domain, tenant, organization, signup, or failure), the claimed email address when an identity was established, and the attempt's source address. Audit details MUST NOT contain configured allowlist values. Attempts that never reach identity verification (for example a missing or invalid one-time state value) MUST NOT write this audit event; they remain covered by the existing failure rate limiting.
- **FR-013**: Every rejection or failure covered by FR-012 that already charges the failed-callback rate-limit budget today MUST continue to charge it exactly once. A successful sign-in, including a second-factor park, MUST NOT charge it and MUST NOT write a FR-012 audit event.

### Configuration and the Entra multi-tenant decision

- **FR-014**: Restriction and `allow_signup` keys MUST be declared inside a provider entry (snake_case), with these names: `allowed_email_domains`, `allowed_hd`, `allowed_tids`, `allowed_github_orgs`, `orgs_url`, and `allow_signup`. List keys MUST be lists of strings; `allow_signup` MUST be a JSON boolean when present. A provider entry whose new keys are present but wrongly shaped MUST be rejected by the existing startup validation from #1866, with the same secret-free rejection reporting, and MUST NOT be advertised. Absent keys MUST mean unrestricted for that dimension (and, for `allow_signup`, inherit the global setting). These names MUST NOT reuse or be confused with the typed-email routing concept from #1718.
- **FR-015**: For Entra, the system MUST keep supporting single-tenant sign-in only in this change: one provider entry per tenant, each with that tenant's issuer pinned. Multi-tenant `common`/`organizations` endpoints MUST NOT be supported by widening the issuer pin. The decision, and the per-tenant workaround, MUST be recorded in a code comment at the issuer-handling point, and the operator-facing explanation MUST be scheduled in the separate provider-guides documentation issue (#1869), not written here. Current rationale: the issuer is pinned deliberately (discovery documents and tokens naming different issuers are refused today); a multi-tenant endpoint issues tokens whose issuer varies per tenant, so accepting it means replacing an exact pin with a pattern — a trust change that does not belong inside a restriction-policy change and must not silently also admit personal accounts a `common` endpoint accepts.

## Acceptance Criteria

- **AC-1**: A sign-in outside the configured email domain / hosted domain / tenant / organization is refused with the generic sign-in-failed outcome, no allowlisted value appears in any user-facing outcome, and no account, link, or session is created or used. (covers FR-001..FR-007)
- **AC-2**: A sign-in inside every configured restriction succeeds, including a member of a listed organization whose membership appears beyond the first page of the organization list. (covers FR-004, FR-005)
- **AC-3**: A first-time sign-in is refused when the provider's effective `allow_signup` is off, an existing account still signs in through that provider, a first-time sign-in succeeds through a provider with `allow_signup` on even while the global setting is off, and an absent `allow_signup` follows the global setting in both positions. (covers FR-008, FR-009)
- **AC-4**: An Entra-shaped single-tenant sign-in with no email claim succeeds via `preferred_username`, and via `upn` when `preferred_username` is absent; it is refused generically when neither fallback is present or neither is email-shaped. (covers FR-010)
- **AC-5**: Each rejection above (domain, hosted domain, tenant, organization, organization-fetch failure, new-account refusal) and each upstream failure after verification began writes exactly one FR-012 audit event with the correct reason category and no allowlisted value, charges the failed-callback budget exactly once, and a successful sign-in writes none and charges none. (covers FR-012, FR-013)
- **AC-6**: A provider entry with a wrongly shaped restriction or `allow_signup` value is rejected at startup with a secret-free reason and is not advertised; valid entries still are; removing the keys restores unrestricted behaviour. (covers FR-014)
- **AC-7**: Tests cover each rejection in AC-1 and AC-5 (domain, hosted domain, tenant, organization, organization-fetch failure, new-account refusal) and each acceptance in AC-2, AC-3, and AC-4. (covers FR-001..FR-013)
- **AC-8**: Single-tenant Entra sign-in with a pinned tenant issuer still works (including its tenant restriction in AC-1), and the `common`/`organizations` non-support decision is recorded in a code comment at the issuer-handling point. (covers FR-015)

## Edge Cases

- An email address whose domain is a subdomain of a listed domain is refused unless the subdomain itself is listed.
- Configured restriction values are normalized (case, surrounding whitespace, and a leading `@` on a domain entry) before matching; empty-list values behave as absent.
- A Google-shaped account with no hosted-domain claim (for example a personal account) is refused when a hosted-domain restriction is configured.
- Signed-claims and profile hosted-domain values disagree: the signed value governs (FR-002).
- The organization list fetch follows pagination to find membership; an HTTP error (for example the token lacking the organization-read scope), a non-list body, or an endpoint the origin guard refuses fails closed generically, with a failure audit event and one budget charge.
- An already-linked returning user who no longer satisfies a restriction is refused (FR-006); a returning user inside every restriction signs in even with `allow_signup` off.
- An unverified-email rejection from the separate verified-email gate (#1863, building in parallel) and a restriction rejection both surface generically; restriction checks run first, inside provisioning nothing is created by either gate, and the internal audit reason names the gate that fired first.
- A `preferred_username` fallback that is not email-shaped (no `@`) is treated as absent, not as an account email.

## Out of Scope

- Provider setup guides and the full configuration reference (separate issue #1869); this change updates only the config-example comments needed to document the new keys.
- Multi-tenant Entra `common`/`organizations` issuer support (FR-015 records the decision not to support it here).
- The verified-email auto-link policy and pre-hijack closure themselves (separate issue #1863); this change composes with that gate as described in Edge Cases and FR-009, and its build must be sequenced or rebased against whichever lands first.
- Typed-email provider routing (`SIGN_IN_DOMAINS`, #1718), workspace-level SSO-only enforcement, group/role claims beyond GitHub organization membership, SAML, SCIM, and any admin UI for managing restrictions.

## Clarifications

- Q: Plan and name the restriction keys so they cannot clash with typed-email routing (`SIGN_IN_DOMAINS`, #1718)? -> A: snake_case keys inside the provider entry — `allowed_email_domains`, `allowed_hd`, `allowed_tids`, `allowed_github_orgs`, `orgs_url`, `allow_signup` — distinct in name and meaning from routing; wrongly shaped values reject the entry at startup rather than being coerced. (chosen by agent, flagged for plan-check)
- Q: Which claims govern each restriction, and what happens when the governing claim is absent? -> A: email domain from the normalized sign-in email; hosted domain from the signed claim preferring over the profile claim; tenant from the signed claim only; any absent governing claim fails to match a configured restriction. (chosen by agent, flagged for plan-check)
- Q: How is GitHub organization membership established, and what happens when it cannot be? -> A: fetch the account's organization list from an operator-configured endpoint under the existing origin guard, with pagination and case-insensitive login matching; every failure to establish membership fails closed generically with an audit event. (chosen by agent, flagged for plan-check)
- Q: Where do restrictions sit relative to provisioning, already-linked sign-in, `allow_signup`, and the parallel verified-email gate (#1863)? -> A: after identity verification, before any provisioning/linking/session shortcut and before `allow_signup` creation logic; restrictions therefore apply to returning users too and fire before the verified-email gate, while `allow_signup` governs only the new-account branch inside provisioning. (chosen by agent, flagged for plan-check)
- Q: Support Entra `common`/`organizations` with templated issuer handling, or keep the per-tenant workaround? -> A: keep the per-tenant workaround (one pinned-issuer entry per tenant); do not widen the issuer pin in this change; record the decision in a code comment and schedule the operator explanation in #1869. (chosen by agent, flagged for plan-check)
