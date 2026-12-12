# Tasks for #1997 — Merge queue closes issues merged to a non-default base

Phases: tests first, implementation, polish. Test tasks are written against the confirmed harness style in `scripts/test_merge_queue.py` (per-instance `_read`/`_mutate`/method stubs inside `TestCase` classes; no live host calls).

## Phase 1 — Setup and tests first

- [x] T001 [AC-1] scripts/test_merge_queue.py — add `test_structured_present_none_in_state_no_fallback`: structured nodes present but none in the sought state returns `[]` with no body consultation and no `pr view` call, plus an overlap case where a body-named structured number appears once from the structured result; keep `test_closing_issues_filters_by_state` unchanged (AC-1, AC-3)
- [x] T002 [AC-2] scripts/test_merge_queue.py — add `test_fallback_multiple_keywords_one_line_mixed_case`: no structured references, body `closes #12 FIXES #34 Resolves #56` on one line returns `[12, 34, 56]` for the merge-close lookup
- [x] T003 [AC-3] scripts/test_merge_queue.py — add `test_fallback_dedupes_preserving_first_appearance`: repeated keyword-named numbers return once each in first-appearance order
- [x] T004 [AC-4] scripts/test_merge_queue.py — add `test_fallback_ignores_bare_and_unrecognised_mentions`: empty body, bare `#N`, PR-number mention without a keyword, `Closed`/`Close`/`fix`/`fixed`/`Resolve`/`resolved` variants, and whole-word case `encloses #N` return nothing; `Closes #N and #M` and `Closes #N, #M` return only N
- [x] T005 [AC-5] scripts/test_merge_queue.py — add revert-path fallback tests: `closing_issues(..., want="CLOSED")` with no structured references returns the body candidates, and a full `handle_red_dev` run reopens a currently-closed fallback issue with the failed-run comment and the `agent:ci-fix` label
- [x] T006 [AC-6] scripts/test_merge_queue.py — add `test_fallback_close_skips_already_closed` (no closing mutation or duplicate comment) and `test_reopen_skips_still_open` (no reopen, comment, or label; mixed closed/open list mutates only the closed issue)
- [x] T007 [AC-7] scripts/test_merge_queue.py — add `test_unreadable_structured_response_no_fallback` (invalid JSON and `_read` raising `RuntimeError` both return `[]`, no body fetch) and `test_unavailable_pr_body_on_revert_still_reverts` (body fetch fails, revert still completes with no reopen mutations)

## Phase 2 — Implementation

- [ ] T008 [AC-2] scripts/merge_queue.py — add `CLOSING_KEYWORD_RE` (`\b(?:closes|fixes|resolves)\s*#(\d+)`, case-insensitive) near `AREA_RE`/`NOTE_RE` and a pure `body_closing_numbers(body)` helper that de-duplicates preserving first-appearance order (AC-2, AC-3, AC-4)
- [ ] T009 [AC-1] scripts/merge_queue.py — refactor `closing_issues(self, n, want="OPEN", body=None)`: `_read` failure, JSON decode error, or non-list parsed value returns `[]` with no fallback; a non-empty parsed list returns exactly the `want`-filtered numbers in reported order with the body never consulted (including when the filtered result is empty); an empty parsed list returns `body_closing_numbers(...)` irrespective of `want` (AC-1, AC-3, AC-7)
- [ ] T010 [AC-7] scripts/merge_queue.py — add `MergeQueue.pr_body(n)` reading `gh pr view --json body` via `_read` and returning `""` on `RuntimeError`; `closing_issues` uses it only when falling back and `body is None`
- [ ] T011 [AC-5] scripts/merge_queue.py — leave the revert call site at `handle_red_dev` passing only `want="CLOSED"` so it reaches the fallback through `pr_body`, and confirm `handle_red_dev` still returns `"reverted"` when no candidates are found
- [ ] T012 [AC-2] scripts/merge_queue.py — pass `body=pr.get("body") or ""` at the merge call site in `run_once`, using the body already fetched by `open_queue` instead of a new read
- [ ] T013 [AC-6] scripts/merge_queue.py — tighten `close_issues` to close only issues whose freshly read state is `OPEN`, skipping all others with no mutation
- [ ] T014 [AC-5] scripts/merge_queue.py — add the per-issue state guard to `reopen_issues`: read current state per issue, reopen/comment/label only when `CLOSED`, skip still-open issues entirely, and skip (without raising) an issue whose state read fails so the revert outcome is unaffected

## Phase 3 — Polish

- [ ] T015 [AC-8] scripts/test_merge_queue.py — run the full suite with `python3 scripts/test_merge_queue.py` from the repo root (command documented at `scripts/test_merge_queue.py` line 8; baseline at plan time was 61 tests OK) and confirm all pre-existing tests pass unchanged alongside the new tests; confirm changed `.py`/`.md` files end with a newline
- [ ] T016 [P] [AC-8] docs/FLEET.md — update the merge-close paragraph (lines 242-245) and Red `dev` step 2 (line 269) to state the implemented contract: structured references when reported, body-keyword (`Closes`/`Fixes`/`Resolves`) fallback only when none are reported, present-but-none-in-state returns empty, reopen only for currently-closed issues
- [ ] T017 [P] [AC-8] .github/workflows/ci.yml — add a fleet-gated `merge-queue-test` job following the `branch-guard-test`/`source-guard-test` pattern, running `python3 scripts/test_merge_queue.py` (no job runs this suite today; see plan Risks)
