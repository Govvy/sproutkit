# Implementation Plan: Merge queue closes issues merged to a non-default base

**Issue**: #1997 fix(infra): merge queue closes issues merged to non-default base
**Spec**: `specs/1997-nondefault-base-closing/spec.md` (Status: Clarified, AC-1..AC-8, FR-001..FR-008)
**Area**: `area:infra-ci` — area context present and read: `.agents/areas/infra-ci.md` covers `scripts/**`.

## Approach

### Current behaviour (confirmed in code)

- `scripts/merge_queue.py:451-467` `MergeQueue.closing_issues(n, want="OPEN")` is the only lookup. It runs one GraphQL read for `closingIssuesReferences(first:20)`, returns `[]` on `json.JSONDecodeError`, and otherwise returns the reported numbers whose `state == want`, in reported order. A `RuntimeError` from `_read` (line 332-333, via `_run` line 324-330) currently propagates.
- Merge path: `run_once` line 661 calls `closing_issues(pr["number"])` after `squash_merge`, then `close_issues(numbers, new_head)` (lines 481-488). `close_issues` already re-reads each issue (`gh issue view ... --json state`) and skips `CLOSED` ones.
- Revert path: `handle_red_dev` lines 598-601 reverts first, derives the PR number from the squash subject (`(#N)`), calls `closing_issues(..., want="CLOSED")`, then `reopen_issues(numbers, run["url"])` (lines 546-551). `reopen_issues` has **no per-issue state check today**: it reopens, comments, and labels every number passed to it. FR-005 therefore requires a new guard on this path (see Risks).
- The revert path knows only the PR number, not the body. The merge path already has the body: `open_queue` (lines 352-357) requests `body` in its `gh pr list --json` fields.
- `re` is already imported (line 16); the script is standard-library only.

### Fallback trigger: when the body is consulted

In `closing_issues`, the trigger is the parsed structured result **before any state filtering**:

| GraphQL outcome | Result | Body consulted |
|---|---|---|
| `_read` raises `RuntimeError`, or output is not valid JSON, or parsed value is not a list | `[]` (FR-007: unreadable, no fallback) | No |
| Parsed list is non-empty | Exactly the entries with `state == want` and an integer `number`, in reported order (existing comprehension, lines 466-467) — even if that filtered list is empty (FR-001, AC-3) | No. The body parameter / PR-body fetch is not used. |
| Parsed list is empty (including empty stdout, treated as `"[]"` as today at line 463) | Body-derived candidates, returned **irrespective of `want`** (FR-002, FR-004) | Yes: the `body` parameter when it is not `None`, otherwise `pr_body(n)` |

"Present but none in the sought state" therefore returns empty with no fallback (AC-3 nuance). "No structured references" means zero references reported, not zero after filtering.

### Keyword grammar and de-duplication

Add one compiled pattern next to `AREA_RE`/`NOTE_RE` (lines 34-35) and one pure helper next to the other builders (for example near `build_close_comment`, line 309):

```python
CLOSING_KEYWORD_RE = re.compile(r"\b(?:closes|fixes|resolves)\s*#(\d+)", re.IGNORECASE)

def body_closing_numbers(body):
    if not body:
        return []
    return list(dict.fromkeys(int(m.group(1)) for m in CLOSING_KEYWORD_RE.finditer(body)))
```

- Only `Closes`/`Fixes`/`Resolves`, case-insensitive (FR-003). `\b` requires a whole-word keyword, so `encloses #N` and `closesx #N` do not match. The keyword must be followed by optional whitespace (`\s*`, which also covers tabs/newlines) and `#` plus digits, so the keyword is also a whole word on its right side.
- Each number needs its own keyword: the pattern consumes nothing past the digits, so `Closes #N and #M` and `Closes #N, #M` return only N, while `Closes #N Fixes #M` on one line returns both (FR-006, AC-4).
- `Closed`, `Close`, `fix`, `fixed`, `Resolve`, `resolved`, bare `#N` mentions, and unrecognised PR-number mentions produce no match (FR-006).
- `dict.fromkeys` de-duplicates while preserving first-appearance order (FR-003, AC-3). Structured results keep reported order and are never reordered.

### Body sources on the two paths

- New `pr_body(n)` method: read with `gh pr view <n> --repo <repo> --json body -q .body` through `_read`; on `RuntimeError` return `""`. Used only when `closing_issues` falls back and no body was supplied.
- Merge path (`run_once`, line 661): pass the body already in hand — `closing_issues(pr["number"], body=pr.get("body") or "")`. A known-empty body (`""`, not `None`) returns no candidates without a fetch.
- Revert path (`handle_red_dev`, line 600): call unchanged, `closing_issues(int(match.group(1)), want="CLOSED")`, so `body=None` triggers `pr_body`. An unavailable body yields no candidates, `reopen_issues([])` does nothing, and `handle_red_dev` still returns `"reverted"` after the revert push (FR-007, AC-7). The lookup must not raise for GraphQL read/parse failures or body-fetch failures, otherwise the already-pushed revert would surface as an exception instead of `"reverted"`.

### State-filter interplay and per-issue guards (FR-005)

- Structured path: `closing_issues` filters by `want` (`OPEN` for merge-close, `CLOSED` for reopen), as today.
- Fallback path: `closing_issues` returns candidates for **either** `want` with no state filtering, because a body carries no state (FR-004). The action methods then decide per issue:
  - `close_issues` (lines 481-488): keep the existing per-issue read; tighten the skip condition from `state == "CLOSED"` to `state != "OPEN"` so only currently-open issues are closed (identical for the `OPEN`/`CLOSED` values GitHub returns, fail-safe otherwise). Already-closed candidates get no duplicate closing comment (AC-6).
  - `reopen_issues` (lines 546-551): **add** the mirror guard — read `gh issue view <num> --repo <repo> --json state -q .state` per number (same shape as `close_issues`), skip unless the state is `CLOSED`, with no reopen, comment, or `agent:ci-fix` label for skipped issues (AC-6). Wrap that read in `try/except RuntimeError: continue` so one unreadable issue is skipped and the revert flow still completes. The guard applies to every number passed in; for structured candidates it is redundant with the lookup filter, for fallback candidates it is the load-bearing check.
- Dry-run is unaffected: `run_once` returns before `close_issues` in dry-run (line 658) and `handle_red_dev` returns `"dry-run"` before the revert/reopen lookup (line 582).

## Files to change

All paths confirmed with `ls`/`grep` in the worktree at `d0e0cfe`.

| Path | Confirmed location | Change |
|---|---|---|
| `scripts/merge_queue.py` | `AREA_RE`/`NOTE_RE` lines 34-35; `closing_issues` lines 451-467; `close_issues` lines 481-488; `reopen_issues` lines 546-551; revert lookup line 600; merge lookup line 661; `open_queue` body field line 356 | Add `CLOSING_KEYWORD_RE` and `body_closing_numbers(body)`; refactor `closing_issues` (trigger table above); add `pr_body(n)`; pass `body=pr.get("body") or ""` at line 661; tighten `close_issues` to OPEN-only; add the CLOSED-only guard to `reopen_issues` |
| `scripts/test_merge_queue.py` | Header run command line 8; `RedDevRecoveryTest` line 456; `test_closing_issues_filters_by_state` line 457; stubbed `test_handle_red_dev_reopens_closed_issues` line 464 (stubs at lines 478-479); `test_full_red_path_reverts_with_bot_identity` line 549 (stubs at lines 564-565) | Add the new tests listed under Test plan, in the existing harness style (see below). Existing tests stay unchanged and must keep passing |
| `.github/workflows/ci.yml` | Sibling script-test jobs: `branch-guard-test` lines 108-116, `db-check-test` lines 207-214, `source-guard-test` lines 197-205 | Add a `merge-queue-test` job following the fleet-gated sibling pattern (see Risks: no job runs this suite today) |
| `docs/FLEET.md` | Merge-close paragraph lines 242-245; Red `dev` step 2 line 269 | State the contract as implemented: structured references when reported, body-keyword fallback when none are reported, present-but-none-in-state returns empty, and reopen only for currently-closed issues |

No change to `.github/workflows/merge-queue.yml`: it already runs the script with `GH_TOKEN` (lines 37-49), and `gh pr view`/`gh issue view` are reads under the same token.

## Data and contract changes

- Persisted data, schemas, config, dependencies: **None.** Standard library only (`re` is already imported).
- Internal API only:
  - `closing_issues(self, n, want="OPEN", body=None)` — one new optional parameter with a default. Existing two-argument callers keep working, including the test stubs at `test_merge_queue.py` lines 474 and 564 (`lambda n, want="OPEN": ...`): the revert call site passes no `body`, so those stubs are never called with a third argument. The merge call site is the only caller that passes `body`.
  - New module-level `body_closing_numbers(body)` and `CLOSING_KEYWORD_RE`.
  - New `MergeQueue.pr_body(n)` method.
- External `gh` reads added, each only on the paths noted: `gh pr view --json body` on the revert path only when the structured result is empty; `gh issue view --json state` per candidate in `reopen_issues` (`close_issues` already performs the equivalent read). No new mutations, labels, or permissions.

## Test plan

Harness style confirmed: there are no fake `_read`/`_mutate` classes. Tests are `unittest.TestCase` classes that stub per instance, for example `q._read = lambda args: nodes` (line 460), `q._mutate = lambda args: mutated.append(args)` (line 563), and whole-method stubs (lines 478-479, 564-565). New tests follow that style: a `_read` stub that dispatches on `args` (GraphQL call vs `pr view` vs `issue view` vs `git log`) and records calls, plus a `_mutate` recorder. No live host calls.

New tests to write first, per AC:

- AC-1: keep `test_closing_issues_filters_by_state` (line 457) unchanged — its any-args `_read` stub returns nodes for every call, which also pins that a non-empty structured result never triggers a body fetch. Add `test_structured_present_none_in_state_no_fallback`: nodes present but none `OPEN`, `want="OPEN"` returns `[]` with a keyword body supplied and no `pr view` call; and an overlap case where the body names a structured number, which appears once from the structured result.
- AC-2: `test_fallback_multiple_keywords_one_line_mixed_case` — structured `[]`, body `closes #12 FIXES #34 Resolves #56` returns `[12, 34, 56]`. Add `test_fallback_close_closes_open_issues_with_sha_comment`: fallback numbers into `close_issues` with a stubbed OPEN issue view record one `gh issue close` mutation whose comment is `build_close_comment(sha)`.
- AC-3: `test_fallback_dedupes_preserving_first_appearance` — `Closes #12 Fixes #34 closes #12 Resolves #34` returns `[12, 34]` (covered for overlap by the AC-1 overlap case).
- AC-4: `test_fallback_ignores_bare_and_unrecognised_mentions` — subTest table over bodies: empty, bare `#12`, a PR-number mention without a keyword, `Closed #12`, `Close #12`, `fix #12`, `fixed #12`, `Resolve #12`, `resolved #12`, `encloses #12`, each returning `[]`; plus `Closes #12 and #34` and `Closes #12, #34` each returning only `[12]`.
- AC-5: `test_revert_fallback_reopens_currently_closed` — full `handle_red_dev` path with real `closing_issues`/`reopen_issues`: structured `[]`, PR body with `Closes #11`, issue view `CLOSED`; asserts result `"reverted"`, one reopen mutation with the failed-run comment, and one `gh issue edit --add-label agent:ci-fix` mutation. Also assert the lookup was called with `want="CLOSED"` semantics by checking `closing_issues(12, want="CLOSED")` returns the body candidate.
- AC-6: `test_fallback_close_skips_already_closed` — `close_issues` with issue view `CLOSED` records no mutation. `test_reopen_skips_still_open` — `reopen_issues` with issue view `OPEN` records no mutation (no reopen, comment, or label); a mixed `[closed, open]` list mutates only the closed issue.
- AC-7: `test_unreadable_structured_response_no_fallback` — GraphQL output `not json` returns `[]` even with a keyword body supplied and makes no `pr view` call; a `_read` that raises `RuntimeError` for the GraphQL call also returns `[]`. `test_unavailable_pr_body_on_revert_still_reverts` — structured `[]`, `pr view` raises `RuntimeError`; `handle_red_dev` returns `"reverted"` with the revert recorded and no reopen mutations.
- AC-8: the whole suite passes (below). Existing tests that stub `closing_issues`/`reopen_issues` — `test_handle_red_dev_reopens_closed_issues` (line 464) and `test_full_red_path_reverts_with_bot_identity` (line 549) — must pass unchanged; no existing test calls the real `reopen_issues` or `close_issues` (confirmed by `grep`), so the new guards break no existing test.

Smoke test / quality gate (smallest real run, exact command):

```bash
python3 scripts/test_merge_queue.py
```

Source: documented in the test file header, `scripts/test_merge_queue.py` line 8. Verified at plan time on `d0e0cfe`: 61 tests, OK. This command is the gate until the polish task wires it into CI (below). Changed `.py`/`.md` files must end with a newline (CI `trailing-newline` job, `.github/workflows/ci.yml` lines 225-241).

## Risks

- **No CI job runs this suite today (premise correction).** A search of `.github/workflows/*.yml` and the `Makefile` found no job executing `scripts/test_merge_queue.py`; the only mention is the header command at line 8 and the inventory row at `docs/FLEET.md` line 120. Sibling script self-tests do have jobs — `branch-guard-test` (`ci.yml` lines 108-116, `bash scripts/branch-guard.test.sh`), `source-guard-test` (lines 197-205), `db-check-test` (lines 207-214, always on) — but they are shell self-tests, and the merge-queue suite is a Python unittest script. The plan therefore tasks adding a fleet-gated `merge-queue-test` job (matching `branch-guard-test`/`source-guard-test` and the fleet gate on `merge-queue.yml` line 29) running `python3 scripts/test_merge_queue.py`. If plan-check judges CI wiring out of scope for FR-008, dropping that one job block leaves the documented local command as the gate, with the residual risk that the suite can rot without CI noticing.
- **Harness premise correction.** The suite uses per-instance lambda stubs on `_read`/`_mutate`/methods inside `TestCase` classes, not fake classes. Test tasks above are written against the confirmed style.
- **Reopen guard is new behaviour, not an existing check.** `reopen_issues` (lines 546-551) reopens unconditionally today; `close_issues` (lines 483-486) is the only path with a state re-check. FR-005/AC-6 require adding the guard to `reopen_issues` (task T014). For structured candidates the guard adds one read per issue and skips an issue whose state read fails, where today a reopen would be attempted; that fail-quiet skip is deliberate so a revert already pushed still reports `"reverted"`.
- **Trigger must be checked before state filtering.** If the implementation filters by `want` first and only then checks for emptiness, a present-but-none-in-state result would wrongly fall back to the body (AC-3). The test in AC-1 pins this.
- **Unreadable vs empty must stay distinct.** Today a JSON decode error returns `[]` and a `_read` failure propagates. The refactor returns `[]` for both (FR-007) and must not fall back in either case; a parsed non-list (for example `null` from `--jq`) is also treated as unreadable.
- **`Closes#N` with no whitespace.** The plan pins `\s*` from the spec wording "after optional whitespace" (FR-003). If reviewers prefer requiring whitespace (`\s+`), only the regex and the AC-4 table change.
- **Keyword naming a non-issue number.** A body such as `Closes #<own PR number>` yields a candidate whose `gh issue view` fails. On the reopen path the new `RuntimeError` skip covers it. On the close path the existing behaviour propagates the read failure after the merge; changing that is outside this spec, and the tighter OPEN-only check does not affect it.
- **Extra reads when the fallback fires.** One `gh pr view` on the revert path (only when the structured result is empty) and one `gh issue view` per reopen candidate. No reads are added on the merge path beyond today's `close_issues` reads.
- **State races.** State can change between the structured lookup and the action; the per-issue reads in both action methods are the mitigation, and the reopen guard extends the existing close-path pattern to the revert path.

## Rollback

Revert the implementation PR (or its commits) on `dev`. There are no migrations, stored data, or config changes to undo: closing the fallback returns the queue to GraphQL-only lookups, and removing the CI job/docs wording restores the previous contract text. Issue closes/reopens already performed by the queue between deployment and rollback are external GitHub mutations and are not undone automatically; reopen or close those issues manually if needed.
