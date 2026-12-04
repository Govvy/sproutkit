# Checklist: #1824 — plan and spec quality

- [x] CHK001 Is AC-2 measurable — does it name the exact failure content (method, path, handler)?
- [x] CHK002 Is AC-3 measurable — does removing one guard fail exactly one identifiable route?
- [x] CHK003 Does every AC (AC-1–AC-7) appear in at least one task?
- [x] CHK004 Does every task name an AC or a polish purpose?
- [x] CHK005 Is the allowlist keyed by method and path (not file or position), with a reason per entry?
- [x] CHK006 Do the allowlist entries cover only the three FR-004 categories?
- [x] CHK007 Are the pinned totals (124 / 60 / 60) asserted in the test with a drift plan (T003 re-measures)?
- [x] CHK008 Does the plan change only `apps/api/tests/test_roles.py` (no runtime, catalog, or migration change)?
- [x] CHK009 Does the plan place the test beside the existing registry-coverage check (no new file), per the issue Notes?
- [x] CHK010 Does the plan name only files/functions confirmed with `ls`/`grep` (`test_roles.py`, `conftest.py` fixtures, `deps.py` guards, `CONVENTIONS.md` rows)?
- [x] CHK011 Does the plan state the quality-gate commands and their source (area file api-http checks + AGENTS.md)?
