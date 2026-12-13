# Checklist: #1957 plan quality

- [x] CHK001 Is AC-1 measurable? Yes: build, unit and full e2e suites pass.
- [x] CHK002 Is AC-2 measurable? Yes: `lang` changes after a workspace switch while a `window` marker set before it survives.
- [x] CHK003 Is AC-3 measurable? Yes: a deliberate missing key makes `routing.spec.ts` fail and names the key.
- [x] CHK004 Is AC-4 measurable? Yes: `toHaveAttribute("lang"| "dir")` in `e2e/i18n.spec.ts`.
- [x] CHK005 Does every FR have a task? FR-001→T004/T006, FR-002→T004, FR-003→T002/T004, FR-004→T002/T005, FR-005→T001/T005, FR-006→T001/T004, FR-007→T004/T008, FR-008→T009.
- [x] CHK006 Is the dependency approved? Yes: `react-i18next` approved by the maintainer 2026-12-03 (milestone tracker, D-09).
- [x] CHK007 Does the resolution order match the API? Yes: user → workspace → `Accept-Language`/browser → `en` (milestone scope; #1951 stores the workspace value).
- [x] CHK008 Can `node --test` load the tested modules? Yes: `resolve.ts` and `pseudo.ts` import nothing; tests import them with `.ts` (CONV-FE-07).
- [x] CHK009 Is out-of-scope respected? Yes: only `NotFoundPage` text moves, as the working example.
