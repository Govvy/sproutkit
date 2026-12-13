# Feature Specification: Before-you-pull upgrade step and a CHANGELOG check for path-list changes

**Issue**: #1981  **Status**: Clarified  **Areas**: area:docs-agents, area:infra-ci

## User Scenarios and Testing

### User Story 1 - An adopter moves files before a release changes project-owned paths (Priority: P1)

An adopter who already keeps files under a path that a release newly declares
project-owned (v0.3.0: `apps/api/tests/project/**`, `apps/web/e2e/project/**`,
`docs/project/**`) reads the upgrade section for that release before merging the
tag. Today the section lists the new paths only as step 6, after the merge, so
the adopter learns about them after the pull.

**Independent test**: Read the v0.3.0 section of `docs/UPGRADING.md` from the top and check that the first action, before any merge instruction, names the new project-owned paths and says what to move.
**Acceptance scenarios**: 1. Given the v0.3.0 section, When an adopter follows it in order, Then the new project-owned paths and the move instruction appear before the instruction to merge the tag. 2. Given a path that is project-owned in `TEMPLATE_PATHS` at v0.3.0, When it is compared with the before-you-pull step, Then every path added to `TEMPLATE_PATHS` since v0.2.0 is named in that step.

### User Story 2 - A release cannot ship a path-list change without telling adopters (Priority: P1)

A maintainer promotes `dev` to `main`. If the promotion adds or removes a pattern
in `TEMPLATE_PATHS` and the same range does not mention that pattern in
`CHANGELOG.md`, the release-notes step fails and the promotion does not proceed.

**Independent test**: Run the release-notes self-test: a fixture range that changes `TEMPLATE_PATHS` with and without a CHANGELOG mention.
**Acceptance scenarios**:
1. Given a range that adds a pattern to `TEMPLATE_PATHS` and adds no CHANGELOG line containing that pattern, When release notes are generated, Then the command exits non-zero and names the pattern.
2. Given the same range with a CHANGELOG line added in the range that contains the pattern, When release notes are generated, Then the command exits 0.
3. Given a range that does not touch `TEMPLATE_PATHS`, When release notes are generated, Then behaviour and exit code are unchanged.
4. Given a range that removes a pattern with no CHANGELOG mention, When release notes are generated, Then the command exits non-zero and names the pattern.

### User Story 3 - Each per-release section can be followed top to bottom (Priority: P2)

An adopter upgrading follows one per-release section. It lists every step in
the order they run, including the steps it relies on from earlier sections,
with numbered steps and explicit cross-references, so "do §6, then §7" cannot
be applied in the wrong order.

**Independent test**: Read the v0.3.0 section and check that its numbered steps, in order, cover the merge, the one-time moves, installs, migration and verification, and that no step requires reading another section first to know when to run it.
**Acceptance scenarios**: 1. Given the v0.3.0 section, When its steps are read in order, Then the before-you-pull step precedes the merge step, the NATS drain precedes stopping the old API, and the migration step follows the merge. 2. Given any step that refers to another section, When it is read, Then it names the section and the exact steps or rows to run there and when.

## Requirements

- **FR-001**: The v0.3.0 upgrade section MUST start with a before-you-pull step that names the project-owned paths added in that release and tells the adopter what to move.
- **FR-002**: The release-notes command MUST detect added and removed patterns in `TEMPLATE_PATHS` between its two refs.
- **FR-003**: The release-notes command MUST fail with a non-zero exit and name each pattern when `CHANGELOG.md` has no line added in the same range that contains that pattern.
- **FR-004**: The release-notes command MUST print the same report and exit 0 when `TEMPLATE_PATHS` is unchanged in the range, or when every changed pattern is mentioned.
- **FR-005**: The release-notes self-test MUST cover the fail case and the pass case.
- **FR-006**: Each per-release section of `docs/UPGRADING.md` MUST number its steps in execution order, include the steps it takes from earlier sections, and cross-reference them by section and step.
- **FR-007**: `docs/UPGRADING.md` MUST state, once, the convention a new per-release section follows (before-you-pull step first, then the merge, then the numbered steps), and the maintainer docs MUST state the new release-notes check.

## Acceptance Criteria

- **AC-1**: The v0.3.0 section has a first step, before the merge instruction, naming `apps/api/tests/project/**`, `apps/web/e2e/project/**` and `docs/project/**` and what to move. (covers FR-001)
- **AC-2**: Release notes for a range that adds a `TEMPLATE_PATHS` pattern without a CHANGELOG line added in that range containing it exit non-zero, and the failure message names the pattern. (covers FR-002, FR-003)
- **AC-3**: Release notes for a range that removes a `TEMPLATE_PATHS` pattern without such a CHANGELOG line exit non-zero. (covers FR-002, FR-003)
- **AC-4**: Release notes for a range that changes `TEMPLATE_PATHS` and adds a CHANGELOG line containing every changed pattern exit 0 with the usual report. (covers FR-004)
- **AC-5**: Release notes for a range that leaves `TEMPLATE_PATHS` unchanged produce the same output and exit code as before this change. (covers FR-004)
- **AC-6**: `scripts/release-notes.test.sh` asserts AC-2, AC-3, AC-4 and AC-5 and passes locally and in the `release-notes` CI job. (covers FR-005)
- **AC-7**: In the v0.3.0 section every step is numbered in execution order, includes the §6 rows it needs at the point they run, and each cross-reference names a section and a step or row. (covers FR-006)
- **AC-8**: `docs/UPGRADING.md` states the per-release section convention, and `docs/FLEET.md` describes the new check next to the `release-notes` rows. (covers FR-007)
- **AC-9**: `CHANGELOG.md` `[Unreleased]` describes the new check and the reordered v0.3.0 section as maintainer tooling and docs, with no adopter action. (covers FR-007)

## Edge Cases

- A pattern changes only in a comment or blank line of `TEMPLATE_PATHS`: not a path-list change.
- A pattern is moved within the file or renamed in a way that adds one and removes one: both are reported.
- `TEMPLATE_PATHS` is absent at BASE or at HEAD: treat the missing side as empty, so all patterns of the other side count as added or removed.
- A CHANGELOG line that exists at BASE and contains the pattern does not count; only lines added in the range count.
- A pattern contains glob characters (`*`, `**`): the match is a literal string match, not a glob match.
- Several changed patterns, one mentioned: the command fails and names only the unmentioned ones.
- The range is empty or the refs are unknown: existing behaviour is unchanged.

## Out of Scope

- Rewriting §6 (the rename table) or sections other than the v0.3.0 per-release section; no earlier per-release section exists in `docs/UPGRADING.md`.
- Detecting other changes to adopter-facing behaviour in the range (renames, migrations).
- Moving or deleting adopter files automatically, or a script that performs the before-you-pull step.
- Changing `scripts/check-template-paths.sh`, `TEMPLATE_PATHS` content, or the promotion workflow beyond the failure the release-notes command already surfaces.

## Clarifications

- Q: Where does the check live, the release-notes command or a separate release PR check? -> A: In the release-notes command. The promotion workflow already runs it for every promotion, its self-test already runs in the `release-notes` CI job, and the issue allows either (`docs/FLEET.md` rows for `release-notes` and `promote`; `.github/workflows/promote.yml`). (chosen by agent, from the repo docs)
- Q: What counts as a mention? -> A: A line added to `CHANGELOG.md` in the same range that contains the pattern as a literal string. A mention that already exists at BASE would let a pattern change in a later release pass unannounced. (chosen by agent, from `docs/product/UPDATE-PATH.md` §3: a change that affects adopters must be announced, never silent)
- Q: Which list is "the project-owned path list"? -> A: `TEMPLATE_PATHS` only; it is the single manifest (`docs/UPGRADING.md` §4 stable surface, `TEMPLATE_PATHS` header). (chosen by agent, from the repo docs)
- Q: Which per-release sections are in scope? -> A: Only the v0.3.0 section (§7); it is the only one that exists. The convention is written down so later sections follow it. (chosen by agent, from `docs/UPGRADING.md`)
- Q: Should a failing check block the promotion? -> A: Yes. The promotion workflow runs the command under `set -euo pipefail`, so a non-zero exit stops the promotion and opens the blocked-promotion issue, which is the intended gate for a release that would surprise adopters (`docs/FLEET.md`, Promotion). (chosen by agent, from the repo docs)
