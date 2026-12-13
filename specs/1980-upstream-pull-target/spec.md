# Feature Specification: make upstream-pull TAG=vX.Y.Z for root and subtree checkouts

**Issue**: #1980  **Status**: Clarified  **Areas**: area:infra-ci

## User Scenarios and Testing

### User Story 1 - Take a template update with one command (Priority: P1)
An adopter who keeps the template at the repository root runs one command with a release tag. The command fetches the tag, merges it, records the tag, reports the template-owned files that changed and checks the migrations. Today the adopter runs each step by hand (docs/UPGRADING.md §2).
**Independent test**: In a fixture repository with a `template` remote holding a newer tag, run the command with that tag and check the merge result, `.template-version` and the printed report.
**Acceptance scenarios**:
1. Given a clean root checkout whose `template` remote has tag `vX.Y.Z`, When the command runs with `TAG=vX.Y.Z`, Then the tag is merged, `.template-version` contains `vX.Y.Z`, the path report runs from the pre-pull commit to HEAD and the migration check runs.
2. Given the same checkout, When the pull completes, Then no push happened and no commit exists beyond the one the merge created.

### User Story 2 - Take a template update in a prefix checkout (Priority: P1)
An adopter who keeps the template under a prefix (`git subtree`, docs/UPGRADING.md §5) runs the same command from the template directory and gets the same result without choosing the subtree commands or the commit range by hand.
**Independent test**: In a fixture repository with the template imported under a prefix, run the command with a newer tag and check the subtree pull, `.template-version` under the prefix and the printed report.
**Acceptance scenarios**:
1. Given a clean checkout where the template root is a subdirectory of the git top level, When the command runs with a valid tag, Then the tag is pulled into that prefix with a squashed subtree pull, `.template-version` under the prefix contains the tag, and the path report compares the project commit before the pull with HEAD.

### User Story 3 - Stop early with a clear message (Priority: P1)
An adopter who forgets the tag, has uncommitted changes, names a tag that does not exist, or hits a path-check failure gets a message that names the cause and the next action, and nothing is changed before the check that failed.
**Independent test**: Run the command with a missing `TAG`, with a dirty tree and with an unknown tag; each exits non-zero with a message and leaves the tree and `.template-version` unchanged.
**Acceptance scenarios**:
1. Given no `TAG`, When the command runs, Then it exits non-zero with a usage message and changes nothing.
2. Given uncommitted changes, When the command runs, Then it exits non-zero naming the dirty tree and changes nothing.
3. Given a tag the `template` remote does not have, When the command runs, Then it exits non-zero naming the tag.
4. Given the path report fails, When the command runs, Then it exits non-zero with the report's message and does not run the migration check.

### User Story 4 - Documented as the preferred path (Priority: P2)
An adopter reading the upgrade guide finds the command first and the manual steps as the explanation of what it does.
**Independent test**: Read docs/UPGRADING.md and check that the command is described as preferred and the manual steps remain.
**Acceptance scenarios**:
1. Given the guide, When an adopter reads §2 and §5, Then each names the command as the preferred path and keeps the manual steps.

## Requirements
- **FR-001**: The system MUST provide a `make upstream-pull TAG=<tag>` target.
- **FR-002**: The system MUST fetch the tag from the `template` remote before changing anything.
- **FR-003**: The system MUST detect whether the template root is the git top level (root checkout) or a subdirectory of it (prefix checkout), and merge the tag for a root checkout or run a squashed subtree pull into that prefix for a prefix checkout.
- **FR-004**: The system MUST write the tag to `.template-version` only after the pull succeeds.
- **FR-005**: The system MUST run the template path report from the project commit recorded before the pull to HEAD, and the migration check after it.
- **FR-006**: The system MUST exit non-zero with a message that names the cause and the next action when `TAG` is missing, the tree is dirty, the `template` remote is missing, the tag cannot be fetched, the pull stops on conflicts, or the path report fails.
- **FR-007**: The system MUST NOT push and MUST NOT create a commit other than the one the pull creates.
- **FR-008**: The system MUST print the next steps from docs/UPGRADING.md after a successful run.
- **FR-009**: The system MUST resolve an annotated tag and its peeled commit to the same result.
- **FR-010**: A shell test MUST cover argument validation, and run in the same CI job as the existing path-report self-test.
- **FR-011**: docs/UPGRADING.md MUST describe the command as the preferred path and keep the manual steps as the explanation of what it does.

## Acceptance Criteria
- **AC-1**: With a missing or empty `TAG`, the command exits non-zero, prints a usage message and changes nothing (covers FR-001, FR-006).
- **AC-2**: With uncommitted changes, the command exits non-zero naming the dirty tree and changes nothing (covers FR-006).
- **AC-3**: With no `template` remote, or a tag the remote does not have, the command exits non-zero naming what is missing, before any merge (covers FR-002, FR-006).
- **AC-4**: In a root checkout, a valid tag is merged, `.template-version` holds the tag, the path report runs from the pre-pull commit to HEAD and the migration check runs (covers FR-002, FR-003, FR-004, FR-005).
- **AC-5**: In a prefix checkout, a valid tag is pulled into the prefix with a squashed subtree pull, `.template-version` under the prefix holds the tag and the path report compares project commits (covers FR-003, FR-004, FR-005).
- **AC-6**: When the pull stops on conflicts, `.template-version` is unchanged and the message points to docs/UPGRADING.md (covers FR-004, FR-006).
- **AC-7**: When the path report fails, the command exits non-zero with that message and the migration check does not run (covers FR-005, FR-006).
- **AC-8**: After a successful run, no push has happened, no commit exists beyond the one the pull created, and the next steps are printed (covers FR-007, FR-008).
- **AC-9**: A lightweight tag and an annotated tag with the same target give the same result (covers FR-009).
- **AC-10**: The shell test covers AC-1 to AC-3 and runs in the CI job that runs `scripts/check-template-paths.test.sh` (covers FR-010).
- **AC-11**: docs/UPGRADING.md names the command as the preferred path in the root update (§2) and the subtree update (§5) and keeps the manual steps (covers FR-011).

## Edge Cases
- First sync of a root checkout whose history shares nothing with the template: the merge needs the unrelated-histories flag, as in docs/UPGRADING.md §2.
- The tag is already merged or equals the recorded version: the command reports that nothing is new and changes nothing.
- A prefix checkout whose prefix does not exist yet: the script itself lives under the prefix, so this cannot occur when it runs; a prefix never imported with `git subtree add` makes the subtree pull fail and the pull-failure message applies. Not covered by a test.
- Detached HEAD or an unfinished merge in progress: the command stops with a message.
- The command runs from a subdirectory other than the template root: it works from the template root, as the other scripts do.
- Untracked files count as a dirty tree only when they could be overwritten; ignored files do not count.

## Out of Scope
- Creating the `template-sync/<tag>` branch, committing `.template-version`, or resolving conflicts.
- Pushing, opening pull requests, or running the four verify commands of docs/UPGRADING.md §3 beyond the migration check.
- Adding the `template` remote or changing remote configuration.
- Changing `check-template-paths.sh` behaviour.

## Clarifications
- Q: Which remote is used? -> A: The remote named `template`, as in docs/UPGRADING.md §1 and §5; a missing remote is a clear error. (chosen by agent, from docs/UPGRADING.md)
- Q: How are root and prefix checkouts told apart? -> A: By whether the template root is the git top level, the same test `scripts/check-template-paths.sh` uses for its prefix handling. (chosen by agent, from docs/UPGRADING.md §5)
- Q: How are annotated and peeled tags handled? -> A: The command resolves the tag to its commit once and uses that commit for the "nothing to pull" ancestor check and the tag name for the pull, so both tag kinds give the same result. `.template-version` records the tag name as given. (chosen by agent, from docs/UPGRADING.md §2 and §5)
- Q: Does the command create the `template-sync/<tag>` branch or commit `.template-version`? -> A: No. The issue limits commits to those the pull creates; the next steps tell the adopter to branch beforehand and commit the recorded tag, as docs/UPGRADING.md §2 does. (chosen by agent, from the issue body)
- Q: Where does the shell test live? -> A: Next to `scripts/check-template-paths.test.sh` and runs in the same CI job (`template-paths`), per the triage comment; it uses local fixture repositories and no network. (chosen by agent, from the triage comment)
