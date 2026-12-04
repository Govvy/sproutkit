# Feature Specification: Route contract checks

**Issue**: #1826  **Status**: Clarified  **Areas**: area:api-http

## User Scenarios and Testing

### User Story 1 - Delete routes return empty success (Priority: P1)
A maintainer adds or edits a delete endpoint and expects the suite to confirm it declares the empty-success status, so clients can rely on one delete contract.
**Independent test**: Add a delete route without the empty-success status and run the contract suite; it fails and names the offending method and path.
**Acceptance scenarios**:
1. Given a delete route exists, When the contract suite runs, Then every delete route declares the empty-success status.

### User Story 2 - Create routes return created status (Priority: P1)
A maintainer adds a creation endpoint and expects the suite to confirm it declares the created status, while action endpoints that legitimately return other success codes stay allowlisted with a reason each.
**Independent test**: Add a resource-creating post route without the created status and run the suite; it fails and names the method and path.
**Acceptance scenarios**:
1. Given a post route that creates a resource, When the contract suite runs, Then it declares the created status unless it is on the documented action allowlist.
2. Given an action post route on the allowlist, When the suite runs, Then it passes and each entry carries a comment stating why the non-created code is correct.

### User Story 3 - List routes keep the shared pagination contract (Priority: P1)
A maintainer adds a list endpoint and expects the suite to confirm it follows the shared list contract (array body plus total-count header built through the shared query helper with explicit sort/filter whitelists), so the frontend data layer keeps working unchanged.
**Independent test**: Add a route that sets the total-count header without going through the shared query helper and run the suite; it fails and names the method and path.
**Acceptance scenarios**:
1. Given any route that sets the total-count header, When the contract suite runs, Then that route applies the shared query helper.
2. Given the one known non-conforming list endpoint, When the suite runs, Then it passes via a documented temporary allowlist entry that references this issue as its follow-up.

### User Story 4 - Error and datetime conventions stay intact (Priority: P2)
A maintainer edits error handling or datetime serialization and expects the suite to confirm errors use the framework exception mechanism and datetimes carry a UTC offset via the shared helpers.
**Independent test**: Introduce a manually built error response or a naive datetime serialization in route code and run the suite; it fails.
**Acceptance scenarios**:
1. Given the route layer, When the contract suite runs, Then no route builds an error response manually.
2. Given the route layer, When the contract suite runs, Then no naive datetime serialization remains.

## Requirements

- **FR-001**: The system MUST verify every delete route declares the empty-success status.
- **FR-002**: The system MUST verify every resource-creating post route declares the created status.
- **FR-003**: The system MUST maintain an allowlist of action post routes that legitimately return other success codes, with one documented reason per entry.
- **FR-004**: The system MUST verify every route that sets the total-count header goes through the shared list-query helper.
- **FR-005**: The system MUST verify no route builds an error response manually instead of raising through the framework exception mechanism.
- **FR-006**: The system MUST verify no naive datetime serialization remains in the route layer.
- **FR-007**: The system MUST key every allowlist entry by HTTP method and path, never by position or index.
- **FR-008**: The system MUST name the offending method and path in each failure message.
- **FR-009**: The system MUST derive its assertions by introspecting the running application routes, not by duplicating a hardcoded route list.

## Acceptance Criteria

- **AC-1**: The contract suite passes on the branch with the documented allowlists in place. (covers FR-001, FR-002, FR-003, FR-004, FR-005, FR-006)
- **AC-2**: Adding a delete route without the empty-success status fails the suite and the failure names the method and path. (covers FR-001, FR-008)
- **AC-3**: Adding a resource-creating post route without the created status fails the suite and the failure names the method and path. (covers FR-002, FR-008)
- **AC-4**: Adding a route that sets the total-count header without the shared query helper fails the suite and the failure names the method and path. (covers FR-004, FR-008)
- **AC-5**: Every allowlist entry is keyed by method and path, and every action post entry carries a comment stating why its status code is correct. (covers FR-003, FR-007)
- **AC-6**: The known non-conforming list endpoint is either migrated to the shared helper (no allowlist needed) or covered by a temporary allowlist entry that references this issue as its follow-up. (covers FR-004, FR-007)
- **AC-7**: The suite passes alongside the existing API test suite with no runtime behavior change. (covers FR-009)

## Edge Cases

- A new action post route that legitimately returns a non-created code needs an allowlist entry with its reason; without one the suite fails.
- The temporary allowlist entry for the known non-conforming list endpoint must not silently become permanent; it references this issue so the follow-up migration stays tracked.
- Routes that return paginated data without the total-count header are outside this check; the check triggers on the header.
- Failure output must identify the route even when several routes share the same path prefix.

## Out of Scope

- Migrating the known non-conforming list endpoint to the shared helper as a runtime change (that migration is a separate change with its own issue if the allowlist path is taken).
- New runtime endpoints, schema changes, or client changes.
- Other convention checks owned by sibling issues (event subjects, auth placement, UUID params, config and data rules).

## Clarifications

- Q: Should this change migrate the known non-conforming list endpoint, or land the check with a temporary allowlist entry pointing at a follow-up? -> A: Land the check with a temporary allowlist entry that references this issue; no runtime change in this item (Gate 0: tests for documented conventions, no runtime change). A separate change can do the migration. (chosen by agent)
- Q: Which post routes belong on the permanent action allowlist? -> A: The action routes named in the issue (suspend, reactivate, transfer, accept, decline, redeliver, plus the token and credential routes), each with a one-line reason; any new action route needs its own entry. (chosen by agent)
- Q: How are allowlist entries keyed so reordering routes cannot silently re-target them? -> A: By HTTP method and path, never by index. (chosen by agent)
