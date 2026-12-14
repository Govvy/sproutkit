# Feature Specification: Single-workspace mode shows Workspace Settings by permission

**Issue**: #1916  **Status**: Clarified  **Areas**: area:web-app

## User Scenarios and Testing

### User Story 1 - Workspace owner or admin in single-workspace mode (Priority: P1)

A deployment running in single-workspace mode still has one shared workspace with a name, members and roles. Its owner or admin opens Workspace Settings from the user menu and administers that workspace: renaming it, managing members, creating and editing roles, and handing ownership to another member. What single-workspace mode forbids stays unavailable: creating a second workspace, switching workspaces, deleting the workspace, and leaving it.

**Independent test**: In single-workspace mode, sign in as the shared workspace owner, open the user menu, enter Workspace Settings, rename the workspace, create a role, and confirm no picker, create, delete or leave action is offered for the shared workspace.

**Acceptance scenarios**:
1. Given single-workspace mode is on and the user qualifies to administer the active workspace, When the user opens the user menu, Then the Workspace Settings entry is shown and opening it lands on the first visible section.
2. Given the workspace owner in single-workspace mode, When the user opens General, Then the workspace can be renamed, and When the user opens Roles, Then a role can be created and an existing role can be edited.
3. Given the workspace owner in single-workspace mode, When the user views General, Then ownership transfer to another member is offered and workspace deletion is not offered.
4. Given any user in single-workspace mode, When the user views the workspace areas, Then no workspace switcher picker, no create-a-second-workspace offer, and no leave action for the shared workspace are presented.

### User Story 2 - Member without the required permissions (Priority: P1)

A member whose role does not qualify them to administer the workspace sees no Workspace Settings entry and is refused the settings pages directly. A qualified user who lacks one section permission does not see that section, and its URL behaves like an unknown section URL.

**Independent test**: In single-workspace mode, open the user menu and a settings URL as a non-admin member; then, as an admitted user lacking one section permission, check the settings nav and that section URL.

**Acceptance scenarios**:
1. Given single-workspace mode is on and the member is not a workspace owner or admin, holds no wildcard permission, and lacks the workspace update permission, When the user opens the user menu, Then no Workspace Settings entry is shown.
2. Given the same member, When the user opens a workspace settings URL directly, Then the access-denied page is shown instead of any section.
3. Given an admitted user who lacks one section permission, When the settings nav renders, Then that section is absent, and When the user opens its URL directly, Then the user is redirected to General, as for an unknown section.
4. Given an admitted user in single-workspace mode, When the settings nav renders, Then each section whose permission the user holds is listed and opens.

### User Story 3 - Multi-workspace mode is unchanged (Priority: P1)

With single-workspace mode off, owners and admins keep the entry, the sections, the workspace switcher with its create option, the danger zone, and the leave action for non-owners, exactly as before.

**Independent test**: With single-workspace mode off, repeat the entry, switcher, danger-zone and leave checks for an owner and for a non-admin member.

**Acceptance scenarios**:
1. Given single-workspace mode is off and the user qualifies to administer the active workspace, When the user opens the user menu, Then the Workspace Settings entry is shown and sections are listed by permission as before.
2. Given single-workspace mode is off, When an owner views the workspace areas, Then the switcher picker with its create option, the create-workspace page, and the danger zone deletion and ownership-transfer controls are available as before.
3. Given single-workspace mode is off and the user does not qualify to administer the workspace, When the user opens the user menu, Then no entry is shown, and When the user opens a settings URL directly, Then the access-denied page is shown, as before.

## Requirements

- **FR-001**: The system MUST show the Workspace Settings entry under the same qualification rule in both modes: a deployment superuser, a workspace owner or admin role (any letter case), a wildcard permission, or the workspace update permission in the active workspace. The single-workspace flag MUST NOT influence entry visibility.
- **FR-002**: The system MUST list workspace settings sections by the same per-section permissions in both modes: General for every admitted user, Roles for holders of the role read permission, Users for holders of the member read permission, Jobs for holders of the jobs read permission, and Audit Log for holders of the audit read permission. Sections registered by a project follow the permission they declare, in both modes.
- **FR-003**: The system MUST refuse a direct workspace settings URL with the access-denied page for a user who does not meet FR-001, in both modes. An admitted user who lacks a section permission MUST be redirected from that section URL to General, as for an unknown section, in both modes.
- **FR-004**: In single-workspace mode, every section shown under FR-002 MUST be fully usable by a user holding its permission, including renaming the workspace and creating and editing roles. Showing the entry without working sections does not satisfy this requirement.
- **FR-005**: In single-workspace mode, the system MUST NOT offer creating a second workspace (no create option in the switcher, the create page redirects home, and no create offer on the zero-workspace surfaces), MUST NOT offer switching workspaces (the workspace name is shown without a picker), MUST NOT offer deleting the shared workspace, and MUST NOT offer leaving the shared workspace.
- **FR-006**: Ownership transfer MUST be offered to the workspace owner in both modes, under the same owner rule as today, including in single-workspace mode, and MUST NOT be offered to non-owners. In single-workspace mode the deletion control stays absent alongside it.
- **FR-007**: With single-workspace mode off, entry and section visibility, the switcher picker and its create option, the create page, the danger zone, and the leave action for non-owners MUST behave exactly as before this change.
- **FR-008**: Automated tests MUST cover Workspace Settings visibility with single-workspace mode on and off, including the no-entry case for a member without the qualifying permissions.
- **FR-009**: This change MUST NOT alter server-side authorisation. The server remains the authority for every section's data and actions, and a user lacking a permission is still refused when requesting it directly.

## Acceptance Criteria

- **AC-1**: In single-workspace mode, a qualified owner or admin sees the Workspace Settings entry and lands on the first visible section. (covers FR-001, FR-002)
- **AC-2**: In single-workspace mode, the owner can rename the workspace and can create and edit roles. (covers FR-004)
- **AC-3**: In single-workspace mode, an admitted user lacking a section permission sees no such section in the nav, and its URL redirects to General. (covers FR-002, FR-003)
- **AC-4**: In single-workspace mode, a member who does not meet the qualification rule sees no entry, and a direct settings URL shows access denied. (covers FR-001, FR-003)
- **AC-5**: In single-workspace mode, the workspace name is shown without a picker, the create page redirects home, and the zero-workspace surfaces offer no way to create a workspace. (covers FR-005)
- **AC-6**: In single-workspace mode, no deletion control and no leave action are offered for the shared workspace. (covers FR-005)
- **AC-7**: In single-workspace mode, the owner is offered ownership transfer and a non-owner is not, while deletion remains unoffered. (covers FR-006)
- **AC-8**: With single-workspace mode off, the entry, permission-filtered sections, switcher picker with create option, create page, danger zone, and non-owner leave action behave as before. (covers FR-007)
- **AC-9**: Automated tests pass that cover entry and section visibility with single-workspace mode on and off. (covers FR-008)
- **AC-10**: A user lacking the relevant permission is still refused by the server when requesting section data or an administrative action directly, in both modes. (covers FR-009)

## Edge Cases

- A custom role holding the workspace update permission but only some section permissions: in single-workspace mode the user is admitted and sees exactly the permitted sections.
- A custom role holding, for example, only the role read or member read permission, without the workspace update permission and without an owner or admin role name: no entry and access denied on a direct URL, in both modes. Holding a section permission alone does not qualify a user for the entry.
- An owner or admin role name in any letter case qualifies the user in both modes, as before.
- A deployment superuser or a wildcard-permission holder qualifies in both modes.
- A user in no workspace in single-workspace mode is redirected from workspace settings URLs to the dashboard zero-workspace guidance, which offers no create action, as before.
- A project-registered section with a declared permission follows FR-002 and FR-003 in single-workspace mode: hidden without the permission, its URL redirected like an unknown section.

## Out of Scope

- Server-side authorisation changes: permission definitions, default role permissions, and the server rules for creating, deleting, leaving a workspace or transferring ownership are unchanged.
- Changing the qualification rule for the entry or the per-section permission mapping in either mode.
- New workspace settings sections, settings routing, or changes to profile settings beyond FR-005.
- The API-level availability of leaving a workspace, which is a server rule and is unchanged by this web change.

## Clarifications

- Q: Is the entry rule the qualification rule used today in multi-workspace mode, or visibility for anyone holding at least one section permission? -> A: The rule used today in multi-workspace mode, unchanged in both modes (FR-001); the per-section permissions govern which sections an admitted user sees, not admission itself. (chosen by agent)
- Q: Do the per-section permission rules change in single-workspace mode? -> A: No. Sections follow the same permission mapping in both modes, including project-registered sections (FR-002). (chosen by agent)
- Q: How do settings URLs behave for a single-workspace user who holds the shared workspace? -> A: As in multi-workspace mode: admitted users reach the settings layout and denied section URLs redirect to General; users who do not meet the qualification rule get the access-denied page (FR-003). (chosen by agent)
- Q: In single-workspace mode, is leaving the shared workspace offered anywhere? -> A: No. FR-005 requires no leave action for the shared workspace in single-workspace mode; the server-side leave rule is unchanged and out of scope. (chosen by agent)
- Q: In single-workspace mode, is ownership transfer offered to the workspace owner? -> A: Yes, under the same owner rule as in multi-workspace mode (FR-006); only deletion stays unoffered beside it. (chosen by agent)
