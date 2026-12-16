# Feature Specification: conventions grep check

**Issue**: #1822 **Status**: Clarified **Areas**: area:infra-ci

## User Scenarios and Testing

### User Story 1 - Maintainer runs the conventions check locally (Priority: P1)

A maintainer working on the codebase runs a single check command from the repository root to verify that no new violations of the greppable architecture conventions were introduced.

**Independent test**: On a clean branch the command exits 0 with a passing message; after planting a violation of any covered rule, it exits non-zero and names the violated rule.

**Acceptance scenarios**:
1. Given a clean working tree on the default branch, When the maintainer runs the check command, Then it exits 0 and reports success.
2. Given a planted string-literal event subject, When the maintainer runs the check command, Then it exits non-zero and names the subject-constant rule.
3. Given a planted concatenated subject constant, When the maintainer runs the check command, Then it exits non-zero and names the subject-constant rule.

### User Story 2 - Continuous integration blocks new violations (Priority: P1)

A contributor opens a pull request that introduces a convention violation; the CI workflow runs the same check and fails the pull request so the violation is caught before merge.

**Independent test**: A pull request containing one planted violation per covered rule produces a failing check job; a clean pull request passes.

**Acceptance scenarios**:
1. Given a pull request with a newly added direct framework import outside the event-driver boundary, When the CI workflow runs, Then the conventions job fails and names the driver-boundary rule.
2. Given a pull request with no new violations, When the CI workflow runs, Then the conventions job passes.

### User Story 3 - Contributor diagnoses and fixes a violation (Priority: P2)

A contributor whose pull request failed the check reads the failure output and locates the offending line and rule without guessing.

**Independent test**: For each covered rule, the failure output contains the rule identifier and the offending location.

**Acceptance scenarios**:
1. Given a failing check, When the contributor reads the output, Then it names the violated rule identifier and the file and line responsible.

## Requirements

- **FR-001**: The check MUST evaluate every greppable rule assigned to this change: the event-subject rules (string-literal subjects and concatenated subject constants), the event-driver import boundary, the event-subscription boundary, the UTC-timestamp rule, and the settings-access rule. The migration revision-id filename check is out of scope for this change and belongs to the follow-up issue.
- **FR-002**: The check MUST be green on the default branch by allowlisting exactly the pre-existing deviations, with each allowlist entry keyed to its location so a moved line does not silently stay allowlisted. The allowlist covers exactly the pre-existing matches on the branch at implementation time (one concatenated-subject deviation and two settings-access matches), and the same change adds a known-deviations record for the settings-access rule listing both matches. The pre-existing matches are not refactored in this change, which is check-only.
- **FR-003**: The check MUST follow the established check-script conventions of the repository: print a passing message on success, and on failure print the violated rule identifier with the offending location and exit non-zero.
- **FR-004**: The continuous-integration workflow MUST run the check as its own job beside the existing migration-hygiene job, on the same pull-request events, and a violation MUST fail the pull request.
- **FR-005**: The conventions document MUST mark the candidate row for the event rules implemented, and the candidate row for the data rules implemented for the timestamp and settings-access rules only, with the row stating that the revision-id filename check is pending the follow-up issue.
- **FR-006**: The change MUST NOT alter runtime behaviour; it adds only a check, its command-runner wiring, CI wiring, and documentation status.

## Acceptance Criteria

- **AC-1**: The check command exits 0 on the branch with no new violations. (covers FR-001, FR-002)
- **AC-2**: Planting a violation of each covered rule (string subject, concatenated subject, direct framework import, direct subscription call, naive timestamp call, direct environment read) turns the check red and the output names the corresponding rule identifier. (covers FR-001, FR-003)
- **AC-3**: Moving an allowlisted line to a new location does not stay silently allowlisted; the check either passes only at the recorded location or fails with the rule identifier. (covers FR-002)
- **AC-4**: The CI workflow runs the check on pull requests and fails the pull request when a violation is planted. (covers FR-004)
- **AC-5**: The candidate rows of the conventions document reflect the implemented state for the rules covered by this change. (covers FR-005)
- **AC-6**: No production code path, configuration default, or migration is modified by this change. (covers FR-006)

## Edge Cases

- A violation planted in a newly added file is detected, not only violations in existing files.
- An allowlist entry whose recorded line drifts (code moves above it) stops matching rather than masking a new violation elsewhere.
- The string-subject detection behaves identically in the local and CI environments (same pattern semantics and exit-code contract).
- A clean tree with only the allowlisted deviations still exits 0; any additional match fails.
- The CI job does not duplicate or replace the existing migration-hygiene job; both run.

## Out of Scope

- Fixing the pre-existing deviations themselves (removing dead fallback code or rerouting direct reads through the approved abstractions); those are the same or a follow-up change.
- The test-based candidate rules (workflow-registry wiring, per-route authorization, HTTP-contract properties, frontend route and permission maps, settings-file consistency); each has its own issue.
- Changing the meaning or wording of any convention rule; this change only enforces the rules as written.
- The migration revision-id filename check ships in the follow-up issue, not here.
- No refactoring of the pre-existing deviations; this change is check-only.

## Clarifications

- Q: Does this change include the migration revision-id filename check, or only the six grep rules? -> A: Only the six grep rules; the filename check belongs to the follow-up issue. (chosen by person)
- Q: Which settings-access matches are allowlisted, and does this change add a known-deviations record for the settings-access rule? -> A: Allowlist exactly the pre-existing matches on the branch (two), each keyed by location, and add the missing known-deviations record for them in the same change; no refactoring. (chosen by person)
- Q: Is the shared data-rules candidate row marked implemented in full by this change, or only for the rules covered here? -> A: Marked implemented only for the timestamp and settings-access rules, stating the filename check is pending the follow-up issue; the event-rules row is marked implemented in full. (chosen by person)
