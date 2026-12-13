# Tasks — #1965 Workspace settings routes from the registry

## Phase 1: Setup and tests first
- [x] T001 [AC-1] [AC-2] [AC-4] apps/web/src/pages/settings/workspace/registered-section.test.ts — test a registered section is listed, routed by key, renders its own component, and is denied without its permission (fails first)
- [x] T002 [AC-3] apps/web/src/pages/settings/workspace/registered-section.test.ts — test the built-in registry keys stay `general`, `roles`, `jobs`, `users`, `audit`
- [x] T003 [AC-5] apps/web/src/pages/settings/workspace/registered-section.test.ts — test the registry and project index sources name the project registration file

## Phase 2: Implementation
- [x] T004 [AC-2] apps/web/src/pages/settings/types.ts — add the pure `isSectionDenied` helper
- [x] T005 [AC-1] [AC-3] apps/web/src/App.tsx — generate workspace settings routes from `workspaceSettings.sections`, keep the catch-all, remove unused imports
- [x] T006 [AC-2] apps/web/src/pages/settings/workspace/WorkspaceSettingsLayout.tsx — redirect to General when the current section is denied
- [x] T007 [P] [AC-1] [AC-5] apps/web/src/project/workspaceSettings.ts — new project-owned registration file with a commented example
- [x] T008 [AC-1] [AC-5] apps/web/src/project/index.ts — side-effect import of the new file and doc comment update

## Phase 3: Polish
- [x] T009 [P] [AC-5] apps/web/src/pages/settings/workspace/registry.ts — doc comment names the project file; layout hint text updated in T006
- [x] T010 [P] [AC-5] docs/UPGRADING.md — list the new project seam where `src/project/index.ts` exports are listed
- [x] T011 [AC-1] [AC-2] [AC-3] apps/web — quality gate: `npm test` and `npm run build`
