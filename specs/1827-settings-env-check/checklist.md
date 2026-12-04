# Checklist: CONV-CFG-02 settings-vs-template check (#1827)

- [x] CHK001 Is AC-1 measurable? Yes — script prints nothing and exits 0 on the finished branch (T007 verifies).
- [x] CHK002 Is AC-2 measurable? Yes — synthetic field produces `missing <NAME>` plus non-zero exit (T001 reproduces pre-fix, T007 verifies post-fix).
- [x] CHK003 Is AC-3 measurable? Yes — commented-out entry passes the `^#? *NAME=` lookup (T007 probes with a temporary `#` prefix).
- [x] CHK004 Is AC-4 measurable? Yes — both names present in the template, each with a comment and an active value (T008 greps).
- [x] CHK005 Is AC-5 measurable? Yes — no `CONV-CFG-02` row under Known deviations (T008 greps).
- [x] CHK006 Is AC-6 measurable? Yes — `make` target passes and an ungated CI job runs the script (T008 checks both).
- [x] CHK007 Does every FR have a task? FR-001/FR-002 → T001, T003, T007; FR-003 → T003, T007; FR-004 → T004, T008; FR-005 → T005, T008; FR-006 → T006, T008.
- [x] CHK008 Does every AC appear in at least one task? AC-1 → T002, T007; AC-2 → T001, T007; AC-3 → T007; AC-4 → T008; AC-5 → T008; AC-6 → T008 (T003–T006 build what T007–T008 verify).
- [x] CHK009 Is any task unneeded by ACs or polish? No — T001/T002 are reproduction, T003–T006 are the fix, T007–T009 are verification plus the documented quality gate.
- [x] CHK010 Are all named files confirmed? Yes — `scripts/check-label-contract.sh`, `Makefile`, `.github/workflows/ci.yml`, `apps/api/src/settings.py`, `apps/api/.env.example`, `docs/architecture/CONVENTIONS.md` all confirmed via `ls`/`grep`; `scripts/check-conventions.sh` confirmed absent, which justifies the standalone-script choice.
- [x] CHK011 Are spec edge cases covered? Yes — digits/multi-underscore names (no mapping change, uppercase transform only), non-field indented lines (regex unchanged from the rule), leading-whitespace comments (`#? *` allows them), one-directional check (stale entries not failures) — noted in plan Approach, probed in T007.
- [x] CHK012 Does the plan change only what the spec requires? Yes — no runtime, schema, migration, or dependency change; `.env.example` values mirror existing defaults.
- [x] CHK013 Is the placement decision recorded with rationale? Yes — standalone script because `check-conventions.sh` does not exist (#1822 still open); spec clarification permits either.
- [x] CHK014 Is the secret check resolved? Yes — both tunables are plain integers with non-secret defaults; active values per spec Clarifications (no new question needed).
