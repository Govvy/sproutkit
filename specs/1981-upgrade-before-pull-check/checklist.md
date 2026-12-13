# Checklist: #1981

- [x] CHK001 Does every FR (FR-001 to FR-007) map to at least one AC?
- [x] CHK002 Is AC-2 measurable (exit code and named pattern)?
- [x] CHK003 Is "mention" defined precisely (literal string in a line added in the range)?
- [x] CHK004 Does every AC appear in at least one task?
- [x] CHK005 Does every task name an AC or a polish purpose?
- [x] CHK006 Are edge cases (missing file, comment-only edit, glob characters, BASE-only mention) covered by tasks?
- [x] CHK007 Is unchanged behaviour for ranges without a path-list change covered by a test (AC-5)?
- [x] CHK008 Does the plan avoid workflow changes, given `promote.yml` already fails on a non-zero exit?
- [x] CHK009 Is a smoke test named that runs the real command?
- [x] CHK010 Are the quality gate commands taken from files in the repo (`ci.yml` job `release-notes`, `trailing-newline`, `check-label-contract.sh`)?
- [x] CHK011 Are rollback steps stated?
- [x] CHK012 Does the plan name only files confirmed to exist (`scripts/release-notes.sh`, `scripts/release-notes.test.sh`, `docs/UPGRADING.md`, `docs/FLEET.md`, `CHANGELOG.md`, `Makefile`)?
