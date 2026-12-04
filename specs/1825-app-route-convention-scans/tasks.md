# Tasks — #1825 Web route convention scans

## Setup and tests first

- [ ] T001 [AC-1] apps/web/src/App.tsx — confirm current routes, resources array, and Authenticated key="app" subtree boundaries in the text.
- [ ] T002 [P] [AC-3] apps/web/src/providers/accessControlProvider.ts — confirm BUILT_IN_PERMISSION_MAP keys and projectPermissionMap spread for the coverage scan.
- [ ] T003 [P] [AC-1] apps/web/src/components/single-workspace-subscriber.test.ts — confirm readFileSync + message-style assertion pattern to copy.

## Implementation

- [ ] T004 [AC-2, AC-5] apps/web/src/app-routes.test.ts — add AUTH-04 scan: routes outside the authenticated layout equal the documented public set exactly.
- [ ] T005 [AC-3, AC-5] apps/web/src/app-routes.test.ts — add AUTH-05 scan: every resources name has a PERMISSION_MAP key except the four allowlisted exceptions with reasons.
- [ ] T006 [AC-4] apps/web/src/app-routes.test.ts — add FE-01 scan: every resource with create: has a matching Route path.
- [ ] T007 [AC-6] apps/web/src/app-routes.test.ts — give every failure a per-path/per-resource message; no bare assert.match over the whole file.

## Polish

- [ ] T008 [AC-1] apps/web/src/app-routes.test.ts — run cd apps/web && npm test, fix until green.
- [ ] T009 [AC-2, AC-3, AC-4] apps/web/src/app-routes.test.ts — run the three mutation checks (move a route, add an unmapped resource, add an unmatched create:) and revert.
- [ ] T010 [polish] apps/web/src/app-routes.test.ts — run cd apps/web && npm run build smoke test (tsc --noEmit + vite build).
