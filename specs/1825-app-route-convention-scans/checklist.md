# Checklist — #1825 Web route convention scans

- [x] CHK001 Is AC-1 measurable — does `cd apps/web && npm test` passing with the new file prove it? Yes: `npm test` runs `node --test "src/**/*.test.ts"` (package.json), which picks up the new file.
- [x] CHK002 Is AC-2 measurable — does the AUTH-04 scan name the moved route path? Yes: T004 asserts per-path with the path in the message; T009 mutates one route to prove it.
- [x] CHK003 Is AC-3 measurable — does the AUTH-05 scan name the unmapped resource? Yes: T005 asserts per-resource; T009 adds one unmapped entry to prove it.
- [x] CHK004 Is AC-4 measurable — does the FE-01 scan name the resource with the unmatched create:? Yes: T006 asserts per-resource; T009 adds one unmatched create: to prove it.
- [x] CHK005 Is AC-5 covered — are the public set and the four exceptions asserted exactly? Yes: T004 asserts set equality on public routes; T005 asserts the exact four-exception allowlist.
- [x] CHK006 Is AC-6 covered — does any failure dump the whole registry text? No: T007 requires a per-offender message on every assert and no bare assert.match.
- [x] CHK007 Does every FR have a task — FR-001..FR-007 mapped? Yes: FR-001→T004, FR-002→T005, FR-003→T006, FR-004/FR-005→T001–T003+T008, FR-006→T007, FR-007→T004–T006 narrow asserts.
- [x] CHK008 Does every task name an AC or a polish purpose? Yes: T001–T009 name AC-1..AC-6; T010 is the build smoke test (polish).
- [x] CHK009 Is the change test-only with no contract change? Yes: only new file is `apps/web/src/app-routes.test.ts`; plan records Data and contract changes: None.
- [x] CHK010 Is the quality gate named with its source? Yes: `npm test` + `npm run build` from `package.json`, `AGENTS.md`, `.agents/areas/web-app.md`, `.github/workflows/ci.yml`.
- [x] CHK011 Are named files/functions confirmed by ls or grep? Yes: `App.tsx`, `accessControlProvider.ts` (BUILT_IN_PERMISSION_MAP, projectPermissionMap), `single-workspace-subscriber.test.ts`, `error-title.test.ts`, `CONVENTIONS.md` rules all read; `app-routes.test.ts` confirmed absent (new) and named in the issue.
