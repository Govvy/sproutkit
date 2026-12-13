# Feature Specification: Rate-limit failed OAuth callbacks

**Issue**: #1865  **Status**: Draft (reconstructed Dec 2026 from the Nov 2026 spec/plan/plan-check comments; clarifications below record those decisions)  **Areas**: none assigned on the issue (reconstructed area context: area:api-http)  **Parent**: #1845

## User Scenarios and Testing

### User Story 1 - Repeated failed SSO callbacks are throttled (Priority: P1)

A person signs in through an external identity provider. Every failed callback from one network address to one provider currently redirects back to the login page without consuming any of the rate-limit budget that the callback already consults, so failed attempts can repeat indefinitely. Repeated failures must become throttled, and the throttled response must tell the caller when to retry.

**Independent test**: With a failure budget of one, make two failing callbacks from the same address to the same provider. The first redirects to the login page with the usual failure message; the second is rejected as too many attempts and carries a retry hint.

**Acceptance scenarios**:

1. Given a failure budget of one for an address and provider, When a callback fails for the first time, Then the caller is redirected to the login page with the existing failure message and one unit of budget is consumed.
2. Given that budget is now exhausted, When another callback arrives from the same address to the same provider, Then it is rejected with HTTP 429 before any provider work, and the response carries a retry hint.

### User Story 2 - Successful SSO sign-ins never consume the failure budget (Priority: P1)

A successful callback, including one that hands the user to a second-factor challenge because the credentials were accepted but sign-in is not finished, is not a failed attempt. It must neither consume budget nor clear budget spent by earlier failures; only the failure charge and the existing budget rules apply.

**Independent test**: With a failure budget of one, complete a successful callback and then a second-factor-parked callback. A following failing callback is still redirected to the login page rather than throttled; only after a failure is the next attempt throttled.

**Acceptance scenarios**:

1. Given a failure budget of one, When a callback succeeds and a sign-in completes, Then a subsequent failing callback is redirected to the login page (not 429), and the attempt after that is 429.
2. Given a failure budget of one, When a callback succeeds but parks the user for a second-factor challenge, Then a subsequent failing callback is redirected to the login page (not 429).

### User Story 3 - Budgets stay isolated per address and provider (Priority: P2)

Failure spending is keyed by network address and by provider. Failures against one provider, or from one address, must not throttle callbacks for a different provider or from a different address.

**Independent test**: Exhaust the budget for one address and provider combination, then attempt a callback for a different provider and from a different address. Neither attempt is throttled by the exhausted budget.

**Acceptance scenarios**:

1. Given the budget for one provider is exhausted from an address, When a callback for a different provider arrives from the same address, Then it is not throttled by that spending.
2. Given the budget for one address is exhausted, When a callback arrives from a different address to the same provider, Then it is not throttled by that spending.

### User Story 4 - The documented rule matches the behaviour (Priority: P2)

The rate-limiter rule text is the record other developers read to decide whether a branch charges the budget. It must state that failed callbacks are charged and successful callbacks are not, replacing the current statement that OAuth routes never charge.

**Independent test**: Read the rule text and confirm it describes charging failed callbacks and not charging successful ones, with no remaining statement that OAuth callbacks are never charged.

**Acceptance scenarios**:

1. Given the updated rule text, When a developer reads the statement about OAuth routes, Then it says failed callbacks charge the budget and successes do not.

## Requirements

- **FR-001**: The system MUST charge one unit of the per-address, per-provider failure budget for every callback that ends in a login-failure redirect: missing or invalid callback parameters, a state that does not match the provider the callback arrived for, an upstream exchange or identity failure, registration being disabled, an account that no longer exists, and token-issue failure.
- **FR-002**: The system MUST NOT charge a callback that succeeds, and MUST NOT charge a callback whose credentials were accepted and that parks the user for a second-factor challenge. A success MUST leave the budget unchanged: it neither consumes nor clears earlier spending.
- **FR-003**: The system MUST keep consulting the existing budget before processing a callback, and MUST reject with HTTP 429 carrying a retry hint once the budget for that address and provider is exhausted. Budget sizes, window, and lockout behaviour are unchanged.
- **FR-004**: Failure spending MUST stay isolated per network address and per provider; spending on one combination MUST NOT throttle a different combination.
- **FR-005**: The rate-limiter rule text MUST state that failed OAuth callbacks are charged and successful callbacks (including the second-factor park) are not charged.
- **FR-006**: Automated tests MUST cover the charging behaviour, MUST update the test that locks in the previous uncharged behaviour, and MUST fail if the charge on failure redirects is removed.

## Acceptance Criteria

- **AC-1**: Repeated failed callbacks from one address to one provider are throttled with HTTP 429 once the failure budget is exhausted; the first failure within budget still redirects to the login page with the existing failure message (covers FR-001, FR-003).
- **AC-2**: The HTTP 429 response carries a retry hint telling the caller when to try again (covers FR-003).
- **AC-3**: Successful callbacks leave the failure budget unchanged, covering both a completed sign-in and a callback parked for a second-factor challenge (covers FR-002).
- **AC-4**: Budgets stay isolated per network address and per provider, so exhausting one combination does not throttle another (covers FR-004).
- **AC-5**: The rate-limiter rule text states that failed OAuth callbacks are charged and successful callbacks are not charged (covers FR-005).
- **AC-6**: Tests fail if the failure charge is removed and pass with it present, including the updated test that previously locked in the uncharged behaviour (covers FR-006).

## Edge Cases

- Failures below the budget keep their current observable behaviour: a redirect to the login page with the same failure message. Only exhaustion changes the outcome, to HTTP 429.
- Every login-failure redirect counts the same. There is no cheaper or free failure category: invalid parameters, upstream failure, disabled registration, a vanished account, and token-issue failure each consume one unit.
- A failure that propagates as a server error rather than returning a login-failure redirect is not one of the enumerated failure redirects and keeps its current behaviour.
- Failures from one shared address (for example behind NAT) can throttle other users of that address and provider. This is the accepted tradeoff of the existing per-address limiter and is not changed by this work.
- The throttle check runs before the callback is processed, so an attempt rejected with HTTP 429 does not itself add a further charge.

## Out of Scope

- The authorize endpoint and the token endpoint keep their current check-only behaviour; neither gains a failure charge.
- Budget sizes, the window, and the lockout duration.
- Limiter storage, including any move beyond a single process.
- Resetting or clearing a budget on success.
- Any web-side change, and any change to login-failure redirect messages or destinations.

## Clarifications

- Q: Which callback exits charge the budget? -> A: All of them that return a login-failure redirect: missing or invalid parameters, provider mismatch on the saved state, upstream exchange or identity failure, registration disabled, vanished account, and token-issue failure. Every sign-in-failed redirect is a failed callback. (chosen by agent, Nov 2026)
- Q: Does a callback parked for a second factor count as a failure? -> A: No. The credentials were accepted, so it is a success and is uncharged, exactly like a completed sign-in. (chosen by agent, Nov 2026)
- Q: Are there blocking questions? -> A: No. The issue description plus the uniform failure-redirect shape of the callback settles the scope; there are no open clarification markers. (chosen by agent, Nov 2026)
