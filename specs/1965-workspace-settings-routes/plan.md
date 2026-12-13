# Plan: Workspace settings routes from the registry (#1965)

Spec: `specs/1965-workspace-settings-routes/spec.md`.

## Approach

- `App.tsx` maps `workspaceSettings.sections` to child routes of the workspace settings layout, the same way it maps `userSettings.sections`. The five hand-written routes and their imports are removed; the catch-all redirect to General stays.
- The layout already computes the user's permissions and the visible sections. It also redirects when the section named by the current URL exists in the registry and the user lacks its permission, to `/settings/workspace/general`, the target unknown keys already use. A pure helper next to `createSettingsRegistry` decides this so a test can cover it without a DOM.
- Registration happens in a new project-owned file under `apps/web/src/project/`, imported for its side effect from `apps/web/src/project/index.ts`, which `App.tsx` already imports. The file ships with no registered section, only a commented example, so no demo tab appears in the nav.
- Routes are read when `App` renders, after all module imports ran, so a section registered at import time is routed.
- The registry doc comment and the layout hint name the project file.

## Files to change

- `apps/web/src/App.tsx`: replace the five workspace section routes with a `workspaceSettings.sections.map(...)`; drop the section imports that become unused (`GeneralSection`, `RolesSection`, `JobsSection`, `UsersSection`, `AuditLogSection`) and the stale "keep this map in sync" comment on the user settings routes only if untrue; import `workspaceSettings` from the registry.
- `apps/web/src/pages/settings/types.ts`: add a pure helper `isSectionDenied(registry, key, can)` (true when the key is registered and `can(section.permission)` is false).
- `apps/web/src/pages/settings/workspace/WorkspaceSettingsLayout.tsx`: redirect to General when the current section is denied; update the hint text to name the project file.
- `apps/web/src/pages/settings/workspace/registry.ts`: update the doc comment to say `register()` is called from the project file.
- `apps/web/src/project/workspaceSettings.ts` (new): project-owned registration file with a commented example.
- `apps/web/src/project/index.ts`: side-effect import of the new file; update its doc comment to list workspace settings tabs as a seam.
- `apps/web/src/pages/settings/workspace/registered-section.test.ts` (new): the tests below.
- `docs/UPGRADING.md`: add the new project file to the list of seams if that list names `src/project/index.ts` exports (line 139 area).

## Data and contract changes

None to the API, schemas, persisted data, config or dependencies. Public web seam: `isSectionDenied` is added to `pages/settings/types.ts`; `SettingsSection` is unchanged.

## Test plan

Tests are plain `node --test` modules, written first (`apps/web/package.json` `test` script), with `react-dom/server` and `createElement` instead of JSX, since `.tsx` cannot load and there is no jsdom.

- AC-1: create a registry with the five built-in keys (stub components), `register()` a new section, assert `sections` contains it, `getVisible` lists it, and `renderToStaticMarkup(createElement(section.component))` outputs its own markup. Also assert the route keys derived from `sections` include the new key.
- AC-2: `isSectionDenied` is true for a registered section whose permission `can` rejects, false when allowed, false for no permission, false for an unregistered key; `getVisible` omits the section.
- AC-3: assert the built-in registry keys are exactly `general`, `roles`, `jobs`, `users`, `audit` by reading the real registry source text for `key:` entries (the real registry imports `.tsx`, which `node --test` cannot load).
- AC-4: the AC-1 test is the covering test.
- AC-5: a test reading the registry and project-index sources asserting they name `project/workspaceSettings`.
- Smoke: `cd apps/web && npm run build` (tsc and vite build), the smallest real run of the built artifact the repo documents.

## Risks

- `risk:high`: `App.tsx` routing and permission-gated access. A wrong redirect could hide built-in tabs; mitigated by deriving the gate from the same `can` used for the nav, and the unchanged admin guard.
- Registration order: a project file that registers after first render is not routed; documented as an edge case.
- Built-in sections with a permission now redirect instead of rendering for an admin lacking it. The admin guard and nav already hide them, so this only closes direct-URL access.

## Rollback

Revert the commit: the hand-written routes return, and the project file is removed. No data or config to undo.
