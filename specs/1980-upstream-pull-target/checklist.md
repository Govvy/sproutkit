# Checklist: #1980

- [x] CHK001 Is every FR covered by at least one AC? (FR-001..FR-011 map to AC-1..AC-11.)
- [x] CHK002 Does every AC appear in at least one task?
- [x] CHK003 Is each AC observable by exit code, message or repository state?
- [x] CHK004 Is the root versus prefix detection rule stated and shared with the path-check script?
- [x] CHK005 Is the handling of annotated and lightweight tags stated (resolve to commit)?
- [x] CHK006 Is it stated that no push and no extra commit occur?
- [x] CHK007 Is the behaviour on conflicts and on a failing path report defined (what runs, what does not)?
- [x] CHK008 Is the test hook for db-check named and limited to the self-test?
- [x] CHK009 Does the plan add no new CI job and reuse `template-paths`?
- [x] CHK010 Does the plan keep the manual steps in docs/UPGRADING.md?
