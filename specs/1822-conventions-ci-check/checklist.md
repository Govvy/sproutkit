# Checklist: `make conventions-check` (issue #1822)

- [x] CHK001 Is every AC measurable by running the check? AC-1/AC-2/AC-3 are exit-code + output assertions on `make conventions-check`; AC-4 is the PR's CI run; AC-5 is a docs diff; AC-6 is `git status --short`. Yes.
- [x] CHK002 Does every FR have a task? FR-001/FR-002 → T001, T002; FR-003 → T002, T006; FR-004 → T004; FR-005 → T005; FR-006 → T008. Yes.
- [x] CHK003 Does every task name an AC or polish purpose? All eight tasks carry an AC tag. Yes.
- [x] CHK004 Is the DATA-06 pattern corrected? The issue's `\|` under `-E` matches a literal pipe (verified empty on this branch); plan.md and T001 require single-pipe `os\.environ|os\.getenv` (verified to return exactly the two allowlisted lines). Yes.
- [x] CHK005 Are all six grep rules covered and no extra check added? T002 implements exactly string-subject, concatenated-subject, import boundary, subscribe boundary, timestamp, settings-access; DATA-03 filename `find` stays in #1828. Yes.
- [x] CHK006 Is the allowlist keyed by file and line for all three known matches? conversations.py:746, embedded.py:25, extensions.py:30; AC-3 verified by T007. Yes.
- [x] CHK007 Does the docs update match the owner's answers? CONV-DATA-06 deviations row added in the same change, EVT row full, DATA row partial with DATA-03 pending #1828 (T005). Yes.
- [x] CHK008 Are all named files/functions confirmed to exist? `scripts/db-check.sh`, `Makefile` targets, `.github/workflows/ci.yml` jobs, `CONVENTIONS.md` tables, and all three allowlisted lines verified with `grep`/`sed` on this branch. Yes.
- [x] CHK009 Does the plan keep the change check-only? T008 asserts only four files change; no runtime, config, or migration edits. Yes.
- [x] CHK010 Are script hygiene requirements captured? Executable bit (like `db-check.sh`), trailing newline (enforced `trailing-newline` job covers `.sh`/`.md`), repo-root execution, GNU-grep note. Yes.
