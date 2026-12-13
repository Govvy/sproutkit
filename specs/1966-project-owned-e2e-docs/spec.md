# Feature Specification: Project-owned paths for web e2e tests and adopter docs

**Issue**: #1966  **Status**: Clarified  **Areas**: area:infra-ci, area:web-e2e, area:docs-agents

## User Scenarios and Testing

### User Story 1 - Add web e2e specs without touching template-owned paths (Priority: P1)

An adopter writes end-to-end specs for their own features. They need a
documented location that the template never changes and that the e2e runner
already collects, so a template update cannot conflict with their specs.

**Independent test**: place a passing spec in the project-owned e2e location and
run the repo's web e2e command with no configuration change; the spec runs.

**Acceptance scenarios**:
1. Given a spec in the project-owned e2e location, When the web e2e command runs, Then that spec is collected and executed without any runner configuration change.
2. Given the template ships the project-owned e2e location, When an adopter opens it, Then a placeholder explains that the location is project-owned.

### User Story 2 - Keep adopter documentation out of template-owned paths (Priority: P1)

An adopter writes their own documentation. They need a documented
project-owned docs location that template releases never change.

**Independent test**: read the update documentation and the ownership manifest;
both list the project docs location as project-owned.

**Acceptance scenarios**:
1. Given the template ships the project docs location, When an adopter opens it, Then a placeholder explains that the location is project-owned.
2. Given a file in the project docs location, When the update path check runs over a range that changes it, Then the file is not reported as template-owned.

### User Story 3 - The path check stays quiet about both locations (Priority: P1)

An adopter runs the update path check before merging a template release. Files
under the two locations must not be reported as template-owned, and the check's
self-test must prove it.

**Independent test**: run the path check self-test; it fails if a file under
either location appears in the report.

**Acceptance scenarios**:
1. Given changes under the project e2e location and the project docs location, When the path check runs, Then neither is listed.
2. Given a change to a template-owned file in the same range, When the path check runs, Then that file is still listed.

## Requirements

- **FR-001**: The system MUST list the project e2e location and the project docs location as project-owned in the ownership manifest.
- **FR-002**: The path check MUST NOT report files under either location as template-owned.
- **FR-003**: The path check self-test MUST fail when a file under either location is reported.
- **FR-004**: A spec placed in the project e2e location MUST be collected by the web e2e command with no runner configuration change.
- **FR-005**: The template MUST ship a placeholder in each location so the locations are discoverable.
- **FR-006**: The update documentation (take-an-update section) MUST list both locations among the project-owned paths.
- **FR-007**: The admission document's update-safety gate MUST state that the template does not change either location.

## Acceptance Criteria

- **AC-1**: The path check skips files under the project e2e location and the project docs location, and still lists template-owned files in the same range (covers FR-001, FR-002).
- **AC-2**: The path check self-test places changes under both locations and fails if either is reported (covers FR-003).
- **AC-3**: A passing spec under the project e2e location runs and passes in the web e2e command with no configuration change (covers FR-004).
- **AC-4**: Each location contains a placeholder that states it is project-owned (covers FR-005).
- **AC-5**: The update documentation's project-owned path list names both locations, and the admission update-safety gate names both as untouched by template changes (covers FR-006, FR-007).
- **AC-6**: The ownership manifest, the update documentation and the admission document list the same project-owned paths (covers FR-001, FR-006, FR-007).

## Edge Cases

- The placeholder in the e2e location is not a spec file and must not be run or fail the e2e command.
- The e2e location is also type-checked by the web project; an empty location must not break the type check.
- Subtree imports: the manifest patterns apply under the import prefix, so both locations are skipped there as well.
- A template release that later adds files under either location would be hidden by the path check; the manifest and docs state that the template does not do this.

## Out of Scope

- A shared helper layer, fixtures or mock API changes for project specs.
- Changes to the web e2e runner configuration or the CI e2e workflow.
- Moving existing template docs or specs.
- A second manifest entry for any other project-owned path.

## Clarifications

- Q: What is the project docs path? -> A: `docs/project/**`, as proposed in the issue body (chosen by agent, source: issue body).
- Q: The issue names `make web-e2e`, but the repo has no such target. Which command proves AC-3? -> A: the existing `make web-test-e2e`; no alias is added (docs/FLEET.md and AGENTS.md define no `web-e2e` target; YAGNI) (chosen by agent).
- Q: ADMISSION Gate 2 has no list of project-owned paths today. What does "add to Gate 2" mean? -> A: add one rule to Gate 2 stating that a change does not edit the project-owned paths listed in the manifest, naming the two new paths with the existing ones; docs/product/ADMISSION.md Gate 2 is the update-safety gate (chosen by agent).
- Q: Does the e2e runner pick up the project location without configuration change? -> A: yes. The runner's test directory is the parent e2e directory and it matches spec files recursively; the placeholder is not a spec file (confirmed in the runner config, chosen by agent).
- Q: Which area label does the change carry? -> A: one area, `infra` (manifest, script, docs, placeholders), as stated in the issue body and docs/product/ADMISSION.md Gate 2 (one area per change) (chosen by agent).
