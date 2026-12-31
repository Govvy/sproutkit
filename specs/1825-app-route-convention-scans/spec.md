# Feature Specification: Web route convention scans

**Issue**: #1825  **Status**: Draft  **Areas**: area:web-app

## User Scenarios and Testing

### User Story 1 - Signed-out visitors only reach public pages (Priority: P1)

A person without a session who opens any private page is sent to sign in, while
the documented public pages (sign in, registration, password recovery, invitation
acceptance, OAuth callback, email verification, plus the catch-all redirects) stay
reachable without a session.

**Independent test**: move one private route outside the authenticated layout and
run the web unit suite — the layout-guard scan fails and names that route.

**Acceptance scenarios**:

1. Given a signed-out visitor, When they open a private page, Then they are sent
   to sign in.
2. Given a signed-out visitor, When they open a documented public page, Then the
   page renders without a session.

### User Story 2 - Every resource has permission coverage (Priority: P1)

A workspace member sees only the actions their role permits: each registered
resource maps to backend permission strings, except the documented exceptions
whose gating lives elsewhere (inbox scopes no role holds; the admin layout that
blocks non-superusers).

**Independent test**: register a new resource with no permission-map entry and run
the web unit suite — the coverage scan fails and names that resource.

**Acceptance scenarios**:

1. Given a new resource that needs a permission, When it is registered, Then it
   has a permission-map entry.
2. Given one of the four documented exceptions, When the coverage scan runs, Then
   it passes because the exception is allowlisted with its reason.

### User Story 3 - Every create flow has a create page (Priority: P2)

A user who can create something reaches the create page through the standard
create control, because each resource that declares a create action has a
matching create route.

**Independent test**: declare a create action on a resource with no matching
route and run the web unit suite — the pairing scan fails and names that
resource.

**Acceptance scenarios**:

1. Given a resource with a create action, When the user activates create, Then a
   create page opens at the matching route.
2. Given a resource with no create action, When the pairing scan runs, Then it
   requires no route for that resource.

## Requirements

- **FR-001**: The scans MUST assert that every route outside the authenticated
  layout belongs to the documented public set (covers the authenticated-layout
  rule, CONV-AUTH-04).
- **FR-002**: The scans MUST assert that every registered resource has a
  permission-map entry, except the four documented exceptions, each allowlisted
  with its reason (covers the permission-gating rule, CONV-AUTH-05).
- **FR-003**: The scans MUST assert that every resource declaring a create action
  has a matching create route (covers the create-registration rule, CONV-FE-01).
- **FR-004**: The scans MUST run as part of the existing web unit test suite with
  no new toolchain or runtime dependency.
- **FR-005**: The scans MUST read the route registry as text and MUST NOT load UI
  modules, since the test runner cannot load component files.
- **FR-006**: Each failure MUST name the offending route path or resource name
  and MUST NOT dump the whole registry text.
- **FR-007**: Each assertion MUST stay narrow (one route path or one resource
  name) and fail loudly if the registry is restructured, rather than falling
  back to a broad match.

## Acceptance Criteria

- **AC-1**: The web unit suite passes with the new scans included (covers FR-004,
  FR-005).
- **AC-2**: Moving a private route outside the authenticated layout makes the
  suite fail and the output names that route path (covers FR-001, FR-006,
  FR-007).
- **AC-3**: Registering a resource with no permission-map entry makes the suite
  fail and the output names that resource (covers FR-002, FR-006, FR-007).
- **AC-4**: Declaring a create action with no matching route makes the suite fail
  and the output names that resource (covers FR-003, FR-006, FR-007).
- **AC-5**: The documented public set and the four permission exceptions are
  asserted exactly as documented; adding any other public route or unmapped
  resource fails the suite (covers FR-001, FR-002).
- **AC-6**: No failure output contains the whole registry text (covers FR-006).

## Edge Cases

- Catch-all and redirect routes count as part of the public set only where the
  documented rule places them; a new catch-all outside it fails.
- Nested routes (settings layouts, member editor sections, generated
  project-owned pages) are inside the authenticated layout; a scanner that cannot
  resolve a generated route must fail loudly rather than silently pass.
- Hidden resources are not exempt from permission coverage unless they are one
  of the four documented exceptions.
- A resource with a list view but no create action needs no create route.
- If the registry becomes too irregular to scan reliably, the fallback (a
  committed manifest read by both the application and the test) is a separate
  decision, not a broader pattern match in this change.

## Out of Scope

- Any runtime, routing, or guard behaviour change; the change is tests only.
- Server-side route contract checks, which belong to the sibling API-side item.
- The manifest fallback described above.
- Migrating pages listed as known deviations of the create/list rules.
- New public pages or new exception kinds; those need a decision record first.

## Clarifications

- No open points. The description, the triage comment, and the architecture
  conventions settle the public set, the four permission exceptions with reasons,
  the create-pairing rule, the text-scan constraint, and the narrow-failure
  style, so no clarification questions were raised.
