# Checklist: In-app set password for passwordless users (#1872)

- [x] CHK001 Is every AC observable and testable as written (status code, sign-in outcome, shown form, audit row)?
- [x] CHK002 Does every FR-001..FR-013 map to at least one AC (FR-001→AC-1, FR-002→AC-2, FR-003→AC-3, FR-004→AC-4, FR-005→AC-5, FR-006→AC-1/AC-6, FR-007→AC-7, FR-008→AC-8, FR-009→AC-9, FR-010→AC-10/AC-13, FR-011→AC-11, FR-012→AC-12, FR-013→AC-10/AC-14)?
- [x] CHK003 Does every AC-1..AC-14 appear in at least one task in tasks.md?
- [x] CHK004 Does every task name an AC or a polish purpose?
- [x] CHK005 Is every file named in the plan confirmed to exist on the plan base (`c14e7fab`) by ls/grep, with the new files marked new?
- [x] CHK006 Is the #1871 precondition stated (build waits for PR #2040 merge; rebase then re-verify) with the exact SecuritySection insertion points named?
- [x] CHK007 Is the AUTH_PASSWORD_ENABLED=false decision stated in spec and plan with its precedent (reset route's 403) and flagged for plan-check?
- [x] CHK008 Is the password-presence signal decided (additive `password_set` on `/me` only, not in `user_to_dict`) with the leak/inference reasoning stated?
- [x] CHK009 Are the touched CONV-* ids listed in the plan header with the per-id consequence stated?
- [x] CHK010 Does the plan state the session, audit, rate-limit and two-factor behaviour of a successful set, each mirroring a named existing flow?
- [x] CHK011 Is there a smoke test (targeted Playwright spec + targeted pytest) and are the gate commands sourced (Makefile targets, area files, CI)?
- [x] CHK012 Does the spec name no files or functions, and does the plan change no spec requirement (the 403-vs-400 disabled status, the two-factor requirement and the revoke-all choice are the spec's own agent-chosen clarifications, flagged in both)?
- [x] CHK013 Is rollback stated, including that passwords set during the window remain set after a revert?
- [x] CHK014 Are the residual risks named for plan-check (stateless access-token window, identity-loading form flash, shared-helper extraction touchpoints)?
