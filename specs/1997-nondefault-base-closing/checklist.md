# Checklist for #1997 — Merge queue closes issues merged to a non-default base

- [x] CHK001 Is every FR (FR-001..FR-008) covered by at least one task in tasks.md?
- [x] CHK002 Is every AC (AC-1..AC-8) covered by at least one test-first task and, where it needs code, one implementation task?
- [x] CHK003 Are all spec premises confirmed against the code with exact paths/lines (closing_issues lines 451-467, merge lookup line 661, revert lookup line 600, close_issues lines 481-488, reopen_issues lines 546-551)?
- [x] CHK004 Are spec/code contradictions recorded instead of designed around (no CI job runs scripts/test_merge_queue.py today; harness is per-instance stubs, not fake classes; reopen_issues has no state check today)?
- [x] CHK005 Does the plan keep the narrow keyword grammar: only Closes/Fixes/Resolves, whole words, case-insensitive, each number with its own keyword, de-duplicated in first-appearance order?
- [x] CHK006 Does the plan trigger the fallback only on zero structured references reported, keeping present-but-none-in-state as empty with no fallback (AC-3)?
- [x] CHK007 Is the new reopen state guard tasked explicitly (T014), including the still-open skip and the state-read-failure skip, instead of assumed to exist?
- [x] CHK008 Are the unreadable-structured (no fallback) and unavailable-body-on-revert (revert still completes) cases both tasked and tested (FR-007, AC-7)?
- [x] CHK009 Is the fallback applied to both lookups with candidates returned irrespective of `want`, and the per-issue state check left to the action methods (FR-004, FR-005)?
- [x] CHK010 Is the exact gate/smoke command named with its source (`python3 scripts/test_merge_queue.py`, scripts/test_merge_queue.py line 8), including the baseline result?
- [x] CHK011 Is `closing_issues` signature compatibility addressed (optional `body=None`; existing two-argument test stubs at lines 474 and 564 keep working)?
- [x] CHK012 Is a docs/FLEET.md contract update tasked for the changed behaviour description (lines 242-245 and 269)?
- [x] CHK013 Does the plan avoid scope creep (no new verb forms, no bare second numbers, no default-branch or host-setting change, no backfill, no union with structured results)?
- [x] CHK014 Does the plan state that there are no data/schema/config/dependency changes, and give a rollback that needs no migration?
