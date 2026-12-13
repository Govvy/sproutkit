# Feature Specification: Workspace settings routes from the registry

**Issue**: #1965  **Status**: Clarified  **Areas**: area:web-app

## User Scenarios and Testing

### User Story 1 - Registered workspace tab opens its own page (Priority: P1)

An adopter registers a workspace settings tab from the project-owned area. The tab appears in the settings nav and opens its own page at its own URL, without any edit to template-owned routing.

**Independent test**: Register a section with a new key from the project-owned area and open `/settings/workspace/<key>` as a workspace admin.

**Acceptance scenarios**:
1. Given a section registered from the project-owned area, When an admin clicks its nav entry, Then the section's own component renders at `/settings/workspace/<key>`.

### User Story 2 - Permission-gated registered tab (Priority: P1)

A registered section that declares a permission is hidden from users who lack it, and its URL behaves like an unknown section for them.

**Independent test**: Open a registered, permission-gated section URL as a user without the permission.

**Acceptance scenarios**:
1. Given a registered section with a permission the user lacks, When the user opens the nav, Then the tab is not listed.
2. Given the same section, When the user opens its URL directly, Then the user is redirected to the General tab, as for an unknown section.

### User Story 3 - Existing tabs unchanged (Priority: P1)

General, roles, jobs, users and audit keep their URLs.

**Independent test**: Open each existing URL and confirm it renders its own section.

**Acceptance scenarios**:
1. Given the existing built-in tabs, When each `/settings/workspace/<key>` URL is opened, Then the matching section renders.

### User Story 4 - Adopter knows where to register (Priority: P2)

The documentation tells an adopter to call `register()` from a project-owned file under the project area.

**Independent test**: Read the documentation and follow it with a new section.

**Acceptance scenarios**:
1. Given the documentation, When an adopter adds a tab, Then no template-owned file is edited beyond the one-time seam.

## Requirements

- **FR-001**: The system MUST generate one workspace settings route per section in the workspace settings registry, including sections registered after the built-ins.
- **FR-002**: The system MUST render a registered section's own component at `/settings/workspace/<key>`.
- **FR-003**: The system MUST hide a section whose permission the user lacks and MUST redirect its URL like an unknown section.
- **FR-004**: The system MUST keep the URLs of the built-in tabs unchanged.
- **FR-005**: The system MUST provide a project-owned file where `register()` is called, and it MUST be loaded without edits to template-owned files per tab.
- **FR-006**: The documentation MUST name the project-owned location for `register()`.
- **FR-007**: A test MUST cover a registered section rendering.

## Acceptance Criteria

- **AC-1**: A section registered from the project area appears in the nav and renders its own component at `/settings/workspace/<key>`. (covers FR-001, FR-002, FR-005)
- **AC-2**: A registered section whose `permission` the user lacks is hidden and its URL redirects as unknown sections do. (covers FR-003)
- **AC-3**: The URLs `general`, `roles`, `jobs`, `users` and `audit` under `/settings/workspace/` keep working. (covers FR-004)
- **AC-4**: An automated test covers a registered section rendering. (covers FR-007)
- **AC-5**: The registry documentation and project area documentation name the project-owned file for `register()`. (covers FR-005, FR-006)

## Edge Cases

- A section registered with a key equal to a built-in key replaces that built-in (registry behaviour); the route follows the registry.
- A section with `visible: false` stays routable and stays out of the nav.
- A key that is not registered redirects to General.
- A user without workspace admin rights still sees the existing access-denied page, before any section is considered.
- Registration must happen before routes are read; a section registered later than first render is not routed.

## Out of Scope

- New settings areas.
- Changes to the user or profile settings registries.
- Changes to the workspace admin guard.

## Clarifications

- Q: Where is `register()` called from? -> A: A project-owned file in the project area, loaded by the project area's index that the app already imports; this is the extension-seam pattern in the project area (docs/UPGRADING.md lists `src/project/index.ts` exports as a seam, and `apps/*/src/project/**` as project-owned). (chosen by agent)
- Q: Does a missing permission redirect or show access denied? -> A: Redirect to General, as unknown sections do, per the issue's AC wording. (chosen by agent)
- Q: Should a `visible: false` section be routable? -> A: Yes; the registry type documents it as hidden from nav but still routable. (chosen by agent)
- Q: Do built-in sections keep the redirect-by-permission behaviour too? -> A: Yes, the same rule applies to every section, built-in or registered; the admin guard already limits who reaches them. (chosen by agent)
