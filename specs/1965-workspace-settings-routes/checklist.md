# Checklist — #1965 Workspace settings routes from the registry

- [x] CHK001 Does every AC (AC-1..AC-5) appear in at least one task? (T001-T011 cover all five.)
- [x] CHK002 Does every FR map to an AC? (FR-001/002/005 to AC-1, FR-003 to AC-2, FR-004 to AC-3, FR-007 to AC-4, FR-005/006 to AC-5.)
- [x] CHK003 Does every task name an AC or a polish purpose? (T011 is the gate; the rest carry AC tags.)
- [x] CHK004 Is AC-2 measurable? (Yes: `isSectionDenied` and `getVisible` results asserted in the test.)
- [x] CHK005 Does the plan add no dependency, backend, migration, config or env change? (None.)
- [x] CHK006 Is the test scope honest about `node --test` limits? (Yes: no `.tsx` import; real registry and layout are checked by source text and by `npm run build`.)
- [x] CHK007 Are the named paths confirmed? (`App.tsx`, `types.ts`, `WorkspaceSettingsLayout.tsx`, `registry.ts`, `project/index.ts` exist; `docs/UPGRADING.md` line 139 lists the project index seam.)
- [x] CHK008 Does the plan keep the user and profile registries untouched? (Yes, out of scope.)
