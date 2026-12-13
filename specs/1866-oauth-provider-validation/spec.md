# Feature Specification: Validate OAuth provider configuration and advertise only valid providers

**Issue**: #1866  **Status**: Clarified  **Areas**: area:config  **Milestone**: 03 - 02 - Auth & Account Security

## User Scenarios and Testing

### User Story 1 - Login shows only usable SSO options (Priority: P1)

A person signing in sees SSO options only for providers that can be used to sign in. When no usable provider is configured, no SSO option is shown and password sign-in remains available as configured.

**Independent test**: Configure one usable provider and one unusable provider. Open the login page and confirm only the usable provider is offered. Then remove all providers and confirm no SSO option is shown.

**Acceptance scenarios**:

1. Given one usable provider and one provider with missing credentials, When the login page loads, Then only the usable provider is offered.
2. Given no provider configured, When the login page loads, Then no SSO option is shown.
3. Given every configured provider is unusable, When the login page loads, Then no SSO option is shown.

### User Story 2 - Operator learns why a provider was rejected (Priority: P1)

An operator deploying the service sees one startup log entry for each rejected provider entry, stating the reason, without any secret value in the log entry.

**Independent test**: Configure entries covering each rejection reason. Start the service and confirm one log entry per rejected entry, each stating its reason and none containing a client secret.

**Acceptance scenarios**:

1. Given each rejection reason present in the configuration, When the service starts, Then one log entry per rejected entry states the reason.
2. Given a rejected entry that contains a client secret, When the rejection is logged, Then the log entry does not contain the secret value.
3. Given rejected entries, When the service starts, Then the service still starts and serves the remaining valid providers.

### User Story 3 - Deployment chart configures providers through one variable (Priority: P2)

An operator deploying through the chart supplies the provider list through one chart value. The chart delivers it to the service as the single provider configuration variable the service reads. Variables the service never reads are not set by the chart.

**Independent test**: Render the chart with a provider list value and confirm the rendered configuration carries that list as the provider configuration variable and carries no per-vendor variables. Render without a list and confirm the delivered configuration is empty.

**Acceptance scenarios**:

1. Given a provider list value set on the chart, When the chart is rendered, Then the rendered configuration carries that list as the provider configuration variable.
2. Given the chart rendered with default values, When the rendered configuration is inspected, Then no per-vendor variables that the service never reads are present.
3. Given a pre-created secret is used instead of a chart-created secret, When the deployment is configured, Then the pre-created secret must carry the provider configuration variable key for providers to be delivered.

## Requirements

### Provider validity

- **FR-001**: Each configured provider entry MUST be checked for a client identifier and a client secret. An entry missing either MUST be rejected.
- **FR-002**: Provider identifiers MUST be unique among valid entries. The first valid entry for an identifier MUST be kept; later valid entries with the same identifier MUST be rejected. Each identifier MUST be advertised at most once.
- **FR-003**: Configuration that is not valid JSON, and configuration that is valid JSON but not a list of entries, MUST be logged as a parse failure and MUST result in no valid providers. The service MUST still start.
- **FR-004**: A provider entry MUST be rejected when it has no usable endpoints. An entry is endpoint-usable only when a discovery location is configured (an explicit discovery address or an issuer), or when both an authorize address and a token address are configured explicitly. An entry presented as an OpenID Connect provider without an issuer, without a discovery address, and without both explicit addresses MUST be rejected.
- **FR-007**: An entry with no usable identifier MUST be rejected and logged. This includes entries that are not objects, entries with a missing identifier, entries with an empty identifier, and entries whose identifier is not a string. An identifier that is rejected for usability does not count as the first occurrence for FR-002.

### Advertisement and startup reporting

- **FR-005**: The public auth configuration MUST advertise only valid providers. The SSO-enabled indicator MUST be true only when at least one valid provider exists. The advertised shape for each provider (identifier and display name) MUST NOT change.
- **FR-006**: Each rejected entry MUST produce one startup log entry stating the reason for rejection. Log entries MUST NOT contain secret values, including client secrets from rejected entries and text from unparseable configuration.
- **FR-008**: Unset or empty configuration MUST be treated as valid-but-empty: no providers are advertised, no SSO option is shown, and no rejection is logged for the empty configuration itself.

### Deployment chart

- **FR-009**: The deployment chart MUST deliver the provider list to the service as the single provider configuration variable, taken from one chart value carrying the provider list. The chart MUST NOT set per-vendor variables that the service never reads. When a pre-created secret is used, the required provider configuration key for that secret MUST be documented.

## Acceptance Criteria

- **AC-1**: A provider with missing credentials is not shown on the login page, and startup logs state the reason. (covers FR-001, FR-005, FR-006)
- **AC-2**: Invalid JSON, duplicate ids, and OIDC-without-issuer entries are logged at startup and excluded from `/auth/config`. (covers FR-002, FR-003, FR-004, FR-006)
- **AC-3**: The Helm chart renders `OAUTH_PROVIDERS`; no unread `MICROSOFT_*`/`OKTA_*` variables remain. (covers FR-009)
- **AC-4**: With no provider configured, no SSO option is shown. (covers FR-005, FR-008)

## Edge Cases

- Duplicate identifiers where the first entry is invalid and a later entry with the same identifier is valid: the later valid entry is kept, per the first-valid rule in FR-002.
- An entry with explicit authorize and token addresses but no discovery location and no issuer is valid (non-OIDC providers use explicit addresses).
- An entry with only an authorize address, or only a token address, and no discovery location is rejected.
- An entry with only an issuer is valid; an entry with only a discovery address is valid.
- Configuration containing a client secret in malformed JSON: the secret text must not appear in any log entry.
- All entries rejected: no SSO option is shown, the SSO-enabled indicator is false, and the service still starts.
- Empty string, whitespace-only, and unset configuration are indistinguishable from no configuration: valid-but-empty, with no rejection logged.

## Out of Scope

- Failing service startup when a provider entry is invalid. Invalid entries are excluded with a log entry and the service starts.
- Checking at startup whether a provider is reachable, or fetching a discovery document at startup. Validity is a property of the configured entries only.
- Changing the login flow, the provider protocols, or the shape of the public auth configuration response.
- Adding new per-vendor provider settings. The provider list remains one configuration value.
- Changing the login page rendering. The login page already shows nothing when the advertised provider list is empty.

## Clarifications

- Q: Must invalid entries stop the service from starting, or be excluded with a log entry? -> A: Excluded with a log entry; the service still starts. (chosen by agent)
- Q: When two provider entries share one id, should the first valid occurrence be kept and later repeats rejected? -> A: Yes. Keep the first valid occurrence, reject and log later repeats, and advertise each id at most once. (chosen by agent)
- Q: Should the deployment chart take the provider list as a single value delivered as the provider configuration variable, replacing per-vendor chart values? -> A: Yes. One value carrying the provider list; per-vendor values are removed. (chosen by agent)
- Rejection logs must never include secret values. Unset or empty configuration is valid-but-empty, not an error. (chosen by agent)
