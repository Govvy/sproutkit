# Feature Specification: Require authentication for /metrics

**Issue**: #1970  **Status**: Clarified  **Areas**: area:api-http, area:docs-agents

## User Scenarios and Testing

### User Story 1 - An authorized scraper reads metrics with a configured token (Priority: P1)

An operator configures a shared metrics token for the deployment and configures the scraper (Prometheus, or an OpenTelemetry Collector with the prometheus receiver) to present it as a bearer credential. The scraper receives the same metrics output as before this change.

**Independent test**: Configure a token, generate known request traffic, scrape the metrics endpoint with the correct bearer credential, and confirm the response is 200 with the same series, labels, and content type as the pre-change endpoint produced for the same traffic.

**Acceptance scenarios**:

1. Given a configured token, When a scraper presents it as a bearer credential, Then the metrics endpoint returns 200 with the unchanged Prometheus text output.
2. Given a configured token, When a scraper presents the credential with a differently-cased scheme name, Then access is granted as in scenario 1; when the token itself differs in case, access is refused.

### User Story 2 - An unauthenticated caller cannot read metrics (Priority: P1)

Anyone who can reach the API but does not hold the configured token cannot read route names, job keys, or traffic volumes from the metrics endpoint. This holds when a token is configured in any environment, and whenever the caller is outside the development environment.

**Independent test**: Configure a token, then request the metrics endpoint with no credential, with a wrong credential, and with a valid user credential instead of the token; confirm every such request is refused and returns no metrics series.

**Acceptance scenarios**:

1. Given a configured token, When the metrics endpoint is requested with no Authorization credential, Then the response is 401 and contains no metrics series.
2. Given a configured token, When the endpoint is requested with a wrong bearer token, Then the response is 401 and contains no metrics series.
3. Given a configured token, When the endpoint is requested with a malformed Authorization value (a non-bearer scheme, or a bearer scheme with no token), Then the response is 401 and contains no metrics series.
4. Given a configured token, When the endpoint is requested with a valid user/session credential but no metrics token, Then the response is 401; no user credential substitutes for the token.
5. Given a configured token in the development environment, When the endpoint is requested with no credential or a wrong credential, Then the response is 401; configuring a token turns the requirement on in every environment.

### User Story 3 - A deployment without a token fails closed outside development (Priority: P1)

An operator who has not configured a token cannot expose metrics by accident in a deployed environment: outside development the endpoint behaves as absent. In development, with no token configured, the endpoint stays open as today for local work.

**Independent test**: With no token configured, request the endpoint without a credential in the development environment (expect the current open behaviour) and in a non-development environment (expect refusal with no metrics series), including when some bearer credential is presented.

**Acceptance scenarios**:

1. Given no configured token and the development environment, When the endpoint is requested with no credential, Then the response is 200 with the current metrics output.
2. Given no configured token and a non-development environment, When the endpoint is requested with no credential, Then the response is 404 and contains no metrics series.
3. Given no configured token and a non-development environment, When the endpoint is requested presenting any bearer credential, Then the response is still 404, because no configured token exists to match.
4. Given an empty configured token value, When the endpoint is requested, Then the empty value counts as not configured and scenarios 1–3 apply by environment.

### User Story 4 - Health, readiness, and metrics content are unchanged (Priority: P2)

Operators and orchestrators keep using the health and readiness endpoints without any credential, and an authorized scraper sees exactly the metrics series it saw before.

**Independent test**: Request the health and readiness endpoints with no credential in a non-development environment with a token configured, and confirm they respond as before; compare an authorized scrape against the pre-change output for identical traffic.

**Acceptance scenarios**:

1. Given any environment, When the health endpoint is requested with no credential, Then it returns 200 as before.
2. Given any environment, When the readiness endpoint is requested with no credential, Then it responds as before (its existing readiness semantics, never a credential refusal introduced by this change).
3. Given identical prior traffic, When an authorized scraper reads the metrics endpoint, Then the series, labels, status codes in labels, values, and content type match the pre-change output.

## Requirements

### Credential requirement

- **FR-001**: The system MUST support one shared metrics token, configured by the operator through the environment variable `METRICS_TOKEN`. An empty or whitespace-only configured value MUST count as not configured. Any other configured value MUST be used exactly as configured, without stripping.
- **FR-002**: When a token is configured, the metrics endpoint MUST grant access only to a request presenting that token as a bearer credential in the Authorization header. The scheme name MUST match case-insensitively; the token MUST match exactly and case-sensitively.
- **FR-003**: The token comparison MUST be constant-time: it MUST NOT short-circuit on the first differing character.
- **FR-004**: When a token is configured, a request with no credential, a wrong token, or a malformed Authorization value MUST be refused with status 401 and MUST NOT return any metrics series. Refusals MUST use the standard error response shape for the status.
- **FR-005**: No user session, account credential, API key, or workspace permission MUST substitute for the metrics token, in any environment.
- **FR-006**: Configuring a token MUST turn the credential requirement on in every environment, including development.

### Behaviour when no token is configured

- **FR-007**: When no token is configured and the environment is development, the metrics endpoint MUST remain open without a credential, returning the current metrics output.
- **FR-008**: When no token is configured and the environment is not development, the metrics endpoint MUST refuse every request with status 404 and MUST NOT return any metrics series, regardless of any credential presented. The test environment is not development for this rule: only the exact development environment is exempt.
- **FR-009**: The environment distinction MUST fail closed: any environment value other than development MUST be treated as non-development.

### Unchanged behaviour

- **FR-010**: The health and readiness endpoints MUST remain reachable without any credential, with their existing response semantics unchanged by this change.
- **FR-011**: For an authorized request, the metrics output MUST be unchanged: same series, labels, values for the same traffic, same content type, and same host status (200).
- **FR-012**: This change MUST NOT alter which series exist, how requests are counted, or how metrics are rendered.

### Operator documentation

- **FR-013**: Operator documentation MUST describe the `METRICS_TOKEN` setting, the behaviour when it is set and when it is unset (by environment), and MUST give scrape configuration examples for Prometheus (an `authorization` block with credentials) and for an OpenTelemetry Collector prometheus receiver (`bearer_token` or `authorization`).
- **FR-014**: The shipped environment-variable template MUST list `METRICS_TOKEN` with a comment explaining it, and MUST NOT contain a real token value. Operator documentation MUST warn that, after this change, an unauthenticated scrape outside development stops working until a token is configured on both the API and the scraper.

## Acceptance Criteria

- **AC-1**: With a token configured, a request presenting it as a bearer credential receives 200, the Prometheus content type, and the unchanged series for the preceding traffic (covers FR-002, FR-011).
- **AC-2**: With a token configured, a request with no Authorization header receives 401 and a body containing no metrics series (covers FR-004).
- **AC-3**: With a token configured, a request with a wrong bearer token receives 401 and no metrics series; a token differing only in case is wrong (covers FR-002, FR-004).
- **AC-4**: With a token configured, a request with a malformed Authorization value (non-bearer scheme, or bearer scheme with an empty token) receives 401 and no metrics series (covers FR-004).
- **AC-5**: With a token configured, a request carrying a valid user/session credential but no metrics token receives 401 and no metrics series (covers FR-005).
- **AC-6**: With a token configured in the development environment, a request with no credential or a wrong credential receives 401 (covers FR-006).
- **AC-7**: With no token configured in the development environment, a request with no credential receives 200 with the current metrics output (covers FR-007).
- **AC-8**: With no token configured in a non-development environment, a request with no credential receives 404 and no metrics series (covers FR-008).
- **AC-9**: With no token configured in a non-development environment, a request presenting any bearer credential still receives 404 and no metrics series (covers FR-008).
- **AC-10**: An empty or whitespace-only configured token value behaves exactly as not configured: open in development (AC-7) and 404 outside development (AC-8). Any other value is used exactly as configured, without stripping (covers FR-001).
- **AC-11**: The health endpoint returns 200 with no credential and the readiness endpoint responds with its existing semantics with no credential, in a non-development environment with a token configured (covers FR-010).
- **AC-12**: For identical prior traffic, an authorized scrape returns the same series, label values, and content type as the pre-change endpoint (covers FR-011, FR-012).
- **AC-13**: Operator documentation and the environment-variable template describe `METRICS_TOKEN`, the set/unset behaviour by environment, and Prometheus and OpenTelemetry Collector scrape examples, and contain no real token value (covers FR-013, FR-014). The token comparison is constant-time as required by FR-003; this is verified by code inspection against FR-003, not by a timing measurement.

## Edge Cases

- A request with duplicate or malformed Authorization headers, an over-long credential, or a token containing spaces or special characters MUST NOT be granted access unless a presented bearer credential exactly equals the configured token; weird inputs are refusals (401 when a token is configured, 404 when none is), never a 500 and never a grant. Pinned parser (plan-check F1): exactly one `Authorization` header, a case-insensitive `bearer` scheme, a whitespace-run separator, and exactly one credential token — duplicates and extra trailing tokens are refused even if one value matches.
- Rotating the token is a configuration change: after the change takes effect, the old token is refused (401 where a credential is required) and the new token grants access (200).
- Non-GET requests to the metrics endpoint keep the routing behaviour they have today; this change governs reading the endpoint.
- A grader or health check that scrapes without a credential in a non-development deployment will see refusals until it is given the token; that breakage is intentional and must be called out in operator documentation (FR-014).

## Out of Scope

- Access with a user login, API key, or workspace permission instead of the shared token.
- Changing the set of metrics series, their labels, or the counting/rendering behaviour (cardinality guarding is a separate concern).
- Adding an OpenTelemetry integration, an IP allowlist, mTLS, or reverse-proxy authentication.
- Wiring the token into shipped deployment manifests and charts; operators supply it through their own environment configuration, using the documented scrape examples.
- Multiple simultaneous tokens, per-scraper tokens, or token expiry.
- Changing the health or readiness endpoints.

## Clarifications

- Q: When no token is configured outside development, is the refusal 404 or 401? -> A: 404, so the endpoint behaves as absent until an operator configures a token; 401 is reserved for a wrong or missing credential when a token is configured. (chosen by agent, from the issue proposal's first-listed option and its test line pairing no-token with 401/404)
- Q: Does the test environment count as development for the open-when-unset rule? -> A: No. Only the exact development environment is exempt; every other environment value, including test and any unknown value, fails closed. Automated tests that need a 200 scrape must configure a token. (chosen by agent, from the issue's "outside development" acceptance line)
- Q: When a token is configured in development, is a credential still required? -> A: Yes. Configuring a token turns the requirement on in every environment; the development exemption applies only when no token is configured. (chosen by agent, from the issue proposal's unconditional "when set" wording)
- Q: Does an empty token value count as configured? -> A: No, an empty or whitespace-only value counts as not configured (amended by plan-check F2). Any other value is used exactly as configured, without stripping, so a blanked-out variable cannot silently become an empty-string credential and a padded value does not silently become the unpadded token (chosen by agent)
- Q: Can a user credential or API key read the endpoint instead of the token? -> A: No. The shared token is the only credential, because scrapers have no user login and a user credential must not become a standing metrics credential. (chosen by agent, from the issue proposal's scraper-credential framing)
