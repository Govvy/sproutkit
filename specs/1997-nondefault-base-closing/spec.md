# Feature Specification: Merge queue closes issues merged to a non-default base

**Issue**: #1997  **Status**: Clarified  **Areas**: infra-ci

## User Scenarios and Testing

### User Story 1 - Closing resolved issues after a merge to a non-default base (Priority: P1)

A maintainer merging through the queue into the integration branch (which is not the repository default branch) needs every issue the pull request body resolves to be closed afterwards, with the usual closing comment naming the merge commit. The host reports no structured closing references for merges into a non-default base, so the queue must not depend on that report alone.

**Independent test**: With no structured closing references reported, run the merge-close step for a pull request whose body names issues with closing keywords; verify exactly those issues (that are still open) are closed. Separately, with structured references present, verify the result is exactly what it was before this change.

**Acceptance scenarios**:

1. Given the host reports no structured closing references and the body contains `Closes #N`, When a gated pull request is squash-merged into the integration branch, Then issue N is closed with a comment naming the merge commit if it is still open.
2. Given the host reports structured references (including open and already-closed ones), When the queue looks up the issues a merged pull request resolved, Then it returns exactly the open references and the body does not add, remove, or reorder any of them.
3. Given no structured references and a body with two closing keywords on one line (for example `Closes #N Fixes #M`, in any letter case), When the queue looks up resolved issues, Then both N and M are returned, once each.

### User Story 2 - Reopening issues when the queue reverts a merge (Priority: P2)

When the newest integration-branch commit turns integration CI red and the queue reverts it after a failed retry, the issues that merge closed must be reopened and labelled for a CI fix, even though the host reports no structured closing references for the original merge into a non-default base. Issues that are not currently closed must not be reopened or labelled as though they had been closed by the merge.

**Independent test**: With no structured closing references reported, run the revert/reopen step for a reverted merge whose original pull request body named an issue with a closing keyword; verify the issue is reopened and labelled only when it is currently closed, and is left untouched when it is still open.

**Acceptance scenarios**:

1. Given no structured references, a reverted merge whose pull request body contained `Closes #N`, and issue N currently closed, When the revert completes, Then N is reopened, commented with the failed run reference, and given the CI-fix label.
2. Given the same revert, but issue N still open (for example it was never actually closed), When the revert completes, Then N is not reopened, not commented on, and not given the CI-fix label by this path.
3. Given structured references present for the reverted pull request, When the queue looks up which issues to reopen, Then it returns exactly the currently-closed references, as before this change.

### User Story 3 - No spurious closures or reopens from incidental mentions (Priority: P3)

A maintainer reading pull request bodies that merely mention other issues or pull requests (including the pull request's own number) needs those mentions to cause no closures and no reopens. Only an explicit closing keyword resolves an issue.

**Independent test**: With no structured closing references reported, run both lookups for bodies containing only incidental number mentions, unrecognised verb variants, and bare second numbers after a keyword; verify both lookups return nothing for those mentions and no closing or reopening action is taken for them.

**Acceptance scenarios**:

1. Given no structured references and a body that mentions `#N` (including a pull request number) with no recognised closing keyword, When the queue looks up resolved issues, Then N is not returned and nothing is closed or reopened.
2. Given a body with `Closed #N` or `fix #N` and no recognised keyword, When the queue looks up resolved issues, Then nothing is returned for N.
3. Given a body with `Closes #N and #M`, When the queue looks up resolved issues, Then only N is returned; the bare `#M` has no keyword of its own and is not returned.

## Requirements

- **FR-001**: When the host reports at least one structured closing reference for a pull request, the queue MUST return exactly those references that match the state being sought (open issues for the merge-close lookup, closed issues for the revert/reopen lookup), in the order reported, and MUST NOT consult the pull request body to add, remove, or reorder results. This applies even when none of the reported references match the state being sought, in which case the result is empty and no fallback runs.
- **FR-002**: When the host reports no structured closing references for a pull request, the queue MUST derive candidate issue numbers from the pull request body for the merge-close lookup, using the grammar in FR-003.
- **FR-003**: The fallback grammar MUST recognise only the closing keywords `Closes`, `Fixes`, and `Resolves`, matched case-insensitively as whole words and each followed (after optional whitespace) by `#` and a number. Every recognised number requires its own preceding keyword, wherever it appears in the body, including multiple keywords on one line. Repeated references to the same number MUST be de-duplicated, preserving first-appearance order.
- **FR-004**: When the host reports no structured closing references, the same body-derived candidates MUST also be used for the revert/reopen lookup (the lookup seeking currently-closed issues to reopen after a revert). A pull request body carries no issue state, so fallback candidates are returned irrespective of the state being sought; the per-issue state check in FR-005 decides whether any action is taken.
- **FR-005**: Before closing or reopening any candidate issue found by the fallback, the queue MUST check that issue's current state: it MUST close only issues that are currently open, and MUST reopen (with its comment and CI-fix label) only issues that are currently closed. A candidate in the other state MUST be skipped with no closing or reopening action for that issue.
- **FR-006**: When the host reports no structured references and the body is empty, missing, or contains no recognised closing keyword, the queue MUST return no candidates and MUST take no closing or reopening action. Numbers mentioned without a recognised keyword — including pull request numbers and bare numbers following a keyword that named an earlier number (`Closes #N and #M`, `Closes #N, #M`) — MUST NOT be treated as resolved issues. Verb forms other than the three in FR-003 (for example `Closed #N`, `Close #N`, `fix #N`, `fixed #N`, `Resolve #N`, `resolved #N`) MUST NOT be recognised.
- **FR-007**: If the host's structured closing-reference response cannot be read or parsed, the queue MUST return no candidates for that lookup and MUST NOT fall back to the body. If the pull request body is unavailable on the revert/reopen path, the queue MUST return no reopen candidates for that path and the revert itself MUST still complete as before.
- **FR-008**: Automated tests in the existing stubbed test-harness style for this queue MUST cover FR-001 through FR-007, including both the merge-close and revert/reopen paths, multiple closing keywords on one line, repeated references, mixed letter case, the non-recognised variants and bare mentions in FR-006, and the state guard in FR-005.

## Acceptance Criteria

- **AC-1**: Given structured references present for a pull request, When either lookup runs, Then the result is exactly the reported references in the sought state (open for merge-close, closed for reopen), the body changes nothing, and pre-existing behaviour and tests for this case pass unchanged. (covers FR-001)
- **AC-2**: Given no structured references and a body containing recognised closing keywords, including multiple keywords on one line and mixed letter case, When the merge-close lookup runs after a successful squash merge to the non-default base, Then every keyword-named issue that is still open is closed with a comment naming the merge commit. (covers FR-002, FR-003, FR-005)
- **AC-3**: Given no structured references and a body repeating the same keyword-named number, When either lookup runs, Then that number appears exactly once, in first-appearance order relative to the other candidates; and given structured references present that name the same number as the body, When either lookup runs, Then the number appears once from the structured result and the body does not supplement it — including when no structured reference matches the state sought, where the result is empty and the body is ignored. (covers FR-001, FR-003)
- **AC-4**: Given no structured references and a body with no recognised closing keyword — empty body, bare `#N` mentions, pull request numbers mentioned without a keyword, `Closed #N` / `fix #N` variants, or a bare second number as in `Closes #N and #M` (only `#N` qualifies) — When either lookup runs, Then no candidate is returned for the non-qualifying mentions and nothing is closed or reopened for them. (covers FR-006)
- **AC-5**: Given no structured references, a merge reverted for red integration CI, and the original pull request body naming an issue with a recognised closing keyword, When the revert/reopen lookup runs, Then that issue is a reopen candidate: it is reopened with the failed-run comment and the CI-fix label if currently closed, and left completely untouched if currently open. The same body fallback that serves the merge-close lookup serves this path. (covers FR-004, FR-005)
- **AC-6**: Given a fallback candidate already closed on the merge-close path, When closing is attempted, Then it is skipped with no duplicate closing comment; and given a fallback candidate still open on the revert/reopen path, When reopening is attempted, Then it is skipped with no reopen comment and no CI-fix label. (covers FR-005)
- **AC-7**: Given an unreadable structured-reference response, When either lookup runs, Then no candidates are returned and the body fallback does not run, even if the body contains a recognised keyword; and given no structured references but an unavailable pull request body on the revert/reopen path, When the revert completes, Then nothing is reopened and the revert outcome is unaffected. (covers FR-007)
- **AC-8**: The queue's automated test suite, run in its existing harness style with no live host calls, covers AC-1 through AC-7 — structured-present unchanged behaviour, structured-empty fallback on both paths, multiple keywords on one line, repeated references, case-insensitivity, non-recognised variants, bare and pull-request-number mentions, and the per-issue state guard — and passes. (covers FR-008)

## Edge Cases

- Structured references present but none in the state sought (for example all already closed on a merge-close lookup): result is empty, the body is ignored, and no fallback runs.
- `Closes #N, #M` and `Closes #N and #M`: only N is recognised; M has no keyword of its own.
- Keyword-like words inside other words (a keyword that is not a whole word) do not qualify; letter case never matters.
- A keyword naming the pull request's own number or another pull request's number without a recognised keyword: not a candidate (shared issue/pull-request numbering means only the keyword test separates the two).
- A keyword-named number whose issue is already in the target state: returned as a fallback candidate, then skipped by the per-issue state check with no action (AC-6).
- Empty, missing, or unreadable pull request body: no candidates from that body; on the revert path the revert still completes (FR-007).
- Unreadable structured-reference response: no candidates and no body fallback, preserving the current fail-quiet behaviour for that lookup (FR-007).

## Out of Scope

- Editing pull request bodies, backfilling closing keywords into already-merged pull requests, or retrospectively closing or reopening issues from past merges.
- Changing the repository default branch, host settings, or the host's native closing-keyword behaviour.
- Recognising closing verb forms beyond `Closes`/`Fixes`/`Resolves`, bare numbers after a keyword, or number mentions without a keyword.
- Changing merge gates, trailer requirements, promotion between branches, or any behaviour for merges performed outside the queue.
- Supplementing a non-empty structured result from the body, or otherwise changing results when structured references are present.

## Clarifications

- Q: Does the body fallback also apply to the revert/reopen lookup that seeks currently-closed issues, or is that lookup deliberately limited to structured references? -> A: The same fallback applies to both lookups. The blind spot is symmetric on a non-default base: once the merge-close fallback closes keyword-named issues, a structured-only reopen lookup would leave them closed after a revert. Safety comes from the keyword grammar (FR-003/FR-006) plus the per-issue current-state check (FR-005): fallback candidates carry no state, so they are returned for either lookup and acted on only when the issue is currently in the state that lookup requires. (chosen by agent)
- Q: Which keyword forms count, and does a number need its own keyword? -> A: Only `Closes`, `Fixes`, and `Resolves`, case-insensitive, as whole words, each directly preceding its own `#number`. Other verb forms (`Closed`, `Close`, `fix`, `fixed`, `Resolve`, `resolved`) and bare second numbers (`Closes #N and #M`) do not count. This keeps the inherited scope and avoids treating descriptive mentions of past fixes as directives. (chosen by agent)
- Q: When structured references exist, does the body supplement them (union with de-duplication), or is the body consulted only when the structured result is empty? -> A: The body is consulted only when the structured result is empty (zero references returned, before any state filtering). When references are present, the result is exactly as before, the body is ignored, and on overlap the structured result is the sole source — existing behaviour is unchanged. (chosen by agent)
- Q: What happens when the structured response is unreadable, or the body is missing or unavailable? -> A: An unreadable structured response yields no candidates and no fallback. A missing/unavailable body yields no candidates; on the revert path the revert still completes and simply reopens nothing. (chosen by agent)
- Q: How are repeated keyword-named numbers ordered? -> A: De-duplicated, preserving first-appearance order in the body. Structured results keep their reported order and are never reordered by the body. (chosen by agent)
