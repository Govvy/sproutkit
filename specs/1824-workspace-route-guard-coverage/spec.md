# Feature Specification: Per-Route Permission Guard Coverage for Workspace-Scoped Endpoints

**Issue**: #1824  **Status**: Clarified  **Areas**: area:api-http

## User Scenarios and Testing

### User Story 1 - Unguarded endpoint added to a guarded router is caught (Priority: P1)

A maintainer adds a new workspace-scoped endpoint to a router module that already declares guards, but forgets to declare a permission guard on the new endpoint. The automated suite fails, naming the new endpoint so the author can fix it before merge.

**Independent test**: add one workspace-scoped endpoint with no permission guard to any router that already has guarded endpoints, then run the suite and observe a failure naming that endpoint.

**Acceptance scenarios**:
1. Given a router module in which every existing endpoint declares a guard, When a new workspace-scoped endpoint without a permission guard is added to it, Then the suite fails and the failure names the endpoint.

### User Story 2 - Removed guard on an existing endpoint is caught (Priority: P1)

A maintainer accidentally or deliberately drops the permission guard from one existing workspace-scoped endpoint. The automated suite fails, naming the affected endpoint.

**Independent test**: remove the permission guard from exactly one existing guarded endpoint, then run the suite and observe a failure naming that endpoint.

**Acceptance scenarios**:
1. Given the suite passing on the current endpoint set, When the permission guard is removed from one existing workspace-scoped endpoint, Then the suite fails and the failure names that endpoint.

### User Story 3 - Legitimate non-standard guards stay explicitly allowlisted (Priority: P2)

A reviewer auditing guard coverage can see exactly which endpoints use a guard other than the standard workspace permission guard, and why each one is exempt. A newly added endpoint cannot silently inherit an exemption meant for a different endpoint.

**Independent test**: inspect the exemption list and confirm every entry is keyed by method and path with a stated reason; add a new endpoint at a new path and confirm no existing entry covers it.

**Acceptance scenarios**:
1. Given the exemption list, When a reviewer reads it, Then each entry states why its endpoint uses a different guard.
2. Given an exemption entry for one method and path, When a new endpoint is added at a different method or path, Then the existing entry does not exempt the new endpoint.

## Requirements

- **FR-001**: The suite MUST enumerate every registered HTTP endpoint and determine which ones are workspace-scoped (endpoints that read the workspace identity from the request).
- **FR-002**: Every workspace-scoped endpoint MUST declare a permission guard, except endpoints on an explicit exemption list.
- **FR-003**: The exemption list MUST be keyed by HTTP method and path, so an entry cannot exempt a different endpoint by position.
- **FR-004**: Each exemption entry MUST state its reason, covering exactly three categories: target-scoped endpoints guarded by a target-specific update check, deployment-wide endpoints guarded by a deployment-administration check, and the two documented endpoints that enforce key permissions inline as a known deviation.
- **FR-005**: Endpoints that are user-scoped by design and serve API-key-only callers MUST satisfy the coverage check through the key-scoped permission guard, which enforces the key's own permission list.
- **FR-006**: A coverage failure MUST identify each offending endpoint by HTTP method, path, and handler name.
- **FR-007**: The check MUST pin the current endpoint totals as a regression tripwire so silent growth or shrinkage of the endpoint set is noticed.
- **FR-008**: The new check MUST sit beside the existing registry-coverage check that asserts the opposite direction (guards covered by the permission registry), reusing its dependency-tree traversal shape.

## Acceptance Criteria

- **AC-1**: The suite passes with the exemption list in place (covers FR-002, FR-004, FR-005).
- **AC-2**: Adding an unguarded workspace-scoped endpoint to any guarded router fails the suite, and the failure names the HTTP method, path, and handler (covers FR-001, FR-002, FR-006).
- **AC-3**: Removing the permission guard from one existing endpoint fails the suite (covers FR-002, FR-006).
- **AC-4**: The exemption list is keyed by method and path; a new endpoint at a different method or path is not covered by any existing entry (covers FR-003).
- **AC-5**: Every exemption entry states its reason, and the entries cover only the three categories in FR-004 (covers FR-004).
- **AC-6**: The suite pins the measured totals (124 endpoints, 60 workspace-scoped, 60 guarded) and fails if they drift without a deliberate update (covers FR-007).
- **AC-7**: The check reuses the traversal shape of the existing registry-coverage check and lives beside it (covers FR-008).

## Edge Cases

- Endpoints with no workspace scope require no guard and are not flagged.
- A new workspace-scoped endpoint using the key-scoped permission guard passes (API-key-only callers).
- Deployment-wide endpoints are exempt only through explicit method-plus-path entries, not by module membership.
- An endpoint whose method or path changes no longer matches its old exemption entry and is re-evaluated.
- Deliberate endpoint additions or removals update the pinned totals in the same change; an unexplained drift fails.

## Out of Scope

- No runtime behavior change; this is an automated check for a documented convention only.
- No change to guard semantics, the permission catalog, or the web permission map.
- No migration of the two inline key-permission checks into a shared guard (tracked separately).
- No change to file-level search checks in the conventions document.

## Clarifications

- Q: Where should the new check live, given the related registry-coverage check has already landed? -> A: Beside the existing registry-coverage check, reusing its traversal shape (chosen by agent, per the issue Notes).
- Q: Should the current endpoint totals be pinned in the check even though they will drift as endpoints are added? -> A: Yes; the pinned totals are a deliberate regression tripwire and are updated in the same change as any endpoint addition or removal (chosen by agent).
- Q: Which guard satisfies the check for the API-key-only user-scoped endpoints? -> A: The key-scoped permission guard, which enforces the key's own permission list (chosen by agent).
- Q: What must a failure report identify? -> A: HTTP method, path, and handler name for each offending endpoint (chosen by agent).
