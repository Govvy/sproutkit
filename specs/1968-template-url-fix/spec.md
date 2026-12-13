# Feature Specification: Template URL points at the existing repository; CI self-test runs

**Issue**: #1968  **Status**: Clarified  **Areas**: area:infra-ci, area:docs-agents

## User Scenarios and Testing

### User Story 1 - Adopter clones the template (Priority: P1)
A new adopter follows the seed steps in the upgrade guide to clone a release tag, and later adds the template as a read-only remote. Both commands must reach a repository that exists.
**Independent test**: run the documented clone command and the documented remote-add and fetch commands against the URL as written.
**Acceptance scenarios**: 1. Given the guide's clone command with a real release tag, When it is run, Then the clone succeeds. 2. Given the guide's remote-add and fetch commands, When they are run, Then the tags are fetched.

### User Story 2 - Template repository CI runs its self-test (Priority: P1)
A maintainer pushes to the template repository and expects the template-paths job to run the path-check self-test and to fail the build when the self-test fails.
**Independent test**: read the CI job definition and run the self-test script locally.
**Acceptance scenarios**: 1. Given the workflow runs in the template repository, When the job starts, Then it takes the self-test branch, not the derived-project branch. 2. Given the self-test fails, When the job ends, Then the workflow run is red. 3. Given the workflow runs in a derived project, Then the job stays advisory and still fetches tags from the template remote.

### User Story 3 - Docs do not claim a rename that has not happened (Priority: P2)
A reader of the migration section is not told that the repository slug changed or that GitHub redirects an old slug.
**Independent test**: search the repository for the old slug and read the last row of the migration table.
**Acceptance scenarios**: 1. Given the repository after the change, When searched for the non-existent slug, Then there are no matches.

## Requirements
- **FR-001**: Every clone, remote and fetch URL for the template in the docs MUST name the repository `kinged007/saas-template`.
- **FR-002**: The template-paths CI job MUST detect the template repository by its real slug `kinged007/saas-template` and run the self-test there.
- **FR-003**: In the template repository the template-paths job MUST NOT be allowed to fail silently: a failing self-test fails the workflow.
- **FR-004**: In derived projects the job MUST remain advisory and keep using the template remote.
- **FR-005**: The migration section of the upgrade guide MUST NOT state that a repository slug rename has happened or that GitHub redirects the old slug.
- **FR-006**: No tracked file MUST reference `kinged007/sproutkit` as a URL or repository slug.

## Acceptance Criteria
- **AC-1**: A search of all tracked files except `specs/1968-template-url-fix` (which names the old slug) for `kinged007/sproutkit` returns no match. (covers FR-001, FR-006)
- **AC-2**: The clone, remote-add and fetch commands in the upgrade guide name `https://github.com/kinged007/saas-template.git` and succeed when run as written. (covers FR-001)
- **AC-3**: In the template-paths job, the template repository is recognised by the slug `kinged007/saas-template` in both the failure-tolerance setting and the origin check, so the self-test branch runs there. (covers FR-002)
- **AC-4**: In the template repository the template-paths job is not marked as allowed to fail, so a failing `scripts/check-template-paths.test.sh` fails the workflow. (covers FR-003)
- **AC-5**: In a derived project the job stays advisory and still adds the template remote at the corrected URL and fetches its tags. (covers FR-004)
- **AC-6**: The last row of the migration table no longer says GitHub redirects the old slug, and no text in the guide implies a slug rename has occurred. (covers FR-005)
- **AC-7**: `scripts/check-template-paths.test.sh` passes when run locally on the branch. (covers FR-003)

## Edge Cases
- The origin URL may be an ssh or https form, with or without `.git`; the origin check matches on the slug substring as before.
- A fork under another owner takes the derived-project branch and remains advisory.
- The self-test has not run in CI since the rebrand; it may fail on first run and the failure must then be fixed in this change or reported.
- Generic mentions of the product name `sproutkit` (package names, directories, chart path) are not URLs or slugs of the template repository and stay.

## Out of Scope
- Renaming the GitHub repository.
- Changing any other rebrand identifier.
- Branch protection or required-check settings.

## Clarifications
- Q: Which other files reference the wrong slug besides the guide and the CI file? -> A: The product update-path document (a reproduction command) and the earlier rebrand spec (a sentence about the new slug). Both are covered by AC-1 ("no file"), so both are updated. (chosen by agent; cites the issue AC "No file references kinged007/sproutkit" and docs/product/UPDATE-PATH.md)
- Q: What happens to the last row of the migration table, which maps the old repository URL to the sproutkit one? -> A: The row is removed, because it describes a rename that has not happened; the owner decision says to drop the redirect sentence and to change the URLs in the same step as a future rename. (chosen by agent; cites the issue Decision and docs/UPGRADING.md)
- Q: If the self-test fails once it runs on this repository, is the fix in scope? -> A: Yes, a fix to the script or a fixture needed to make AC-7 pass is in scope; a failure outside the path-check script is reported, not fixed. (chosen by agent; cites the issue AC "fails the build when it fails")
