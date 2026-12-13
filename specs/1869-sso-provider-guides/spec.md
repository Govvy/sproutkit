# Feature Specification: Per-provider SSO setup guides and config reference

**Issue**: #1869  **Status**: Clarified  **Areas**: area:docs-agents, area:api-http

## User Scenarios and Testing

### User Story 1 - Operator sets up one SSO provider (Priority: P1)

An operator who administers the identity provider sets up one provider (Microsoft Entra, Google Workspace, GitHub, or Okta) by following that provider's guide alone: registering the application in the provider console, registering the redirect URI, and configuring the deployment from the guide's sample, with placeholder values only.

**Independent test**: give a reviewer only one provider guide and the example env file; the reviewer can state the registration steps, the exact redirect URIs to register for local development and for production, every value to fill in, and how to confirm the provider is advertised and sign-in works.

**Acceptance scenarios**: 1. Given a provider guide, When the reviewer follows its contents list, Then prerequisites, registration steps, redirect URIs, required scopes or claims, a placeholder-only config sample, and a verification step are each present. 2. Given production and local development, When the reviewer reads the redirect URI section, Then both URIs are stated and neither is the frontend callback path.

### User Story 2 - Operator restricts who may sign in and understands auto-linking (Priority: P1)

An operator who needs organisation-only sign-in reads, in the guide for the chosen provider, which restriction options exist for that provider, what each one configures, and its default; and understands the auto-link policy, including that the strict verified-email-only default refuses sign-in and linking when the provider does not assert a verified email.

**Independent test**: for each provider, a reviewer can tabulate restriction options (allowed email domains where applicable, Google hosted-domain restriction, Entra tenant restriction, GitHub organisation membership, per-provider sign-up permission) with defaults, and state the auto-link outcome for verified and unverified provider assertions.

**Acceptance scenarios**: 1. Given a restriction rejection, When the reviewer reads the guide, Then the documented outcome is a generic failure that does not reveal the allowlist. 2. Given an unverified email assertion, When the reviewer reads the auto-link section, Then the documented outcome is no sign-in to and no link with an existing account.

### User Story 3 - Operator diagnoses a generic sign-in failure (Priority: P2)

An operator whose users see a generic sign-in failure follows the troubleshooting content to distinguish an invalid provider configuration (provider not advertised, reason logged at startup), a redirect or registration mistake, an auto-link refusal, a restriction rejection, and a provider-side failure, without exposing secrets or allowlist contents.

**Independent test**: a reviewer can match each listed generic cause to the operator action that resolves it, using only the guide and config reference.

**Acceptance scenarios**: 1. Given an incorrectly configured provider, When the reviewer reads troubleshooting, Then it states the provider will not be advertised and where the logged reason appears. 2. Given a restriction or auto-link refusal, When the reviewer reads troubleshooting, Then it names the configuration to check without instructing the operator to disclose allowlist values to users.

### User Story 4 - Maintainer verifies the documentation matches the landed behaviour (Priority: P1)

A maintainer reviewing the change checks a list of documentation truths against the code and example env file in the same tree: every SSO variable is documented once, the architecture document describes the final flow, and the stale session-restore sentence in that document is corrected (folded in from #2021).

**Independent test**: a reviewer diffs three lists — variables in the example env file, entries in the config reference, and claims in the provider guides and architecture document — and finds no documented variable absent from the env file, no env-file SSO variable undocumented, and no claim about behaviour that is not in the tree.

**Acceptance scenarios**: 1. Given the merged tree, When the reviewer compares the config reference with the example env file, Then the SSO variable lists match exactly. 2. Given the architecture document, When the reviewer reads the session paragraph, Then it states the always-attempt boot refresh behaviour and does not claim a refresh is skipped when a storage marker is absent.

## Requirements

- **FR-001**: A setup guide MUST exist for each of the four providers named in the epic (Microsoft Entra, Google Workspace, GitHub, Okta), and each guide MUST be followable on its own for that provider.
- **FR-002**: Each guide MUST contain: prerequisites (provider tenant or account and the administrative rights needed, plus the deployment base URLs the setup depends on); application registration steps in that provider; the redirect URIs to register for local development and for production; the scopes or claims the setup requires; a configuration sample using placeholder values only; and a verification step confirming the provider appears as a sign-in option and a test sign-in succeeds.
- **FR-003**: Each guide MUST document the sign-in restriction options that the landed code provides for that provider — allowed email domains, the Google hosted-domain restriction, the Entra tenant restriction, GitHub organisation membership, and per-provider permission to create new users — naming where each is configured and what happens when it is absent. An absent per-provider sign-up permission MUST be documented as falling back to the global registration setting. Restrictions MUST be documented as server-enforced, with rejections generic and not revealing the allowlist. No restriction option that has not landed in the tree MUST be documented as available.
- **FR-004**: The auto-link policy MUST be documented (in the shared config reference and linked or restated from each guide): same-email SSO sign-in links to an existing account only when the provider asserts a verified email; the strict verified-email-only behaviour is the default once the #1863 change has landed; an unverified assertion neither signs in to nor links an existing account and fails generically; an existing password account whose email is unverified cannot be claimed by a later SSO sign-in with the same email. The documented configuration key name and default MUST be the ones landed by #1863; no key name from current `dev` may be invented, because that key is not present on `dev` at spec time.
- **FR-005**: The Okta guide MUST present Okta as generic OIDC configuration: Okta-specific values are limited to the issuer and discovery values an operator supplies, and the guide MUST state that there is no Okta-specific code path or setting.
- **FR-006**: The Entra guide MUST document the per-tenant issuer path as the supported configuration (one provider entry per tenant, each with its own discovery or issuer value) unless the #1868 change lands templated handling for multi-party issuers, in which case the guide MUST document the landed behaviour and its limits instead. The guide MUST NOT claim support for multi-party issuers that the landed code does not provide.
- **FR-007**: A shared config reference MUST list every SSO-related variable present in the example env file in the tree at build time, grouped by purpose, with the meaning, default, and effect of each. On current `dev` that set is: the provider-list variable and every key within a provider entry (identifier, display name, discovery URL, issuer, authorise/token/userinfo/email/JWKS endpoint URLs where applicable, client identifier, client secret, scopes); the global registration setting; the password sign-in setting; and the base URL setting that determines redirect targets. Once landed, the reference MUST also list the #1863 auto-link option and the #1868 restriction and per-provider sign-up keys under the names and defaults they landed with. A variable absent from the example env file MUST NOT appear in the reference.
- **FR-008**: The example env file MUST document every SSO variable with a comment covering its shape and effect, and MUST agree with the guides and the config reference. Content already accurate on `dev` (provider entry shapes for discovery-based and explicitly-configured providers, private-email lookup for non-OIDC providers, issuer pinning, PKCE expectation) MUST be retained or corrected only where the landed dependencies change the behaviour.
- **FR-009**: The architecture document's SSO description MUST match the final landed flow: provider configuration as a JSON list, discovery for OIDC providers and explicit endpoint URLs for non-OIDC providers, startup validation with only valid providers advertised, and generic failures. The architecture document MUST link to the guide set and the config reference.
- **FR-010**: The architecture document's browser-session paragraph MUST be corrected as in #2021: boot performs one silent refresh attempt through the shared single-flight helper on every boot, a missing refresh cookie yields an unauthenticated response leading to sign-in, and no storage marker gates the attempt.
- **FR-011**: Troubleshooting content MUST cover the generic sign-in failure cases an operator can act on: invalid or incomplete provider configuration (not advertised, reason logged at startup without secrets), duplicate provider identifiers, redirect URI mismatch, missing or unverified email (including the private-email case for GitHub, which needs the email scope and the private-email endpoint), restriction rejection, auto-link refusal, and provider-side failures surfaced under the generic oauth error codes already documented. Each case MUST name the configuration fact to check.
- **FR-012**: Every statement in the guide set, config reference, example env file, and architecture document MUST be true against the code and configuration in the tree at build time, after the #1866, #1868, and #1863 dependencies have landed. Samples MUST use placeholders for secrets, tenant identifiers, and domains; no real credential or tenant value may appear.

## Acceptance Criteria

- **AC-1**: A guide exists for each of Entra, Google, GitHub, and Okta, and each guide contains sections for prerequisites, provider-side registration steps, redirect URI registration, required scopes or claims, a placeholder-only configuration sample, and verification. (covers FR-001, FR-002)
- **AC-2**: Each guide states the redirect URI to register as the deployment's API callback URL for that provider (the provider-identifier segment varies, the pattern does not), with a local-development example and a production example, and no guide instructs registering the frontend callback path with the provider. (covers FR-002)
- **AC-3**: Each guide documents the restriction options available for its provider in the landed tree (allowed email domains; Google hosted domain; Entra tenant; GitHub organisation membership; per-provider new-user permission with the global setting as default), states the effect of leaving each unset, and states that a rejection is generic and does not reveal the allowlist. (covers FR-003)
- **AC-4**: The auto-link policy is stated in the config reference and linked or restated from every guide: verified-email-only is the default landed behaviour; an unverified assertion signs in to and links no existing account; an unverified-email password account cannot be claimed by later SSO; the named configuration key and default match what #1863 landed. (covers FR-004)
- **AC-5**: The Okta guide states that configuration is generic OIDC, uses only Okta issuer/discovery values as examples, and claims no Okta-specific setting or behaviour. (covers FR-005)
- **AC-6**: The Entra guide documents one-provider-entry-per-tenant as the supported path, or documents templated multi-party issuer handling only if #1868 landed it, and makes no support claim the landed code does not provide. (covers FR-006)
- **AC-7**: A reviewer comparing the config reference against the example env file in the build tree finds every SSO variable and provider-entry key listed exactly once with meaning and default, and finds no documented variable absent from the env file. (covers FR-007, FR-012)
- **AC-8**: Every SSO variable in the example env file carries a comment describing its shape and effect, the comments agree with the guides and reference, and samples contain placeholder secrets only. (covers FR-008, FR-012)
- **AC-9**: The architecture document describes provider configuration, discovery versus explicit endpoints, startup validation with only valid providers advertised, and generic failures consistently with the landed code, and links to the guide set and config reference with resolving links. (covers FR-009)
- **AC-10**: The architecture document's session paragraph contains no claim that boot refresh is skipped when a storage marker is absent; it states one refresh is attempted on every boot and a missing cookie leads to sign-in. (covers FR-010)
- **AC-11**: Troubleshooting content maps each generic cause in FR-011 to a concrete configuration check, distinguishes "provider not advertised" from callback and rejection failures, and never instructs disclosing secrets or allowlist contents. (covers FR-011)
- **AC-12**: Doc review against the build tree finds no statement describing an unlanded key, restriction, or issuer behaviour as present, and no real secret, tenant, or domain values in any sample. (covers FR-012)

## Edge Cases

- The tree at spec time (`origin/dev` at 9fd444f1) has #1866 landed but neither the #1863 auto-link option nor the #1868 restriction keys. The guides are built only after both land; if either lands with different key names, defaults, or Entra issuer handling than assumed here, the documents follow the landed behaviour.
- An invalid provider entry is not advertised and the startup log gives the reason without secret values; the verification step in each guide must not treat a missing sign-in option as a broken button.
- With no provider configured, no SSO option is shown; guides must not promise a sign-in button for an unconfigured or invalid provider.
- Tokens from a different Entra tenant than the configured issuer fail generically under per-tenant pinning; the Entra guide states this rather than presenting it as a registration error.
- A GitHub account with a private email address needs the email scope and the private-email endpoint; without them the outcome is the generic failure, which troubleshooting must say plainly. The same entry shape with self-hosted endpoints covers GitHub Enterprise Server at the level the example env file already documents.
- An Entra account may present no email claim; any fallback documented (for example to a username claim) must be the behaviour #1868 landed, stated only once it has landed. Email-domain routing of a typed address, if present in the landed tree, is distinct from restriction allowlists and must not be conflated with them; restriction key names must not reuse routing key names.
- The new guide directory is a new documentation location. At build time the plan must confirm the documentation area mapping covers the chosen directory, updating that mapping in the same change only if the existing globs do not cover it.

## Out of Scope

- Any code, configuration-behaviour, Helm, or schema change. Implementing the restrictions, sign-up permission, claim handling, or auto-link policy belongs to #1868 and #1863; this issue only documents the landed result.
- Guides for providers other than the four named, and SAML, SCIM, back-channel logout, and IdP-initiated sign-in (also out of scope in epic #1845).
- Live verification against real provider tenants. Accuracy is checked against the code and configuration in the tree, following the epic's audit basis.
- Restructuring the README, the operations document, or the error-code document. Existing generic oauth error codes are referenced as they stand; new codes, if any, are #1868 territory.
- The standalone fix for #2021 as a separate change: the sentence correction is folded into this issue (FR-010, AC-10) because this issue already updates that document.

## Clarifications

- Q: Where do the four guides and the config reference live — a providers directory, an authentication directory, or as flat top-level documents? -> A: In a subject-grouped authentication documentation directory under `docs/`, following the existing grouping precedent of the architecture and product subdirectories; top-level `docs/` files are single-topic documents, and a providers directory was rejected because the config reference, restriction options, and auto-link policy are authentication-wide, not provider-specific. The plan chooses exact file names. (chosen by agent)
- Q: Does the Entra guide document templated handling for multi-party issuers (`common`/`organizations`), or the per-tenant path? -> A: The per-tenant path (one provider entry per tenant) unless #1868 lands templated handling, in which case the guide documents the landed decision; the guide must never claim support the landed code does not provide. This is a dependency on the #1868 spec, which is being written in parallel, and `blocked` stays on this issue until plan/build so the wording follows the landed decision. (chosen by agent)
- Q: Are there Okta-specific settings to document? -> A: No. There is no Okta-specific code path; the guide documents generic OIDC configuration with Okta issuer and discovery values as the worked example. (chosen by agent, from the current generic provider configuration in the tree)
- Q: Which configuration keys does the config reference list now, and which are dependencies? -> A: The keys present on current `dev` (FR-007) are the baseline. The auto-link option from #1863 and the restriction and per-provider sign-up keys from #1868 are documented only under the names, defaults, and semantics they land with; no planned key is documented as present. `blocked` is retained through this hand-off because plan/build wait for #1868 (and the #1863 key) to land. (chosen by agent)
- Q: Is the stale boot-refresh sentence (#2021) fixed standalonely or folded in here? -> A: Folded in. This issue already updates the architecture document, and #2021 names this issue as the natural home; see FR-010 and AC-10. (chosen by agent)
