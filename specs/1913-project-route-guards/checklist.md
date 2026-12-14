# Checklist: Project route guards (#1913)

- [x] CHK001 Is every AC (AC-1..AC-15) measurable as written? Yes — each names an observable render, redirect, header, menu or docs outcome.
- [x] CHK002 Does every FR have at least one covering task? Yes — FR-001..FR-013 map through AC-1..AC-15 to T001..T015.
- [x] CHK003 Does every AC appear in at least one task? Yes — AC-1..AC-13 in T001/T002/T003/T005/T006/T009/T010, AC-14 in T011..T014, AC-15 in T015 (AC-8 additionally in T004).
- [x] CHK004 Is the fail-closed rule (FR-002/AC-8) covered on both route and menu sides? Yes — single normalizeProjectAccess in T004, unit-tested in T001, used by T005 and T006.
- [x] CHK005 Is the stale-header requirement (FR-008/AC-9/AC-10) decided rather than deferred? Yes — root-cause fix in T009/T010 with tests-first regression in T003; plan states AC-9/AC-10 cannot pass without it.
- [x] CHK006 Does the plan keep the closed public set true in the same change (FR-012)? Yes — T011 rewords CONV-AUTH-04 text and Check; no enforcing test exists to update (check tracked as #1825, CONVENTIONS.md:382).
- [x] CHK007 Are all named files confirmed to exist (or marked new)? Yes — every path was read/grepped in the worktree; new files are lib/projectAccess.ts, lib/projectAccess.test.ts, e2e/project-route-guards.spec.ts.
- [x] CHK008 Is the demo change minimal and the default demo entry untouched? Yes — T007/T008 only add ungated demo components and entries; project-demo stays default ("workspace").
- [x] CHK009 Does the test plan use only documented repo commands? Yes — make web-test / web-build / web-test-e2e from the Makefile (web-build Makefile:207-209, web-test :211-213, web-test-e2e :219-220).
- [x] CHK010 Are compat and rollback stated? Yes — optional seam field, absent = today's behaviour; revert restores routing, docs revert with code (plan.md Data/contract + Rollback).
- [x] CHK011 Is the AC-8 e2e residual (no shipped invalid demo route) stated openly? Yes — plan Risks: unit normalization + workspace-bucket e2e composition, flagged for plan-check.
- [x] CHK012 Are CONV IDs touched named? Yes — CONV-AUTH-04 (changed, T011), CONV-AUTH-05 (analysed, unchanged), CONV-FE-07 (followed by T004/T001).
