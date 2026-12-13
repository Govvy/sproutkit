# Feature Specification: Designate support users reachable without member:read

**Issue**: #2005  **Status**: Clarified  **Areas**: area:api-http, area:api-domain  **Milestone**: 01 - Messaging & Notifications

## User Scenarios and Testing

### User Story 1 - An administrator designates support users (Priority: P1)

A workspace administrator designates specific active members as support users and later removes the designation, so that members who cannot read the full member list can still reach those designated users.

**Independent test**: With an administrator account and a second active member, designate that member, confirm the designated-only listing contains them, remove the designation, and confirm they no longer appear.

**Acceptance scenarios**:

1. Given an active member who is not designated, When a user holding `member:update` designates them, Then the membership is designated in that workspace only.
2. Given a designated member, When a user holding `member:update` removes the designation, Then the membership is no longer designated.
3. Given a user without `member:update`, When they attempt either operation, Then the attempt is refused and the designation state does not change.

### User Story 2 - A member without member:read finds and messages designated support users (Priority: P1)

An active member who has `message:create` but not `member:read` obtains only the designated support users of their workspace and starts a conversation with one of them.

**Independent test**: With a caller holding `message:create` without `member:read`, list designated support users, then start a conversation with a listed user and confirm creation succeeds.

**Acceptance scenarios**:

1. Given designated and non-designated active members, When the caller lists designated support users, Then only designated active members are returned.
2. Given a designated active support user, When the caller creates a conversation with them as the other participant, Then the conversation is created.

### User Story 3 - A member without member:read cannot initiate with non-designated users (Priority: P1)

The same caller cannot bypass discovery restrictions by calling conversation creation directly with a non-designated member's identifier.

**Independent test**: With the caller from story 2, attempt to create a conversation with an active non-designated member and confirm the attempt is refused and no conversation is created.

**Acceptance scenarios**:

1. Given an active non-designated member, When a caller without `member:read` creates a conversation with them, Then creation is refused.
2. Given a caller with `member:read`, When they create a conversation with any active member, Then creation succeeds as before.

### User Story 4 - Existing member and participant behaviour is unchanged (Priority: P2)

Users with `member:read` keep the full member list, and participants of existing conversations keep reading and responding without `member:read`.

**Independent test**: Confirm the full member list still returns all members for a `member:read` holder, and a participant without `member:read` can still read and send in an existing conversation.

**Acceptance scenarios**:

1. Given a user with `member:read`, When they list members, Then all members are returned as before, each showing its designation state.
2. Given a participant without `member:read` in an existing conversation, When they read or send in that conversation, Then the behaviour is unchanged even if the other participant is not, or is no longer, designated.

## Requirements

### Designation storage and lifecycle

- **FR-001**: The system MUST store support designation as a flag on the individual workspace membership record. A user MAY be designated in one workspace and not in another; designation MUST NOT carry across workspaces.
- **FR-002**: There MUST be at most one designation for a given membership in a given workspace. New memberships MUST start undesignated.
- **FR-003**: Designation MUST be independent of role: changing a member's role MUST NOT change their designation, and designating a member MUST NOT change their role or permissions. A designated member gains no permission and loses none by being designated.
- **FR-004**: Removing a membership MUST end its designation. If the same user later rejoins the workspace, the new membership MUST start undesignated.
- **FR-005**: Only an active membership MAY become designated. Attempting to designate an invited or suspended membership MUST be refused with a conflict response (409) and MUST NOT change state. Suspending a designated member MUST NOT clear the designation; while non-active the member is excluded by FR-010 and FR-012, and on reactivation a retained designation applies again unless removed. Removing a designation MAY be applied to a membership in any status.

### Designation administration

- **FR-006**: Designating and removing a designation MUST require the caller to hold `member:update` in the workspace, in addition to being an active member of that workspace. The workspace owner role (wildcard) and the administrator role (whose default permission set includes `member:update`) satisfy this requirement by the existing defaults.
- **FR-007**: A caller without `member:update` attempting to designate or remove a designation MUST receive a 403 refusal with code `permission_missing`, and no state MUST change.
- **FR-008**: The target of designation or removal MUST be a membership of the caller's workspace. A target outside the workspace MUST be refused as a member not found in this workspace (404), with no state change in any workspace.
- **FR-009**: Designating an already designated active membership, and removing the designation from a membership that is not designated, MUST succeed idempotently, leaving the state unchanged. A successful operation MUST return the target membership and its resulting designation state. The full member list (`member:read`) MUST show each member's current designation state so administration surfaces can display it.

### Designated-only listing

- **FR-010**: The system MUST allow an active workspace member who holds `message:create` to retrieve the designated support users of their workspace without holding `member:read`. Holding `member:read` MUST NOT be required, and holding `member:read` alone without `message:create` MUST NOT satisfy this capability.
- **FR-011**: A caller who does not hold `message:create`, or who is not an active member of the workspace, MUST be refused the designated-only listing with a 403 refusal (`permission_missing` where the refusal is a missing permission). No member data MUST be returned on refusal.
- **FR-012**: The designated-only listing MUST contain only memberships that are designated and active in the caller's workspace. Invited or suspended designated members MUST be excluded. When no active member is designated, the result MUST be an empty list.
- **FR-013**: Each entry in the designated-only listing MUST contain only the minimal identity needed to start a conversation: the user identifier, the display name as shown in the member list, and the avatar URL. It MUST NOT contain email addresses, roles, permission sets, or other member-list fields, and MUST NOT contain any non-designated member.
- **FR-014**: The designated-only listing MUST have a stable order: by display name ascending, with the user identifier ascending as tie-breaker.

### Conversation initiation

- **FR-015**: Conversation creation MUST enforce this rule server-side, before any conversation, participant, message, or notification side effect. When the creator lacks `member:read` in the workspace, every other participant MUST be a designated active member; if any other participant is not designated, the whole creation MUST be refused. A mixed participant list containing any non-designated member MUST NOT be partially created. The existing validation that other participants are active members MUST continue to apply and MUST be decided before this designation rule, so a non-active participant keeps the existing refusal.
- **FR-016**: Refusal under FR-015 MUST be a 403 response with code `permission_missing`, identifying the missing `member:read` permission, consistent with the existing permission-gate refusal shape. A 404 response MUST NOT be used for this refusal: the target is an active member whose existence is not hidden, only initiation is restricted.
- **FR-017**: When the creator holds `member:read`, conversation creation with any active member MUST remain unchanged, whether or not any participant is designated.
- **FR-018**: This rule MUST apply to every new conversation creation request by a creator without `member:read`. Creation does not return an existing conversation in place of creating one, so an existing conversation with the same participants MUST NOT bypass the rule. Participants of existing conversations MUST retain their current ability to read, send, and respond without `member:read`, regardless of current designation state, and removing a designation MUST NOT affect existing conversations.

### Audit and API keys

- **FR-019**: A designation change and a designation removal MUST each produce an audit record identifying the workspace, the acting user, the target membership and user, the action, and the resulting state. No-op repeats under FR-009, refused administration attempts, designated-only listings, and refused conversation creations MUST NOT produce a designation audit record.
- **FR-020**: API-key callers MUST be judged by the API key's own permission list, never by the key owner's role, with no special case for this feature: designation administration requires `member:update` on the key, the designated-only listing requires `message:create` on the key, and the initiation restriction in FR-015 is decided by whether the key's list contains `member:read`. Audit records for API-key administration MUST identify the key-owning user as the actor, as existing audited API-key actions do.

## Acceptance Criteria

- **AC-1**: A user holding `member:update` can designate an active workspace member as a support user and remove that designation; the designation is scoped to that workspace only. (covers FR-001, FR-002, FR-005, FR-006, FR-009)
- **AC-2**: A user without `member:update` cannot designate or remove a support user; the attempt is refused with 403 `permission_missing` and no state changes. (covers FR-007, FR-019)
- **AC-3**: An active workspace member who has `message:create` but not `member:read` can retrieve the workspace's designated support users without holding `member:read`; the result contains only designated active members, with user identifier, display name, and avatar URL only, in stable order, and not the full member list. (covers FR-010, FR-012, FR-013, FR-014)
- **AC-4**: That user can start a conversation whose other participant is a designated support user, without holding `member:read`. (covers FR-015, FR-017, FR-018)
- **AC-5**: Through this path, a user without `member:read` cannot initiate a conversation with a non-designated user: non-designated users are not returned as support users, and initiation to them is refused server-side with 403 `permission_missing` before any conversation side effect, including when submitted directly to the conversation-creation operation or combined with a designated participant. (covers FR-013, FR-015, FR-016, FR-018)
- **AC-6**: A user with `member:read` keeps current behaviour: the full member list and conversation creation with any active member are unchanged, and the member list additionally shows each member's designation state. (covers FR-009, FR-017)
- **AC-7**: Existing participant-based behaviour is unchanged: any participant can still read and respond/send in conversations they belong to without `member:read`, and non-active (invited/suspended) members cannot be designated or added as participants. (covers FR-005, FR-015, FR-018)
- **AC-8**: Invited and suspended members never appear in the designated-only listing or become newly designated; a suspended designated member who is reactivated is listed again unless the designation was removed, and a removed-and-rejoined member starts undesignated. (covers FR-004, FR-005, FR-012)
- **AC-9**: Designation and removal of a designation are audited with actor, target, workspace, and resulting state; no-op repeats, refused attempts, listings, and refused initiations produce no designation audit record. (covers FR-009, FR-019)
- **AC-10**: An API key judged by its own permission list can administer designations only with `member:update`, list designated support users only with `message:create`, and initiate conversations unrestricted only when its list contains `member:read`. (covers FR-020)
- **AC-11**: Designation carries no purpose or category label: administering and listing a designation exposes no category, and returning the same member to undesignated or designated states involves no label. (covers FR-001, FR-006, FR-013)

## Edge Cases

- No designated active members: the designated-only listing is empty, and a caller without `member:read` cannot initiate a conversation with anyone.
- A multi-participant creation by a caller without `member:read` where only some participants are designated: the whole request is refused with no partial conversation.
- The creator is among the participant identifiers supplied: the creator is not counted as an "other participant" for the designation rule, as in existing creation behaviour.
- Designating the same membership concurrently or repeatedly: exactly one designation exists, repeats are idempotent no-ops, and only an actual change is audited.
- A designated member is suspended: they disappear from the designated-only listing and cannot be newly added to a conversation, while their existing conversations keep the current participant behaviour.
- A designated member's role changes, including to or from administrator: designation and its discoverability are unaffected.
- The same user is a member of two workspaces and designated in only one: listing and initiation in the other workspace do not see the designation.
- A caller without `member:read` already participates in a conversation with a user who is later undesignated: reading and responding in that conversation continue unchanged.

## Out of Scope

- Any web administration control and any Support section UI (sibling issues #2006 and #2007 consume this API).
- Purpose or category labels on a designation, such as billing versus technical support; see Clarifications.
- Groups and group messaging, and any marker distinguishing support conversations from ordinary conversations.
- Changing who may add or remove participants of an existing conversation; that path keeps its current rules.
- Changing the `member:read` full member list, the default permissions of any role, or the existing `message:create` enforcement on conversation creation beyond the designation rule in FR-015.
- New notifications for designation changes, beyond the audit record in FR-019.

## Clarifications

- Q: Where is designation stored: a flag on the membership record, workspace flags, or a dedicated role? -> A: A designation flag on the individual membership record (FR-001). Workspace flags are a workspace-wide feature-flag setting, not per-member state, and encoding members there would conflate unrelated concerns; a dedicated role would replace the member's functional role and grant or withhold permissions, while designation must be independent of role and permissions (FR-003). A membership flag gives the required per-workspace-member scope, dies with the membership (FR-004), and needs no duplicate-designation handling (FR-002). (chosen by agent)
- Q: Which existing permission administers designation, and what happens without it? -> A: `member:update`, the existing member-management permission already required for role changes and suspend/reactivate member operations. The owner role's wildcard and the administrator role's default set include it. Without it the refusal is the existing 403 `permission_missing` shape (FR-006, FR-007, AC-2). (chosen by agent)
- Q: When a caller without `member:read` tries to initiate with a non-designated active member, is the refusal 403 `permission_missing` or a 404 that hides the member? -> A: 403 `permission_missing` naming the missing `member:read` permission (FR-016). This matches the existing permission-gate refusal shape and the acceptance wording "initiation to them is refused"; the member is an active co-member, so existence is not hidden — only discovery and initiation are restricted. The check is server-side at creation, before any side effect, including for direct API submissions and mixed participant lists (FR-015, AC-5). (chosen by agent)
- Q: Do purpose or category labels (for example billing or technical support) accompany a designation in this issue? -> A: No. Designation is a binary state only (FR-001, AC-11). None of AC-1 to AC-7 requires a label, the sibling administration and Support-section issues consume a binary designation, and the parent frames differentiated destinations as future Groups evolution. Labels are deferred with Groups. (chosen by agent)
- Q: What exactly does the designated-only listing return, who may call it, and in what order? -> A: An active member holding `message:create` (session role or API-key list; `member:read` neither required nor sufficient alone) receives only designated active members, each with user identifier, display name, and avatar URL and nothing else, ordered by display name then user identifier (FR-010 to FR-014). This is the minimal identity needed to start a conversation, without exposing the full member list's email, role, or other fields to callers who cannot read it. (chosen by agent)

## Assumptions

- Conversation creation today always creates a new conversation and never returns an existing one for the same participants; FR-018 is written for that behaviour and introduces no lookup-or-return path.
- API-key administration actions record the key-owning user as the audit actor, matching existing audited actions performed with API keys.
- Existing conversation-creation enforcement for session callers is unchanged by this feature; the only new initiation rule is FR-015. The designated-only listing's `message:create` requirement applies to session and API-key callers alike (FR-010, FR-020).
